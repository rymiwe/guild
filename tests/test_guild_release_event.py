#!/usr/bin/env python3
"""A verified GitHub event wakes one release step after the live commit still matches."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PINS = {"conclave": "a" * 40}
HEAD = "b" * 40
PIN_HEAD = "c" * 40
MERGE = "d" * 40
STUB_GH = """#!/usr/bin/env python3
import json, os, sys
data = json.load(open(os.environ["GH_FIXTURE"]))
key = sys.argv[2]
if key not in data:
    print("unexpected gh call: " + " ".join(sys.argv[1:]), file=sys.stderr)
    sys.exit(1)
print(data[key])
"""
STUB_STEP = """#!/bin/sh
printf '%s\\n' "$*" >> "$WAKE_LOG"
"""
STUB_SYSTEMCTL = """#!/bin/sh
printf '%s\\n' "$*" >> "$UNIT_LOG"
"""


def open_pin(number: int = 7, *, state: str = "open", merged: bool = False) -> dict:
    """A Guild pin pull as GET /repos/{owner}/{repo}/pulls/{number} returns it."""
    return {"number": number, "state": state, "merged": merged, "merge_commit_sha": MERGE if merged else None,
            "head": {"ref": "pin/conclave-bbbbbbb", "sha": PIN_HEAD, "repo": {"full_name": "acme/guild"}},
            "base": {"ref": "main", "repo": {"full_name": "acme/guild"}}}


def member_push_gh(sha: str, *, actions: bool = False, statuses: list | None = None) -> dict:
    return {
        f"repos/acme/conclave/commits/main": json.dumps({"sha": sha, "parents": []}),
        "repos/acme/conclave/actions/permissions": json.dumps({"enabled": actions}),
        f"repos/acme/conclave/commits/{sha}/status": json.dumps({"statuses": statuses or []}),
    }


class ReleaseEventTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="guild-release-event-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.env = {"PATH": f"{self.tmp / 'stub'}:/usr/bin:/bin", "HOME": str(self.tmp),
                    "XDG_STATE_HOME": str(self.tmp / "state"), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@acme.example",
                    "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@acme.example",
                    "GH_FIXTURE": str(self.tmp / "gh.json"), "WAKE_LOG": str(self.tmp / "wake.log"),
                    "UNIT_LOG": str(self.tmp / "unit.log"),
                    "GUILD_RELEASE_EVENT_STATE": str(self.tmp / "event-state"),
                    "GUILD_EVENT_AUTHENTICATED": "1",
                    "GUILD_RELEASE_EVENT_STEPS": "local-ci,pin,update"}
        (self.tmp / "stub").mkdir()
        (self.tmp / "stub" / "gh").write_text(STUB_GH)
        (self.tmp / "stub" / "gh").chmod(0o755)
        (self.tmp / "stub" / "systemctl").write_text(STUB_SYSTEMCTL)
        (self.tmp / "stub" / "systemctl").chmod(0o755)
        bare, self.repo = self.tmp / "origin.git", self.tmp / "guild"
        (self.repo / "bin").mkdir(parents=True)
        (self.repo / "tests").mkdir()
        shutil.copy(ROOT / "bin" / "guild-release-event", self.repo / "bin" / "guild-release-event")
        os.chmod(self.repo / "bin" / "guild-release-event", 0o755)
        for name in ("guild-local-ci", "guild-pin", "guild-update"):
            path = self.repo / "bin" / name
            path.write_text(STUB_STEP)
            path.chmod(0o755)
        (self.repo / "tests" / "member-pins.json").write_text(json.dumps(PINS) + "\n")
        self.git("init", "-q", "--bare", "-b", "main", str(bare), cwd=self.tmp)
        self.git("init", "-q", "-b", "main", cwd=self.repo)
        self.git("add", "-A", cwd=self.repo)
        self.git("commit", "-qm", "pins", cwd=self.repo)
        self.git("remote", "add", "origin", "https://github.com/acme/guild.git", cwd=self.repo)
        self.git("config", f"url.{bare}.insteadOf", "https://github.com/acme/guild.git", cwd=self.repo)
        self.git("push", "-q", "origin", "main", cwd=self.repo)

    def git(self, *args: str, cwd: Path) -> None:
        out = subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)

    def send(self, name: str, payload: dict, delivery: str = "delivery-1", **env: str) -> subprocess.CompletedProcess:
        gh = env.pop("gh", {})
        (self.tmp / "gh.json").write_text(json.dumps(gh))
        run_env = {**self.env, "GUILD_EVENT_NAME": name, "GUILD_EVENT_DELIVERY": delivery, **env}
        return subprocess.run([str(self.repo / "bin" / "guild-release-event")], cwd=self.repo, env=run_env,
                              input=json.dumps(payload), capture_output=True, text=True)

    def woke(self) -> list[str]:
        log = self.tmp / "wake.log"
        return log.read_text().splitlines() if log.exists() else []

    def started(self) -> list[str]:
        log = self.tmp / "unit.log"
        return log.read_text().splitlines() if log.exists() else []

    def after(self, gh: dict, *args: str) -> subprocess.CompletedProcess:
        (self.tmp / "gh.json").write_text(json.dumps(gh))
        # A local step runs it with none of the delivery variables a webhook ingress sets.
        env = {k: v for k, v in self.env.items()
               if k not in ("GUILD_EVENT_AUTHENTICATED", "GUILD_RELEASE_EVENT_STEPS")}
        return subprocess.run([str(self.repo / "bin" / "guild-release-event"), "--after", *args], cwd=self.repo,
                              env=env, capture_output=True, text=True)

    def repo_of(self, name: str, branch: str = "main") -> dict:
        return {"name": name, "full_name": f"acme/{name}", "default_branch": branch}

    def test_member_merge_then_pass_then_pin_merge_wakes_each_step_once(self) -> None:
        push = self.send("push", {"ref": "refs/heads/main", "after": HEAD, "repository": self.repo_of("conclave")},
                         gh=member_push_gh(HEAD))
        self.assertEqual(push.returncode, 0, push.stderr)
        self.assertEqual(self.woke(), [f"conclave {HEAD}"])

        again = self.send("push", {"ref": "refs/heads/main", "after": HEAD, "repository": self.repo_of("conclave")},
                          gh={})
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("duplicate delivery", again.stdout)
        self.assertEqual(self.woke(), [f"conclave {HEAD}"])

        stale = self.send("push", {"ref": "refs/heads/main", "after": "e" * 40, "repository": self.repo_of("conclave")},
                          delivery="delivery-stale",
                          gh={f"repos/acme/conclave/commits/main": json.dumps({"sha": HEAD, "parents": []})})
        self.assertEqual(stale.returncode, 0, stale.stderr)
        self.assertIn("nothing to wake", stale.stdout)
        self.assertEqual(self.woke(), [f"conclave {HEAD}"])

        passed = self.send("status", {"context": "local-tests", "state": "success", "sha": HEAD,
                                      "repository": self.repo_of("conclave")}, delivery="delivery-pass",
                           gh={f"repos/acme/conclave/commits/main": json.dumps({"sha": HEAD, "parents": []})})
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(self.woke(), [f"conclave {HEAD}", "--auto"])

        pin_pass = self.send("check_run", {"action": "completed",
                                           "check_run": {"conclusion": "success", "head_sha": PIN_HEAD},
                                           "repository": self.repo_of("guild")}, delivery="delivery-pin",
                             gh={f"repos/acme/guild/commits/main": json.dumps({"sha": "f" * 40, "parents": []}),
                                 "repos/acme/guild/pulls?state=open&per_page=100&page=1": json.dumps([
                                     {"head": {"ref": "pin/conclave-bbbbbbb", "sha": PIN_HEAD,
                                               "repo": {"full_name": "acme/guild"}}},
                                     {"head": {"ref": "pin/from-a-fork", "sha": "9" * 40,
                                               "repo": {"full_name": "fork/guild"}}},
                                 ])})
        self.assertEqual(pin_pass.returncode, 0, pin_pass.stderr)
        self.assertEqual(self.woke(), [f"conclave {HEAD}", "--auto", "--auto"])

        merged = self.send("pull_request", {
            "action": "closed",
            "pull_request": {"merged": True, "merge_commit_sha": MERGE,
                             "head": {"ref": "pin/conclave-bbbbbbb", "sha": PIN_HEAD},
                             "base": {"ref": "main"}},
            "repository": self.repo_of("guild")}, delivery="delivery-merge",
            gh={f"repos/acme/guild/commits/main": json.dumps(
                {"sha": MERGE, "parents": [{"sha": "f" * 40}, {"sha": PIN_HEAD}]})})
        self.assertEqual(merged.returncode, 0, merged.stderr)
        self.assertIn("update", merged.stdout)
        self.assertEqual(self.woke(), [f"conclave {HEAD}", "--auto", "--auto", ""])

        moved = self.send("pull_request", {
            "action": "closed",
            "pull_request": {"merged": True, "merge_commit_sha": MERGE,
                             "head": {"ref": "pin/conclave-bbbbbbb", "sha": PIN_HEAD},
                             "base": {"ref": "main"}},
            "repository": self.repo_of("guild")}, delivery="delivery-moved",
            gh={f"repos/acme/guild/commits/main": json.dumps({"sha": "f" * 40, "parents": [{"sha": PIN_HEAD}]})})
        self.assertEqual(moved.returncode, 0, moved.stderr)
        self.assertIn("nothing to wake", moved.stdout)
        self.assertEqual(len(self.woke()), 4)

    def test_a_failed_step_can_be_delivered_again(self) -> None:
        (self.repo / "bin" / "guild-local-ci").write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$WAKE_LOG\"\nexit 1\n")
        body = {"ref": "refs/heads/main", "after": HEAD, "repository": self.repo_of("conclave")}
        gh = member_push_gh(HEAD)
        first = self.send("push", body, gh=gh)
        self.assertEqual(first.returncode, 1, first.stderr)
        second = self.send("push", body, gh=gh)
        self.assertEqual(second.returncode, 1, second.stderr)
        self.assertEqual(self.woke(), [f"conclave {HEAD}", f"conclave {HEAD}"])

    def test_unset_steps_and_a_bad_signature_start_nothing(self) -> None:
        body = {"ref": "refs/heads/main", "after": HEAD, "repository": self.repo_of("conclave")}
        gh = member_push_gh(HEAD)
        quiet = self.send("push", body, delivery="delivery-quiet", gh=gh, GUILD_RELEASE_EVENT_STEPS="")
        self.assertEqual(quiet.returncode, 0, quiet.stderr)
        self.assertIn("not enabled", quiet.stdout)
        self.assertEqual(self.woke(), [])

        raw = json.dumps(body).encode()
        secret = "test-secret"
        signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        (self.tmp / "gh.json").write_text(json.dumps(gh))
        run_env = {**self.env, "GUILD_EVENT_NAME": "push", "GUILD_EVENT_DELIVERY": "delivery-hmac",
                   "GUILD_EVENT_AUTHENTICATED": "", "GUILD_GITHUB_WEBHOOK_SECRET": secret,
                   "GUILD_EVENT_SIGNATURE": signature}
        signed = subprocess.run([str(self.repo / "bin" / "guild-release-event")], cwd=self.repo, env=run_env,
                                input=raw, capture_output=True)
        self.assertEqual(signed.returncode, 0, signed.stderr)
        self.assertEqual(self.woke(), [f"conclave {HEAD}"])

        refused = self.send("push", body, delivery="delivery-open", gh=gh,
                            GUILD_EVENT_AUTHENTICATED="", GUILD_EVENT_SIGNATURE="sha256=00")
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertEqual(self.woke(), [f"conclave {HEAD}"])

    def test_a_push_does_not_start_when_actions_are_on_or_a_status_exists(self) -> None:
        body = {"ref": "refs/heads/main", "after": HEAD, "repository": self.repo_of("conclave")}
        actions = self.send("push", body, delivery="delivery-actions", gh=member_push_gh(HEAD, actions=True))
        self.assertEqual(actions.returncode, 0, actions.stderr)
        self.assertIn("nothing to wake", actions.stdout)
        self.assertEqual(self.woke(), [])

        posted = self.send("push", body, delivery="delivery-status", gh=member_push_gh(
            HEAD, statuses=[{"context": "local-tests", "state": "success"}]))
        self.assertEqual(posted.returncode, 0, posted.stderr)
        self.assertIn("nothing to wake", posted.stdout)
        self.assertEqual(self.woke(), [])

        started = self.send("push", body, delivery="delivery-start", gh=member_push_gh(HEAD))
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertEqual(self.woke(), [f"conclave {HEAD}"])

    def test_a_non_ascii_signature_is_refused(self) -> None:
        body = {"ref": "refs/heads/main", "after": HEAD, "repository": self.repo_of("conclave")}
        raw = json.dumps(body).encode()
        (self.tmp / "gh.json").write_text("{}")
        env = {**self.env, "GUILD_EVENT_NAME": "push", "GUILD_EVENT_DELIVERY": "delivery-nonascii",
               "GUILD_EVENT_AUTHENTICATED": "", "GUILD_GITHUB_WEBHOOK_SECRET": "test-secret",
               "GUILD_EVENT_SIGNATURE": "sha256=é"}
        done = subprocess.run([str(self.repo / "bin" / "guild-release-event")], cwd=self.repo, env=env,
                              input=raw, capture_output=True)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertNotIn(b"Traceback", done.stderr)
        self.assertEqual(self.woke(), [])

    def test_a_week_old_delivery_marker_is_removed(self) -> None:
        deliveries = self.tmp / "event-state" / "deliveries"
        deliveries.mkdir(parents=True)
        old = deliveries / "delivery-old"
        recent = deliveries / "delivery-recent"
        old.write_text("push\n")
        recent.write_text("push\n")
        now = time.time()
        week = 7 * 24 * 60 * 60
        os.utime(old, (now - week - 60, now - week - 60))
        os.utime(recent, (now - 60, now - 60))
        body = {"repository": {"name": "other", "full_name": "acme/other", "default_branch": "main"}}
        done = self.send("push", body, delivery="delivery-new", gh={})
        self.assertEqual(done.returncode, 0, done.stderr)
        names = {path.name for path in deliveries.iterdir()}
        self.assertNotIn("delivery-old", names)
        self.assertIn("delivery-recent", names)
        self.assertIn("delivery-new", names)

    def test_an_opened_pin_pull_wakes_its_suite(self) -> None:
        gh = {"repos/acme/guild/pulls?state=open&per_page=100&page=1": json.dumps([open_pin()]),
              "repos/acme/guild/actions/permissions": json.dumps({"enabled": False}),
              f"repos/acme/guild/commits/{PIN_HEAD}/status": json.dumps({"statuses": []})}
        body = {"action": "opened", "pull_request": open_pin(), "repository": self.repo_of("guild")}
        opened = self.send("pull_request", body, gh=gh)
        self.assertEqual(opened.returncode, 0, opened.stderr)
        self.assertEqual(self.woke(), [f"guild {PIN_HEAD}"])

        fork = open_pin()
        fork["head"]["repo"]["full_name"] = "fork/guild"
        forked = self.send("pull_request", {**body, "pull_request": fork}, delivery="delivery-fork", gh=gh)
        self.assertIn("nothing to wake", forked.stdout)
        actions = self.send("pull_request", body, delivery="delivery-actions",
                            gh={**gh, "repos/acme/guild/actions/permissions": json.dumps({"enabled": True})})
        self.assertIn("nothing to wake", actions.stdout)
        self.assertEqual(self.woke(), [f"guild {PIN_HEAD}"])

    def test_each_local_step_starts_the_next_unit_by_the_delivery_rules(self) -> None:
        guild = json.dumps(self.repo_of("guild"))
        pulls = "repos/acme/guild/pulls?state=open&per_page=100&page=1"
        # A member suite passed on its live head: the pin step opens a pull.
        member = self.after({"repos/acme/conclave": json.dumps(self.repo_of("conclave")),
                             "repos/acme/conclave/commits/main": json.dumps({"sha": HEAD, "parents": []})},
                            "status", "conclave", HEAD)
        self.assertEqual(member.returncode, 0, member.stderr)
        self.assertEqual(self.started(), ["--user start --no-block guild-pin.service"])

        # The pin step opened pull 7 while Actions is off: its suite runs.
        opened = self.after({"repos/acme/guild": guild, "repos/acme/guild/pulls/7": json.dumps(open_pin()),
                             pulls: json.dumps([open_pin()]),
                             "repos/acme/guild/actions/permissions": json.dumps({"enabled": False}),
                             f"repos/acme/guild/commits/{PIN_HEAD}/status": json.dumps({"statuses": []})},
                            "pull_request", "7")
        self.assertEqual(opened.returncode, 0, opened.stderr)
        self.assertEqual(self.started()[1:], ["--user start --no-block guild-local-ci.service"])

        # The pull head passed: the pin step merges it.
        passed = self.after({"repos/acme/guild": guild, pulls: json.dumps([open_pin()]),
                             "repos/acme/guild/commits/main": json.dumps({"sha": "f" * 40, "parents": []})},
                            "status", "guild", PIN_HEAD)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(self.started()[2:], ["--user start --no-block guild-pin.service"])

        # The pull merged: the installer host's own timer installs it, so nothing starts here.
        merged = self.after({"repos/acme/guild": guild,
                             "repos/acme/guild/pulls/7": json.dumps(open_pin(state="closed", merged=True)),
                             "repos/acme/guild/commits/main": json.dumps(
                                 {"sha": MERGE, "parents": [{"sha": "f" * 40}, {"sha": PIN_HEAD}]})},
                            "pull_request", "7")
        self.assertEqual(merged.returncode, 0, merged.stderr)
        self.assertIn("guild-update.timer", merged.stdout)
        self.assertEqual(len(self.started()), 3, self.started())
        # A local step starts units; it never runs a step command inline.
        self.assertEqual(self.woke(), [])

    def test_after_starts_nothing_for_a_stale_head_or_a_suite_already_run(self) -> None:
        stale = self.after({"repos/acme/conclave": json.dumps(self.repo_of("conclave")),
                            "repos/acme/conclave/commits/main": json.dumps({"sha": HEAD, "parents": []})},
                           "status", "conclave", "e" * 40)
        self.assertEqual(stale.returncode, 0, stale.stderr)
        self.assertIn("nothing to wake", stale.stdout)
        ran = self.after({"repos/acme/guild": json.dumps(self.repo_of("guild")),
                          "repos/acme/guild/pulls/7": json.dumps(open_pin()),
                          "repos/acme/guild/pulls?state=open&per_page=100&page=1": json.dumps([open_pin()]),
                          "repos/acme/guild/actions/permissions": json.dumps({"enabled": False}),
                          f"repos/acme/guild/commits/{PIN_HEAD}/status": json.dumps(
                              {"statuses": [{"context": "local-tests", "state": "pending"}]})},
                         "pull_request", "7")
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("nothing to wake", ran.stdout)
        for args in (("status", "conclave"), ("status", "conclave", "abc"), ("pull_request", "x"), ("push",)):
            bad = self.after({}, *args)
            self.assertEqual(bad.returncode, 2, bad.stderr)
            self.assertIn("usage", bad.stderr)
        self.assertEqual(self.started(), [])


if __name__ == "__main__":
    unittest.main()
