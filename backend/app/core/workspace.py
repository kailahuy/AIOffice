from __future__ import annotations

import json
import os
import resource
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from app.config import settings


class WorkspaceError(ValueError):
    """Raised when a requested workspace operation is invalid or unsafe."""


class WorkspaceService:
    """Project-scoped file workspace and allowlisted build/test runner.

    Files are always confined to one AVCO project directory. Commands are
    selected from a fixed list and invoked without a shell. Build/test commands
    still execute the project's own build scripts; this is not an OS-level
    security sandbox.
    """

    IGNORED_DIRECTORIES = {
        ".git", ".venv", "venv", "node_modules", "__pycache__", ".build", ".swiftpm",
        "dist", "build", "DerivedData", "Pods", ".idea",
    }
    MAX_FILE_BYTES = 256_000
    MAX_LIST_ENTRIES = 300
    MAX_OUTPUT_CHARS = 24_000
    DEFAULT_TIMEOUT_SECONDS = 120
    MAX_TIMEOUT_SECONDS = 240

    TOOL_CATALOG = [
        {
            "name": "workspace.list_files",
            "description": "List files and directories inside this project's isolated workspace.",
            "arguments": {"directory": "relative path; optional, default '.'"},
        },
        {
            "name": "workspace.read_file",
            "description": "Read a UTF-8 text file inside this project's workspace; large files can be read in chunks.",
            "arguments": {
                "path": "relative file path",
                "offset_chars": "optional character offset, default 0",
                "max_chars": "optional chunk size, maximum 16000 characters",
            },
        },
        {
            "name": "workspace.write_file",
            "description": "Create or replace a UTF-8 text file inside this project's workspace.",
            "arguments": {
                "path": "relative file path",
                "content": "complete UTF-8 file content",
            },
        },
        {
            "name": "workspace.write_files",
            "description": "Create or replace up to 20 UTF-8 text files in one tool call (2 MB total).",
            "arguments": {
                "files": "array of objects with relative path and complete UTF-8 content",
            },
        },
        {
            "name": "workspace.run_check",
            "description": (
                "Run one supported project check without a shell: python_tests, "
                "python_compile, node_install, node_build, node_test, swift_test, ios_build, android_build, android_test, or git_status."
            ),
            "arguments": {
                "check": "one supported check identifier",
                "test_directory": "optional relative directory for python_tests",
                "working_directory": "optional relative package/project directory for Node or Gradle checks",
                "project_path": "relative .xcodeproj or .xcworkspace for ios_build",
                "scheme": "Xcode scheme for ios_build",
                "timeout_seconds": "optional integer, capped at 240",
            },
        },
    ]

    def __init__(self, root: str | Path | None = None):
        configured_root = root if root is not None else settings.workspaces_dir
        self.root = Path(configured_root).expanduser().resolve()

    @classmethod
    def tool_catalog(cls) -> list[dict[str, Any]]:
        return [dict(item) for item in cls.TOOL_CATALOG]

    @staticmethod
    def _safe_project_id(project_id: int | str) -> str:
        value = str(project_id).strip()
        if not value or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in value):
            raise WorkspaceError("Invalid project identifier")
        return value

    def project_root(self, project_id: int | str, create: bool = True) -> Path:
        safe_id = self._safe_project_id(project_id)
        self.root.mkdir(parents=True, exist_ok=True)
        root = (self.root / f"project-{safe_id}").resolve()
        try:
            root.relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceError("Project workspace escaped the workspace root") from exc
        if create:
            root.mkdir(parents=True, exist_ok=True)
        return root

    def _resolve_path(
        self,
        project_id: int | str,
        relative_path: str,
        *,
        allow_root: bool = False,
    ) -> tuple[Path, Path]:
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise WorkspaceError("A non-empty relative path is required")
        candidate_path = Path(relative_path)
        if candidate_path.is_absolute():
            raise WorkspaceError("Absolute paths are not allowed")
        if any(part in {"..", ""} for part in candidate_path.parts):
            raise WorkspaceError("Path traversal is not allowed")
        if not allow_root and str(candidate_path) in {".", ""}:
            raise WorkspaceError("A file path is required")

        root = self.project_root(project_id)
        current = root
        for part in candidate_path.parts:
            current = current / part
            if current.exists() and current.is_symlink():
                raise WorkspaceError("Symbolic links are not allowed in the workspace")

        resolved = current.resolve(strict=False)
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise WorkspaceError("Path escapes this project's workspace") from exc
        return root, resolved

    def list_files(
        self,
        project_id: int | str,
        directory: str = ".",
        max_entries: int = 150,
    ) -> dict[str, Any]:
        root, target = self._resolve_path(
            project_id,
            directory or ".",
            allow_root=True,
        )
        if not target.exists():
            return {"directory": directory, "items": [], "count": 0}
        if not target.is_dir():
            raise WorkspaceError("Requested path is not a directory")

        limit = max(1, min(int(max_entries), self.MAX_LIST_ENTRIES))
        items: list[dict[str, Any]] = []
        for current_dir, directories, filenames in os.walk(target, followlinks=False):
            directories[:] = sorted(
                name for name in directories
                if name not in self.IGNORED_DIRECTORIES
                and not (Path(current_dir) / name).is_symlink()
            )
            for name in sorted(filenames):
                path = Path(current_dir) / name
                if path.is_symlink():
                    continue
                try:
                    relative = path.relative_to(root).as_posix()
                    size = path.stat().st_size
                except (OSError, ValueError):
                    continue
                items.append({"path": relative, "type": "file", "size_bytes": size})
                if len(items) >= limit:
                    return {"directory": directory, "items": items, "count": len(items), "truncated": True}

            for name in directories:
                path = Path(current_dir) / name
                try:
                    relative = path.relative_to(root).as_posix()
                except ValueError:
                    continue
                items.append({"path": relative, "type": "directory"})
                if len(items) >= limit:
                    return {"directory": directory, "items": items, "count": len(items), "truncated": True}

        items.sort(key=lambda item: (item["path"], item["type"]))
        return {"directory": directory, "items": items, "count": len(items), "truncated": False}

    def reset_generated_application(self, project_id: int | str) -> dict[str, Any]:
        """Replace generated app files while preserving user inputs and non-app data."""
        root = self.project_root(project_id)
        removed = []
        for name in [
            "src", "public", "index.html", "package.json", "package-lock.json",
            "tsconfig.json", "tsconfig.app.json", "vite.config.ts", "README.md",
        ]:
            path = root / name
            if path.is_symlink():
                raise WorkspaceError("Symbolic links are not allowed in the workspace")
            if path.is_dir():
                shutil.rmtree(path)
                removed.append(name)
            elif path.exists():
                path.unlink()
                removed.append(name)
        return {"status": "PASS", "removed": removed}

    def read_file(
        self,
        project_id: int | str,
        path: str,
        *,
        offset_chars: int = 0,
        max_chars: int = 12_000,
    ) -> dict[str, Any]:
        _, target = self._resolve_path(project_id, path)
        if not target.exists() or not target.is_file():
            raise WorkspaceError(f"File not found: {path}")
        size = target.stat().st_size
        if size > self.MAX_FILE_BYTES:
            raise WorkspaceError(
                f"File is too large to read ({size} bytes; limit {self.MAX_FILE_BYTES})"
            )
        try:
            content = target.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise WorkspaceError("Only UTF-8 text files can be read with this tool") from exc
        offset = max(0, int(offset_chars))
        limit = max(1, min(int(max_chars), 16_000))
        chunk = content[offset:offset + limit]
        next_offset = offset + len(chunk)
        return {
            "path": path,
            "content": chunk,
            "size_bytes": size,
            "total_characters": len(content),
            "offset_chars": offset,
            "next_offset_chars": next_offset if next_offset < len(content) else None,
            "truncated": next_offset < len(content),
        }

    def write_file(
        self,
        project_id: int | str,
        path: str,
        content: str,
    ) -> dict[str, Any]:
        if not isinstance(content, str):
            raise WorkspaceError("File content must be a string")
        encoded = content.encode("utf-8")
        if len(encoded) > self.MAX_FILE_BYTES:
            raise WorkspaceError(
                f"File is too large to write ({len(encoded)} bytes; limit {self.MAX_FILE_BYTES})"
            )

        root, target = self._resolve_path(project_id, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-check the path after creating directories to reject a symlink race.
        current = root
        for part in target.relative_to(root).parts[:-1]:
            current = current / part
            if current.is_symlink():
                raise WorkspaceError("Symbolic links are not allowed in the workspace")
        if target.exists() and target.is_symlink():
            raise WorkspaceError("Symbolic links are not allowed in the workspace")

        temporary = target.with_name(target.name + ".avco-tmp")
        if temporary.exists() and temporary.is_symlink():
            raise WorkspaceError("Unsafe temporary file path")
        temporary.write_bytes(encoded)
        temporary.replace(target)
        return {
            "path": target.relative_to(root).as_posix(),
            "written": True,
            "size_bytes": len(encoded),
        }

    def write_files(
        self,
        project_id: int | str,
        files: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Write a bounded batch of project files in one model tool call."""
        if not isinstance(files, list) or not files:
            raise WorkspaceError("files must be a non-empty array")
        if len(files) > 20:
            raise WorkspaceError("A single batch may contain at most 20 files")

        validated = []
        seen_paths = set()
        total_bytes = 0
        for item in files:
            if not isinstance(item, dict):
                raise WorkspaceError("Each batch file must be an object")
            relative_path = item.get("path")
            file_content = item.get("content")
            if not isinstance(relative_path, str) or not isinstance(file_content, str):
                raise WorkspaceError("Each batch file needs string path and content fields")
            normalized_path = Path(relative_path).as_posix()
            if normalized_path in seen_paths:
                raise WorkspaceError(f"Duplicate path in write batch: {normalized_path}")
            seen_paths.add(normalized_path)
            encoded = file_content.encode("utf-8")
            if len(encoded) > self.MAX_FILE_BYTES:
                raise WorkspaceError(
                    f"File is too large to write ({normalized_path}; limit {self.MAX_FILE_BYTES} bytes)"
                )
            total_bytes += len(encoded)
            if total_bytes > 2 * 1024 * 1024:
                raise WorkspaceError("A single write batch is limited to 2 MB of UTF-8 content")
            # Validate every destination before changing any file.
            self._resolve_path(project_id, normalized_path)
            validated.append((normalized_path, file_content))

        written = []
        errors = []
        for relative_path, file_content in validated:
            try:
                written.append(self.write_file(project_id, relative_path, file_content))
            except (WorkspaceError, OSError) as exc:
                errors.append({
                    "path": relative_path,
                    "error": f"{type(exc).__name__}: {str(exc)[:500]}",
                })

        return {
            "status": "PASS" if not errors else "PARTIAL",
            "written": len(written) == len(validated),
            "written_count": len(written),
            "requested_count": len(validated),
            "files": written,
            "errors": errors,
            "total_bytes": total_bytes,
        }

    def resolve_download_file(self, project_id: int | str, relative_path: str) -> Path:
        """Resolve one regular file for a download response without reading it into memory."""
        _, target = self._resolve_path(project_id, relative_path)
        if target.is_symlink() or not target.is_file():
            raise WorkspaceError(f"Workspace file not found: {relative_path}")
        return target

    def create_project_archive(self, project_id: int | str) -> dict[str, Any]:
        """Create a ZIP of deliverable files while excluding caches and dependencies."""
        root = self.project_root(project_id, create=False)
        if not root.exists():
            raise WorkspaceError("Project workspace does not exist")

        self.root.mkdir(parents=True, exist_ok=True)
        archive_fd, archive_name = tempfile.mkstemp(
            prefix=f"avco-project-{self._safe_project_id(project_id)}-",
            suffix=".zip",
            dir=self.root,
        )
        os.close(archive_fd)
        archive_path = Path(archive_name)
        files_added = 0
        total_uncompressed_bytes = 0
        max_archive_source_bytes = 300 * 1024 * 1024

        try:
            with zipfile.ZipFile(
                archive_path,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=6,
            ) as archive:
                for current_dir, directories, filenames in os.walk(root, followlinks=False):
                    current_path = Path(current_dir)
                    directories[:] = sorted(
                        name for name in directories
                        if name not in self.IGNORED_DIRECTORIES
                        and not (current_path / name).is_symlink()
                    )

                    for filename in sorted(filenames):
                        source = current_path / filename
                        if source.is_symlink() or filename.endswith(".avco-tmp"):
                            continue
                        try:
                            size = source.stat().st_size
                            relative = source.relative_to(root).as_posix()
                        except (OSError, ValueError):
                            continue

                        if size > self.MAX_FILE_BYTES and source.suffix.lower() not in {
                            ".zip", ".mp4", ".mov", ".pdf", ".png", ".jpg", ".jpeg"
                        }:
                            # Large generated artifacts may still be delivered,
                            # but arbitrary oversized text files are omitted.
                            continue
                        total_uncompressed_bytes += size
                        if total_uncompressed_bytes > max_archive_source_bytes:
                            raise WorkspaceError(
                                "Project workspace exceeds the 300 MB archive limit"
                            )
                        archive.write(source, arcname=relative)
                        files_added += 1

            if files_added == 0:
                raise WorkspaceError("Project workspace contains no deliverable files")
            return {
                "path": archive_path,
                "filename": f"AVCO_Project_{self._safe_project_id(project_id)}_Workspace.zip",
                "files": files_added,
                "uncompressed_bytes": total_uncompressed_bytes,
                "archive_bytes": archive_path.stat().st_size,
            }
        except Exception:
            archive_path.unlink(missing_ok=True)
            raise

    def available_checks(self) -> list[dict[str, Any]]:
        checks = [
            ("python_tests", "Run Python unittest discovery", "python3", "backend"),
            ("python_compile", "Compile Python source files", "python3", "backend"),
            ("node_install", "Install package dependencies without lifecycle scripts", "npm", "frontend"),
            ("node_build", "Run the package's npm build script", "npm", "frontend"),
            ("node_test", "Run the package's npm test script in CI mode", "npm", "frontend"),
            ("swift_test", "Run Swift Package Manager tests", "swift", "ios"),
            ("ios_build", "Build an Xcode project for the iOS Simulator", "xcodebuild", "ios"),
            ("android_build", "Build an Android debug APK using the project Gradle wrapper", "java", "android"),
            ("android_test", "Run Android debug unit tests using the project Gradle wrapper", "java", "android"),
            ("git_status", "Read local Git status and diff summary", "git", "source_control"),
            ("react_native_doctor", "Run React Native environment diagnostics", "npx", "mobile_hybrid"),
            ("expo_doctor", "Run Expo project diagnostics", "npx", "mobile_hybrid"),
            ("flutter_analyze", "Analyze a Flutter project", "flutter", "mobile_hybrid"),
            ("flutter_test", "Run Flutter tests", "flutter", "mobile_hybrid"),
            ("flutter_build", "Build a Flutter Android APK", "flutter", "mobile_hybrid"),
        ]
        return [
            {
                "name": name,
                "description": description,
                "available": shutil.which(executable) is not None,
                "category": category,
            }
            for name, description, executable, category in checks
        ]

    def run_check(
        self,
        project_id: int | str,
        check: str,
        *,
        test_directory: str = "tests",
        working_directory: str = ".",
        project_path: str = "",
        scheme: str = "",
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        root = self.project_root(project_id)
        timeout = self.DEFAULT_TIMEOUT_SECONDS
        if timeout_seconds is not None:
            timeout = max(5, min(int(timeout_seconds), self.MAX_TIMEOUT_SECONDS))

        command: list[str]
        command_cwd = root
        if check == "python_tests":
            _, tests_path = self._resolve_path(project_id, test_directory)
            if not tests_path.is_dir():
                raise WorkspaceError(f"Python test directory not found: {test_directory}")
            relative_tests = tests_path.relative_to(root).as_posix()
            command = ["python3", "-m", "unittest", "discover", "-s", relative_tests, "-v"]
        elif check == "python_compile":
            command = ["python3", "-m", "compileall", "-q", "."]
        elif check in {"node_install", "node_build", "node_test"}:
            _, package_root = self._resolve_path(
                project_id,
                working_directory or ".",
                allow_root=True,
            )
            if not package_root.is_dir():
                raise WorkspaceError(f"Node working directory not found: {working_directory}")
            command_cwd = package_root
            package_file = package_root / "package.json"
            if not package_file.is_file():
                raise WorkspaceError("package.json was not found in the project workspace")
            try:
                package = json.loads(package_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise WorkspaceError(f"Cannot read package.json: {exc}") from exc
            if check == "node_install":
                command = ["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund"]
            else:
                script_name = "build" if check == "node_build" else "test"
                scripts = package.get("scripts", {}) if isinstance(package, dict) else {}
                if script_name not in scripts:
                    raise WorkspaceError(f"package.json does not define a '{script_name}' script")
                command = ["npm", "run", script_name]
        elif check == "swift_test":
            _, swift_root = self._resolve_path(
                project_id,
                working_directory or ".",
                allow_root=True,
            )
            if not (swift_root / "Package.swift").is_file():
                raise WorkspaceError("Package.swift was not found in the project workspace")
            command_cwd = swift_root
            command = ["swift", "test"]
        elif check in {"android_build", "android_test"}:
            _, android_root = self._resolve_path(
                project_id,
                working_directory or ".",
                allow_root=True,
            )
            if not android_root.is_dir():
                raise WorkspaceError(f"Android working directory not found: {working_directory}")
            wrapper = android_root / "gradlew"
            if wrapper.is_symlink() or not wrapper.is_file():
                raise WorkspaceError(
                    f"Gradle wrapper not found in Android working directory: {working_directory}"
                )
            command_cwd = android_root
            gradle_task = "assembleDebug" if check == "android_build" else "testDebugUnitTest"
            command = ["bash", str(wrapper), gradle_task]
        elif check == "ios_build":
            if not project_path or not scheme:
                raise WorkspaceError("ios_build requires project_path and scheme")
            _, xcode_path = self._resolve_path(project_id, project_path)
            if not xcode_path.exists() or xcode_path.suffix not in {".xcodeproj", ".xcworkspace"}:
                raise WorkspaceError("project_path must identify an existing .xcodeproj or .xcworkspace")
            command = [
                "xcodebuild",
                "-project" if xcode_path.suffix == ".xcodeproj" else "-workspace",
                str(xcode_path),
                "-scheme", scheme,
                "-configuration", "Debug",
                "-sdk", "iphonesimulator",
                "CODE_SIGNING_ALLOWED=NO",
                "build",
            ]
        elif check == "git_status":
            if not (root / ".git").exists():
                raise WorkspaceError("Git metadata was not found in the project workspace")
            command = ["git", "status", "--short"]
        elif check in {"react_native_doctor", "expo_doctor"}:
            _, package_root = self._resolve_path(
                project_id,
                working_directory or ".",
                allow_root=True,
            )
            if not (package_root / "package.json").is_file():
                raise WorkspaceError("package.json was not found in the project workspace")
            command_cwd = package_root
            command = (
                ["npx", "react-native", "doctor"]
                if check == "react_native_doctor"
                else ["npx", "expo-doctor"]
            )
        elif check in {"flutter_analyze", "flutter_test", "flutter_build"}:
            _, flutter_root = self._resolve_path(
                project_id,
                working_directory or ".",
                allow_root=True,
            )
            if not (flutter_root / "pubspec.yaml").is_file():
                raise WorkspaceError("pubspec.yaml was not found in the project workspace")
            command_cwd = flutter_root
            command = (
                ["flutter", "analyze"]
                if check == "flutter_analyze"
                else ["flutter", "test"]
                if check == "flutter_test"
                else ["flutter", "build", "apk"]
            )
        else:
            raise WorkspaceError(
                "Unsupported check. Use python_tests, python_compile, node_install, "
                "node_build, node_test, react_native_doctor, expo_doctor, "
                "flutter_analyze, flutter_test, flutter_build, swift_test, ios_build, "
                "android_build, android_test, or git_status."
            )

        sandbox_mode = str(settings.workspace_sandbox_mode or "host").lower()
        if sandbox_mode == "docker":
            docker = shutil.which("docker")
            if not docker:
                return {
                    "check": check,
                    "status": "UNAVAILABLE",
                    "command": command,
                    "error": "Docker sandbox is configured but Docker is unavailable.",
                }
            relative_cwd = command_cwd.relative_to(root).as_posix()
            image = (
                settings.workspace_python_image
                if check in {"python_tests", "python_compile"}
                else settings.workspace_node_image
                if check.startswith("node_")
                else ""
            )
            if not image:
                return {
                    "check": check,
                    "status": "UNAVAILABLE",
                    "command": command,
                    "error": f"Docker sandbox is not configured for {check}.",
                }
            network = "default" if check == "node_install" else "none"
            container_cwd = (
                "/workspace"
                if relative_cwd == "."
                else f"/workspace/{relative_cwd}"
            )
            command = [
                docker,
                "run",
                "--rm",
                "--network",
                network,
                "--cpus",
                str(settings.workspace_cpu_count),
                "--memory",
                f"{settings.workspace_memory_mb}m",
                "--pids-limit",
                "256",
                "--read-only",
                "--tmpfs",
                "/tmp:rw,noexec,nosuid,size=256m",
                "-v",
                f"{root}:/workspace",
                "-w",
                container_cwd,
                image,
                Path(command[0]).name,
                *command[1:],
            ]
        else:
            executable = shutil.which(command[0])
            if not executable:
                return {
                    "check": check,
                    "status": "UNAVAILABLE",
                    "command": command,
                    "error": f"Required executable '{command[0]}' is not installed on this AVCO host.",
                }
            command[0] = executable

        environment = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", str(root)),
            "CI": "1",
            "LANG": os.environ.get("LANG", "C.UTF-8"),
        }
        try:
            def limit_host_process() -> None:
                if sandbox_mode != "host":
                    return
                cpu_seconds = max(1, int(timeout))
                memory_bytes = max(256, int(settings.workspace_memory_mb)) * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
                resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
                resource.setrlimit(resource.RLIMIT_NPROC, (1024, 1024))
                try:
                    resource.setrlimit(
                        resource.RLIMIT_AS,
                        (memory_bytes, memory_bytes),
                    )
                except (OSError, ValueError):
                    pass

            completed = subprocess.run(
                command,
                cwd=command_cwd,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
                shell=False,
                preexec_fn=limit_host_process if os.name == "posix" else None,
            )
            stdout = (completed.stdout or "")[-self.MAX_OUTPUT_CHARS:]
            stderr = (completed.stderr or "")[-self.MAX_OUTPUT_CHARS:]
            return {
                "check": check,
                "status": "PASS" if completed.returncode == 0 else "FAIL",
                "return_code": completed.returncode,
                "command": command,
                "stdout": stdout,
                "stderr": stderr,
                "timed_out": False,
            }
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else str(exc.stdout or "")
            stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else str(exc.stderr or "")
            return {
                "check": check,
                "status": "TIMEOUT",
                "command": command,
                "stdout": stdout[-self.MAX_OUTPUT_CHARS:],
                "stderr": stderr[-self.MAX_OUTPUT_CHARS:],
                "timeout_seconds": timeout,
            }

    def execute_tool(
        self,
        project_id: int | str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        args = arguments if isinstance(arguments, dict) else {}
        if tool_name == "workspace.list_files":
            return self.list_files(
                project_id,
                directory=str(args.get("directory") or "."),
                max_entries=args.get("max_entries", 150),
            )
        if tool_name == "workspace.read_file":
            return self.read_file(
                project_id,
                str(args.get("path") or ""),
                offset_chars=args.get("offset_chars", 0),
                max_chars=args.get("max_chars", 12_000),
            )
        if tool_name == "workspace.write_file":
            return self.write_file(
                project_id,
                str(args.get("path") or ""),
                args.get("content", ""),
            )
        if tool_name == "workspace.write_files":
            return self.write_files(
                project_id,
                args.get("files", []),
            )
        if tool_name == "workspace.run_check":
            return self.run_check(
                project_id,
                str(args.get("check") or ""),
                test_directory=str(args.get("test_directory") or "tests"),
                project_path=str(args.get("project_path") or ""),
                scheme=str(args.get("scheme") or ""),
                working_directory=str(args.get("working_directory") or "."),
                timeout_seconds=args.get("timeout_seconds"),
            )
        raise WorkspaceError(f"Tool is not available: {tool_name}")
