"""Exercise the release pipeline against real disposable Git remotes and app directories."""
import json
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest import mock

import update


def bundle(path, version, commit):
    contents = path / "Contents"
    contents.mkdir(parents=True, exist_ok=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "com.steipete.codexbar", "CFBundleShortVersionString": version,
        "CodexGitCommit": commit[:9], "SUEnableAutomaticChecks": False, "SUFeedURL": "",
    }))


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.repo = root / "fork"
        self.upstream = root / "upstream"
        self.remote = root / "origin.git"
        for path in (self.upstream, self.repo):
            path.mkdir()
        for args in (["init", "--bare", "-b", "main", self.remote], ["init", "-b", "main", self.upstream]):
            self.git(root, *args)
        self.identity(self.upstream)
        (self.upstream / "version").write_text("0.85.0")
        (self.upstream / ".gitignore").write_text("CodexBar.app/\n")
        self.commit(self.upstream, "Base")
        self.git(self.upstream, "tag", "v0.85.0")
        self.git(root, "clone", "-q", self.upstream, self.repo)
        self.identity(self.repo)
        self.git(self.repo, "remote", "rename", "origin", "upstream")
        self.git(self.repo, "remote", "add", "origin", self.remote)
        (self.repo / "weekly-row").write_text("countdown and timestamp")
        self.old = self.commit(self.repo, "Customize the weekly row")
        self.git(self.repo, "push", "-q", "origin", "main")
        (self.upstream / "version").write_text("0.86.0")
        self.tagged = self.commit(self.upstream, "Next release")
        self.git(self.upstream, "tag", "-a", "v0.86.0", "-m", "Stable")
        self.tag = "v0.86.0"
        self.built = []
        self.app = root / "Applications/CodexBar.app"
        state = root / "support"
        state.mkdir()
        bundle(self.app, "0.85.0", self.old)
        self.addCleanup(mock.patch.stopall)
        mock.patch.multiple(update, REPO=self.repo, STATE=state, APP=self.app, STAGE=root / "staging",
                            FORK=str(self.remote), UPSTREAM=str(self.upstream), UI_COMMIT=self.old).start()
        self.outputs = {}
        real_run = update.run

        def simulated_tools(*args, cwd=None, record=None):
            if args[0] == "gh":
                return json.dumps(dict(draft=False, prerelease=False, tag_name=self.tag))
            if args[0] in ("swift", "codesign") or args[:2] == ("make", "check"):
                return ""
            if args[:2] == ("make", "test-fast"):
                return self.outputs.get("tests", "\n".join(f"Suite {s} passed" for s in update.SUITES.split("|")))
            if args[0] == "./Scripts/package_app.sh":
                revision = self.git(cwd, "rev-parse", "HEAD")
                self.built.append((cwd, revision))
                self.assertEqual((cwd / "weekly-row").read_text(), "countdown and timestamp")
                bundle(cwd / "CodexBar.app", (cwd / "version").read_text(), revision)
                return self.outputs.get("package", "Launch smoke check OK: passed\ncold WebKit maintenance OK.")
            return real_run(*args, cwd=cwd, record=record)

        mock.patch.object(update, "run", side_effect=simulated_tools).start()
        mock.patch.object(update, "stop").start()
        mock.patch.object(update, "app_pids", return_value=[]).start()
        self.start = mock.patch.object(update, "start").start()

    @staticmethod
    def git(cwd, *args):
        return subprocess.check_output(["git", *args], cwd=cwd, stderr=subprocess.STDOUT, text=True).strip()

    def identity(self, repo):
        self.git(repo, "config", "user.email", "test@example.invalid")
        self.git(repo, "config", "user.name", "Updater test")
        self.git(repo, "config", "commit.gpgsign", "false")
        self.git(repo, "config", "tag.gpgSign", "false")

    def commit(self, repo, message):
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", message)
        return self.git(repo, "rev-parse", "HEAD")

    def test_success_and_next_check(self):
        update.update()
        tip = self.git(self.remote, "rev-parse", "main")
        self.assertEqual(update.info(self.app)["CodexGitCommit"], tip[:9])
        self.assertEqual(update.info(update.STAGE / "Previous.app")["CodexGitCommit"], self.old[:9])
        self.assertTrue(update.ancestor(self.tagged, tip))
        self.assertEqual([rev for _, rev in self.built], [tip, tip])
        self.assertNotEqual(self.built[0][0], self.built[1][0])
        update.update()
        self.assertEqual(len(self.built), 2)
        self.start.assert_called_once()

    def test_missing_ui_suite_blocks_push_and_install(self):
        self.outputs["tests"] = "0 tests passed"
        with self.assertRaisesRegex(RuntimeError, "Missing successful test suite"):
            update.update()
        self.assertEqual(self.git(self.remote, "rev-parse", "main"), self.old)
        self.assertFalse(self.built)
        self.start.assert_not_called()

    def test_merge_conflict_preserves_fork_and_app(self):
        (self.upstream / "weekly-row").write_text("conflicting upstream row")
        self.commit(self.upstream, "Another release")
        self.tag = "v0.87.0"
        self.git(self.upstream, "tag", self.tag)
        with self.assertRaisesRegex(RuntimeError, "CONFLICT"):
            update.update()
        self.assertEqual(self.git(self.remote, "rev-parse", "main"), self.old)
        self.assertEqual(update.info(self.app)["CodexGitCommit"], self.old[:9])
        self.assertFalse(self.built)

    def test_changed_main_blocks_install_after_validation(self):
        real_tip = update.main_tip
        calls = 0

        def moved_tip():
            nonlocal calls
            calls += 1
            if calls == 4:  # The final fetch just before app replacement.
                self.git(self.repo, "fetch", "origin", "main")
                self.git(self.repo, "reset", "--quiet", "--hard", "FETCH_HEAD")
                (self.repo / "other-work").write_text("a concurrent fork change")
                self.commit(self.repo, "Concurrent work")
                self.git(self.repo, "push", "-q", "origin", "main")
            return real_tip()

        with mock.patch.object(update, "main_tip", side_effect=moved_tip):
            with self.assertRaisesRegex(RuntimeError, "main changed while packaging"):
                update.update()
        self.assertEqual(update.info(self.app)["CodexGitCommit"], self.old[:9])
        self.start.assert_not_called()

    def test_bad_package_blocks_push(self):
        self.outputs["package"] = "launch check skipped"
        with self.assertRaisesRegex(RuntimeError, "launch checks"):
            update.update()
        self.assertEqual(self.git(self.remote, "rev-parse", "main"), self.old)
        self.start.assert_not_called()

    def test_failed_launch_rolls_back_and_next_run_resumes(self):
        self.start.side_effect = [RuntimeError("failed launch"), None, None]
        with self.assertRaisesRegex(RuntimeError, "failed launch"):
            update.update()
        self.assertEqual(update.info(self.app)["CodexGitCommit"], self.old[:9])
        tip = self.git(self.remote, "rev-parse", "main")
        self.assertNotEqual(tip, self.old)
        update.update()
        self.assertEqual(self.git(self.remote, "rev-parse", "main"), tip)
        self.assertEqual(update.info(self.app)["CodexGitCommit"], tip[:9])

    def test_interrupted_swap_restores_previous_app(self):
        update.STAGE.mkdir()
        incoming = update.STAGE / "Incoming.app"
        bundle(incoming, "0.86.0", self.tagged)
        (update.STATE / "install.json").write_text(json.dumps({"old": self.old[:9], "new": self.tagged[:9]}))
        update.exchange(self.app, incoming)
        update.recover()
        self.assertEqual(update.info(self.app)["CodexGitCommit"], self.old[:9])
        self.start.assert_called_once()

    def test_usage_gate_skips_without_work(self):
        with mock.patch("update.subprocess.run", return_value=subprocess.CompletedProcess([], 1)) as guard, \
                mock.patch("update.update") as task:
            update.scheduled()
            guard.assert_called_once_with([update.GUARD, "--quiet"])
            task.assert_not_called()


if __name__ == "__main__":
    unittest.main()
