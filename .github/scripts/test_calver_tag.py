"""Test the calendar tag selector and Git integration without publishing."""

import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

import calver_tag as CALVER

SCRIPT = Path(__file__).with_name("calver_tag.py")
DAY = date(2027, 1, 5)


def init_repo(work):
    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(work), *args], text=True
        ).strip()

    git("init", "-q")
    git("config", "user.email", "calver@example.invalid")
    git("config", "user.name", "CalVer Tests")
    return git


class CalVerTests(unittest.TestCase):
    def test_first_release(self):
        self.assertEqual(CALVER.choose_tag(["v0.0.53"], [], DAY), "v2027.01.05")

    def test_multiple_releases(self):
        self.assertEqual(
            CALVER.choose_tag(["v2027.01.05", "v2027.01.05.10"], [], DAY),
            "v2027.01.05.11",
        )

    def test_new_day(self):
        self.assertEqual(CALVER.choose_tag(["v2027.01.04.8"], [], DAY), "v2027.01.05")

    def test_idempotent_across_dates(self):
        self.assertEqual(
            CALVER.choose_tag(["v2027.01.05"], ["v2026.12.29.2"], DAY),
            "v2026.12.29.2",
        )

    def test_ignore_non_calver_tags(self):
        self.assertEqual(
            CALVER.choose_tag(["v2027.01.05.1", "v2027.01.05-rc", "v0.0.53"], [], DAY),
            "v2027.01.05",
        )

    def test_dry_run_annotated_collision_and_rerun(self):
        with tempfile.TemporaryDirectory() as work:

            git = init_repo(work)
            git("commit", "--allow-empty", "-qm", "Previous")
            base = datetime.now(timezone.utc).strftime("v%Y.%m.%d")
            git("tag", "-a", base, "-m", "Previous release")
            git("commit", "--allow-empty", "-qm", "Next")

            def dry_run():
                return subprocess.check_output(
                    [sys.executable, str(SCRIPT), "--dry-run"], cwd=work, text=True
                ).strip()

            self.assertEqual(dry_run(), base + ".2")
            self.assertEqual(git("tag", "--list"), base)
            git("tag", "-a", base + ".2", "-m", "Current release")
            self.assertEqual(dry_run(), base + ".2")
            self.assertEqual(git("tag", "--list"), base + "\n" + base + ".2")

    def test_publish_to_temporary_remote_is_idempotent(self):
        with tempfile.TemporaryDirectory() as work:
            remote = Path(work) / "remote.git"
            local = Path(work) / "local"
            subprocess.check_call(["git", "init", "-q", "--bare", str(remote)])
            subprocess.check_call(["git", "init", "-q", str(local)])

            def git(*args):
                return subprocess.check_output(
                    ["git", "-C", str(local), *args], text=True
                ).strip()

            git("config", "user.email", "calver@example.invalid")
            git("config", "user.name", "CalVer Tests")
            git("remote", "add", "origin", str(remote))
            git("commit", "--allow-empty", "-qm", "Earlier untagged commit")
            stale = git("rev-parse", "HEAD")
            git("commit", "--allow-empty", "-qm", "First")
            base = datetime.now(timezone.utc).strftime("v%Y.%m.%d")

            def publish():
                return subprocess.check_output(
                    [sys.executable, str(SCRIPT)], cwd=local, text=True
                ).strip()

            self.assertEqual(publish(), base)
            self.assertEqual(publish(), base)
            first = git("rev-parse", base)
            git("commit", "--allow-empty", "-qm", "Second")
            self.assertEqual(publish(), base + ".2")
            self.assertEqual(publish(), base + ".2")
            self.assertEqual(git("rev-parse", base), first)
            self.assertEqual(git("rev-parse", base + ".2"), git("rev-parse", "HEAD"))
            before = git("ls-remote", "--tags", "origin")
            git("checkout", "--detach", stale)
            self.assertEqual(publish(), "")
            self.assertEqual(git("ls-remote", "--tags", "origin"), before)

    def test_latest_and_delayed_backfill(self):
        with tempfile.TemporaryDirectory() as work:

            git = init_repo(work)
            git("commit", "--allow-empty", "-qm", "Earlier")
            older = git("rev-parse", "HEAD")
            git("commit", "--allow-empty", "-qm", "Later")
            newer = git("rev-parse", "HEAD")
            git("tag", "v2026.12.29")
            git("tag", "v2026.12.29.10")
            output = Path(work) / "output.txt"

            def select_latest():
                output.unlink(missing_ok=True)
                subprocess.check_call(
                    [
                        sys.executable,
                        str(SCRIPT),
                        "--dry-run",
                        "--github-output",
                        str(output),
                    ],
                    cwd=work,
                )
                return dict(
                    line.split("=", 1) for line in output.read_text().splitlines()
                )

            self.assertEqual(
                select_latest(), {"tag": "v2026.12.29.10", "latest": "true"}
            )
            git("checkout", "--detach", older)
            # A delayed, previously untagged ancestor receives no new tag.
            self.assertEqual(select_latest(), {"tag": "", "latest": "false"})
            git("tag", "v2026.12.29.9")
            self.assertEqual(
                select_latest(), {"tag": "v2026.12.29.9", "latest": "false"}
            )
            git("tag", "v2026.12.29.11")
            self.assertEqual(
                select_latest(), {"tag": "v2026.12.29.11", "latest": "false"}
            )
            git("checkout", "--detach", newer)
            self.assertEqual(
                select_latest(), {"tag": "v2026.12.29.10", "latest": "true"}
            )


if __name__ == "__main__":
    unittest.main()
