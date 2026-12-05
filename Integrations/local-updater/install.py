"""Install the tested updater from a clean checkout of the fork's GitHub main."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile

LABEL = "com.omshejul.codexbar-updater"
GUI = f"gui/{os.getuid()}"
SOURCE = Path(__file__).resolve().parent
STATE = Path.home() / "Library/Application Support/CodexBarUpdater"
PLIST = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=SOURCE, text=True).strip()


def install():
    if git("remote", "get-url", "origin") != "https://github.com/omshejul/CodexBar.git":
        raise RuntimeError("Expected Om's CodexBar fork")
    git("fetch", "--quiet", "origin", "refs/heads/main:refs/remotes/origin/main")
    if git("rev-parse", "HEAD") != git("rev-parse", "origin/main") or git("status", "--porcelain"):
        raise RuntimeError("Install from a clean checkout of origin/main")
    STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        script = Path(tmp) / "update.py"
        shutil.copyfile(SOURCE / "update.py", script)
        script.replace(STATE / "update.py")
    config = {
        "Label": LABEL,
        "ProgramArguments": ["/usr/bin/python3", str(STATE / "update.py")],
        "StartCalendarInterval": {"Hour": 3, "Minute": 0},
        "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin",
                                 "GH_PROMPT_DISABLED": "1", "GIT_TERMINAL_PROMPT": "0", "PYTHONUNBUFFERED": "1"},
        "StandardOutPath": str(STATE / "schedule.log"),
        "StandardErrorPath": str(STATE / "schedule.log"),
    }
    pending = PLIST.with_suffix(".tmp")
    with pending.open("wb") as stream:
        plistlib.dump(config, stream)
    pending.replace(PLIST)
    if subprocess.run(["launchctl", "print", GUI + "/" + LABEL], capture_output=True).returncode == 0:
        subprocess.run(["launchctl", "bootout", GUI + "/" + LABEL], check=True)
    subprocess.run(["launchctl", "enable", GUI + "/" + LABEL], check=True)
    subprocess.run(["launchctl", "bootstrap", GUI, str(PLIST)], check=True)


if __name__ == "__main__":
    install()
