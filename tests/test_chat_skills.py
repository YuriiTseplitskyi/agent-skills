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
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("CHAT_USAGE_", "CLAUDE_APP_DATA", "CODEX_HOME", "GEMINI_"))}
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

    # ---------- Codex
    def codex(self):
        reset5, resetw = (START + timedelta(hours=5)).timestamp(), (START + timedelta(days=7)).timestamp()

        def ev(minute, typ, **payload):
            return {"timestamp": at(minute), "type": typ, "payload": payload}

        def count(minute, total, last, five, week):
            use = {"input_tokens": last, "cached_input_tokens": 0, "output_tokens": 0, "total_tokens": last}
            return ev(minute, "event_msg", type="token_count", info={"total_token_usage": {"total_tokens": total}, "last_token_usage": use},
                      rate_limits={"limit_id": "codex", "primary": {"used_percent": five, "window_minutes": 300, "resets_at": reset5},
                                   "secondary": {"used_percent": week, "window_minutes": 10080, "resets_at": resetw}})

        def say(minute, role, text):
            return ev(minute, "response_item", type="message", role=role, content=[{"type": "input_text", "text": text}])

        def command(minute, cmd, code):
            return ev(minute, "event_msg", type="item_completed", item={"type": "CommandExecution", "id": f"c{minute}", "command": ["bash", "-lc", cmd],
                                                                        "exit_code": code, "aggregated_output": "out"})
        day = self.home / ".codex" / "sessions" / "2026" / "01" / "01"
        write(day / "rollout-a.jsonl", [
            ev(0, "session_meta", id="c-main", source="cli"), ev(0, "turn_context", model="gpt-x"),
            say(0, "user", "<environment_context>\n<cwd>/x</cwd>"), say(0, "user", "Fix the pump"), count(1, 100, 100, 0, 5),
            command(2, "pytest -q", 1), count(3, 400, 300, 4, 6), count(3, 400, 300, 4, 6), say(4, "assistant", "Pump fixed."),
            say(100, "user", "Now the valve"), count(101, 500, 100, 6, 6)])
        write(day / "rollout-b.jsonl", [
            ev(50, "session_meta", id="c-sub", parent_thread_id="c-main", source={"subagent": {"thread_spawn": {"agent_nickname": "Tester"}}}),
            ev(50, "turn_context", model="gpt-x"), say(50, "user", "Test the pump"), count(51, 100, 100, 5, 6)])
        write(self.home / ".codex" / "session_index.jsonl", [{"id": "c-main", "thread_name": "ABC-20 Pump"}])

    def test_codex_shares_follow_its_own_readings(self):
        self.codex()
        c = self.usage("ABC-20")[0]
        self.assertEqual((c["agent"], c["requests"], c["tokens"]), ("codex", 4, 600))  # the repeated count is one request
        self.assertAlmostEqual(c["five_hour_pct"], 6)  # 0 -> 4 -> 5 -> 6 %
        self.assertAlmostEqual(c["weekly_pct"], 1)  # 5 % was used before the first reading
        self.assertAlmostEqual(c["parts"]["subagent: Tester"]["five_hour_pct"], 1)
        self.assertEqual(self.usage("ABC-20", "--agent", "codex")[0]["sid"], "c-main")
        self.assertIn("Not found", self.run_script(USAGE, "ABC-20", "--agent", "claude").stdout)

    def test_codex_review(self):
        self.codex()
        out = self.home / "cr"
        self.run_script(DIGEST, "c-main", "--out", str(out))
        facts = json.loads((out / "steps.json").read_text(encoding="utf-8"))
        self.assertEqual((facts["agent"], facts["unit"], len(facts["steps"]), facts["main_errors"], facts["main_tests"]), ("codex", "limits", 2, 1, 1))
        self.assertAlmostEqual(facts["steps"][0]["five_hour_pct"], 5)  # the subagent ran in the first step
        text = (out / "digest.md").read_text(encoding="utf-8")
        self.assertIn("Now the valve", text)
        self.assertNotIn("environment_context", text)
        self.assertIn("SUBAGENT 'Tester'", text)

    def test_codex_without_limit_readings_gives_tokens(self):
        day = self.home / ".codex" / "sessions" / "d"
        write(day / "rollout-k.jsonl", [
            {"timestamp": at(0), "type": "session_meta", "payload": {"id": "key", "source": "cli"}},
            {"timestamp": at(1), "type": "event_msg", "payload": {"type": "token_count", "rate_limits": None, "info": {
                "total_token_usage": {"total_tokens": 7}, "last_token_usage": {"input_tokens": 5, "output_tokens": 2, "total_tokens": 7}}}}])
        c = self.usage("key")[0]
        self.assertEqual((c["tokens"], c["five_hour_pct"]), (7, None))

    # ---------- Gemini CLI
    def test_gemini_tokens_rewind_and_review(self):
        chats = self.home / ".gemini" / "tmp" / "hash" / "chats"
        tok = {"input": 10, "output": 5, "total": 15}
        write(chats / "session-1.jsonl", [
            {"sessionId": "g1", "projectHash": "hash", "startTime": at(0)},
            {"id": "1", "timestamp": at(0), "type": "user", "content": [{"text": "Draw a map"}]},
            {"id": "2", "timestamp": at(1), "type": "gemini", "content": "Wrong map", "tokens": tok, "model": "gem"},
            {"$rewindTo": "2"},
            {"id": "3", "timestamp": at(2), "type": "gemini", "content": "Right map", "tokens": tok, "model": "gem",
             "toolCalls": [{"id": "t", "name": "run_shell_command", "args": {"command": "python eval_map.py"}, "status": "error", "timestamp": at(2)}]},
            {"$set": {"summary": "ABC-30 Map"}}])
        write(chats / "g1" / "g2.jsonl", [
            {"sessionId": "g2", "projectHash": "hash", "kind": "subagent", "subagentMetadata": {"agentName": "scout", "parentSessionId": "g1"}},
            {"id": "9", "timestamp": at(3), "type": "gemini", "content": "Found", "tokens": tok, "model": "gem"}])
        c = self.usage("ABC-30")[0]
        self.assertEqual((c["tokens"], c["five_hour_pct"]), (45, None))
        self.assertEqual(c["parts"]["subagent: scout"]["tokens"], 15)
        out = self.home / "gr"
        self.run_script(DIGEST, "ABC-30", "--out", str(out))
        text = (out / "digest.md").read_text(encoding="utf-8")
        self.assertIn("EXPERIMENT[local]", text)
        self.assertNotIn("Wrong map", text)
        (out / "tree.json").write_text(json.dumps({"blocks": [{"steps": [1, 1], "kind": "result", "by": "chat", "title": "Map"}]}), encoding="utf-8")
        self.assertIn("blocks sum 45 vs chat 45 tokens", self.run_script(RENDER, "--dir", str(out)).stdout)
        self.assertIn("45 tokens", (out / "report.md").read_text(encoding="utf-8"))

    # ---------- a transcript of any other agent
    def transcript(self, name, text, *args):
        f = self.home / name
        f.write_text(text, encoding="utf-8")
        out = self.home / (name + ".out")
        self.run_script(DIGEST, "--transcript", str(f), "--out", str(out), *args)
        return out, json.loads((out / "steps.json").read_text(encoding="utf-8"))["steps"]

    def test_transcript_turn_marks(self):
        for user, agent in (("## User", "## Agent"), ("**You:**", "**Agent:**"), ("User: do it", "Agent: done"), ("### 👤 User (10:02)", "### Grok"), ("_**User**_", "_**Agent**_")):
            text = f"# Chat\n\n{user}\n\nfirst\n\n{agent}\n\n```\nUser: in code\n```\nThe user wants more. Your turn.\n\n{user}\n\nsecond\n"
            self.assertEqual(len(self.transcript("chat.md", text)[1]), 2, user)

    def test_transcript_report_has_no_cost_or_time(self):
        out, steps = self.transcript("chat.md", "## User\nA\n## Agent\nB\n## User\nC\n", "--title", "My chat")
        (out / "tree.json").write_text(json.dumps({"task": {"from": "user", "text": "A"}, "blocks": [
            {"steps": [1, 1], "kind": "decision", "by": "chat", "title": "B"}, {"steps": [2, 2], "kind": "question", "by": "user", "title": "C"}]}), encoding="utf-8")
        self.assertIn("no cost", self.run_script(RENDER, "--dir", str(out)).stdout)
        page = (out / "report.html").read_text(encoding="utf-8")
        self.assertIn("<h1>My chat</h1>", page)
        self.assertNotIn("0.0 %", page)
        self.assertIn(">S2<", page)

    def test_transcript_json_and_unmarked_text(self):
        turns = [{"role": "user", "parts": [{"text": "A"}]}, {"role": "model", "parts": [{"text": "B"}]}, {"role": "user", "parts": [{"text": "C"}]}]
        self.assertEqual(len(self.transcript("chat.json", json.dumps(turns))[1]), 2)
        self.assertEqual(len(self.transcript("plain.txt", "\n\n".join(["word " * 500] * 6))[1]), 3)

    def test_transcript_bad_input(self):
        for name, text in (("empty.md", "  \n"), ("odd.json", '{"a": 1}')):
            f = self.home / name
            f.write_text(text, encoding="utf-8")
            p = self.run_script(DIGEST, "--transcript", str(f), "--out", str(self.home / "o"), ok=False)
            self.assertEqual(p.returncode, 1)
            self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(self.run_script(DIGEST, "--out", str(self.home / "o"), ok=False).returncode, 2)

    def test_unknown_chat_stops_the_digest(self):
        p = self.run_script(DIGEST, "nothing like this", "--out", str(self.home / "x"), ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("matched 0 chats", p.stderr)


if __name__ == "__main__":
    unittest.main()
