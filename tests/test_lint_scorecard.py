"""Behavior tests for lint-scorecard and scorecard-append (Paul prose-to-checks #8)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(os.path.dirname(HERE), "bin")
LINT = os.path.join(ROOT, "lint-scorecard")
APPEND = os.path.join(ROOT, "scorecard-append")

TS = "2026-11-20T07:00:00-08:00"
TS2 = "2026-11-20T07:00:05-08:00"


def good_decision(did="cole-x-2026-11-24", bot="Code Cole"):
    return [
        {"ts": TS, "bot": bot, "decision_id": did, "stage": "pending",
         "options": {"A": "go", "B": "hold"}, "bot_lean": "A", "bot_lean_ts": TS,
         "automatable_bot": "no", "gate_candidate": ""},
        {"ts": TS2, "bot": bot, "decision_id": did, "stage": "jev",
         "jev_lean": "A", "jev_ts": TS2, "jev_conf": 0.8, "automatable_jev": "no"},
    ]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.log = os.path.join(self.dir, "log.jsonl")
        agents = os.path.join(self.dir, "agents")
        for i, name in enumerate(["Code Cole · Personal code & fleet tooling",
                                  "Work Wes · Work coding lead", "Family"]):
            os.makedirs(os.path.join(agents, str(i)))
            with open(os.path.join(agents, str(i), "profile.json"), "w") as f:
                json.dump({"name": name}, f)
        self.env = dict(os.environ, AGENTS_DIR=agents, SCORECARD_FILE=self.log)

    def tearDown(self):
        self.tmp.cleanup()

    def read_bytes(self):
        with open(self.log, "rb") as f:
            return f.read()

    def read_text(self):
        with open(self.log, encoding="utf-8") as f:
            return f.read()

    def write(self, rows, raw_lines=()):
        with open(self.log, "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
            for line in raw_lines:
                f.write(line + "\n")

    def baseline(self, n):
        with open(self.log + ".lint-baseline", "w") as f:
            f.write(f"# lint-scorecard baseline\nlines: {n}\n")

    def lint(self, *args):
        return subprocess.run([sys.executable, LINT, *args], env=self.env,
                              capture_output=True, text=True)

    def append(self, row_text, *args, env=None):
        return subprocess.run([sys.executable, APPEND, *args], input=row_text,
                              env=env or self.env, capture_output=True, text=True)

    def env_with(self, **kv):
        env = {k: v for k, v in self.env.items()
               if k not in ("SCORECARD_FILE", "HITL_SCORECARD_LOG")}
        env.update(kv)
        return env


class LintTests(Base):
    def test_clean_log_passes_fail_any(self):
        self.write(good_decision())
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 bad", r.stdout)

    def test_noncanonical_bot_names_flagged_with_fix(self):
        rows = good_decision(bot="work-wes")
        self.write(rows)
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 1)
        self.assertIn("BOT", r.stdout)
        self.assertIn("'Work Wes'", r.stdout)  # suggests canonical form

    def test_suffix_and_placeholder_bot_names_flagged(self):
        for bad in ("Work Wes overnight", "Work Wes · Work coding lead", "?", "A", "Family"):
            self.write(good_decision(bot=bad))
            r = self.lint("--fail-any")
            self.assertEqual(r.returncode, 1, bad)

    def test_missing_decision_id_flagged(self):
        rows = good_decision()
        del rows[1]["decision_id"]
        self.write(rows)
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 1)
        self.assertIn("DECISION_ID", r.stdout)

    def test_bad_json_line_flagged(self):
        self.write(good_decision(), raw_lines=["{not json"])
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 1)
        self.assertIn("JSON", r.stdout)

    def test_decision_without_jev_lean_flagged(self):
        self.write(good_decision()[:1])
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 1)
        self.assertIn("NO_JEV_LEAN", r.stdout)

    def test_jev_unavailable_with_reason_passes(self):
        rows = good_decision()
        rows[1] = {"ts": TS2, "bot": "Code Cole", "decision_id": rows[0]["decision_id"],
                   "stage": "jev", "jev_lean": "unavailable", "jev_reason": "API 503 after retry"}
        self.write(rows)
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_jev_unavailable_without_reason_flagged(self):
        rows = good_decision()
        rows[1] = {"ts": TS2, "bot": "Code Cole", "decision_id": rows[0]["decision_id"],
                   "stage": "jev", "jev_lean": "unavailable"}
        self.write(rows)
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 1)
        self.assertIn("JEV_REASON", r.stdout)

    def test_missing_bot_lean_ts_flagged(self):
        rows = good_decision()
        del rows[0]["bot_lean_ts"]
        self.write(rows)
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 1)
        self.assertIn("NO_BOT_LEAN_TS", r.stdout)

    def test_null_bot_lean_counts_as_present(self):
        rows = good_decision()
        rows[0]["bot_lean"] = None
        self.write(rows)
        self.assertEqual(self.lint("--fail-any").returncode, 0)

    def test_jev_before_bot_lean_flagged(self):
        rows = good_decision()
        rows[0]["bot_lean_ts"] = TS2
        rows[1]["jev_ts"] = TS
        self.write(rows)
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 1)
        self.assertIn("LEAN_ORDER", r.stdout)

    def test_default_mode_reports_but_exits_zero(self):
        self.write(good_decision(bot="?"))
        r = self.lint()
        self.assertEqual(r.returncode, 0)
        self.assertIn("BOT", r.stdout)

    def test_fail_new_ignores_rows_inside_baseline(self):
        legacy = good_decision(did="old-1", bot="wes")
        self.write(legacy + good_decision(did="new-1"))
        self.baseline(len(legacy))
        r = self.lint("--fail-new")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("old", r.stdout)

    def test_fail_new_fails_on_row_after_baseline(self):
        legacy = good_decision(did="old-1")
        self.write(legacy + good_decision(did="new-1", bot="code-cole"))
        self.baseline(len(legacy))
        r = self.lint("--fail-new")
        self.assertEqual(r.returncode, 1)
        self.assertIn("NEW", r.stdout)

    def test_fail_new_without_baseline_is_loud_not_silent(self):
        self.write(good_decision(bot="?"))
        r = self.lint("--fail-new")
        self.assertEqual(r.returncode, 2)
        self.assertIn("baseline", r.stderr)

    def test_by_bot_counts(self):
        self.write(good_decision(did="a", bot="wes") + good_decision(did="b", bot="wes"))
        r = self.lint("--by-bot")
        self.assertIn("wes: 4", r.stdout)

    def test_json_output(self):
        self.write(good_decision(bot="?"))
        r = self.lint("--json")
        data = json.loads(r.stdout)
        self.assertGreaterEqual(data["bad"], 1)
        self.assertTrue(all({"line", "code", "why", "new"} <= set(f) for f in data["findings"]))

    def test_fresh_pending_row_inside_grace_not_flagged(self):
        self.write(good_decision()[:1])
        r = self.lint("--fail-any", "--now", "2026-11-20T07:05:00-08:00")
        self.assertEqual(r.returncode, 0, r.stdout)
        r = self.lint("--fail-any", "--now", "2026-11-20T08:00:00-08:00")
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_check_mode_validates_one_row_on_stdin(self):
        ok = json.dumps(good_decision()[0])
        r = subprocess.run([sys.executable, LINT, "--check"], input=ok, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        bad = json.dumps(dict(good_decision()[0], bot="cole"))
        r = subprocess.run([sys.executable, LINT, "--check"], input=bad, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)

    def test_missing_file_exits_2(self):
        r = self.lint("--file", os.path.join(self.dir, "nope.jsonl"))
        self.assertEqual(r.returncode, 2)

    def test_lint_never_edits_log(self):
        self.write(good_decision(bot="?"))
        before = self.read_bytes()
        self.lint("--fail-any")
        self.assertEqual(self.read_bytes(), before)


class AppendTests(Base):
    def test_good_row_appended_once(self):
        self.write(good_decision())
        row = {"ts": TS, "bot": "Code Cole", "decision_id": "cole-y", "stage": "pending",
               "options": {"A": "x"}, "bot_lean": "A", "bot_lean_ts": TS,
               "automatable_bot": "no"}
        r = self.append(json.dumps(row))
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = self.read_text().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(json.loads(lines[-1])["decision_id"], "cole-y")

    def test_bad_bot_refused_file_unchanged(self):
        self.write(good_decision())
        before = self.read_bytes()
        row = {"ts": TS, "bot": "work-wes", "decision_id": "w-1", "stage": "pending"}
        r = self.append(json.dumps(row))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Work Wes", r.stderr)
        self.assertEqual(self.read_bytes(), before)

    def test_missing_ts_refused(self):
        self.write([])
        r = self.append(json.dumps({"bot": "Code Cole", "decision_id": "c", "stage": "pending"}))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.read_text(), "")

    def test_not_json_refused(self):
        self.write([])
        r = self.append("hello")
        self.assertEqual(r.returncode, 1)

    def test_multiline_input_refused(self):
        self.write([])
        row = json.dumps({"ts": TS, "bot": "Code Cole", "decision_id": "c", "stage": "pending"})
        r = self.append(row + "\n" + row)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.read_text(), "")

    def test_bad_automatable_value_refused(self):
        self.write([])
        row = {"ts": TS, "bot": "Code Cole", "decision_id": "c", "stage": "pending",
               "automatable_bot": "yes"}
        r = self.append(json.dumps(row))
        self.assertEqual(r.returncode, 1)
        self.assertIn("automatable_bot", r.stderr)


def pending_row(did, bot="Code Cole"):
    return {"ts": TS, "bot": bot, "decision_id": did, "stage": "pending",
            "options": {"A": "go"}, "bot_lean": "A", "bot_lean_ts": TS,
            "automatable_bot": "no"}


class EnvAliasTests(Base):
    """$HITL_SCORECARD_LOG is an alias of $SCORECARD_FILE (Paul audit 2026-11-24 change 1).

    Precedence: --file, then the env vars, then the fleet default. If both env vars
    are set to different files, both tools refuse (exit 2) instead of guessing.
    """

    def other_log(self):
        path = os.path.join(self.dir, "other.jsonl")
        with open(path, "w") as f:
            f.write(json.dumps(good_decision(did="other")[0]) + "\n")
        return path

    def test_lint_reads_hitl_alias_when_only_it_is_set(self):
        self.write(good_decision())
        env = self.env_with(HITL_SCORECARD_LOG=self.log)
        r = subprocess.run([sys.executable, LINT, "--json"], env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["file"], self.log)

    def test_append_writes_hitl_alias_when_only_it_is_set(self):
        self.write([])
        r = self.append(json.dumps(pending_row("alias-1")),
                        env=self.env_with(HITL_SCORECARD_LOG=self.log))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.read_text().splitlines()), 1)

    def test_both_set_to_same_file_is_fine(self):
        self.write([])
        env = self.env_with(HITL_SCORECARD_LOG=self.log, SCORECARD_FILE=self.log)
        self.assertEqual(self.append(json.dumps(pending_row("same-1")), env=env).returncode, 0)
        r = subprocess.run([sys.executable, LINT], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_both_set_to_different_files_refuses(self):
        self.write([])
        other = self.other_log()
        env = self.env_with(HITL_SCORECARD_LOG=other, SCORECARD_FILE=self.log)
        r = self.append(json.dumps(pending_row("diff-1")), env=env)
        self.assertEqual(r.returncode, 2)
        self.assertIn("HITL_SCORECARD_LOG", r.stderr)
        self.assertEqual(self.read_text(), "")
        with open(other) as f:
            self.assertEqual(len(f.read().splitlines()), 1)
        r = subprocess.run([sys.executable, LINT], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("HITL_SCORECARD_LOG", r.stderr)

    def test_file_flag_beats_both_env_vars(self):
        self.write([])
        other = self.other_log()
        env = self.env_with(HITL_SCORECARD_LOG=other, SCORECARD_FILE=other + ".nope")
        r = self.append(json.dumps(pending_row("flag-1")), "--file", self.log, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.read_text().splitlines()), 1)
        r = subprocess.run([sys.executable, LINT, "--json", "--file", self.log], env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["file"], self.log)


class LockAndBaselineTests(Base):
    def test_concurrent_appends_lose_nothing(self):
        self.write([])
        n = 20
        procs = [subprocess.Popen([sys.executable, APPEND], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env=self.env, text=True) for _ in range(n)]
        for i, p in enumerate(procs):
            p.stdin.write(json.dumps(pending_row(f"lock-{i:02d}")))
            p.stdin.close()
        codes = [p.wait() for p in procs]
        for p in procs:
            p.stdout.close()
            p.stderr.close()
        self.assertEqual(codes, [0] * n)
        text = self.read_text()
        self.assertTrue(text.endswith("\n"))
        ids = [json.loads(line)["decision_id"] for line in text.splitlines()]
        self.assertEqual(sorted(ids), [f"lock-{i:02d}" for i in range(n)])

    def test_write_baseline_counts_rows_like_the_lint(self):
        rows = good_decision(did="old-1", bot="wes")
        self.write(rows, raw_lines=["", "   "])
        r = self.lint("--write-baseline")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.log + ".lint-baseline") as f:
            self.assertIn("lines: 2\n", f.read())
        with open(self.log, "a") as f:
            f.write(json.dumps(pending_row("new-1", bot="code-cole")) + "\n")
        r = self.lint("--fail-new", "--json")
        data = json.loads(r.stdout)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(sorted({f["decision_id"] for f in data["findings"] if f["new"]}), ["new-1"])
        self.assertTrue(all(not f["new"] for f in data["findings"] if f["decision_id"] == "old-1"))

    def test_jev_raw_is_not_a_jev_lean(self):
        rows = good_decision()
        rows[1] = {"ts": TS2, "bot": "Code Cole", "decision_id": rows[0]["decision_id"],
                   "stage": "jev", "jev_raw": "A", "jev_ts": TS2}
        self.write(rows)
        r = self.lint("--fail-any")
        self.assertEqual(r.returncode, 1)
        self.assertIn("NO_JEV_LEAN", r.stdout)



def poteto_row(did="cole-x-2026-11-24", **kv):
    row = {"ts": TS2, "bot": "Code Cole", "decision_id": did, "stage": "poteto-shadow",
           "poteto_rubric": "v1-b3b273cf", "poteto_model": "gemini-4-neon-low",
           "poteto_lean": "A", "poteto_principle": "Build the Lever", "poteto_why": "w",
           "poteto_conf": 0.8, "poteto_latency_s": 12.0,
           "auto_state": "rule", "auto_kind": "check", "auto_rule": "lint it", "auto_why": "same each time"}
    row.update(kv)
    return {k: v for k, v in row.items() if v is not DROP}


DROP = object()


class PotetoShadowTests(Base):
    """Stage poteto-shadow rows and match_poteto (poteto lean design 8; audit change 7)."""

    def lint_rows(self, *extra):
        self.write(good_decision() + list(extra))
        return self.lint("--fail-any")

    def test_valid_poteto_rows_pass(self):
        unavailable = poteto_row(poteto_lean="unavailable", poteto_reason="timeout",
                                 poteto_principle=DROP, poteto_why=DROP, poteto_conf=DROP,
                                 auto_state="unavailable", auto_reason="timeout",
                                 auto_kind=DROP, auto_rule=DROP, auto_why=DROP)
        no_lean = poteto_row(poteto_lean=None, poteto_principle=DROP, auto_state="human",
                             auto_kind=DROP, auto_rule=DROP)
        r = self.lint_rows(poteto_row(), unavailable, no_lean)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_fallback_rows_pass(self):
        answered = poteto_row(poteto_model="fable", poteto_fallback_from="gemini-4-neon-low",
                              poteto_primary_reason="judge exit 3 RESOURCE_EXHAUSTED",
                              poteto_fallback_pick="route")
        failed = poteto_row(poteto_lean="unavailable", poteto_reason="judge exit 3 RESOURCE_EXHAUSTED",
                            poteto_fallback_reason="fable: no JSON in judge answer",
                            poteto_principle=DROP, poteto_why=DROP, poteto_conf=DROP,
                            auto_state="unavailable", auto_reason="judge exit 3 RESOURCE_EXHAUSTED",
                            auto_kind=DROP, auto_rule=DROP, auto_why=DROP)
        r = self.lint_rows(answered, failed)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_old_automatable_vocabulary_is_not_an_auto_state(self):
        r = self.lint_rows(poteto_row(auto_state="partial"))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("POTETO", r.stdout)

    def test_unavailable_lean_needs_a_reason(self):
        r = self.lint_rows(poteto_row(poteto_lean="unavailable", poteto_principle=DROP))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("POTETO", r.stdout)

    def test_letter_lean_needs_a_principle_and_rubric(self):
        r = self.lint_rows(poteto_row(poteto_principle=DROP))
        self.assertEqual(r.returncode, 1, r.stdout)
        r = self.lint_rows(poteto_row(poteto_rubric=DROP))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("POTETO", r.stdout)

    def test_rule_state_needs_kind_and_rule(self):
        r = self.lint_rows(poteto_row(auto_kind="vibes"))
        self.assertEqual(r.returncode, 1, r.stdout)
        r = self.lint_rows(poteto_row(auto_rule=DROP))
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_match_poteto_must_be_bool(self):
        did = good_decision()[0]["decision_id"]
        res = {"ts": TS2, "bot": "Code Cole", "decision_id": did, "stage": "resolution",
               "ryan_pick": "A", "match_bot": True, "match_jev": True, "match_poteto": "yes"}
        r = self.lint_rows(res)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("POTETO", r.stdout)

    def test_append_refuses_a_bad_poteto_row(self):
        self.write(good_decision())
        before = self.read_bytes()
        r = self.append(json.dumps(poteto_row(auto_state="full")))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self.read_bytes(), before)

    def resolution(self, pick, **kv):
        did = good_decision()[0]["decision_id"]
        row = {"ts": TS2, "bot": "Code Cole", "decision_id": did, "stage": "resolution",
               "ryan_pick": pick, "match_bot": pick == "A", "match_jev": pick == "A"}
        row.update(kv)
        return json.dumps(row)

    def last_row(self):
        return json.loads(self.read_text().splitlines()[-1])

    def test_append_fills_match_poteto_on_a_resolution(self):
        self.write(good_decision() + [poteto_row()])
        r = self.append(self.resolution("A"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIs(self.last_row()["match_poteto"], True)
        r = self.append(self.resolution("B: hold"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIs(self.last_row()["match_poteto"], False)

    def test_append_leaves_match_poteto_off_without_a_poteto_lean(self):
        unavailable = poteto_row(poteto_lean="unavailable", poteto_reason="timeout", poteto_principle=DROP,
                                 auto_state="unavailable", auto_reason="timeout", auto_kind=DROP, auto_rule=DROP)
        for rows in (good_decision(), good_decision() + [unavailable]):
            self.write(rows)
            r = self.append(self.resolution("A"))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("match_poteto", self.last_row())

    def test_append_keeps_a_written_match_poteto(self):
        self.write(good_decision() + [poteto_row()])
        r = self.append(self.resolution("A", match_poteto=False))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIs(self.last_row()["match_poteto"], False)


class LeanOrderTieTests(Base):
    """Paul 2026-11-30 audit Fix 4: order in structure. --card refuses bot_lean_ts >= jev_ts
    (strict <), so the lint must flag a same-second tie too, and scorecard-append must refuse
    one row carrying both timestamps (the bot's lean is its own earlier write)."""

    def tie_batch(self, n=12):
        rows = []
        for i in range(n):
            did = f"batch-tie-{i:02d}"
            rows += [{"ts": TS, "bot": "Code Cole", "decision_id": did, "stage": "pending",
                      "options": {"A": "go", "B": "hold"}, "bot_lean": "A", "bot_lean_ts": TS,
                      "automatable_bot": "no", "gate_candidate": ""},
                     {"ts": TS, "bot": "Code Cole", "decision_id": did, "stage": "jev",
                      "jev_lean": "A", "jev_ts": TS, "jev_conf": 0.8, "automatable_jev": "no"}]
        return rows

    def test_same_second_ties_are_lean_order_findings(self):
        self.write(self.tie_batch())
        r = self.lint("--fail-any", "--json")
        self.assertEqual(r.returncode, 1, r.stdout)
        codes = [f["code"] for f in json.loads(r.stdout)["findings"]]
        self.assertEqual(codes.count("LEAN_ORDER"), 12, codes)

    def test_strictly_earlier_bot_lean_still_passes(self):
        self.write(good_decision())
        self.assertEqual(self.lint("--fail-any").returncode, 0)

    def test_append_refuses_one_row_with_both_timestamps(self):
        self.write(good_decision())
        before = self.read_bytes()
        row = {"ts": TS2, "bot": "Code Cole", "decision_id": "cole-y-2026-11-24", "stage": "pending",
               "options": {"A": "go", "B": "hold"}, "bot_lean": "A", "bot_lean_ts": TS,
               "jev_lean": "A", "jev_ts": TS2, "automatable_bot": "no"}
        r = self.append(json.dumps(row))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("bot_lean_ts", r.stderr)
        self.assertEqual(self.read_bytes(), before)

    def test_append_still_takes_the_normal_separate_rows(self):
        self.write([])
        for row in good_decision():
            r = self.append(json.dumps(row))
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.read_text().splitlines()), 2)

class CorrectionTestLinesTests(Base):
    """Paul 2026-11-30 re-audit fix B: a correction's test_lines must be a non-empty list of
    positive ints (no bools, no strings), so scorecard-append can't write a fail-open list."""

    def correction(self, lines):
        return {"ts": TS2, "bot": "Code Cole", "decision_id": "cole-x-2026-11-24", "stage": "correction",
                "test": True, "test_lines": lines, "notes": "test: fixture proof runs"}

    def check(self, row):
        return subprocess.run([sys.executable, LINT, "--check"], input=json.dumps(row), env=self.env,
                              capture_output=True, text=True)

    def test_check_refuses_bad_test_lines(self):
        for bad in (["3"], [], [0], [True], [-1], [1.0], "1502", None, [1502, "x"]):
            r = self.check(self.correction(bad))
            self.assertEqual(r.returncode, 1, f"{bad!r} accepted: {r.stderr}")
            self.assertIn("TEST_LINES", r.stderr)

    def test_check_accepts_positive_int_lists(self):
        for good in ([1502], [1502, 1503, 1504, 1505, 1506, 1507], [1508]):
            r = self.check(self.correction(good))
            self.assertEqual(r.returncode, 0, f"{good!r} refused: {r.stderr}")

    def test_append_refuses_bad_test_lines_and_leaves_log(self):
        self.write(good_decision())
        before = self.read_bytes()
        r = self.append(json.dumps(self.correction(["3"])))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self.read_bytes(), before)

    def test_correction_without_test_lines_is_unaffected(self):
        row = self.correction(None)
        del row["test_lines"]
        self.assertEqual(self.check(row).returncode, 0)

if __name__ == "__main__":
    unittest.main()
