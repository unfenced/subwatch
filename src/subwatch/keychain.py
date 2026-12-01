"""Mail passwords live in the macOS Keychain, never in a file.

On other systems the password comes from SUBWATCH_PASSWORD or is asked for each time.
"""
from __future__ import annotations

import getpass
import os
import shutil
import subprocess
import sys

SERVICE = "subwatch"


def available() -> bool:
    return sys.platform == "darwin" and shutil.which("security") is not None


def store(account: str) -> bool:
    """Ask for the password in the terminal and save it. `security` prompts itself, so the
    password never appears in a command line or in this program's memory."""
    if not available():
        print("The macOS Keychain isn't available here; set SUBWATCH_PASSWORD instead.")
        return False
    print(f"Enter the app-specific password for {account} (typing is hidden).")
    r = subprocess.run(["security", "add-generic-password", "-U", "-s", SERVICE, "-a", account, "-w"])
    return r.returncode == 0


def get(account: str) -> str | None:
    env = os.environ.get("SUBWATCH_PASSWORD")
    if env:
        return env
    if available():
        r = subprocess.run(
            ["security", "find-generic-password", "-s", SERVICE, "-a", account, "-w"],
            capture_output=True, text=True,
        )
        if r.returncode == 0:
            return r.stdout.rstrip("\n")
    if sys.stdin.isatty():
        return getpass.getpass(f"Password for {account}: ")
    return None


def remove(account: str) -> bool:
    if not available():
        return False
    r = subprocess.run(
        ["security", "delete-generic-password", "-s", SERVICE, "-a", account],
        capture_output=True,
    )
    return r.returncode == 0
