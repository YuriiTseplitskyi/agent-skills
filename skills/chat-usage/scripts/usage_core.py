"""The Claude Code part of the chat-usage skill: read its transcripts and the desktop app's own records,
rebuild the 5-hour and weekly limit windows, and calibrate them from the app's usage-card history.

Read-only. Never prints tokens or other secrets: from the app's session files only id, title,
cliSessionId, spawnedFrom and createdAt are read.

Facts this relies on (checked in December 2026 on real files, Windows desktop app):
- ~/.claude/projects/*/<uuid>.jsonl: one record per content block; real token counts are in
  message.usage.iterations[]; one API response repeats under one message.id (dedupe by it).
- <uuid>/subagents/agent-*.jsonl + .meta.json: subagent transcripts (description, type, model).
- requestSessionId on a request = the previous transcript file of the same chat (a chat spans
  several files after /clear, compaction or a restart).
- records with quotaLimits.status == "rejected": a 429 limit stop (five_hour / seven_day, resetsAt).
- <app data>/claude-code-sessions/<acct>/<org>/local_<id>.json: the desktop app's chat
  (sessionId, cliSessionId = newest transcript, title, spawnedFrom). <app data>: see app_dirs().
- <app data>/plan-usage-history.json: samples {t ms, u: {fh: 5-hour %, sd: weekly %}}.
- A 5-hour window starts at the first request after the previous window ended, floored to 10 minutes
  (matched all 20 known windows from 429 resetsAt); the weekly window has a fixed weekly reset.
- Weight of a request = its API-equivalent price (the CLI's own per-token prices, exact fit on its
  cost-state records); spend per limit % is calibrated per window from the usage card.
"""

from __future__ import annotations

import bisect
import glob
import json
import os
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = Path(os.path.expanduser("~"))
PROJECTS = HOME / ".claude" / "projects"
LOCAL = None  # astimezone(None): times are shown in this computer's time zone


def app_dirs() -> list[Path]:
    """Folders that may hold the desktop app's records. CLAUDE_APP_DATA adds one. Only the first
    default (Windows) was tested; without the app the skill still works from the transcripts."""
    env = os.environ.get("CLAUDE_APP_DATA")
    local = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local") / "Claude-Data"
    roots = [Path(env)] if env else []
    roots += sorted(p for p in local.glob("*") if p.is_dir()) if local.is_dir() else []
    roots += [HOME / "Library" / "Application Support" / "Claude", HOME / ".config" / "Claude"]
    if os.environ.get("APPDATA"):
        roots.append(Path(os.environ["APPDATA"]) / "Claude")
    return [r for r in dict.fromkeys(roots) if r.is_dir()]


# $/Mtok: input, output, cache read, cache write 5m, cache write 1h (CLI's own prices, 2026-12-09).
PRICES = {
    "claude-sonnet-5-5": (2.0, 10.0, 0.1, 2.5, 4.0),
    "claude-opus-5-5": (4.0, 20.0, 0.2, 5.0, 8.0),
    "claude-fable-5-2": (8.0, 40.0, 0.2, 10.0, 16.0),
    "claude-haiku-5-5": (0.4, 2.0, 0.02, 0.5, 0.8),  # rough; Haiku spend is negligible
}
FIVE = timedelta(hours=5)
WEEK = timedelta(days=7)
# Fallback calibration (API-equivalent $ at 100 %), used only when no card sample covers a window.
# Measured on one account and one plan: on another plan set your own values in the environment.
FALLBACK_5H = float(os.environ.get("CHAT_USAGE_5H_USD") or 225.0)
FALLBACK_WEEK = float(os.environ.get("CHAT_USAGE_WEEK_USD") or 1300.0)


def model_key(m: str) -> str:
    for k in ("opus", "sonnet", "fable", "haiku"):
        if k in m:
            return k
    return m or "?"


@dataclass
class Req:
    ts: datetime
    model: str
    usd: float
    tid: str  # transcript uuid of the main chat file
    agent: str  # "" = the chat itself, else subagent id
    tokens: int = 0


@dataclass
class Transcript:
    tid: str
    path: Path
    title: str = ""
    prev: set = field(default_factory=set)
    agents: dict = field(default_factory=dict)  # agent id -> meta


@dataclass
class Chat:
    sid: str  # local_… id, or the transcript uuid when the app has no record
    title: str
    tids: list
    parent: str = ""
    created: datetime | None = None


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _price(model: str, it: dict) -> float:
    p = PRICES.get(model, PRICES["claude-opus-5-5"])
    cc = it.get("cache_creation") or {}
    w5 = cc.get("ephemeral_5m_input_tokens") or 0
    w1 = cc.get("ephemeral_1h_input_tokens") or 0
    if w5 + w1 == 0:
        w5 = it.get("cache_creation_input_tokens") or 0
    return ((it.get("input_tokens") or 0) * p[0] + (it.get("output_tokens") or 0) * p[1]
            + (it.get("cache_read_input_tokens") or 0) * p[2] + w5 * p[3] + w1 * p[4]) / 1e6


def _tokens(it: dict) -> int:
    return sum(it.get(x) or 0 for x in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


def _jsonl(path: Path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.strip():
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue


class Data:
    def __init__(self, since: datetime):
        self.reqs: dict[str, Req] = {}
        self.trans: dict[str, Transcript] = {}
        self.stops: list[tuple] = []  # (kind, first hit time, resets_at)
        self._load_transcripts(since)
        self.req_list = sorted(self.reqs.values(), key=lambda r: r.ts)
        self._times = [r.ts for r in self.req_list]
        self._cum = [0.0]
        for r in self.req_list:
            self._cum.append(self._cum[-1] + r.usd)
        self.apps = self._load_app_sessions()
        self.samples = self._load_card_history()

    # ---------- loading
    def _load_transcripts(self, since):
        hits = {}
        for f in PROJECTS.glob("*/*.jsonl"):
            sdir = f.with_suffix("")
            subs = list((sdir / "subagents").glob("agent-*.jsonl")) if sdir.is_dir() else []
            newest = max([f.stat().st_mtime] + [s.stat().st_mtime for s in subs])
            if datetime.fromtimestamp(newest, timezone.utc) < since:
                continue
            t = Transcript(f.stem, f)
            ct = sdir / "custom-title.json"
            if ct.is_file():
                try:
                    t.title = json.loads(ct.read_text(encoding="utf-8")).get("customTitle", "")
                except (OSError, json.JSONDecodeError):
                    pass
            self._scan(f, t, "", hits)
            for s in subs:
                aid = s.stem.removeprefix("agent-")
                meta = {}
                mf = s.with_suffix(".meta.json")
                if mf.is_file():
                    try:
                        meta = json.loads(mf.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        pass
                t.agents[aid] = meta
                self._scan(s, t, aid, hits)
            self.trans[t.tid] = t
        for (kind, reset), first in hits.items():
            self.stops.append((kind, first, reset))
        self.stops.sort(key=lambda x: x[1])

    def _scan(self, path, t, agent, hits):
        for o in _jsonl(path):
            q = o.get("quotaLimits")
            if q and q.get("status") == "rejected" and q.get("resetsAt") and o.get("timestamp"):
                key = (q.get("rateLimitType") or "?", datetime.fromtimestamp(q["resetsAt"], timezone.utc))
                ts = _ts(o["timestamp"])
                hits[key] = min(hits.get(key, ts), ts)
            typ = o.get("type")
            if typ == "assistant":
                m = o.get("message") or {}
                mid, model = m.get("id"), m.get("model") or ""
                if not mid or model == "<synthetic>" or "usage" not in m:
                    continue
                u = m["usage"]
                its = u.get("iterations") or [u]
                self.reqs[mid] = Req(_ts(o["timestamp"]), model, sum(_price(model, it) for it in its), t.tid, agent,
                                     sum(map(_tokens, its)))
                rs = o.get("requestSessionId")
                if not agent and rs and rs != t.tid:
                    t.prev.add(rs)
            elif typ == "custom-title" and not agent:
                t.title = o.get("customTitle") or t.title

    def _load_app_sessions(self) -> dict:
        apps = {}
        for f in [f for r in app_dirs() for f in glob.glob(str(r / "claude-code-sessions" / "*" / "*" / "local_*.json"))]:
            try:
                d = json.loads(Path(f).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            sid = d.get("sessionId") or Path(f).stem
            created = d.get("createdAt")
            apps[sid] = {
                "title": d.get("title") or "",
                "cli": d.get("cliSessionId") or d.get("lastAssistantCliSessionId") or "",
                "parent": (d.get("spawnedFrom") or {}).get("sessionId", ""),
                "created": datetime.fromtimestamp(created / 1000, timezone.utc) if created else None,
                "archived": bool(d.get("isArchived")),
            }
        return apps

    def _load_card_history(self) -> list:
        out = []
        for f in [str(r / "plan-usage-history.json") for r in app_dirs() if (r / "plan-usage-history.json").is_file()]:
            try:
                d = json.loads(Path(f).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            for s in d.get("samples", []):
                u = s.get("u") or {}
                out.append((datetime.fromtimestamp(s["t"] / 1000, timezone.utc), u.get("fh"), u.get("sd")))
        return sorted(out)

    # ---------- spend
    def spend(self, a: datetime, b: datetime) -> float:
        i, j = bisect.bisect_left(self._times, a), bisect.bisect_right(self._times, b)
        return self._cum[j] - self._cum[i]

    # ---------- chats
    def chat_of_app(self, sid: str) -> Chat:
        a = self.apps[sid]
        owned = {x["cli"] for k, x in self.apps.items() if k != sid and x["cli"]}
        return Chat(sid, a["title"], self._chain(a["cli"], owned), a["parent"], a["created"])

    def _chain(self, newest: str, owned: set) -> list:
        """The newest transcript file of a chat and the earlier files it continued from."""
        tids, todo = [], [newest] if newest else []
        while todo:
            t = todo.pop()
            if t in tids or t not in self.trans:
                continue
            tids.append(t)
            for p in self.trans[t].prev:
                pt = self.trans.get(p)
                if pt is None or p in owned:
                    continue  # belongs to another chat (a fork's parent, for example)
                if pt.title and self.trans[t].title and pt.title != self.trans[t].title:
                    continue
                todo.append(p)
        return tids

    def _chats_without_app(self, match) -> list[Chat]:
        """Chats known only from transcripts (terminal use, or no desktop app records)."""
        owned = {x["cli"] for x in self.apps.values() if x["cli"]}
        hit = [t for t in self.trans.values() if t.tid not in owned and t.title and match(t.title)]
        older = {p for t in hit for p in self._chain(t.tid, owned)[1:]}
        return [Chat(t.tid, t.title, self._chain(t.tid, owned)) for t in hit if t.tid not in older]

    def resolve(self, ref: str) -> list[Chat]:
        """A local_… id, a transcript uuid, a task ID (ABC-12) or words of the title."""
        ref = ref.strip()
        if ref in self.apps:
            return [self.chat_of_app(ref)]
        if ref in self.trans:
            for sid, a in self.apps.items():
                if a["cli"] == ref:
                    return [self.chat_of_app(sid)]
            owned = {x["cli"] for x in self.apps.values() if x["cli"]}
            return [Chat(ref, self.trans[ref].title, self._chain(ref, owned))]
        low = ref.lower()
        if re.fullmatch(r"[A-Za-z]{2,6}-\d+", ref):
            match = lambda title: re.match(re.escape(ref) + r"\b", title, re.I)
        else:
            match = lambda title: low in title.lower()
        hit = [s for s, a in self.apps.items() if match(a["title"])]
        if not hit:
            return self._chats_without_app(match)
        chats = [self.chat_of_app(s) for s in hit]
        return [c for c in chats if c.tids] or chats

    def children(self, sid: str) -> list[Chat]:
        return [self.chat_of_app(s) for s, a in self.apps.items() if a["parent"] == sid]

    def reqs_of(self, chat: Chat) -> list[Req]:
        ts = set(chat.tids)
        return [r for r in self.req_list if r.tid in ts]

    # ---------- windows
    def five_hour_windows(self) -> list[list]:
        if not hasattr(self, "_wins"):
            # windows known exactly from a 429 stop (resetsAt - 5 h .. resetsAt) win over rebuilt ones
            known = sorted({(reset - FIVE, reset) for kd, _, reset in self.stops if kd == "five_hour"})
            wins = []
            for r in self.req_list:
                if wins and r.ts < wins[-1][1]:
                    continue
                kw = next((w for w in known if w[0] <= r.ts < w[1]), None)
                if kw:
                    wins.append(list(kw))
                    continue
                st = r.ts.replace(minute=r.ts.minute - r.ts.minute % 10, second=0, microsecond=0)
                if wins and st < wins[-1][1]:
                    st = wins[-1][1]
                end = st + FIVE
                nxt = next((w[0] for w in known if st < w[0] < end), None)
                wins.append([st, nxt or end])
            self._wins = wins
            self._win_starts = [w[0] for w in wins]
        return self._wins

    def five_hour_window_at(self, t: datetime):
        wins = self.five_hour_windows()
        i = bisect.bisect_right(self._win_starts, t) - 1
        return wins[i] if i >= 0 and wins[i][0] <= t < wins[i][1] else None

    def week_anchor(self) -> datetime:
        """One weekly reset: CHAT_USAGE_WEEK_RESET (ISO time), the latest weekly stop, or, when nothing
        is known, Monday 00:00 UTC (the report then warns)."""
        if not hasattr(self, "_anchor"):
            env = os.environ.get("CHAT_USAGE_WEEK_RESET")
            resets = [reset for kind, _, reset in self.stops if kind == "seven_day"]
            if env:
                self._anchor, self.week_source = _ts(env), "CHAT_USAGE_WEEK_RESET"
                if self._anchor.tzinfo is None:
                    self._anchor = self._anchor.astimezone()
            elif resets:
                self._anchor, self.week_source = max(resets), "weekly stop"
            else:
                self._anchor, self.week_source = datetime(2026, 1, 5, tzinfo=timezone.utc), "assumed Monday 00:00 UTC"
        return self._anchor

    def week_of(self, t: datetime) -> tuple[datetime, datetime]:
        a = self.week_anchor()
        k = (t - a) // WEEK
        return a + k * WEEK, a + (k + 1) * WEEK

    def capacity(self, start: datetime, end: datetime, kind: str) -> tuple[float, str]:
        """API-equivalent $ that fill this window, from the app's card samples inside it or a 429 stop."""
        idx = 1 if kind == "five_hour" else 2
        lo = 15 if kind == "five_hour" else 5
        for k, first, reset in self.stops:
            if k == kind and start <= first < end and self.spend(start, first) > 0:
                return self.spend(start, first), "limit stop (exact 100 %)"
        vals = []
        for t, *v in self.samples:
            pct = v[idx - 1]
            if start <= t < end and pct is not None and lo <= pct < 100:
                vals.append((pct, self.spend(start, t) / pct * 100))
        if vals:
            # the highest readings carry the least rounding error
            top = sorted(vals, reverse=True)[: max(1, len(vals) // 3)]
            return statistics.median(v for _, v in top), "card readings"
        near = []
        for t, *v in self.samples:
            pct = v[idx - 1]
            if pct is not None and lo <= pct < 100 and abs(t - start) < timedelta(days=14):
                w0 = self.window_start_at(t, kind)
                if w0:
                    near.append(self.spend(w0, t) / pct * 100)
        if len(near) >= 3:
            return statistics.median(near), "nearby card readings"
        return (FALLBACK_5H if kind == "five_hour" else FALLBACK_WEEK), "fallback constant"

    def window_start_at(self, t: datetime, kind: str):
        if kind != "five_hour":
            return self.week_of(t)[0]
        w = self.five_hour_window_at(t)
        return w[0] if w else None
