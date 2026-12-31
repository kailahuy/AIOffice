from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolSpec:
    id: str
    executable: str
    purpose: str
    install_command: tuple[str, ...] | None
    guide: str
    requires_network: bool = True
    estimated_impact: str = "project-local dependency install"


TOOL_SPECS = {
    "flutter": ToolSpec(
        "flutter",
        "flutter",
        "Analyze, test and build Flutter/Dart apps",
        ("brew", "install", "--cask", "flutter"),
        "brew install --cask flutter",
        True,
        "Installs Flutter SDK globally for the current macOS user.",
    ),
    "expo": ToolSpec(
        "expo",
        "npx",
        "Run Expo doctor and package tooling",
        ("npm", "install", "-g", "expo-cli"),
        "npm install -g expo-cli; npx expo-doctor",
        True,
        "Installs Expo CLI globally through npm.",
    ),
    "react-native": ToolSpec(
        "react-native",
        "npx",
        "Run React Native doctor and package tooling",
        ("npm", "install", "-g", "react-native-cli"),
        "npm install -g react-native-cli; npx react-native doctor",
        True,
        "Installs React Native CLI globally through npm.",
    ),
}


def _required_tools(request: str) -> list[str]:
    normalized = str(request or "").lower()
    def explicitly_excluded(marker: str) -> bool:
        escaped = re.escape(marker)
        return bool(re.search(
            rf"(?:do not|don't|not use|without|exclude|khong dung|không dùng)"
            rf"[^.;\n]{{0,80}}{escaped}",
            normalized,
        ))

    required = []
    if ("flutter" in normalized or "dart" in normalized) and not explicitly_excluded("flutter"):
        required.append("flutter")
    if "expo" in normalized and not explicitly_excluded("expo"):
        required.append("expo")
    react_native = (
        ("react native" in normalized and not explicitly_excluded("react native"))
        or ("react-native" in normalized and not explicitly_excluded("react-native"))
    )
    if react_native:
        required.append("react-native")
    return list(dict.fromkeys(required))


def preflight(request: str) -> dict[str, Any]:
    required = _required_tools(request)
    missing = []
    available = []
    plan = []
    for tool_id in required:
        spec = TOOL_SPECS[tool_id]
        found = shutil.which(spec.executable)
        if tool_id in {"expo", "react-native"}:
            found = None
        row = {
            "id": spec.id,
            "executable": spec.executable,
            "purpose": spec.purpose,
            "available": bool(found),
            "path": found,
            "install_command": list(spec.install_command) if spec.install_command else None,
            "guide": spec.guide,
            "requires_network": spec.requires_network,
            "estimated_impact": spec.estimated_impact,
            "requires_sudo": False,
        }
        plan.append(row)
        (available if found else missing).append(row)
    return {
        "detected_tools": required,
        "available": available,
        "missing": missing,
        "install_plan": plan,
        "needs_consent": bool(missing),
        "no_unapproved_shell": True,
    }


def install(spec_id: str, timeout_seconds: int) -> dict[str, Any]:
    spec = TOOL_SPECS.get(spec_id)
    if spec is None or spec.install_command is None:
        raise ValueError(f"Tool '{spec_id}' is not in the installer allowlist.")
    command = list(spec.install_command)
    if any(token in {"sudo", "su", "bash", "sh", "-c"} for token in command):
        raise ValueError("Privileged or shell installers are not allowed.")
    executable = shutil.which(command[0])
    if not executable:
        return {
            "tool": spec_id,
            "status": "UNAVAILABLE",
            "command": command,
            "error": f"Package manager '{command[0]}' is not installed.",
        }
    command[0] = executable
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        check=False,
        shell=False,
        env={
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", ""),
            "CI": "1",
        },
    )
    return {
        "tool": spec_id,
        "status": "PASS" if completed.returncode == 0 else "FAIL",
        "command": command,
        "return_code": completed.returncode,
        "stdout": (completed.stdout or "")[-8000:],
        "stderr": (completed.stderr or "")[-8000:],
    }
