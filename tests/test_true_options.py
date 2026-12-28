#!/usr/bin/env python3
"""true-options: one TRUE cell per card option from guild true-check (phase 1: T, R, U, never-gated)."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin" / "true-options"

COUNTING_JUDGE = """#!/bin/sh
n=$(cat "$JUDGE_DIR/calls" 2>/dev/null || echo 0)
echo $((n + 1)) > "$JUDGE_DIR/calls"
echo '{"id": "j", "family": "gpt", "answers": {"E": {"choice": "pass", "confidence": 0.9, "cites": "docs/a.md"}, "P": {"choice": "pass", "confidence": 0.9}}}'
"""

RECORDING_CHECK = """#!/bin/sh
# Stand-in true-check: records each subject it is sent, answers a held result.
cat "$2" >> "$JUDGE_DIR/subjects.jsonl"
echo >> "$JUDGE_DIR/subjects.jsonl"
echo '{"status": "hold", "allowed": false, "allow_reason": "TRUE(+P) holds", "letters": {"T": {"verdict": "pass", "evidence": "1 item (limit 1)"}, "R": {"verdict": "pass", "evidence": "undo: x"}, "U": {"verdict": "pass", "evidence": "fixed"}, "E": {"verdict": "unknown", "evidence": "e"}, "P": {"verdict": "unknown", "evidence": "p"}}}'
exit 11
"""


def handoff(count, undo="delete the handoff files"):
    return {"action": "route-internal", "evidence": ["docs/a.md"], "builder": {"run_id": "r1"},
            "object": {"kind": "handoff-files", "count": count, "lines": 0, "name": "audit", "undo": undo}}


NONE = {"action": "none"}


class TrueOptions(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        judge = self.tmp / "judge-ask"
        judge.write_text(COUNTING_JUDGE)
        judge.chmod(0o755)
        seats = self.tmp / "seats.json"
        seats.write_text(json.dumps([{"family": "gpt", "model": "g"}, {"family": "gemini", "model": "x"}]))
        routes = self.tmp / "routes.jsonl"
        routes.write_text(json.dumps({"run_id": "r1", "family": "claude", "model": "m", "cli": "t3"}) + "\n")
        self.log = self.tmp / "log.jsonl"
        self.env = {**os.environ, "HITL_SCORECARD_LOG": str(self.log), "JUDGE_DIR": str(self.tmp),
                    "TRUE_CHECK_JUDGE": str(judge), "TRUE_CHECK_SEATS": str(seats),
                    "TRUE_CHECK_ROUTE_LOG": str(routes), "PATH": f"{self.tmp}:{os.environ['PATH']}"}
        for k in ("SCORECARD_FILE", "TRUE_OPTIONS_CHECK", "TRUE_CHECK_DEFAULT_FAMILY"):
            self.env.pop(k, None)

    def rows(self, *rows):
        self.log.write_text("".join(json.dumps({"bot": "Test Bot", "decision_id": "d1", **r}) + "\n" for r in rows))

    def run_opts(self, did="d1"):
        cp = subprocess.run(["python3", str(BIN), did], text=True, capture_output=True, env=self.env)
        out = json.loads(cp.stdout) if cp.returncode == 0 else None
        return cp.returncode, out, cp.stderr

    def calls(self):
        p = self.tmp / "calls"
        return int(p.read_text()) if p.exists() else 0

    def test_phase1_line_marks_rule_fail_and_unjudged_e_p(self):
        self.rows({"stage": "pending", "options": {"A": "Audit all", "B": "Audit one", "C": "Skip"},
                   "true": {"A": handoff(48), "B": handoff(1), "C": NONE}})
        rc, out, err = self.run_opts()
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["line"], "🤖 TRUE · A T✗ R✓ U✓ E– P– · B T✓ R✓ U✓ E? P? · C no action\n"
                                      "↳ A T: object.count 48, limit 1")
        self.assertEqual(self.calls(), 0, "phase 1 never calls the E/P judge")
        self.assertEqual(out["options"]["A"]["letters"]["T"], "fail")
        self.assertEqual(out["options"]["B"]["allowed"], False)
        self.assertEqual(out["options"]["C"], {"action": "none", "no_action": True})

    def test_never_gated_option_is_locked(self):
        self.rows({"stage": "pending", "options": {"A": "Delete the watch", "B": "Keep it"},
                   "true": {"A": {"action": "delete", "evidence": ["docs/a.md"],
                                  "object": {"kind": "routine", "count": 1, "undo": "recreate it"}},
                            "B": NONE}})
        rc, out, err = self.run_opts()
        self.assertEqual((rc, out["line"]), (0, "🤖 TRUE · A 🔒 delete: always Ryan · B no action"), err)

    def test_d3_no_action_options_are_never_sent_to_true_check(self):
        rec = self.tmp / "true-check"
        rec.write_text(RECORDING_CHECK)
        rec.chmod(0o755)
        self.env["TRUE_OPTIONS_CHECK"] = str(rec)
        self.rows({"stage": "pending", "options": {"A": "Do it", "B": "Wait", "C": "Hold"},
                   "true": {"A": handoff(1), "B": NONE, "C": NONE}})
        rc, out, err = self.run_opts()
        self.assertEqual(rc, 0, err)
        sent = [json.loads(l) for l in (self.tmp / "subjects.jsonl").read_text().splitlines() if l.strip()]
        self.assertEqual([s["action"] for s in sent], ["route-internal"])
        self.assertEqual(sent[0]["goal"], "Do it", "goal defaults to the option label")
        self.assertTrue(out["line"].endswith("· B no action · C no action"))

    def test_unknown_action_and_missing_block_say_so(self):
        self.rows({"stage": "pending", "options": {"A": "Start the daemon", "B": "Wait"},
                   "true": {"A": {"action": "start-service", "object": {"count": 1}}}})
        rc, out, err = self.run_opts()
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["line"], "🤖 TRUE · A ? no action type · B ? no action type\n"
                                      "↳ A unknown action 'start-service'")

    def test_no_true_block_at_all_marks_every_option(self):
        self.rows({"stage": "pending", "options": {"A": "x", "B": "y"}})
        rc, out, err = self.run_opts()
        self.assertEqual((rc, out["line"]), (0, "🤖 TRUE · A ? no action type · B ? no action type"), err)

    def test_d5_code_option_without_a_patch(self):
        self.rows({"stage": "pending", "options": {"A": "Fix round, then merge", "B": "Skip"},
                   "true": {"A": {"action": "merge", "repo": "rymiwe/guild", "evidence": ["docs/a.md"]},
                            "B": NONE}})
        rc, out, err = self.run_opts()
        self.assertEqual((rc, out["line"]), (0, "🤖 TRUE · A ? no patch yet · B no action"), err)

    def test_latest_true_block_wins(self):
        self.rows({"stage": "pending", "options": {"A": "x"}, "true": {"A": handoff(48)}},
                  {"stage": "correction", "true": {"A": handoff(1)}})
        rc, out, err = self.run_opts()
        self.assertTrue(out["line"].startswith("🤖 TRUE · A T✓ R✓ U✓ E? P?"), out["line"])

    def test_true_check_failure_exits_nonzero_with_a_reason(self):
        bad = self.tmp / "broken-check"
        bad.write_text("#!/bin/sh\necho boom >&2\nexit 2\n")
        bad.chmod(0o755)
        self.env["TRUE_OPTIONS_CHECK"] = str(bad)
        self.rows({"stage": "pending", "options": {"A": "x"}, "true": {"A": handoff(1)}})
        rc, out, err = self.run_opts()
        self.assertEqual(rc, 1)
        self.assertIn("true-check exit 2", err)

    def signal_of(self, opts, blocks):
        self.rows({"stage": "pending", "options": opts, "true": blocks})
        rc, out, err = self.run_opts()
        self.assertEqual(rc, 0, err)
        return out

    def test_t1_pr29_shape_carries_no_signal(self):
        merge = {"action": "merge", "repo": "rymiwe/guild", "evidence": ["docs/a.md"]}
        out = self.signal_of({"A": "Fix, then merge", "B": "Merge as is", "C": "Skip"},
                             {"A": merge, "B": merge, "C": NONE})
        self.assertEqual(out["line"], "🤖 TRUE · A ? no patch yet · B ? no patch yet · C no action")
        self.assertIs(out["signal"], False)

    def test_t2_unknown_action_names_carry_no_signal(self):
        out = self.signal_of({"A": "Build it", "B": "Wait"}, {"A": {"action": "build", "object": {"count": 1}}})
        self.assertEqual(out["line"], "🤖 TRUE · A ? no action type · B ? no action type\n"
                                      "↳ A unknown action 'build'")
        self.assertIs(out["signal"], False)

    def test_t3_never_gated_lock_is_signal(self):
        out = self.signal_of({"A": "Delete the watch", "B": "Keep it"},
                             {"A": {"action": "delete", "evidence": ["docs/a.md"],
                                    "object": {"kind": "routine", "count": 1, "undo": "recreate it"}},
                              "B": NONE})
        self.assertTrue(out["line"].startswith("🤖 TRUE · A 🔒 delete:"), out["line"])
        self.assertIs(out["signal"], True)

    def test_t4_letter_cells_are_signal(self):
        out = self.signal_of({"A": "Audit one", "B": "Skip"}, {"A": handoff(1), "B": NONE})
        self.assertTrue(out["line"].startswith("🤖 TRUE · A T✓ R✓ U✓"), out["line"])
        self.assertIs(out["signal"], True)

    def test_t5_one_letter_cell_beside_no_patch_is_signal(self):
        merge = {"action": "merge", "repo": "rymiwe/guild", "evidence": ["docs/a.md"]}
        out = self.signal_of({"A": "Audit one", "B": "Merge"}, {"A": handoff(1), "B": merge})
        self.assertIn("· B ? no patch yet", out["line"])
        self.assertIs(out["signal"], True)

    def test_unknown_decision_exits_1(self):
        self.rows({"stage": "pending", "options": {"A": "x"}})
        rc, _, err = self.run_opts("nope")
        self.assertEqual(rc, 1)
        self.assertIn("no logged options for nope", err)


if __name__ == "__main__":
    unittest.main()
