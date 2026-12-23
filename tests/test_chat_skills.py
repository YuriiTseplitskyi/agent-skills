"""Runs chat-usage and chat-review on a small made-up chat in a temporary home folder."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "skills"
USAGE = ROOT / "chat-usage" / "scripts" / "chat_usage.py"
DIGEST = ROOT / "chat-review" / "scripts" / "review_digest.py"
RENDER = ROOT / "chat-review" / "scripts" / "render_review.py"
START = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=8)


def at(minutes):
    return (START + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def answer(minute, mid, text=None, tool=None, prev=None):
    content = [{"type": "text", "text": text}] if text else [tool]
    rec = {"type": "assistant", "timestamp": at(minute),
           "message": {"id": mid, "model": "claude-opus-5-5", "content": content,
                       "usage": {"input_tokens": 1000, "output_tokens": 2000}}}
    if prev:
        rec["requestSessionId"] = prev
    return rec


def user(minute, text):
    return {"type": "user", "timestamp": at(minute), "message": {"content": text}}


def write(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


class ChatSkills(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        proj = self.home / ".claude" / "projects" / "demo"
        title = {"type": "custom-title", "customTitle": "ABC-12 Garden planner"}
        write(proj / "old.jsonl", [title, user(0, "Plan the garden"), answer(1, "m1", "First plan.")])
        spawn = {"type": "tool_use", "id": "t1", "name": "Agent",
                 "input": {"description": "find plants", "prompt": "List plants for shade"}}
        done = {"type": "user", "timestamp": at(20), "toolUseResult": {"agentId": "a1"},
                "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}}
        write(proj / "new.jsonl", [title, user(10, "Use shade plants"), answer(11, "m2", tool=spawn, prev="old"), done,
                                   answer(21, "m3", "Done: 5 shade plants chosen.")])
        write(proj / "new" / "subagents" / "agent-a1.jsonl", [answer(15, "m4", "Five plants found.")])
        (proj / "new" / "subagents" / "agent-a1.meta.json").write_text(
            json.dumps({"description": "find plants", "agentType": "general-purpose"}), encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("CHAT_USAGE_", "CLAUDE_APP_DATA"))}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), LOCALAPPDATA=str(self.home / "none"),
                        APPDATA=str(self.home / "none"))

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, script, *args, ok=True, **env):
        p = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, encoding="utf-8",
                           env={**self.env, **env})
        if ok:
            self.assertEqual(p.returncode, 0, p.stderr)
        return p

    def usage(self, *args, **env):
        return json.loads(self.run_script(USAGE, *args, "--json", **env).stdout)["chats"]

    def test_chat_without_app_records_is_found_and_joined(self):
        for ref in ("ABC-12", "garden planner", "new"):
            chats = self.usage(ref)
            self.assertEqual(len(chats), 1, ref)
            self.assertEqual(set(chats[0]["parts"]), {"main chat", "subagent: find plants"})
            # 4 requests of (1000 * 4 + 2000 * 20) / 1e6 = 0.044 each, against the fallback of 225
            self.assertAlmostEqual(chats[0]["five_hour_pct"], 4 * 0.044 / 225 * 100, places=6)

    def test_task_id_does_not_match_a_longer_number(self):
        self.assertIn("Not found: ABC-1", self.run_script(USAGE, "ABC-1").stdout)

    def test_plan_size_from_environment(self):
        self.assertAlmostEqual(self.usage("ABC-12", CHAT_USAGE_5H_USD="22.5")[0]["five_hour_pct"], 4 * 0.044 / 22.5 * 100, places=6)

    def test_fallback_and_assumed_week_are_reported(self):
        out = self.run_script(USAGE, "ABC-12").stdout
        self.assertIn("WARNING", out)
        self.assertIn("assumed Monday", out)
        out = self.run_script(USAGE, "ABC-12", CHAT_USAGE_WEEK_RESET="2026-01-05T19:00:00+00:00").stdout
        self.assertIn("CHAT_USAGE_WEEK_RESET", out)

    def test_app_records_and_card(self):
        app = self.home / "app"
        write(app / "claude-code-sessions" / "a" / "o" / "local_1.json",
              [{"sessionId": "local_1", "cliSessionId": "new", "title": "Renamed in the app", "createdAt": 0}])
        t = (START + timedelta(minutes=30)).timestamp() * 1000
        (app / "plan-usage-history.json").write_text(json.dumps({"samples": [{"t": t, "u": {"fh": 50, "sd": 10}}]}), encoding="utf-8")
        chat = self.usage("renamed", CLAUDE_APP_DATA=str(app))[0]
        self.assertEqual(chat["sid"], "local_1")
        self.assertAlmostEqual(chat["five_hour_pct"], 50, places=3)
        self.assertAlmostEqual(chat["weekly_pct"], 10, places=3)

    def test_review_end_to_end(self):
        out = self.home / "review"
        self.run_script(DIGEST, "ABC-12", "--out", str(out))
        steps = json.loads((out / "steps.json").read_text(encoding="utf-8"))
        self.assertAlmostEqual(sum(s["five_hour_pct"] for s in steps["steps"]), steps["five_hour_pct"], places=9)
        self.assertEqual(steps["agents"][0]["name"], "find plants")
        self.assertIn("Use shade plants", (out / "digest.md").read_text(encoding="utf-8"))
        (out / "tree.json").write_text(json.dumps({
            "task": {"from": "user", "text": "Plan the garden"}, "summary": "Plants chosen",
            "blocks": [{"steps": [1, len(steps["steps"])], "kind": "decision", "by": "user", "title": "Shade <plants>",
                        "details": [{"kind": "subagents", "items": [{"name": "find plants", "told": "list", "returned": "5"}]}]}],
            "solutions": [], "open": []}), encoding="utf-8")
        p = self.run_script(RENDER, "--dir", str(out))
        self.assertIn("diff 0.00 %", p.stdout)
        page = (out / "report.html").read_text(encoding="utf-8")
        self.assertIn("Shade &lt;plants&gt;", page)

    def test_records_out_of_time_order(self):
        proj = self.home / ".claude" / "projects" / "demo"
        with open(proj / "new.jsonl", "a", encoding="utf-8") as fh:
            for r in (answer(-600, "m5", "Copied from earlier."), answer(22, "m6", "End.")):
                fh.write(json.dumps(r) + "\n")
        self.run_script(DIGEST, "ABC-12", "--out", str(self.home / "r"))
        steps = json.loads((self.home / "r" / "steps.json").read_text(encoding="utf-8"))
        # minutes 0-1, 10-11 (old file and new file), 11-20 and 20-22
        self.assertAlmostEqual(steps["main_active_h"], (1 + 1 + 9 + 2) / 60, places=2)

    def test_unknown_chat_stops_the_digest(self):
        p = self.run_script(DIGEST, "nothing like this", "--out", str(self.home / "x"), ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("matched 0 chats", p.stderr)


if __name__ == "__main__":
    unittest.main()
