"""Behavior tests for bin/poteto-judge (Paul's 13 prototype tests, ported, plus the shared-call,
never-gated, no-Cursor-fallback, timeout-budget and card-truncation tests).

Run: python3 tests/test_poteto_judge.py -v
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "bin", "poteto-judge")
TRUE_CHECK = os.path.join(ROOT, "bin", "true-check")
JUDGE_ASK = os.path.join(ROOT, "bin", "judge-ask")
RUBRIC = os.path.join(ROOT, "docs", "rubric-v1.md")

ROWS = [
    {"ts": "2026-11-20T12:45:03-08:00", "bot": "Ledger Leo", "decision_id": "d1", "stage": "pending",
     "options": {"A": "Hide dupes now", "B": "Hold cleanup", "C": "Ask first"},
     "bot_lean": "A", "notes": "restore validation"},
    {"ts": "2026-11-20T12:45:04-08:00", "decision_id": "d1", "stage": "jev", "jev_lean": "B"},
    {"ts": "2026-11-20T12:46:00-08:00", "decision_id": "d1", "stage": "card-built", "card_id": "abc"},
    {"ts": "2026-11-20T13:07:00-08:00", "decision_id": "d1", "stage": "resolution", "ryan_pick": "A",
     "notes": "RYAN SAID A"},
]


def load(path, name):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def stub(d, out, rc=0, sleep=0, name="stub.sh", count=None):
    seen = os.path.join(d, "prompt.txt")
    path = os.path.join(d, name)
    tally = f"echo x >> {count}\n" if count else ""
    with open(path, "w") as f:
        f.write(f"#!/bin/sh\n{tally}cat > {seen}\nsleep {sleep}\nprintf '%s' '{out}'\nexit {rc}\n")
    os.chmod(path, 0o755)
    return path, seen


def seq_stub(d, steps, count):
    """A judge command whose n-th call sleeps and prints steps[n-1] = (sleep_s, output)."""
    path = os.path.join(d, "seq.sh")
    arms = "".join(f"  {i}) sleep {sl}; printf '%s' '{out}';;\n" for i, (sl, out) in enumerate(steps, 1))
    with open(path, "w") as f:
        f.write(f"#!/bin/sh\ncat > /dev/null\necho x >> {count}\nn=$(wc -l < {count})\ncase $n in\n{arms}esac\n")
    os.chmod(path, 0o755)
    return path


def run(stub_out, stub_rc=0, sleep=0, timeout="5", did="d1", extra_env=None):
    d = tempfile.mkdtemp()
    log = os.path.join(d, "log.jsonl")
    with open(log, "w") as f:
        for r in ROWS:
            f.write(json.dumps(r) + "\n")
    cmd, seen = stub(d, stub_out, stub_rc, sleep)
    env = dict(os.environ, POTETO_RUBRIC=RUBRIC, HITL_SCORECARD_LOG=log,
               POTETO_JUDGE_CMD=cmd, POTETO_JUDGE_TIMEOUT=timeout)
    env.pop("SCORECARD_FILE", None)
    env.update(extra_env or {})
    p = subprocess.run([sys.executable, TOOL, "card", did], capture_output=True, text=True, env=env)
    prompt = ""
    if os.path.exists(seen):
        with open(seen) as f:
            prompt = f.read()
    with open(log) as f:
        after = f.read()
    return p, prompt, after, log


GOOD = '{"lean": "B", "principle": "Subtract Before You Add", "why": "hold the risky half", "conf": 0.7}'


class T(unittest.TestCase):
    def test_good_answer_prints_one_card_line_naming_principle(self):
        p, _, _, _ = run(GOOD)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["line"], "🥔 Poteto: B · Subtract Before You Add")
        self.assertEqual(out["row"]["poteto_lean"], "B")
        self.assertEqual(out["row"]["poteto_principle"], "Subtract Before You Add")
        self.assertIn("poteto_rubric", out["row"])

    def test_unlisted_principle_is_unavailable_not_a_lean(self):
        p, _, _, _ = run('{"lean": "B", "principle": "Vibes", "why": "x", "conf": 0.9}')
        self.assertEqual(p.returncode, 0)
        out = json.loads(p.stdout)
        self.assertTrue(out["line"].startswith("🥔 Poteto: unavailable"), out)
        self.assertEqual(out["row"]["poteto_lean"], "unavailable")

    def test_letter_not_in_options_is_unavailable(self):
        p, _, _, _ = run('{"lean": "Z", "principle": "Build the Lever", "why": "x", "conf": 0.9}')
        self.assertEqual(json.loads(p.stdout)["row"]["poteto_lean"], "unavailable")

    def test_model_error_never_blocks(self):
        p, _, _, _ = run("boom", stub_rc=1)
        self.assertEqual(p.returncode, 0)
        self.assertTrue(json.loads(p.stdout)["line"].startswith("🥔 Poteto: unavailable"))

    def test_timeout_never_blocks(self):
        p, _, _, _ = run(GOOD, sleep=3, timeout="1")
        self.assertEqual(p.returncode, 0)
        self.assertIn("timeout", json.loads(p.stdout)["row"]["poteto_reason"])

    def test_null_lean_is_shown_as_no_lean(self):
        p, _, _, _ = run('{"lean": null, "principle": null, "why": "taste call", "conf": 0.2}')
        self.assertEqual(json.loads(p.stdout)["line"], "🥔 Poteto: no lean (taste call)")

    def test_blind_packet_has_no_leans_and_no_post_card_rows(self):
        _, prompt, _, _ = run(GOOD)
        self.assertIn("Hide dupes now", prompt)
        self.assertNotIn("RYAN SAID A", prompt)
        self.assertNotIn("bot_lean", prompt)
        self.assertNotIn("jev_lean", prompt)

    def test_never_writes_the_scorecard(self):
        _, _, after, _ = run(GOOD)
        self.assertEqual(after.count("\n"), len(ROWS))


class CorrectionRows(unittest.TestCase):
    """Paul 2026-11-30 re-audit fix C: corrections never relabel a decision; the packet is the
    bot's own pre-card context, so blind_packet skips stage=correction rows."""

    def test_blind_packet_skips_correction_rows(self):
        d = tempfile.mkdtemp()
        log = os.path.join(d, "log.jsonl")
        rows = [{"ts": "2026-11-20T12:45:03-08:00", "bot": "Fleet Scout", "decision_id": "d2", "stage": "readout",
                 "options": {"A": "Weekly", "B": "Try once"}, "notes": "shadow readout idea"},
                {"ts": "2026-11-20T12:50:00-08:00", "bot": "Code Cole", "decision_id": "d2", "stage": "correction",
                 "test": True, "test_lines": [1], "notes": "test: proof runs"}]
        with open(log, "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        mod = load(TOOL, "poteto_judge_corr")
        packet = mod.blind_packet("d2", log)
        self.assertEqual((packet.get("bot"), packet.get("notes")), ("Fleet Scout", "shadow readout idea"))
        self.assertEqual(packet.get("options"), {"A": "Weekly", "B": "Try once"})


RULE = ('{"lean": "A", "principle": "Build the Lever", "why": "x", "conf": 0.8, "automate": "rule", '
        '"rule_kind": "check", "rule": "Hide restored rows that pair 1:1 by date and amount after a CSV backup", '
        '"automate_why": "same pattern each restore"}')
RULE_TEXT = "Hide restored rows that pair 1:1 by date and amount after a CSV backup"


class Automate(unittest.TestCase):
    def test_rule_answer_gives_one_text_line_and_a_candidate(self):
        p, _, _, _ = run(RULE)
        out = json.loads(p.stdout)
        # Paul audit change 4: the card line carries at most 60 characters of the rule.
        self.assertEqual(out["text"], "🤖 Automate: rule (check) · " + RULE_TEXT[:59] + "…")
        self.assertEqual(out["row"]["auto_state"], "rule")
        c = out["candidate"]
        self.assertEqual((c["kind"], c["bot"], c["decision_id"]), ("check", "Ledger Leo", "d1"))
        self.assertEqual(len(c["key"]), 12)
        self.assertEqual(c["rule"], RULE_TEXT)  # the full rule goes to rule-candidates

    def test_rule_without_rule_text_is_unavailable_and_no_candidate(self):
        p, _, _, _ = run('{"lean": "A", "principle": "Build the Lever", "why": "x", "automate": "rule", '
                         '"rule_kind": null, "rule": null}')
        out = json.loads(p.stdout)
        self.assertEqual(out["row"]["auto_state"], "unavailable")
        self.assertIsNone(out["candidate"])
        self.assertEqual(out["line"], "🥔 Poteto: A · Build the Lever")

    def test_human_and_assist_lines(self):
        p, _, _, _ = run('{"lean": null, "principle": null, "why": "taste", "automate": "human", '
                         '"automate_why": "taste call"}')
        self.assertEqual(json.loads(p.stdout)["text"], "🤖 Automate: keep human · taste call")
        p, _, _, _ = run('{"lean": null, "principle": null, "why": "t", "automate": "assist", '
                         '"automate_why": "script drafts it"}')
        self.assertEqual(json.loads(p.stdout)["text"], "🤖 Automate: assist · script drafts it")

    def test_never_gated_action_cannot_be_rule(self):
        p, _, _, _ = run('{"lean": "A", "principle": "Build the Lever", "why": "x", "automate": "rule", '
                         '"rule_kind": "gate-row", "rule": "Auto-send the nudge email to Tim"}')
        self.assertEqual(json.loads(p.stdout)["row"]["auto_state"], "unavailable")


class Rubric(unittest.TestCase):
    def test_every_rubric_principle_is_accepted(self):
        _, names, _ = load(TOOL, "poteto_judge_r").rubric(RUBRIC)
        for n in ("Outcome-Oriented Execution", "Separate Before Serializing Shared State", "Build the Lever"):
            self.assertIn(n, names)
        self.assertEqual(len(names), 17)


class Shared(unittest.TestCase):
    """One judge, shared with true-check (design 2, audit changes 2 and 3)."""

    def test_rubric_principles_are_true_check_principles(self):
        pj, tc = load(TOOL, "poteto_judge_s1"), load(TRUE_CHECK, "true_check_s1")
        _, names, _ = pj.rubric(RUBRIC)
        for n in names:
            self.assertIn(pj.principle_slug(n), tc.PRINCIPLE_NAMES, n)

    def test_never_gated_list_is_read_from_true_check(self):
        # "phishing" is only in true-check's NEVER_GATED, not in the keyword backstop.
        p, _, _, _ = run('{"lean": "A", "principle": "Build the Lever", "why": "x", "automate": "rule", '
                         '"rule_kind": "policy", "rule": "Mark phishing lookalikes as read"}')
        row = json.loads(p.stdout)["row"]
        self.assertEqual((row["auto_state"], row["auto_reason"]), ("unavailable", "never-gated action"))

    def test_system_change_rule_is_never_gated(self):
        # "system-change" reaches the backstop only through true-check's NEVER_GATED.
        p, _, _, _ = run('{"lean": "A", "principle": "Build the Lever", "why": "x", "automate": "rule", '
                         '"rule_kind": "policy", "rule": "Restart the service after a system-change window"}')
        row = json.loads(p.stdout)["row"]
        self.assertEqual((row["auto_state"], row["auto_reason"]), ("unavailable", "never-gated action"))

    def test_shared_call_true_check_reads_only_e_and_p(self):
        """One request carries true-check's E/P questions and the poteto question. The same
        answer gives true-check its letters (poteto keys ignored) and poteto-judge its lean."""
        pj, tc = load(TOOL, "poteto_judge_s2"), load(TRUE_CHECK, "true_check_s2")
        subject = {"action": "local-build", "goal": "make the card lean deterministic",
                   "diff": {"patch": "diff --git a/x.py b/x.py\n"}, "evidence": ["tests/test_x.py"]}
        packet = {"bot": "Ledger Leo", "options": {"A": "go", "B": "hold"}}
        req = pj.shared_request(packet, subject, RUBRIC)
        self.assertEqual(set(req["questions"]), {"E", "P", "poteto"})
        self.assertEqual(req["questions"]["E"], tc.judge_request(subject, False, None, None)["questions"]["E"])
        self.assertEqual(req["principles"], list(tc.PRINCIPLE_NAMES))
        ep = {"E": {"choice": "pass", "confidence": 0.9, "cites": "tests/test_x.py"},
              "P": {"choice": "pass", "confidence": 0.9}}
        combined = {"id": "c1", "answers": dict(ep, poteto={
            "lean": "A", "principle": "Prove It Works", "why": "w", "conf": 0.8,
            "automate": "assist", "automate_why": "script preps it"})}
        self.assertEqual(tc.judge_letters(combined, "", subject),
                         tc.judge_letters({"id": "c1", "answers": ep}, "", subject))
        a = pj.answer_of(combined)
        self.assertEqual((a["lean"], a["principle"]), ("A", "Prove It Works"))


class Seat(unittest.TestCase):
    def test_default_seat_is_gemini_neon_low_through_agy(self):
        pj = load(TOOL, "poteto_judge_seat")
        self.assertEqual(pj.DEFAULT_MODEL, "gemini-4-neon-low")
        self.assertTrue(pj.default_cmd().startswith("agy --model gemini-4-neon-low "))
        self.assertEqual(pj.DEFAULT_TIMEOUT, 20.0)

    def test_no_agy_is_unavailable_and_never_falls_back_to_cursor(self):
        d = tempfile.mkdtemp()
        calls = os.path.join(d, "cursor-calls")
        for name in ("cursor-agent", "cursor", "agent", "judge-ask"):
            stub(d, GOOD, name=name, count=calls)
        log = os.path.join(d, "log.jsonl")
        with open(log, "w") as f:
            for r in ROWS:
                f.write(json.dumps(r) + "\n")
        env = {"PATH": d + ":/usr/bin:/bin", "HITL_SCORECARD_LOG": log, "POTETO_RUBRIC": RUBRIC}
        p = subprocess.run([sys.executable, TOOL, "card", "d1"], capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["row"]["poteto_lean"], "unavailable")
        self.assertFalse(os.path.exists(calls), "a Cursor or other seat was called")

    def test_one_retry_inside_the_budget_then_unavailable(self):
        d = tempfile.mkdtemp()
        calls = os.path.join(d, "calls")
        cmd, _ = stub(d, "SERVICE_UNAVAILABLE (code 503)", rc=1, count=calls)
        p, _, _, _ = run("unused", extra_env={"POTETO_JUDGE_CMD": cmd})
        self.assertEqual(json.loads(p.stdout)["row"]["poteto_lean"], "unavailable")
        with open(calls) as f:
            self.assertEqual(len(f.read().split()), 2)

    def test_t1_timeout_then_success_is_one_retry_with_a_fresh_budget(self):
        d = tempfile.mkdtemp()
        calls = os.path.join(d, "calls")
        cmd = seq_stub(d, [(3, GOOD), (0, GOOD)], calls)
        p, _, _, _ = run("unused", timeout="1", extra_env={"POTETO_JUDGE_CMD": cmd})
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["line"], "🥔 Poteto: B · Subtract Before You Add")
        self.assertEqual(out["row"]["poteto_attempts"], 2)
        with open(calls) as f:
            self.assertEqual(len(f.read().split()), 2)

    def test_t2_two_timeouts_are_unavailable_after_exactly_two_calls(self):
        d = tempfile.mkdtemp()
        calls = os.path.join(d, "calls")
        cmd = seq_stub(d, [(3, GOOD), (3, GOOD)], calls)
        p, _, _, _ = run("unused", timeout="1", extra_env={"POTETO_JUDGE_CMD": cmd})
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["row"]["poteto_lean"], "unavailable")
        self.assertEqual(out["row"]["poteto_reason"], "timeout")
        self.assertEqual(out["row"]["poteto_attempts"], 2)
        self.assertTrue(out["line"].startswith("🥔 Poteto: unavailable"))
        with open(calls) as f:
            self.assertEqual(len(f.read().split()), 2)

    def test_single_attempt_rows_carry_no_attempts_field(self):
        p, _, _, _ = run(GOOD)
        self.assertNotIn("poteto_attempts", json.loads(p.stdout)["row"])

    def test_quota_429_is_not_retried(self):
        """Paul guild#96 R1: a quota error cannot succeed on retry, so exactly 1 agy call."""
        d = tempfile.mkdtemp()
        calls = os.path.join(d, "calls")
        err = ('error: Individual quota reached. Resets in 2h40m49s.\\nAGY_ERROR: {"short_error":'
               '"RESOURCE_EXHAUSTED (code 429): Individual quota reached.","status":"RESOURCE_EXHAUSTED",'
               '"error_code":429,"code_kind":"http","retryable":true}')
        cmd, _ = stub(d, err, rc=3, count=calls)
        p, _, _, _ = run("unused", extra_env={"POTETO_JUDGE_CMD": cmd})
        row = json.loads(p.stdout)["row"]
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(row["poteto_lean"], "unavailable")
        self.assertIn("RESOURCE_EXHAUSTED", row["poteto_reason"])
        with open(calls) as f:
            self.assertEqual(len(f.read().split()), 1)

    def test_permanent_errors_and_bad_json_are_not_retried(self):
        for out, rc in (("UNAUTHENTICATED (code 401)", 1), ("bad JSON", 0)):
            with self.subTest(out=out):
                d = tempfile.mkdtemp()
                calls = os.path.join(d, "calls")
                cmd, _ = stub(d, out, rc=rc, count=calls)
                p, _, _, _ = run("unused", extra_env={"POTETO_JUDGE_CMD": cmd})
                self.assertEqual(json.loads(p.stdout)["row"]["poteto_lean"], "unavailable")
                with open(calls) as f:
                    self.assertEqual(len(f.read().split()), 1)

    def test_row_carries_bot_and_model_for_the_scorecard(self):
        p, _, _, _ = run(GOOD)
        row = json.loads(p.stdout)["row"]
        self.assertEqual((row["bot"], row["stage"], row["decision_id"]), ("Ledger Leo", "poteto-shadow", "d1"))
        self.assertIn("poteto_model", row)
        self.assertIsInstance(row["poteto_latency_s"], float)


FAKE_CLI = """#!/usr/bin/env python3
# Stand-in for codex, agy, claude, cursor-agent and grok: logs what it was given, prints out.txt.
import json, os, sys
d = os.environ["FAKE_CLI_DIR"]
agent = os.path.join(os.getcwd(), ".agents", "agents", "judge.md")
rec = {"name": os.path.basename(sys.argv[0]), "argv": sys.argv[1:], "cwd": os.getcwd(),
       "agent": open(agent).read() if os.path.exists(agent) else None, "stdin": sys.stdin.read()}
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps(rec) + "\\n")
sys.stdout.write(open(os.path.join(d, "out.txt")).read())
sys.exit(int(open(os.path.join(d, "rc")).read()))
"""

CODEX = {"family": "gpt", "vendor": "openai", "seat": "chatgpt", "model": "gpt-6.2-astra", "effort": "high",
         "runner": ["codex", "exec", "-m", "gpt-6.2-astra"]}
AGY = {"family": "gemini", "vendor": "google", "seat": "google", "model": "gemini-pro-orchestrator-argon",
       "effort": "high", "runner": ["agy", "--model", "gemini-pro-orchestrator-argon"]}
CLAUDE = {"family": "claude", "vendor": "anthropic", "seat": "claude", "model": "fable", "effort": "high",
          "runner": ["claude", "-p", "--model", "fable"]}
EP = {"E": {"choice": "pass", "confidence": 0.9, "cites": "tests/test_x.py"}, "P": {"choice": "pass", "confidence": 0.9}}


class JudgeAsk(unittest.TestCase):
    """bin/judge-ask runs true-check's E/P request on the seat it names, tool-less, from an empty dir."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        for name in ("codex", "agy", "claude", "cursor-agent", "grok"):
            path = os.path.join(self.d, name)
            with open(path, "w") as f:
                f.write(FAKE_CLI)
            os.chmod(path, 0o755)
        self.out(json.dumps({"answers": EP}))
        self.env = dict(os.environ, FAKE_CLI_DIR=self.d, PATH=self.d + ":" + os.environ["PATH"])

    def out(self, text, rc=0):
        with open(os.path.join(self.d, "out.txt"), "w") as f:
            f.write(text)
        with open(os.path.join(self.d, "rc"), "w") as f:
            f.write(str(rc))

    def calls(self):
        path = os.path.join(self.d, "calls.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(line) for line in f]

    def ask(self, seat):
        tc = load(TRUE_CHECK, "true_check_for_judge_ask")
        subject = {"action": "local-build", "goal": "Drop a dead branch.", "evidence": ["tests/test_x.py"],
                   "diff": {"patch": "diff --git a/bin/x b/bin/x\n"}}
        path = os.path.join(self.d, "request.json")
        with open(path, "w") as f:
            json.dump(tc.judge_request(subject, False, "claude", seat), f)
        return subprocess.run([sys.executable, JUDGE_ASK, path], capture_output=True, text=True,
                              env=self.env, cwd=self.d)

    def test_codex_seat_runs_read_only_with_the_prompt_on_stdin(self):
        p = self.ask(CODEX)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual((out["answers"], out["seat"], out["model"]), (EP, "chatgpt", "gpt-6.2-astra"))
        self.assertNotIn("family", out, "the seat record names the family, not the judge")
        (c,) = self.calls()
        self.assertEqual((c["name"], c["argv"][:3], c["argv"][-1]), ("codex", ["exec", "-m", "gpt-6.2-astra"], "-"))
        for flag in (["-s", "read-only"], ["-c", "model_reasoning_effort=high"]):
            i = c["argv"].index(flag[0])
            self.assertEqual(c["argv"][i:i + 2], flag)
        self.assertIn("--ephemeral", c["argv"])
        self.assertNotEqual(os.path.realpath(c["cwd"]), os.path.realpath(self.d))
        self.assertIn("<<<BEGIN CHANGE>>>", c["stdin"])
        self.assertIn('"answers"', c["stdin"])

    def test_agy_seat_runs_an_agent_with_no_tools(self):
        p = self.ask(AGY)
        self.assertEqual(p.returncode, 0, p.stderr)
        (c,) = self.calls()
        self.assertEqual(c["argv"][:2], ["--model", "gemini-pro-orchestrator-argon"])
        self.assertEqual(c["argv"][c["argv"].index("--agent") + 1], "judge")
        self.assertIn("--sandbox", c["argv"])
        self.assertIn("tools: []", c["agent"])
        self.assertIn("<<<BEGIN CHANGE>>>", c["argv"][c["argv"].index("-p") + 1])

    def test_claude_seat_runs_with_no_tools(self):
        p = self.ask(CLAUDE)
        self.assertEqual(p.returncode, 0, p.stderr)
        (c,) = self.calls()
        self.assertEqual(c["argv"][:3], ["-p", "--model", "fable"])
        i = c["argv"].index("--tools")
        self.assertEqual(c["argv"][i + 1], "")
        self.assertEqual(c["argv"][c["argv"].index("--permission-mode") + 1], "dontAsk")
        self.assertIn("<<<BEGIN CHANGE>>>", c["stdin"])

    def test_other_seats_launch_nothing(self):
        for seat in ({"family": "claude", "vendor": "anthropic", "seat": "cursor", "model": "fable",
                      "runner": ["cursor-agent", "--model", "fable"]},
                     {"family": "grok", "vendor": "xai", "seat": "grok", "model": "grok-native",
                      "runner": ["grok", "--model", "grok-native"]},
                     dict(CODEX, seat="chatgpt-work"), dict(AGY, seat="google-work"),
                     dict(CODEX, vendor="google"), dict(AGY, model="claude-opus-5-5-high"),
                     dict(AGY, runner=["agy", "--model", "claude-opus-5-5-high"]),
                     dict(CODEX, runner=["/tmp/codex", "exec", "-m", "gpt-6.2-astra"]),
                     {"family": "gpt", "model": "g"}, None):
            p = self.ask(seat)
            self.assertEqual(p.returncode, 3, seat)
            self.assertTrue(p.stderr.startswith("judge-ask: "), p.stderr)
        self.assertEqual(self.calls(), [])

    def test_quota_error_is_one_call(self):
        self.out("RESOURCE_EXHAUSTED (code 429)", rc=1)
        p = self.ask(CODEX)
        self.assertEqual((p.returncode, len(self.calls())), (1, 1))
        self.assertIn("judge exit 1", p.stderr)

    def test_an_answer_without_answers_fails(self):
        self.out('{"ok": true}')
        p = self.ask(CODEX)
        self.assertEqual(p.returncode, 1)
        self.assertIn("no answers", p.stderr)


FALLBACK_CLI = """#!/usr/bin/env python3
# Stand-in for agy, claude, codex, cursor-agent, grok and seat-usage: logs the call, then
# prints out-<name>.txt after sleep-<name> seconds and exits rc-<name> (0 when absent).
import json, os, sys, time
d = os.environ["FAKE_CLI_DIR"]
name = os.path.basename(sys.argv[0])
calls_path = os.path.join(d, "calls.jsonl")
nth = 1
if os.path.exists(calls_path):
    nth += sum(1 for line in open(calls_path) if json.loads(line)["name"] == name)
def read(k, default):
    # out-<name>-<n>, sleep-<name>-<n>, rc-<name>-<n> script the n-th call; the plain file is the default.
    for suffix in ("-" + str(nth), ""):
        p = os.path.join(d, k + "-" + name + suffix)
        if os.path.exists(p):
            return open(p).read()
    return default
rec = {"name": name, "argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": sys.stdin.read()}
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps(rec) + "\\n")
time.sleep(float(read("sleep", "0")))
sys.stdout.write(read("out", ""))
sys.exit(int(read("rc", "0")))
"""

QUOTA_ERR = ('error: Individual quota reached. Resets in 2h40m49s.\nAGY_ERROR: {"short_error":'
             '"RESOURCE_EXHAUSTED (code 429): Individual quota reached.","status":"RESOURCE_EXHAUSTED",'
             '"error_code":429,"code_kind":"http","retryable":true}')
FABLE_ROW = {"role": "voter", "seat": "claude", "family": "fable", "vendor": "anthropic", "model": "fable",
             "effort": "high", "runner": ["claude", "-p", "--model", "fable"]}
GOOGLE_SKIPS = [{"family": "neon", "seat": "google", "vendor": "google", "model": "gemini-4-neon-high",
                 "reason": "shares builder vendor google", "code": "builder_vendor"},
                {"family": "grok", "seat": "grok", "vendor": "xai", "model": "grok-native",
                 "reason": "grok capped", "code": "capped"}]


def route(reviewers, skipped=(), mode="default"):
    return json.dumps([{"role": "review", "mode": mode, "reason": "r", "builder_vendor": "google",
                        "reviewers": list(reviewers), "skipped": list(skipped)}])


class QuotaFallback(unittest.TestCase):
    """Option A: on an agy quota error only, one call to one fallback seat with the same blind prompt."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.bin = os.path.join(self.d, "bin")
        os.mkdir(self.bin)
        for name in ("agy", "claude", "codex", "cursor-agent", "grok", "seat-usage"):
            self.cli(name)
        self.log = os.path.join(self.d, "log.jsonl")
        with open(self.log, "w") as f:
            for r in ROWS:
                f.write(json.dumps(r) + "\n")
        self.env = {"PATH": self.bin + ":/usr/bin:/bin", "FAKE_CLI_DIR": self.d, "HITL_SCORECARD_LOG": self.log,
                    "POTETO_RUBRIC": RUBRIC, "HOME": self.d}
        self.set("agy", out=QUOTA_ERR, rc=3)
        self.set("claude", out=GOOD)
        self.set("codex", out=GOOD)

    def cli(self, name):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(FALLBACK_CLI)
        os.chmod(path, 0o755)

    def set(self, name, out=None, rc=None, sleep=None, call=None):
        """call=n scripts only the n-th call of that CLI; without it the setting is the default."""
        for k, v in (("out", out), ("rc", rc), ("sleep", sleep)):
            if v is not None:
                with open(os.path.join(self.d, f"{k}-{name}" + (f"-{call}" if call else "")), "w") as f:
                    f.write(str(v))

    def calls(self, name=None):
        path = os.path.join(self.d, "calls.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            rows = [json.loads(line) for line in f]
        return [r for r in rows if name is None or r["name"] == name]

    def card(self):
        p = subprocess.run([sys.executable, TOOL, "card", "d1"], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_p1_quota_falls_back_to_the_routed_seat(self):
        self.set("seat-usage", out=route([FABLE_ROW], GOOGLE_SKIPS))
        out = self.card()
        row = out["row"]
        self.assertEqual(out["line"], "🥔 Poteto: B · Subtract Before You Add")
        self.assertEqual((row["poteto_lean"], row["poteto_model"]), ("B", "fable"))
        self.assertEqual(row["poteto_fallback_from"], "gemini-4-neon-low")
        self.assertEqual(row["poteto_fallback_pick"], "route")
        self.assertIn("RESOURCE_EXHAUSTED", row["poteto_primary_reason"])
        self.assertEqual((len(self.calls("agy")), len(self.calls("claude"))), (1, 1))
        (su,) = self.calls("seat-usage")
        self.assertEqual(su["argv"], ["--route", "review", "--builder-vendor", "google", "--json"])
        self.assertNotEqual(os.path.realpath(su["cwd"]), os.path.realpath(self.d))
        (c,) = self.calls("claude")
        self.assertEqual(c["argv"][:3], ["-p", "--model", "fable"])
        self.assertEqual(c["argv"][c["argv"].index("--tools") + 1], "")
        self.assertEqual(c["argv"][c["argv"].index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(c["argv"][c["argv"].index("--output-format") + 1], "text")
        self.assertEqual(os.listdir(c["cwd"]) if os.path.isdir(c["cwd"]) else [], [])
        self.assertIn("Hide dupes now", c["stdin"])
        self.assertNotIn("bot_lean", c["stdin"])

    def test_p2_stale_readings_only_use_the_fixed_fable_seat(self):
        stale = [{"family": "astra", "seat": "chatgpt", "vendor": "openai", "model": "gpt-6.3-astra",
                  "reason": "Codex reading 40m old", "code": "stale"},
                 {"family": "fable", "seat": "claude", "vendor": "anthropic", "model": "fable",
                  "reason": "claude read_state rate_limited", "code": "read_state:rate_limited"}]
        self.set("seat-usage", out=route([], GOOGLE_SKIPS + stale))
        row = self.card()["row"]
        self.assertEqual((row["poteto_lean"], row["poteto_model"]), ("B", "fable"))
        self.assertEqual(row["poteto_fallback_pick"], "fixed-stale")
        (c,) = self.calls("claude")
        self.assertEqual(c["argv"][:3], ["-p", "--model", "fable"])

    def test_p2b_fable_without_room_blocks_the_fixed_seat(self):
        skips = [{"family": "astra", "seat": "chatgpt", "vendor": "openai", "model": "gpt-6.3-astra",
                  "reason": "Codex reading 40m old", "code": "stale"},
                 {"family": "fable", "seat": "claude", "vendor": "anthropic", "model": "fable",
                  "reason": "near hard cap", "code": "near_cap"}]
        self.set("seat-usage", out=route([], skips))
        row = self.card()["row"]
        self.assertEqual(row["poteto_lean"], "unavailable")
        self.assertIn("poteto_fallback_reason", row)
        self.assertEqual(self.calls("claude"), [])

    def test_p2c_non_stale_fable_skip_blocks_the_fixed_seat(self):
        skips = [{"family": "astra", "seat": "chatgpt", "vendor": "openai", "model": "gpt-6.3-astra",
                  "reason": "Codex reading 40m old", "code": "stale"},
                 {"family": "fable", "seat": "claude", "vendor": "anthropic", "model": "fable",
                  "reason": "fable disabled", "code": "disabled"}]
        self.set("seat-usage", out=route([], skips))
        row = self.card()["row"]
        self.assertEqual(row["poteto_lean"], "unavailable")
        self.assertIn("poteto_fallback_reason", row)
        self.assertEqual(self.calls("claude"), [])

    def test_p2d_stale_cursor_fable_skip_alone_never_seats_the_fixed_seat(self):
        skips = [{"seat": "cursor", "vendor": "anthropic", "family": "fable", "model": "fable", "code": "stale"}]
        self.set("seat-usage", out=route([], skips))
        row = self.card()["row"]
        self.assertEqual(row["poteto_lean"], "unavailable")
        self.assertIn("poteto_fallback_reason", row)
        self.assertEqual(self.calls("claude"), [])

    def test_p2e_capped_cursor_fable_skip_never_blocks_the_fixed_seat(self):
        skips = [{"seat": "cursor", "vendor": "anthropic", "family": "fable", "model": "fable", "code": "capped"},
                 {"family": "astra", "seat": "chatgpt", "vendor": "openai", "model": "gpt-6.3-astra",
                  "reason": "Codex reading 40m old", "code": "stale"}]
        self.set("seat-usage", out=route([], skips))
        row = self.card()["row"]
        self.assertEqual((row["poteto_lean"], row["poteto_model"]), ("B", "fable"))
        self.assertEqual(row["poteto_fallback_pick"], "fixed-stale")
        (c,) = self.calls("claude")
        self.assertEqual(c["argv"][:3], ["-p", "--model", "fable"])

    def test_p2f_stale_unsupported_seat_skip_alone_never_seats_the_fixed_seat(self):
        skips = [{"seat": "chatgpt-work", "vendor": "openai", "family": "astra", "model": "gpt-6.3-astra",
                  "code": "stale"}]
        self.set("seat-usage", out=route([], skips))
        row = self.card()["row"]
        self.assertEqual(row["poteto_lean"], "unavailable")
        self.assertIn("poteto_fallback_reason", row)
        self.assertEqual(self.calls("claude"), [])

    def test_p2g_capped_unsupported_seat_skip_never_blocks_the_fixed_seat(self):
        skips = [{"seat": "chatgpt-work", "vendor": "openai", "family": "astra", "model": "gpt-6.3-astra",
                  "code": "capped"},
                 {"family": "astra", "seat": "chatgpt", "vendor": "openai", "model": "gpt-6.3-astra",
                  "reason": "Codex reading 40m old", "code": "stale"},
                 {"family": "fable", "seat": "claude", "vendor": "anthropic", "model": "fable",
                  "reason": "Claude reading 40m old", "code": "stale"}]
        self.set("seat-usage", out=route([], skips))
        row = self.card()["row"]
        self.assertEqual((row["poteto_lean"], row["poteto_model"]), ("B", "fable"))
        self.assertEqual(row["poteto_fallback_pick"], "fixed-stale")
        (c,) = self.calls("claude")
        self.assertEqual(c["argv"][:3], ["-p", "--model", "fable"])

    def test_p1b_plain_http_429_falls_back_with_a_quota_reason(self):
        self.set("agy", out="HTTP 429 Too Many Requests", rc=1)
        self.set("seat-usage", out=route([FABLE_ROW]))
        row = self.card()["row"]
        self.assertEqual((row["poteto_lean"], row["poteto_model"]), ("B", "fable"))
        self.assertIn("quota", row["poteto_primary_reason"])
        self.assertEqual((len(self.calls("agy")), len(self.calls("claude"))), (1, 1))

    def test_p3c_plain_http_429_fallback_failure_keeps_a_quota_reason(self):
        self.set("agy", out="HTTP 429 Too Many Requests", rc=1)
        self.set("seat-usage", out=route([FABLE_ROW]))
        self.set("claude", out="not json", rc=0)
        row = self.card()["row"]
        self.assertEqual(row["poteto_lean"], "unavailable")
        self.assertIn("quota", row["poteto_reason"])
        self.assertTrue(row.get("poteto_fallback_reason"), row)
        self.assertEqual((len(self.calls("agy")), len(self.calls("claude"))), (1, 1))

    def test_p3_fallback_failure_keeps_the_primary_reason(self):
        self.set("seat-usage", out=route([FABLE_ROW]))
        for out, rc in ((QUOTA_ERR, 1), ("not json", 0)):
            with self.subTest(out=out[:20]):
                self.set("claude", out=out, rc=rc)
                open(os.path.join(self.d, "calls.jsonl"), "w").close()
                res = self.card()
                row = res["row"]
                self.assertEqual(row["poteto_lean"], "unavailable")
                self.assertIn("RESOURCE_EXHAUSTED", row["poteto_reason"])
                self.assertTrue(row.get("poteto_fallback_reason"), row)
                self.assertTrue(res["line"].startswith("🥔 Poteto: unavailable"))
                self.assertEqual((len(self.calls("agy")), len(self.calls("claude"))), (1, 1))

    def test_p3b_transient_fallback_failure_is_not_retried(self):
        self.set("seat-usage", out=route([FABLE_ROW]))
        self.set("claude", out='error: {"status":"UNAVAILABLE","error_code":503}', rc=1)
        res = self.card()
        row = res["row"]
        self.assertEqual(row["poteto_lean"], "unavailable")
        self.assertIn("RESOURCE_EXHAUSTED", row["poteto_reason"])
        self.assertEqual(row["poteto_fallback_reason"], "fable: judge exit 1 UNAVAILABLE")
        self.assertTrue(res["line"].startswith("🥔 Poteto: unavailable"))
        self.assertEqual((len(self.calls("agy")), len(self.calls("claude"))), (1, 1))

    def test_p4_cursor_grok_or_opus_route_seat_is_never_called(self):
        hard = [{"family": "astra", "seat": "chatgpt", "vendor": "openai", "model": "gpt-6.3-astra",
                 "reason": "codex capped", "code": "capped"}]
        for seat in ({"seat": "cursor", "family": "fable", "vendor": "anthropic", "model": "fable",
                      "runner": ["cursor-agent", "--model", "fable"]},
                     {"seat": "cursor", "family": "grok", "vendor": "xai", "model": "grok",
                      "runner": ["cursor-agent", "--model", "grok"]},
                     {"seat": "grok", "family": "grok", "vendor": "xai", "model": "grok-native",
                      "runner": ["grok", "--model", "grok-native"]},
                     {"seat": "claude", "family": "opus", "vendor": "anthropic", "model": "claude-opus-5-5",
                      "runner": ["claude", "-p", "--model", "claude-opus-5-5"]}):
            with self.subTest(seat=seat["runner"]):
                open(os.path.join(self.d, "calls.jsonl"), "w").close()
                self.set("seat-usage", out=route([dict(seat, role="voter")], hard))
                row = self.card()["row"]
                self.assertEqual(row["poteto_lean"], "unavailable")
                self.assertIn("RESOURCE_EXHAUSTED", row["poteto_reason"])
                self.assertEqual([c["name"] for c in self.calls()], ["agy", "seat-usage"])

    def test_p5_timeout_never_falls_back(self):
        self.set("agy", out=GOOD, rc=0, sleep=3)
        self.env["POTETO_JUDGE_TIMEOUT"] = "1"
        self.set("seat-usage", out=route([FABLE_ROW]))
        row = self.card()["row"]
        self.assertEqual(row["poteto_reason"], "timeout")
        # The timeout retry is a second agy call; a timeout still never reaches seat-usage or a fallback seat.
        self.assertEqual([c["name"] for c in self.calls()], ["agy", "agy"])

    def test_p6_custom_judge_cmd_quota_never_falls_back(self):
        cmd, _ = stub(self.d, QUOTA_ERR.replace("\n", "\\n"), rc=3, count=os.path.join(self.d, "custom"))
        self.env["POTETO_JUDGE_CMD"] = cmd
        self.set("seat-usage", out=route([FABLE_ROW]))
        row = self.card()["row"]
        self.assertEqual(row["poteto_lean"], "unavailable")
        self.assertNotIn("poteto_fallback_reason", row)
        with open(os.path.join(self.d, "custom")) as f:
            self.assertEqual(len(f.read().split()), 1)
        self.assertEqual(self.calls(), [])

    def test_p7_no_agy_never_falls_back(self):
        os.remove(os.path.join(self.bin, "agy"))
        self.set("seat-usage", out=route([FABLE_ROW]))
        row = self.card()["row"]
        self.assertEqual((row["poteto_lean"], row["poteto_reason"]), ("unavailable", "agy not on PATH"))
        self.assertEqual(self.calls(), [])

    def test_p8_agy_answer_needs_no_route_and_no_fallback(self):
        self.set("agy", out=GOOD, rc=0)
        self.set("seat-usage", out=route([FABLE_ROW]))
        row = self.card()["row"]
        self.assertEqual((row["poteto_lean"], row["poteto_model"]), ("B", "gemini-4-neon-low"))
        self.assertNotIn("poteto_fallback_from", row)
        self.assertEqual([c["name"] for c in self.calls()], ["agy"])


    def test_p9_invalid_fallback_answer_never_keeps_fallback_automation_fields(self):
        # merge-gate r8: a fallback answer with a valid automate block but a bad lean or
        # principle must not leave the fallback's automation fields on a row still
        # attributed to gemini-4-neon-low.
        self.set("seat-usage", out=route([FABLE_ROW], GOOGLE_SKIPS))
        auto = '"automate": "rule", "rule_kind": "check", "rule": "lint it", "automate_why": "cheap"'
        for bad in ('{"lean": "Z", "principle": "Subtract Before You Add", "why": "x", ' + auto + '}',
                    '{"lean": "B", "principle": "Not In Rubric", "why": "x", ' + auto + '}'):
            with self.subTest(answer=bad[:12]):
                open(os.path.join(self.d, "calls.jsonl"), "w").close()
                self.set("claude", out=bad)
                out = self.card()
                row = out["row"]
                self.assertEqual(row["poteto_lean"], "unavailable")
                self.assertEqual((len(self.calls("agy")), len(self.calls("claude"))), (1, 1))
                if row["poteto_model"] == "gemini-4-neon-low":
                    self.assertNotEqual(row.get("auto_state"), "rule", row)
                    self.assertNotIn("auto_rule", row)
                    self.assertIsNone(out["candidate"], out)
                    self.assertNotIn("lint it", out["text"])
                else:
                    self.assertEqual(row["poteto_model"], "fable")
                    self.assertEqual(row.get("poteto_fallback_from"), "gemini-4-neon-low")
    def test_t4_timeout_then_quota_runs_the_one_fallback(self):
        """A timeout, then a quota error on the retry: the retry counts as attempt 2, then #207's one fallback."""
        self.env["POTETO_JUDGE_TIMEOUT"] = "1"
        self.set("agy", out=GOOD, rc=0, sleep=3, call=1)
        self.set("agy", out=QUOTA_ERR, rc=3, sleep=0, call=2)
        self.set("seat-usage", out=route([FABLE_ROW], GOOGLE_SKIPS))
        row = self.card()["row"]
        self.assertEqual((row["poteto_lean"], row["poteto_model"]), ("B", "fable"))
        self.assertEqual(row["poteto_attempts"], 2)
        self.assertEqual(row["poteto_fallback_from"], "gemini-4-neon-low")
        self.assertIn("RESOURCE_EXHAUSTED", row["poteto_primary_reason"])
        self.assertEqual((len(self.calls("agy")), len(self.calls("claude"))), (2, 1))

    def test_t3_quota_is_not_retried_by_the_timeout_path(self):
        self.set("seat-usage", out=route([FABLE_ROW], GOOGLE_SKIPS))
        row = self.card()["row"]
        self.assertNotIn("poteto_attempts", row)
        self.assertEqual((len(self.calls("agy")), len(self.calls("claude"))), (1, 1))

    def test_t5_transient_retry_adds_no_timeout_retry(self):
        self.set("agy", out="SERVICE_UNAVAILABLE (code 503)", rc=1)
        self.set("seat-usage", out=route([FABLE_ROW]))
        row = self.card()["row"]
        self.assertEqual(row["poteto_lean"], "unavailable")
        self.assertNotIn("poteto_attempts", row)
        self.assertEqual([c["name"] for c in self.calls()], ["agy", "agy"])


if __name__ == "__main__":
    unittest.main()
