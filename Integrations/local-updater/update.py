"""Update Om's customized CodexBar from published stable releases on this Mac."""
import ctypes
import fcntl
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime

REPO = Path.home() / "Code/CodexBar"
STATE = Path.home() / "Library/Application Support/CodexBarUpdater"
APP = Path("/Applications/CodexBar.app")
STAGE = APP.parent / ".codexbar-local-updater"
GUARD = Path.home() / ".codex/bin/automation-usage-allowed"
UPSTREAM = "https://github.com/steipete/CodexBar.git"
FORK = "https://github.com/omshejul/CodexBar.git"
UI_COMMIT = "6faedd7d491a2484c4660041ad9a64b3ab4f9bcc"
SUITES = ("WeeklyResetRowRenderTests|MenuCardModelCodexProjectionTests|MenuCardHeightFingerprintTests|"
          "MenuBarLayoutRendererTests|CodexResetCreditsMenuCardTests")


def log(message):
    print(datetime.now().astimezone().isoformat(timespec="seconds"), message, flush=True)


def run(*args, cwd=None, record=None):
    result = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace")
    if record:
        (STATE / (record + ".log")).write_text(result.stdout)
    if result.returncode:
        raise RuntimeError(f"{args[0]} {args[1]} exited {result.returncode}\n{result.stdout[-2500:]}")
    return result.stdout.strip()


def git(*args, cwd=None):
    return run("git", *args, cwd=cwd or REPO)


def ancestor(older, newer):
    code = subprocess.run(["git", "merge-base", "--is-ancestor", older, newer], cwd=REPO).returncode
    if code > 1 or code < 0:
        raise RuntimeError("Could not verify commit ancestry")
    return code == 0


def main_tip():
    git("fetch", "--quiet", "origin", "refs/heads/main:refs/remotes/origin/main")
    return git("rev-parse", "refs/remotes/origin/main")


def version(text):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", text):
        raise ValueError(f"Unexpected release version {text!r}")
    return tuple(map(int, text.split(".")))


def info(app):
    with (app / "Contents/Info.plist").open("rb") as data:
        meta = plistlib.load(data)
    if meta["CFBundleIdentifier"] != "com.steipete.codexbar":
        raise ValueError(f"Unexpected bundle at {app}")
    commit = meta["CodexGitCommit"]
    if not re.fullmatch("[a-f0-9]{7,40}", commit):
        raise ValueError(f"Unexpected build commit at {app}")
    return meta


@contextmanager
def checkout(commit):
    with tempfile.TemporaryDirectory(prefix="CodexBar-update-", dir=REPO.parent) as tmp:
        root = Path(tmp) / "src"
        git("worktree", "add", "--quiet", "--detach", str(root), commit)
        try:
            yield root
        finally:
            git("worktree", "remove", "--force", str(root))


def clean(root):
    if git("status", "--porcelain", cwd=root):
        raise RuntimeError("Build or tests changed the checkout")


def package(root, tag, revision):
    run("swift", "package", "resolve", cwd=root, record="resolve")
    out = run("./Scripts/package_app.sh", "release", cwd=root, record="package")
    if "Launch smoke check OK:" not in out or "cold WebKit maintenance OK." not in out:
        raise RuntimeError("Release package did not pass both launch checks")
    bundle = root / "CodexBar.app"
    meta = info(bundle)
    if (meta["CFBundleShortVersionString"] != tag[1:] or
            git("rev-parse", meta["CodexGitCommit"] + "^{commit}", cwd=root) != revision or
            meta.get("SUEnableAutomaticChecks") is not False or meta.get("SUFeedURL")):
        raise RuntimeError("Unexpected release bundle version, commit, or upstream updater settings")
    run("codesign", "--verify", "--deep", "--strict", bundle)
    clean(root)
    return bundle


def test_candidate(root):
    run("swift", "package", "resolve", cwd=root, record="resolve")
    run("make", "check", cwd=root, record="check")
    out = run("make", "test-fast", "FILTER=" + SUITES, cwd=root, record="tests")
    for suite in SUITES.split("|"):
        if f"Suite {suite} passed" not in out:
            raise RuntimeError(f"Missing successful test suite {suite}")
    clean(root)


def exchange(a, b):
    # Darwin exchanges the two directory names atomically on the same volume.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renamex_np(os.fsencode(a), os.fsencode(b), 2) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def app_pids():
    pattern = "^" + re.escape(str(APP / "Contents/MacOS/CodexBar")) + r"( |$)"
    p = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True)
    if p.returncode not in (0, 1):
        raise RuntimeError("Could not inspect running app")
    return [int(value) for value in p.stdout.split()]


def stop():
    for pid in app_pids():
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(100):
        if not app_pids():
            return
        time.sleep(0.2)
    raise RuntimeError("CodexBar did not quit")


def start():
    run("open", APP)
    time.sleep(6)
    if not app_pids():
        raise RuntimeError("Installed CodexBar did not stay running")


def recover():
    journal = STATE / "install.json"
    if not journal.exists():
        return
    tx = json.loads(journal.read_text())
    incoming = STAGE / "Incoming.app"
    current = info(APP)["CodexGitCommit"]
    if current == tx["new"]:
        if not incoming.exists() and info(STAGE / "Previous.app")["CodexGitCommit"] == tx["old"]:
            journal.unlink()  # Install completed before interruption.
            return
        if info(incoming)["CodexGitCommit"] != tx["old"]:
            raise RuntimeError("Rollback copy does not match the transaction")
        stop()
        exchange(APP, incoming)
    elif current != tx["old"]:
        raise RuntimeError("Another app was installed during this transaction")
    if not app_pids():
        start()
    journal.unlink()
    log("Recovered previous CodexBar")


def install(bundle, old, new, root, revision):
    STAGE.mkdir(mode=0o700, exist_ok=True)
    incoming = STAGE / "Incoming.app"
    previous = STAGE / "Previous.app"
    if incoming.exists():
        shutil.rmtree(incoming)
    run("ditto", bundle, incoming)
    run("codesign", "--verify", "--strict", "--deep", incoming)
    if info(incoming)["CodexGitCommit"] != new or info(APP)["CodexGitCommit"] != old:
        raise RuntimeError("App changed while staging the update")
    clean(root)
    if main_tip() != revision or git("rev-parse", "HEAD", cwd=root) != revision:
        raise RuntimeError("Fork main changed while packaging")
    journal = STATE / "install.json"
    temp = journal.with_suffix(".tmp")
    temp.write_text(json.dumps({"old": old, "new": new}))
    temp.replace(journal)
    try:
        stop()
        exchange(APP, incoming)
        start()
        if info(APP)["CodexGitCommit"] != new:
            raise RuntimeError("Unexpected installed build")
        if previous.exists():
            shutil.rmtree(previous)
        incoming.rename(previous)
        journal.unlink()
    except BaseException:
        recover()
        raise


def update():
    recover()
    if git("remote", "get-url", "--push", "origin") != FORK or git("remote", "get-url", "upstream") != UPSTREAM:
        raise RuntimeError("Unexpected fork or upstream remote")
    release = json.loads(run("gh", "api", "repos/steipete/CodexBar/releases/latest"))
    tag = release["tag_name"]
    if release["draft"] or release["prerelease"] or not tag.startswith("v"):
        raise ValueError("Expected a published stable release")
    latest = version(tag[1:])
    old = info(APP)
    installed = version(old["CFBundleShortVersionString"])
    if latest < installed:
        log(f"Installed version is newer than {tag}")
        return
    base = main_tip()
    ref = "refs/tags/" + tag
    # Fetching without force also rejects a release tag that moved.
    git("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "upstream", ref + ":" + ref)
    tagged = git("rev-parse", ref + "^{commit}")
    current = git("rev-parse", "--verify", old["CodexGitCommit"] + "^{commit}")
    if latest == installed and ancestor(tagged, current) and ancestor(UI_COMMIT, current) and ancestor(current, base):
        log(f"Already current: {tag} ({old['CodexGitCommit']})")
        return
    if not ancestor(UI_COMMIT, base):
        raise RuntimeError("Customized weekly row is missing from fork history")
    started = time.monotonic()
    log(f"Testing {tag}")
    with checkout(base) as root:
        git("-c", "rerere.enabled=false", "merge", "--no-edit", tagged, cwd=root)
        tested = git("rev-parse", "HEAD", cwd=root)
        test_candidate(root)
        package(root, tag, tested)
        if main_tip() != base:
            raise RuntimeError("Fork main changed during validation")
        if tested != base:
            git("push", "origin", tested + ":refs/heads/main", cwd=root)
    if main_tip() != tested:
        raise RuntimeError("Tested revision is no longer the tip of fork main")
    with checkout(tested) as root:
        clean(root)
        bundle = package(root, tag, tested)
        install(bundle, old["CodexGitCommit"], info(bundle)["CodexGitCommit"], root, tested)
    log(f"Installed {tag} ({tested[:12]})")
    if time.monotonic() - started > 900:
        notify(
            f"CodexBar {tag} is installed on your Mac. The weekly reset UI passed its tests. "
            f"https://github.com/omshejul/CodexBar/commit/{tested}")


def notify(message):
    notifier = Path.home() / ".codex/skills/notify/scripts/notify.mjs"
    try:
        run("node", notifier, "--to", "om", "--text", message)
    except (OSError, RuntimeError) as exc:
        log(f"Notify delivery failed: {exc}")
        return False
    return True


def scheduled():
    try:
        if subprocess.run([GUARD, "--quiet"]).returncode != 0:
            return
    except OSError:
        return
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "updater.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        pending = STATE / "failure-notified"
        try:
            update()
        except Exception:
            if not pending.exists() and notify(
                "The nightly CodexBar updater needs attention. See the local schedule.log in "
                "~/Library/Application Support/CodexBarUpdater. https://github.com/omshejul/CodexBar"
            ):
                pending.touch()
            raise
        pending.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        scheduled()
    except Exception as exc:
        log(f"Update failed: {exc}")
        sys.exit(1)
