import asyncio
import json
import tempfile
import zipfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.tool_execution import ToolExecutionEngine
from app.core.workspace import WorkspaceError, WorkspaceService
from app.core.toolchain_bootstrap import preflight


class WorkspaceServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.workspace = WorkspaceService(Path(self.temp_dir.name))

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_projects_have_separate_workspace_roots(self):
        self.workspace.write_file(10, "README.md", "Project ten")
        self.workspace.write_file(11, "README.md", "Project eleven")

        first = self.workspace.read_file(10, "README.md")
        second = self.workspace.read_file(11, "README.md")

        self.assertEqual(first["content"], "Project ten")
        self.assertEqual(second["content"], "Project eleven")
        self.assertNotEqual(
            self.workspace.project_root(10),
            self.workspace.project_root(11),
        )

    def test_write_read_and_chunk_large_text_files(self):
        source = "0123456789" * 100
        written = self.workspace.write_file(1, "src/sample.txt", source)

        first = self.workspace.read_file(1, "src/sample.txt", max_chars=100)
        second = self.workspace.read_file(
            1,
            "src/sample.txt",
            offset_chars=first["next_offset_chars"],
            max_chars=100,
        )

        self.assertTrue(written["written"])
        self.assertEqual(first["content"], source[:100])
        self.assertEqual(second["content"], source[100:200])
        self.assertTrue(first["truncated"])
        self.assertEqual(second["offset_chars"], 100)

    def test_batch_writer_creates_multiple_files_and_rejects_duplicate_paths(self):
        result = self.workspace.write_files(5, [
            {"path": "Sources/App.swift", "content": "import SwiftUI\\n"},
            {"path": "README.md", "content": "# Demo\\n"},
        ])

        self.assertTrue(result["written"])
        self.assertEqual(result["written_count"], 2)
        self.assertEqual(
            self.workspace.read_file(5, "Sources/App.swift")["content"],
            "import SwiftUI\\n",
        )
        with self.assertRaises(WorkspaceError):
            self.workspace.write_files(5, [
                {"path": "same.txt", "content": "first"},
                {"path": "same.txt", "content": "second"},
            ])

    def test_list_files_ignores_generated_dependencies(self):
        self.workspace.write_file(1, "src/main.py", "print('hello')")
        self.workspace.write_file(1, "node_modules/pkg/index.js", "ignored")

        listing = self.workspace.list_files(1)

        paths = {item["path"] for item in listing["items"]}
        self.assertIn("src", paths)
        self.assertIn("src/main.py", paths)
        self.assertNotIn("node_modules/pkg/index.js", paths)

    def test_path_traversal_and_absolute_paths_are_rejected(self):
        with self.assertRaises(WorkspaceError):
            self.workspace.write_file(1, "../outside.txt", "no")
        with self.assertRaises(WorkspaceError):
            self.workspace.read_file(1, "/etc/passwd")

    def test_symbolic_links_are_rejected(self):
        root = self.workspace.project_root(1)
        outside = Path(self.temp_dir.name) / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        (root / "escape.txt").symlink_to(outside)

        with self.assertRaises(WorkspaceError):
            self.workspace.read_file(1, "escape.txt")

    def test_project_archive_contains_only_that_project_deliverables(self):
        self.workspace.write_file(41, "README.md", "Project 41")
        self.workspace.write_file(41, "src/main.py", "print('41')")
        self.workspace.write_file(41, "node_modules/pkg/index.js", "dependency")
        self.workspace.write_file(42, "README.md", "Project 42")

        archive = self.workspace.create_project_archive(41)
        try:
            with zipfile.ZipFile(archive["path"], "r") as zipped:
                names = set(zipped.namelist())
                self.assertEqual(
                    names,
                    {"README.md", "src/main.py"},
                )
                self.assertEqual(zipped.read("README.md").decode("utf-8"), "Project 41")
            self.assertEqual(archive["files"], 2)
            self.assertGreater(archive["archive_bytes"], 0)
        finally:
            archive["path"].unlink(missing_ok=True)

    def test_download_path_resolver_rejects_traversal(self):
        self.workspace.write_file(1, "docs/brief.md", "brief")
        target = self.workspace.resolve_download_file(1, "docs/brief.md")

        self.assertTrue(target.is_file())
        with self.assertRaises(WorkspaceError):
            self.workspace.resolve_download_file(1, "../outside.txt")

    def test_archive_requires_an_existing_nonempty_project_workspace(self):
        with self.assertRaises(WorkspaceError):
            self.workspace.create_project_archive(999)

    def test_oversized_file_writes_are_rejected(self):
        with self.assertRaises(WorkspaceError):
            self.workspace.write_file(
                1,
                "large.txt",
                "x" * (self.workspace.MAX_FILE_BYTES + 1),
            )

    def test_node_install_requires_a_package_manifest(self):
        with self.assertRaises(WorkspaceError):
            self.workspace.run_check(1, "node_install")

    def test_node_dependency_install_is_available_as_a_general_check(self):
        checks = {item["name"]: item for item in self.workspace.available_checks()}
        self.assertIn("node_install", checks)

    def test_node_build_can_target_a_nested_package_directory(self):
        self.workspace.write_file(
            3,
            "frontend/package.json",
            json.dumps({"scripts": {"build": "vite build"}}),
        )

        with patch("app.core.workspace.shutil.which", return_value="/usr/bin/npm"), patch(
            "app.core.workspace.subprocess.run"
        ) as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "build complete"
            run.return_value.stderr = ""
            result = self.workspace.run_check(
                3,
                "node_build",
                working_directory="frontend",
            )

        self.assertEqual(result["status"], "PASS")
        self.assertEqual(
            run.call_args.kwargs["cwd"],
            self.workspace.project_root(3) / "frontend",
        )

    def test_android_build_requires_a_project_gradle_wrapper(self):
        self.workspace.write_file(4, "android/app/build.gradle", "plugins {}")
        with self.assertRaises(WorkspaceError):
            self.workspace.run_check(
                4,
                "android_build",
                working_directory="android",
            )

    def test_unknown_build_checks_are_rejected(self):
        with self.assertRaises(WorkspaceError):
            self.workspace.run_check(1, "run_any_shell_command")

    def test_mobile_hybrid_toolchains_report_real_availability(self):
        checks = {
            item["name"]: item["available"]
            for item in self.workspace.available_checks()
        }
        self.assertIn("react_native_doctor", checks)
        self.assertIn("expo_doctor", checks)
        self.assertIn("flutter_test", checks)
        self.assertIn("flutter_build", checks)

    def test_toolchain_preflight_only_proposes_allowlisted_installs(self):
        with patch(
            "app.core.toolchain_bootstrap.shutil.which",
            return_value=None,
        ):
            report = preflight(
                "Build a Flutter and React Native application.",
            )
        self.assertEqual(
            {item["id"] for item in report["missing"]},
            {"flutter", "react-native"},
        )
        self.assertTrue(report["needs_consent"])
        self.assertTrue(all(
            not item["requires_sudo"] for item in report["install_plan"]
        ))

    def test_python_compile_check_reports_real_command_result(self):
        self.workspace.write_file(1, "src/sample.py", "value = 1\n")
        result = self.workspace.run_check(1, "python_compile")

        self.assertIn(result["status"], {"PASS", "UNAVAILABLE"})
        if result["status"] == "PASS":
            self.assertEqual(result["return_code"], 0)


class ToolExecutionEngineTests(unittest.TestCase):
    def test_agent_can_write_file_read_tool_result_and_finish(self):
        class FakeRouter:
            def __init__(self):
                self.responses = [
                    {
                        "type": "tool_call",
                        "tool": "workspace.write_file",
                        "arguments": {
                            "path": "src/main.py",
                            "content": "print('AVCO')\n",
                        },
                        "reason": "Create the requested starter source file.",
                    },
                    {
                        "type": "tool_call",
                        "tool": "workspace.read_file",
                        "arguments": {"path": "src/main.py"},
                        "reason": "Verify the file content after writing.",
                    },
                    {
                        "type": "final",
                        "content": "Created src/main.py and verified its contents.",
                    },
                ]

            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                self.assert_json_mode = json_mode
                response = self.responses.pop(0)
                return json.dumps(response), "local"

        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = WorkspaceService(Path(temp_dir))
            engine = ToolExecutionEngine(workspace)
            router = FakeRouter()

            result, provider, trace = asyncio.run(
                engine.execute(
                    skill={
                        "code": "task_decomposition",
                        "name": "Task Decomposition",
                        "instructions": "Create the requested artifact.",
                    },
                    input_data={"assigned_task": "Create a starter Python file."},
                    model_router=router,
                    provider="local",
                    system="You are an AVCO specialist.",
                    project_id=7,
                    execution_tools=[
                        "workspace.write_file",
                        "workspace.read_file",
                    ],
                )
            )

            file_result = workspace.read_file(7, "src/main.py")
            self.assertEqual(result, "Created src/main.py and verified its contents.")
            self.assertEqual(provider, "local")
            self.assertEqual(file_result["content"], "print('AVCO')\n")
            self.assertEqual([item["tool"] for item in trace], [
                "workspace.write_file",
                "workspace.read_file",
            ])
            self.assertNotIn("content", trace[1]["result"])

    def test_agent_cannot_call_a_tool_that_was_not_assigned(self):
        class FakeRouter:
            def __init__(self):
                self.responses = [
                    {
                        "type": "tool_call",
                        "tool": "workspace.write_file",
                        "arguments": {"path": "x.txt", "content": "x"},
                    },
                    {
                        "type": "final",
                        "content": "No file was written because the tool was not assigned.",
                    },
                ]

            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                return json.dumps(self.responses.pop(0)), "local"

        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = WorkspaceService(Path(temp_dir))
            engine = ToolExecutionEngine(workspace)
            result, _, trace = asyncio.run(
                engine.execute(
                    skill={"code": "general", "name": "General", "instructions": "Analyze."},
                    input_data={},
                    model_router=FakeRouter(),
                    provider="local",
                    system="System",
                    project_id=8,
                    execution_tools=["workspace.list_files"],
                )
            )

            self.assertIn("No file was written", result)
            self.assertEqual(trace[0]["status"], "ERROR")
            self.assertFalse((workspace.project_root(8) / "x.txt").exists())

    def test_agent_cannot_repeat_unchanged_workspace_listing(self):
        class FakeRouter:
            def __init__(self):
                self.responses = [
                    {
                        "type": "tool_call",
                        "tool": "workspace.list_files",
                        "arguments": {"directory": "."},
                        "reason": "inspect",
                    },
                    {
                        "type": "tool_call",
                        "tool": "workspace.list_files",
                        "arguments": {"directory": "."},
                        "reason": "inspect again",
                    },
                    {
                        "type": "final",
                        "content": "Inspection complete.",
                    },
                ]

            async def generate(self, prompt, provider="auto", system="", json_mode=False):
                return json.dumps(self.responses.pop(0)), "local"

        with tempfile.TemporaryDirectory() as temp_dir:
            engine = ToolExecutionEngine(WorkspaceService(Path(temp_dir)))
            result, _, trace = asyncio.run(
                engine.execute(
                    skill={"code": "general", "name": "General", "instructions": "Inspect."},
                    input_data={},
                    model_router=FakeRouter(),
                    provider="local",
                    system="System",
                    project_id=9,
                    execution_tools=["workspace.list_files"],
                )
            )

            self.assertEqual(result, "Inspection complete.")
            self.assertEqual(len(trace), 2)
            self.assertEqual(trace[1]["status"], "SKIPPED")
            self.assertIn("already been listed", trace[1]["result"]["error"])


if __name__ == "__main__":
    unittest.main()
