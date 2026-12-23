"""How much of the 5-hour and weekly usage limits one or more Claude Code chats used. Read-only.

  python chat_usage.py <ref> [<ref> ...] [--children] [--days 35] [--json]

<ref>: a local_… chat id, a transcript uuid, a task ID (ABC-12) or words of the chat title.
--children: also count the chats this chat started (start_session), each shown on its own line.
Output: markdown with percentages of the limits (no dollars), per 5-hour window, per week, per part
(main chat, each subagent), per day and per model, plus the calibration used.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from usage_core import LOCAL, Data, model_key  # noqa: E402


def k(t):
    return t.astimezone(LOCAL)


def p(v: float) -> str:
    v *= 100
    return f"{v:.1f} %" if v < 10 else f"{v:.0f} %"


class Pct:
    """Converts requests to % of their 5-hour and weekly windows, caching each window's capacity."""

    def __init__(self, d: Data):
        self.d = d
        self.cap5, self.capw = {}, {}

    def five(self, t):
        w = self.d.five_hour_window_at(t)
        key = w[0]
        if key not in self.cap5:
            self.cap5[key] = (w[1],) + self.d.capacity(w[0], w[1], "five_hour")
        return key, self.cap5[key]

    def week(self, t):
        a, b = self.d.week_of(t)
        if a not in self.capw:
            self.capw[a] = (b,) + self.d.capacity(a, b, "seven_day")
        return a, self.capw[a]

    def of(self, r):
        _, (_, c5, _) = self.five(r.ts)
        _, (_, cw, _) = self.week(r.ts)
        return r.usd / c5, r.usd / cw


def report(d: Data, pc: Pct, chats, now) -> tuple[str, dict]:
    lines, js = [], {"chats": []}
    for chat in chats:
        rs = d.reqs_of(chat)
        head = f"## {chat.title or '(untitled)'} ({chat.sid})"
        if not rs:
            lines += [head, "", "No requests found in the transcripts on this PC.", ""]
            continue
        t5 = tw = 0.0
        win5, winw = defaultdict(float), defaultdict(float)
        parts = defaultdict(lambda: [0.0, 0.0])
        day = defaultdict(lambda: [0.0, 0.0])
        mod = defaultdict(float)
        agents = {}
        for t in chat.tids:
            agents.update(d.trans[t].agents)
        for r in rs:
            a5, aw = pc.of(r)
            t5 += a5
            tw += aw
            win5[pc.five(r.ts)[0]] += a5
            winw[pc.week(r.ts)[0]] += aw
            name = "main chat" if not r.agent else "subagent: " + (agents.get(r.agent, {}).get("description") or r.agent)
            parts[name][0] += a5
            parts[name][1] += aw
            day[k(r.ts).strftime("%m-%d")][0] += a5
            day[k(r.ts).strftime("%m-%d")][1] += aw
            mod[model_key(r.model)] += aw
        first, last = rs[0].ts, rs[-1].ts
        lines += [head, "",
                  f"Active {k(first):%m-%d %H:%M} .. {k(last):%m-%d %H:%M} · {len(chat.tids)} transcript file(s) · "
                  f"{len({r.agent for r in rs if r.agent})} subagents · " +
                  ", ".join(f"{m} {v / tw:.0%}" for m, v in sorted(mod.items(), key=lambda kv: -kv[1])), "",
                  f"**Total: {p(t5)} of a 5-hour limit ({t5:.2f} windows) · {p(tw)} of a weekly limit**", "",
                  "| 5-hour window | this chat | whole window | stop |", "|---|---:|---:|---|"]
        for st in sorted(win5):
            end, cap, src = pc.cap5[st]
            stop = [f for kd, f, _ in d.stops if kd == "five_hour" and st <= f < end]
            whole = d.spend(st, stop[0] if stop else min(end, now)) / cap
            lines.append(f"| {k(st):%m-%d %H:%M}-{k(end):%H:%M} | {p(win5[st])} | {p(whole)} | "
                         f"{'stop ' + k(stop[0]).strftime('%H:%M') if stop else ''} |")
        lines += ["", "| week | this chat | whole week | stop |", "|---|---:|---:|---|"]
        for st in sorted(winw):
            end, cap, src = pc.capw[st]
            stop = [f for kd, f, _ in d.stops if kd == "seven_day" and st <= f < end]
            whole = d.spend(st, stop[0] if stop else min(end, now)) / cap
            lines.append(f"| {k(st):%m-%d %H:%M} .. {k(end):%m-%d %H:%M} | {p(winw[st])} | {p(whole)} | "
                         f"{'stop ' + k(stop[0]).strftime('%m-%d %H:%M') if stop else ''} |")
        lines += ["", "| part | 5-hour limit | weekly limit |", "|---|---:|---:|"]
        for n, (a5, aw) in sorted(parts.items(), key=lambda kv: -kv[1][1]):
            lines.append(f"| {n} | {p(a5)} | {p(aw)} |")
        lines += ["", "By day: " + ", ".join(f"{dd} {p(v[0])} of 5 h / {p(v[1])} of week" for dd, v in sorted(day.items())), ""]
        js["chats"].append({"sid": chat.sid, "title": chat.title, "five_hour_pct": t5 * 100, "weekly_pct": tw * 100,
                            "windows": {k(s).isoformat(): v * 100 for s, v in win5.items()},
                            "weeks": {k(s).isoformat(): v * 100 for s, v in winw.items()},
                            "parts": {n: {"five_hour_pct": v[0] * 100, "weekly_pct": v[1] * 100} for n, v in parts.items()}})
    def tally(caps):
        c = defaultdict(int)
        for v in caps.values():
            c[v[2].split(" (")[0]] += 1
        return ", ".join(f"{n} {src}" for src, n in sorted(c.items()))
    if pc.cap5:
        lines.append(f"Calibration: 5-hour windows: {tally(pc.cap5)}; weeks: {tally(pc.capw)}. "
                     "'whole window' is counted up to its stop. Window starts rebuilt from request times (±10 min). "
                     f"Weekly reset: {d.week_source}. Times: this computer's time zone.")
        if d.week_source.startswith("assumed"):
            lines.append("WARNING: the day of your weekly reset is not known, so the weekly numbers can be wrong: "
                         "set CHAT_USAGE_WEEK_RESET to one of your resets (ISO time).")
        if any("fallback" in v[2] for v in [*pc.cap5.values(), *pc.capw.values()]):
            lines.append("WARNING: some windows used the fallback constant, measured on another account's plan: "
                         "those percentages are only right relative to each other.")
    return "\n".join(lines), js


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("refs", nargs="+")
    ap.add_argument("--children", action="store_true")
    ap.add_argument("--days", type=int, default=35, help="how far back to read transcripts")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    now = datetime.now(timezone.utc)
    d = Data(since=now - timedelta(days=a.days))
    pc = Pct(d)
    chats, missing, many = [], [], []
    for ref in a.refs:
        found = d.resolve(ref)
        if not found:
            missing.append(ref)
        if len(found) > 8:
            many.append((ref, len(found)))
            found = found[:8]
        chats += found
    seen, uniq = set(), []
    for c in chats:
        if c.sid not in seen:
            seen.add(c.sid)
            uniq.append(c)
    text, js = report(d, pc, uniq, now)
    if a.children:
        kids = [c for c in (x for p_ in uniq for x in d.children(p_.sid)) if c.sid not in seen]
        rows = []
        for c in kids:
            rs = d.reqs_of(c)
            if rs:
                v = [pc.of(r) for r in rs]
                rows.append((sum(x[1] for x in v), sum(x[0] for x in v), c, rs[0].ts))
        rows.sort(key=lambda x: -x[0])
        tw, t5 = sum(r[0] for r in rows), sum(r[1] for r in rows)
        text += (f"\n\n## Chats started by it: {len(rows)}, together {p(t5)} of a 5-hour limit · {p(tw)} of a weekly limit\n\n"
                 "| chat | started | 5-hour limit | weekly limit |\n|---|---|---:|---:|\n" +
                 "\n".join(f"| {(c.title or c.sid).replace('|', '/')} | {k(t0):%m-%d} | {p(a5)} | {p(aw)} |" for aw, a5, c, t0 in rows))
        js["children"] = [{"sid": c.sid, "title": c.title, "five_hour_pct": a5 * 100, "weekly_pct": aw * 100} for aw, a5, c, _ in rows]
    if missing:
        text = f"Not found: {', '.join(missing)}\n\n" + text
    if many:
        text = "".join(f"'{r}' matched {n} chats; showing 8. Use a task ID or local_ id.\n" for r, n in many) + "\n" + text
    if len(uniq) > 1:
        tot5 = sum(c["five_hour_pct"] for c in js["chats"])
        totw = sum(c["weekly_pct"] for c in js["chats"])
        text = f"**All {len(js['chats'])} chats together: {tot5:.0f} % of a 5-hour limit · {totw:.1f} % of a weekly limit**\n\n" + text
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(js, ensure_ascii=False, indent=1) if a.json else text)


if __name__ == "__main__":
    main()
