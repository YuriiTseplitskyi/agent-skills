"""One interface to the chats of different agents. Read-only.

  load(ref, days, agent)  ->  Loaded: one chat, its requests with their cost, its records and its subagents
  find(ref, days, agent)  ->  [Loaded, ...]

Readers: Claude Code (usage_core.Data), Codex and Gemini CLI (this file). Codex and Gemini records are turned into
the record shape of Claude Code, so chat-review needs one scanner only. Agents without readable files on disk
(Antigravity, Cursor / Grok Build, others) go through an exported or written transcript: see chat-review.

Where the files are (the folder can be moved with the named variable):
- Codex: $CODEX_HOME (default ~/.codex): sessions/**/rollout-*.jsonl, archived_sessions/*.jsonl, session_index.jsonl
  (titles). After each request Codex writes token_count with its own used % of the 5-hour and weekly limits.
- Gemini CLI: $GEMINI_CLI_HOME/.gemini (default ~/.gemini): tmp/<project>/chats/session-*.jsonl or .json, subagents in
  chats/<parent id>/<id>.jsonl. Tokens per message; no limit %.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

NAMES = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI", "text": "transcript"}
CODEX_CONTEXT = ("# AGENTS.md instructions", "<environment_context", "<user_instructions", "<permissions", "<turn_aborted",
                 "<codex_internal", "<skill", "<subagent_notification")


@dataclass
class Cost:
    ts: datetime
    model: str
    agent: str  # "" = the chat itself, else subagent id
    tokens: int
    five: float | None = None  # share of the 5-hour limit, 0..1
    week: float | None = None
    win5: datetime | None = None  # start of the 5-hour window
    winw: datetime | None = None
    weight: float = 1.0  # only used to split one rise of a limit reading between its requests


@dataclass
class Loaded:
    agent: str
    sid: str
    title: str
    files: list = field(default_factory=list)
    main: list = field(default_factory=list)  # record lists of the chat, oldest file first
    subs: dict = field(default_factory=dict)  # id -> (meta, records)
    costs: list = field(default_factory=list)
    parent: str = ""
    notes: list = field(default_factory=list)

    @property
    def unit(self) -> str:
        """limits: % of the limits are known; tokens: only token counts; none: nothing."""
        if any(c.five is not None or c.week is not None for c in self.costs):
            return "limits"
        return "tokens" if self.costs else "none"


def ts(v) -> datetime | None:
    if not v:
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc)
    t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def read_jsonl(path) -> list:
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(o, dict):
                out.append(o)
    return out


def matches(ref: str, sid: str, title: str) -> bool:
    ref = ref.strip()
    if ref == sid:
        return True
    if re.fullmatch(r"[A-Za-z]{2,6}-\d+", ref):
        return bool(re.match(re.escape(ref) + r"\b", title, re.I))
    return bool(ref) and ref.lower() in title.lower()


# ---------- records in the shape of Claude Code
def rec_user(t, text):
    return {"type": "user", "timestamp": t, "message": {"content": text}}


def rec_peer(t, who, text):
    """A message from another chat."""
    return {"type": "user", "timestamp": t, "origin": {"kind": "peer", "name": who, "body": text}, "message": {"content": [{"type": "text", "text": text}]}}


def rec_says(t, text):
    return {"type": "assistant", "timestamp": t, "message": {"content": [{"type": "text", "text": text}]}}


def rec_tool(t, t_end, tid, name, inp, output="", error=False, extra=None):
    return [{"type": "assistant", "timestamp": t, "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}},
            {"type": "user", "timestamp": t_end or t, "toolUseResult": {"stdout": output, **(extra or {})},
             "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": output, "is_error": error}]}}]


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        return content.get("text") or ""
    return "\n".join(x for x in (text_of(c) for c in content or []) if x)


def first_words(records) -> str:
    for r in records:
        c = (r.get("message") or {}).get("content")
        if r.get("type") == "user" and isinstance(c, str):
            return " ".join(c.split())[:80]
    return ""


# ---------- Codex
def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def codex_files(days) -> list[Path]:
    h = codex_home()
    since = datetime.now(timezone.utc) - timedelta(days=days)
    fs = [*(h / "sessions").glob("**/*.jsonl"), *(h / "archived_sessions").glob("*.jsonl")]
    return sorted(f for f in fs if ts(f.stat().st_mtime) >= since)


class CodexFile:
    def __init__(self, path: Path):
        self.path = path
        self.raw = read_jsonl(path)
        meta = next((o.get("payload") or {} for o in self.raw if o.get("type") == "session_meta"), {})
        self.sid = meta.get("id") or path.stem[-36:]
        src = meta.get("source")
        sub = src.get("subagent") if isinstance(src, dict) else None
        spawn = next((v for v in sub.values() if isinstance(v, dict)), {}) if isinstance(sub, dict) else {}
        self.parent = meta.get("parent_thread_id") or spawn.get("parent_thread_id") or ""
        self.label = ""
        if sub:
            word = sub if isinstance(sub, str) else next((v for v in sub.values() if isinstance(v, str)), "")
            self.label = spawn.get("agent_nickname") or spawn.get("agent_role") or word or "subagent"
        first = meta.get("subagent_history_start_ordinal")
        if isinstance(first, int):  # earlier records are the parent's history
            self.raw = [o for o in self.raw if not isinstance(o.get("ordinal"), int) or o["ordinal"] >= first]
        self.costs, self.readings = [], []
        self._costs()

    def _costs(self):
        model, seen = "", None
        for o in self.raw:
            p = o.get("payload") or {}
            if o.get("type") == "turn_context":
                model = p.get("model") or model
            if p.get("type") != "token_count":
                continue
            t, info, rl = ts(o.get("timestamp")), p.get("info") or {}, p.get("rate_limits") or {}
            total, last = info.get("total_token_usage"), info.get("last_token_usage")
            if last and total != seen:  # the same count can be written twice
                inp, cached, out = (last.get(x) or 0 for x in ("input_tokens", "cached_input_tokens", "output_tokens"))
                self.costs.append(Cost(t, model or "?", "", last.get("total_tokens") or inp + out,
                                       weight=max(inp - cached, 0) + 0.1 * cached + 6 * out + 1))
            seen = total
            for w in ("primary", "secondary"):
                x = rl.get(w) or {}
                if x.get("window_minutes") and x.get("resets_at") and x.get("used_percent") is not None:
                    self.readings.append((t, int(x["window_minutes"]), ts(x["resets_at"]), float(x["used_percent"]), rl.get("limit_id")))

    def records(self) -> list:
        items = any((o.get("payload") or {}).get("type") == "item_completed"
                    and (o["payload"].get("item") or {}).get("type") == "CommandExecution" for o in self.raw)
        results = {}
        for o in self.raw:
            p = o.get("payload") or {}
            if p.get("type") in ("function_call_output", "custom_tool_call_output"):
                results[p.get("call_id")] = (o.get("timestamp"), text_of(p.get("output")))
        out = []
        for o in self.raw:
            t, p = o.get("timestamp"), o.get("payload") or {}
            k = p.get("type")
            if o.get("type") == "response_item" and k == "message":
                out += self._message(t, p)
            elif k == "item_completed":
                out += self._item(t, p, len(out))
            elif k in ("function_call", "custom_tool_call") and not items:
                out += self._call(t, p, results)
            elif o.get("type") == "compacted":
                out.append({"type": "system", "subtype": "compact_boundary", "timestamp": t})
        return out

    @staticmethod
    def _message(t, p) -> list:
        if p.get("role") == "assistant":
            return [rec_says(t, text_of(p.get("content")))]
        if p.get("role") != "user":
            return []
        parts = [text_of(c) for c in p.get("content") or []]
        txt = "\n".join(x for x in parts if x and not x.lstrip().startswith(CODEX_CONTEXT))
        return [rec_user(t, txt)] if txt.strip() else []

    @staticmethod
    def _item(t, p, n) -> list:
        i = p.get("item") or {}
        a, b = ts(p.get("started_at_ms")), ts(p.get("completed_at_ms"))
        a, b, tid = a.isoformat() if a else t, b.isoformat() if b else t, i.get("id") or str(n)
        if i.get("type") == "CommandExecution":
            cmd = i.get("command")
            cmd = " ".join(map(str, cmd)) if isinstance(cmd, list) else str(cmd or "")
            return rec_tool(a, b, tid, "Bash", {"command": cmd}, i.get("aggregated_output") or "", bool(i.get("exit_code")))
        if i.get("type") == "FunctionCallOutput":  # a task or message another chat sent to this one
            txt = text_of(i.get("output"))
            who = re.search(r"<source_thread_id>(.*?)</source_thread_id>", txt)
            txt = re.sub(r"<source_thread_id>.*?</source_thread_id>|</?codex_delegation>|</?input>", "", txt).strip()
            return [rec_peer(t, f"chat {who.group(1)}" if who else "another chat", txt)] if txt else []
        if i.get("type") in ("FileChange", "McpToolCall", "Extension"):
            name = {"FileChange": "Edit", "Extension": i.get("kind") or "tool"}.get(i["type"]) or f"{i.get('server')}.{i.get('tool')}"
            return rec_tool(a, b, tid, name, {}, "", i.get("status") == "failed")
        return []

    @staticmethod
    def _call(t, p, results) -> list:
        raw = p.get("arguments") or p.get("input") or ""
        try:
            inp = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            inp = {"command": str(raw)}
        cmd = (inp.get("cmd") or inp.get("command")) if isinstance(inp, dict) else None
        end, res = results.get(p.get("call_id"), (t, ""))
        bad = re.search(r"exit(?:ed with)? code:? ([1-9]\d*)", res[:400], re.I) is not None
        if cmd:
            cmd = " ".join(map(str, cmd)) if isinstance(cmd, list) else str(cmd)
            return rec_tool(t, end, p.get("call_id"), "Bash", {"command": cmd}, res, bad)
        return rec_tool(t, end, p.get("call_id"), p.get("name") or "tool", {}, "", bad)


def codex_limits(files: list[CodexFile]) -> list[str]:
    """Give each request its share of the limits from Codex's own readings: every rise of the used % is split over the
    requests made since the rise before it. Returns the notes for the report."""
    reads = [r for f in files for r in f.readings]
    if not reads:
        return ["Codex wrote no limit readings (API key use, for example): tokens only."]
    main = Counter(r[4] for r in reads).most_common(1)[0][0]
    costs = sorted((c for f in files for c in f.costs), key=lambda c: c.ts)
    before = []
    for kind, win, lo, hi in (("five", "win5", 240, 360), ("week", "winw", 9000, 11000)):
        wins = []  # [reset, minutes, readings]
        for t, mins, reset, pct, lim in sorted((r for r in reads if r[4] == main and lo <= r[1] <= hi), key=lambda r: (r[2], r[0])):
            if wins and abs(reset - wins[-1][0]) < timedelta(minutes=30):
                wins[-1][2].append((t, pct))
            else:
                wins.append([reset, mins, [(t, pct)]])
        for reset, mins, rs in wins:
            rs.sort()
            start = reset - timedelta(minutes=mins)
            top = rs[0][1] if rs[0][1] > 1 else 0.0  # already used when the first local reading came
            if top:
                before.append(top)
            mine = [c for c in costs if start <= c.ts <= rs[-1][0] and getattr(c, kind) is None]
            for c in mine:
                setattr(c, kind, 0.0)
                setattr(c, win, start)
            i, group = 0, []
            for t, pct in rs:
                while i < len(mine) and mine[i].ts <= t:
                    group.append(mine[i])
                    i += 1
                if pct > top and group:
                    total = sum(c.weight for c in group)
                    for c in group:
                        setattr(c, kind, getattr(c, kind) + (pct - top) / 100 * c.weight / total)
                    group = []
                top = max(top, pct)
    notes = ["Shares come from Codex's own limit readings (steps of 1 %), so each can be off by about 1 point."]
    if before:
        notes.append(f"{len(before)} limit window(s) on this computer were partly used before the first local reading (up to {max(before):.0f} %): "
                     "that part belongs to no chat here.")
    return notes


def codex_find(ref, days) -> list[Loaded]:
    files = [CodexFile(f) for f in codex_files(days)]
    index = codex_home() / "session_index.jsonl"
    titles = {o.get("id"): o.get("thread_name") or "" for o in read_jsonl(index)} if index.is_file() else {}
    by_id, kids = defaultdict(list), defaultdict(list)
    for f in files:
        by_id[f.sid].append(f)
    for s, fs in by_id.items():
        if fs[0].parent:
            kids[fs[0].parent].append(s)

    def title(s):
        return titles.get(s) or first_words(by_id[s][0].records()) or "(untitled)"

    # a reviewer or worker chat is a part of its parent when the parent is here
    hit = [ref] if ref in by_id else [s for s, fs in by_id.items() if fs[0].parent not in by_id and matches(ref, s, title(s))]
    if not hit:
        return []
    notes, out = codex_limits(files), []
    for s in hit:
        fs = by_id[s]
        L = Loaded("codex", s, title(s), [f.path for f in fs], [f.records() for f in fs], parent=fs[0].parent, notes=notes)
        L.costs = [c for f in fs for c in f.costs]
        todo, n = list(kids[s]), Counter()
        while todo:
            k = todo.pop(0)
            todo += kids[k]
            fs = by_id[k]
            label = fs[0].label or "subagent"
            n[label] += 1
            models = Counter(c.model for f in fs for c in f.costs)
            L.subs[k] = ({"description": f"{label} {n[label]}" if n[label] > 1 else label, "agentType": label,
                          "model": models.most_common(1)[0][0] if models else None}, [r for f in fs for r in f.records()])
            for f in fs:
                for c in f.costs:
                    c.agent = k
                    L.costs.append(c)
        L.costs.sort(key=lambda c: c.ts)
        out.append(L)
    return out


# ---------- Gemini CLI
def gemini_home() -> Path:
    return Path(os.environ.get("GEMINI_CLI_HOME") or Path.home()) / ".gemini"


class GeminiFile:
    def __init__(self, path: Path):
        self.path, self.meta, msgs, spent = path, {}, {}, {}
        for o in self._lines(path):
            if "$set" in o:
                s = dict(o["$set"] or {})
                if isinstance(s.get("messages"), list):
                    msgs = {m["id"]: m for m in s.pop("messages") if isinstance(m, dict) and m.get("id")}
                self.meta.update(s)
            elif "$rewindTo" in o:
                ids = list(msgs)
                msgs = {i: msgs[i] for i in ids[:ids.index(o["$rewindTo"]) if o["$rewindTo"] in ids else 0]}
            elif "$patch" in o:
                self._patch(msgs, o["$patch"] or {})
            elif isinstance(o.get("id"), str) and "type" in o:
                msgs[o["id"]] = {**msgs.get(o["id"], {}), **o}
                if o.get("tokens"):
                    spent[o["id"]] = o  # stays spent when the message is rewound later
            elif o.get("sessionId"):
                self.meta.update(o)
        self.msgs = list(msgs.values())
        sm = self.meta.get("subagentMetadata") or {}
        self.sid = self.meta.get("sessionId") or path.stem
        self.parent = sm.get("parentSessionId") or (path.parent.name if path.parent.name != "chats" else "")
        self.label = sm.get("agentName") or "subagent"
        self.costs = []
        for m in spent.values():
            k = m["tokens"]
            n = k.get("total") or sum(k.get(x) or 0 for x in ("input", "output", "thoughts", "tool"))
            if m.get("timestamp"):
                self.costs.append(Cost(ts(m["timestamp"]), m.get("model") or "?", "", n))

    @staticmethod
    def _lines(path) -> list:
        if path.suffix == ".jsonl":
            return read_jsonl(path)
        try:
            d = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            return []
        return [{k: v for k, v in d.items() if k != "messages"}, *(d.get("messages") or [])] if isinstance(d, dict) else []

    @staticmethod
    def _patch(msgs, p):
        for u in [p, *(p.get("updates") or [])]:
            m = msgs.get(u.get("id"))
            if m is None:
                continue
            if "content" in u:
                m["content"] = u["content"]
            for tc in u.get("toolCalls") or []:
                for old in m.get("toolCalls") or []:
                    if old.get("id") == tc.get("id"):
                        old.update(tc)
        for i in p.get("removeIds") or []:
            msgs.pop(i, None)

    def records(self) -> list:
        out = []
        for m in self.msgs:
            t, txt = m.get("timestamp"), text_of(m.get("displayContent") or m.get("content"))
            if m.get("type") not in ("user", "gemini"):
                continue
            if txt.strip():
                out.append((rec_user if m["type"] == "user" else rec_says)(t, txt))
            for tc in m.get("toolCalls") or []:
                a, bad = tc.get("args") or {}, tc.get("status") in ("error", "cancelled")
                tt, tid, name = tc.get("timestamp") or t, tc.get("id") or str(len(out)), tc.get("name") or "tool"
                if tc.get("agentId"):
                    told = {"description": name, "prompt": json.dumps(a, ensure_ascii=False)}
                    out += rec_tool(tt, tt, tid, "Agent", told, "", bad, {"agentId": tc["agentId"]})
                elif a.get("command"):
                    res = tc.get("resultDisplay") if isinstance(tc.get("resultDisplay"), str) else ""
                    out += rec_tool(tt, tt, tid, "Bash", {"command": str(a["command"]), "description": a.get("description")}, res, bad)
                else:
                    out += rec_tool(tt, tt, tid, name, {}, "", bad)
        return out


def gemini_find(ref, days) -> list[Loaded]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    paths = [p for g in ("tmp/*/chats/*.json*", "tmp/*/chats/*/*.jsonl") for p in gemini_home().glob(g)]
    files = [GeminiFile(p) for p in paths if p.suffix in (".json", ".jsonl") and ts(p.stat().st_mtime) >= since]
    ids, out = {f.sid for f in files}, []
    for f in files:
        title = f.meta.get("summary") or first_words(f.records()) or "(untitled)"
        if f.parent in ids or not matches(ref, f.sid, title):
            continue
        L = Loaded("gemini", f.sid, title, [f.path], [f.records()], costs=list(f.costs))
        L.notes.append("Gemini CLI writes tokens but no share of its limits; its command /stats model shows the limits.")
        for k in files:
            if k.parent == f.sid:
                L.subs[k.sid] = ({"description": k.label, "agentType": k.label, "model": k.costs[0].model if k.costs else None}, k.records())
                for c in k.costs:
                    c.agent = k.sid
                    L.costs.append(c)
        L.costs.sort(key=lambda c: c.ts)
        out.append(L)
    return out


# ---------- Claude Code
def claude_find(ref, days) -> list[Loaded]:
    from chat_usage import Pct
    from usage_core import Data
    d = Data(since=datetime.now(timezone.utc) - timedelta(days=days))
    pc, out = Pct(d), []
    for chat in d.resolve(ref):
        L = Loaded("claude", chat.sid, chat.title, parent=chat.parent)
        L.files = sorted((d.trans[t].path for t in chat.tids), key=lambda p: p.stat().st_mtime)
        L.main = [read_jsonl(f) for f in L.files]
        for f in L.files:
            for sp in sorted((f.with_suffix("") / "subagents").glob("agent-*.jsonl")):
                mp = sp.with_suffix(".meta.json")
                meta = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {}
                L.subs[sp.stem.removeprefix("agent-")] = (meta, read_jsonl(sp))
        for r in d.reqs_of(chat):
            five, week = pc.of(r)
            L.costs.append(Cost(r.ts, r.model, r.agent, r.tokens, five, week, pc.five(r.ts)[0], pc.week(r.ts)[0]))
        out.append(L)
    return out


FINDERS = {"claude": claude_find, "codex": codex_find, "gemini": gemini_find}


def installed() -> list[str]:
    here = {"claude": Path.home() / ".claude" / "projects", "codex": codex_home() / "sessions", "gemini": gemini_home() / "tmp"}
    return [a for a in FINDERS if here[a].is_dir()]


def find(ref: str, days: int, agent: str = "auto") -> list[Loaded]:
    return [L for a in (installed() if agent == "auto" else [agent]) for L in FINDERS[a](ref, days)]


def load(ref: str, days: int, agent: str = "auto") -> Loaded:
    hits = find(ref, days, agent)
    if len(hits) != 1:
        looked = ", ".join(NAMES[a] for a in (installed() if agent == "auto" else [agent])) or "no agent's chats found here"
        raise SystemExit(f"'{ref}' matched {len(hits)} chats ({looked}): " + "; ".join(f"[{L.agent}] {L.sid} {L.title}" for L in hits[:10]))
    if not any(hits[0].main):
        raise SystemExit(f"{hits[0].sid}: no transcript on this computer")
    return hits[0]
