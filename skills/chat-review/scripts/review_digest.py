"""Digest of one agent chat for the chat-review skill. Read-only.

  python review_digest.py <ref> --out <dir> [--agent auto|claude|codex|gemini] [--days 35] [--device-re REGEX]
  python review_digest.py --transcript <file.md|txt|json> --out <dir> [--title "…"] [--user-mark REGEX]

<ref>: a chat id, a task ID (ABC-12) or words of the chat title, for agents that keep readable chat files (as chat-usage).
--transcript: a chat exported or written down as text, for any other agent. Such a report has no times and no cost.
Writes to <dir>:
  steps.json    chat facts, the steps (S1..Sn: time range, cost in % of the limits or in tokens),
                subagents (spawn step, model, cost), totals
  digest.md     the chronological digest the model pass reads (or digest_part1.md, … when it is longer
                than --max-chars; each part holds whole steps and the subagents spawned in them)
Costs come from chat-usage (sources.py). Each request counts toward one step:
main-chat requests by time, subagent requests toward the step that last spawned or resumed that subagent,
so the steps add up to the chat total exactly.
"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

# chat-usage is installed next to this skill
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "chat-usage" / "scripts"))
from sources import FINDERS, NAMES, load, text_of  # noqa: E402

LOCAL = None  # astimezone(None): this computer's time zone

SKIP = ("<system-reminder", "[Earlier usage-limit", "Base directory for this skill", "<local-command",
        "<command-name>", "Caveat:", "<tools-used-before")
TEST_RE = re.compile(r"\b(pytest|pre-commit|unittest|tox|nox|npm (?:run )?test|cargo test|go test|ruff|mypy)\b|test_\w+\.py")
EXP_RE = re.compile(r"--gpus|\b(nohup|setsid)\b|blender\s+(-b|--background)|"
                    r"python3?\s+(-\w+\s+)*\S*(train|eval|render|infer|predict|bench|sweep|experiment)\w*\.py", re.I)
NOTE_RE = re.compile(r"\b(git (?:commit|push|merge|rebase)|gh (?:pr|issue|run)|scp|rsync|docker (?:run|build|exec)|nohup|setsid|kubectl|gcloud|gsutil|aws )\b")


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def hm(t):
    return t.astimezone(LOCAL).strftime("%m-%d %H:%M") if t else "?"


def clip(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def blocks(o):
    c = (o.get("message") or {}).get("content")
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return [b for b in (c or []) if isinstance(b, dict)]


def place_of(cmd, device_re):
    hosts = re.findall(r"\bssh\s+(?:-\S+\s+(?:\S+\s+)?)*?([A-Za-z][\w.@-]+)", cmd)
    p = "ssh:" + hosts[0].split("@")[-1] if hosts else "local"
    if re.search(r"\bdocker (run|exec|build|compose)\b", cmd):
        p += "+docker"
    if device_re and re.search(device_re, cmd):
        p += "+device"
    return p


class Part:
    """Facts about one transcript (main or a subagent)."""

    def __init__(self, label, meta=None):
        self.label, self.meta = label, meta or {}
        self.tools, self.places = Counter(), Counter()
        self.errors = self.results = self.tests = self.exps = 0
        self.first = self.last = None
        self.active = timedelta()
        self.final = ""
        self.stops = []


def scan(recs, part, ev, device_re, main):
    """Fill part facts; for the main chat also append timeline events (t, kind, text)."""
    names, last = {}, None
    for o in recs:
        t = ts(o.get("timestamp"))
        if t:
            # records are not always in time order: only a step forward counts as active time
            if last and timedelta(0) < t - last < timedelta(minutes=10):
                part.active += t - last
            part.first = min(part.first or t, t)
            part.last = last = max(last or t, t)
        typ = o.get("type")
        q = o.get("quotaLimits") or {}
        if typ == "assistant" and q.get("status") == "rejected":
            part.stops.append((t, q.get("rateLimitType")))
            if main:
                ev.append((t, "LIMIT-STOP", f"{q.get('rateLimitType')} limit; resets {hm(datetime.fromtimestamp(q.get('resetsAt', 0), timezone.utc))}"))
        if typ == "system" and o.get("subtype") == "compact_boundary" and main:
            ev.append((t, "COMPACTION", ""))
        if typ == "user":
            origin = o.get("origin") or {}
            for b in blocks(o):
                if b.get("type") == "tool_result":
                    part.results += 1
                    n, inp = names.get(b.get("tool_use_id"), ("?", {}))
                    tur = o.get("toolUseResult")
                    if b.get("is_error"):
                        part.errors += 1
                        if main:
                            ev.append((t, "ERROR", f"{n}: {clip(b.get('content'), 160)}"))
                    if not main:
                        continue
                    if n in ("Agent", "Task") and isinstance(tur, dict) and tur.get("agentId"):
                        ev.append((t, "AGENT-ID", tur["agentId"]))
                    if n == "SendMessage" and isinstance(tur, dict) and (tur.get("resumedAgentId") or tur.get("revivedAgentId")):
                        ev.append((t, "AGENT-RESUMED", tur.get("resumedAgentId") or tur.get("revivedAgentId")))
                    if "publish" in n and "artifact" in n.lower() or n == "Artifact":
                        u = re.findall(r"https://claude\.ai/[^\s\"'),]+", json.dumps(tur))
                        ev.append((t, "ARTIFACT", (u[0] if u else "") + (" (failed)" if b.get("is_error") or "Error" in str(tur)[:40] else "")))
                    if n in ("Bash", "PowerShell") and isinstance(tur, dict):
                        so = tur.get("stdout", "") or ""
                        for pr in sorted(set(re.findall(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+", so)))[:2]:
                            ev.append((t, "PR", pr))
                        for cm in re.findall(r"^\[([\w./-]+) ([0-9a-f]{7,})\] (.+)$", so, re.M)[:3]:
                            ev.append((t, "COMMIT", f"{cm[0]} {cm[1]} {clip(cm[2], 100)}"))
                    continue
                txt = b.get("text", "")
                if b.get("type") != "text" or not txt or not main:
                    continue
                if origin.get("kind") == "peer":
                    body = origin.get("body") or ""
                    if "[Subagent hand-back]" in body[:200]:
                        body = re.sub(r"^.*?The report follows:\s*", "", body, flags=re.S)
                        ev.append((t, "SUBAGENT-REPORT", clip(body, 900)))
                    else:
                        ev.append((t, f"MESSAGE from {origin.get('name') or origin.get('from')}", clip(body, 1500)))
                    break
                if "<task-notification>" in txt:
                    st = re.search(r"<status>(\w+)</status>", txt)
                    sm = re.search(r"<summary>(.*?)</summary>", txt, re.S)
                    if st and st.group(1) in ("completed", "failed", "killed"):
                        ev.append((t, "WAKE", f"{st.group(1)}: {clip(sm.group(1) if sm else '', 160)}"))
                    continue
                if txt.startswith("[Usage limit reached"):
                    ev.append((t, "LIMIT-NOTICE", ""))
                    continue
                if o.get("isMeta") or o.get("isCompactSummary") or txt.lstrip().startswith(SKIP):
                    continue
                if txt.startswith("Background (from the session") or "## You are a session started from another session" in txt[:300]:
                    ev.append((t, "TASK-BRIEF", clip(txt, 3000)))
                else:
                    ev.append((t, "USER", clip(txt, 1500)))
        if typ == "assistant":
            for b in blocks(o):
                if b.get("type") == "text" and b.get("text"):
                    part.final = b["text"]
                    if main and len(b["text"]) > 150:
                        ev.append((t, "SAYS", clip(b["text"], 700)))
                if b.get("type") != "tool_use":
                    continue
                n, inp = b.get("name"), b.get("input") or {}
                names[b.get("id")] = (n, inp)
                part.tools[n] += 1
                if n in ("Bash", "PowerShell"):
                    cmd = inp.get("command", "")
                    p = place_of(cmd, device_re)
                    part.places[p] += 1
                    is_test, is_exp = bool(TEST_RE.search(cmd)), bool(EXP_RE.search(cmd))
                    part.tests += is_test
                    part.exps += is_exp
                    if main and (p != "local" or inp.get("run_in_background") or is_test or is_exp or NOTE_RE.search(cmd)):
                        kind = "TEST" if is_test else ("EXPERIMENT" if is_exp else "RUN")
                        bg = ",bg" if inp.get("run_in_background") else ""
                        ev.append((t, f"{kind}[{p}{bg}]", clip((inp.get("description") or "") + " :: " + cmd, 200)))
                elif not main:
                    continue
                elif n in ("Agent", "Task"):
                    ev.append((t, "SPAWN", f"{inp.get('description')} | type={inp.get('subagent_type') or 'general-purpose'} "
                                           f"model={inp.get('model') or 'inherit'} | instructions: {clip(inp.get('prompt'), 1500)}"))
                elif n == "SendMessage":
                    ev.append((t, f"SEND to {inp.get('to')}", clip(inp.get("message"), 500)))
                elif n in ("AskUserQuestion", "ExitPlanMode", "mcp__ccd_turn__wrap_up"):
                    ev.append((t, "ASKS-USER" if n != "mcp__ccd_turn__wrap_up" else "END-OF-TURN",
                               clip(json.dumps(inp, ensure_ascii=False), 600)))
                elif n in ("CronCreate", "CronDelete", "ScheduleWakeup", "Monitor") or "scheduled_task" in n or "start_session" in n:
                    ev.append((t, n.split("__")[-1], clip(json.dumps(inp, ensure_ascii=False), 200)))
                elif n == "Skill":
                    ev.append((t, "SKILL", inp.get("skill", "")))
                elif "notion" in n and any(k in n for k in ("create", "update")):
                    ev.append((t, n.split("__")[-1], clip(inp.get("markdown") or inp.get("content") or "", 160)))


USER_MARK = r"^[\W_]{0,12}(?:user|you|human|me)(?![a-z0-9])\s*(?:$|[:*_\]]|\([^)]*\)\W*$|[-|\u2013\u2014]\s*\d)"


def transcript_text(path: Path) -> str:
    """The text of an exported chat. A JSON export (a list of turns, or an object holding one) becomes marked text."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() != ".json":
        return raw
    d = json.loads(raw)
    if isinstance(d, dict):
        d = next((d[k] for k in ("messages", "history", "contents", "turns") if isinstance(d.get(k), list)), None)
    if not isinstance(d, list):
        sys.exit(f"{path.name}: no list of messages in this JSON; export the chat as Markdown or text instead")
    out = []
    for m in d:
        who = str(m.get("role") or m.get("type") or "?").lower()
        txt = text_of(m.get("parts") or m.get("content") or m.get("text"))
        if txt.strip():
            out.append(f"## {'User' if who in ('user', 'human') else who.title()}\n\n{txt}\n")
    return "\n".join(out)


def split_transcript(text: str, mark: str, size: int = 6000) -> list[str]:
    """Steps of a text transcript: one per user turn, or pieces of about `size` characters when no turn is marked."""
    lines = text.splitlines()
    starts, fenced = [], False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and re.search(mark, line, re.I):
            starts.append(i)
    if len(starts) >= 2:
        edges = [0, *starts[1:], len(lines)]
        return ["\n".join(lines[a:b]).strip() for a, b in zip(edges, edges[1:])]
    out = [[]]
    for para in re.split(r"\n\s*\n", text):
        if out[-1] and sum(map(len, out[-1])) + len(para) > size:
            out.append([])
        out[-1].append(para)
    return [t for t in ("\n\n".join(p).strip() for p in out) if t]


def write_digest(out: Path, head: str, texts: list[str], max_chars: int) -> list[str]:
    """digest.md, or digest_part1.md, … when it is longer than max_chars; each part holds whole steps."""
    for old in out.glob("digest*.md"):
        old.unlink()
    parts, size = [[]], len(head)
    for i, tx in enumerate(texts):
        if parts[-1] and size + len(tx) > max_chars:
            parts.append([])
            size = len(head)
        parts[-1].append(i)
        size += len(tx)
    if len(parts) == 1:
        (out / "digest.md").write_text(head + "".join(texts), encoding="utf-8")
        return ["digest.md"]
    names = []
    for k, idx in enumerate(parts, 1):
        note = f"Part {k} of {len(parts)}: steps S{idx[0] + 1}-S{idx[-1] + 1} of S1-S{len(texts)}.\n\n"
        names.append(f"digest_part{k}.md")
        (out / names[-1]).write_text(head + note + "".join(texts[i] for i in idx), encoding="utf-8")
    return names


def from_transcript(a, out: Path):
    path = Path(a.transcript)
    steps = split_transcript(transcript_text(path), a.user_mark)
    if not steps:
        sys.exit(f"{path.name}: empty transcript")
    title = a.title or path.stem
    head = (f"# Chat: {title} (transcript {path.name})\n"
            "An exported or written transcript, cut into steps at the user's turns. No times, no cost; subagents and commands only as the text names them.\n\n")
    texts = [f"## S{i}\n{s}\n\n" for i, s in enumerate(steps, 1)]
    names = write_digest(out, head, texts, a.max_chars)
    facts = {"agent": "text", "unit": "none", "sid": path.name, "title": title, "first": None, "last": None, "main_active_h": None,
             "steps": [{"id": i, "start": None, "end": None, "five_hour_pct": 0, "weekly_pct": 0, "tokens": 0, "agents": {}}
                       for i in range(1, len(steps) + 1)],
             "agents": [], "five_hour_pct": 0, "weekly_pct": 0, "tokens": 0, "digest_files": names,
             "digest_chars": len(head) + sum(map(len, texts)), "generated": datetime.now(timezone.utc).astimezone(LOCAL).isoformat()}
    (out / "steps.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{title}: {len(steps)} steps, digest {facts['digest_chars']} chars in {len(names)} file(s): {', '.join(names)}; no times or cost in a transcript")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("ref", nargs="?")
    ap.add_argument("--agent", choices=["auto", *FINDERS], default="auto", help="whose chats to search (default: every agent found here)")
    ap.add_argument("--transcript", help="a chat exported or written down as .md, .txt or .json")
    ap.add_argument("--title", help="title of the chat in --transcript")
    ap.add_argument("--user-mark", default=USER_MARK, help="regex of the line that starts a user's turn in --transcript")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-chars", type=int, default=180000)
    ap.add_argument("--days", type=int, default=35)
    ap.add_argument("--device-re", default="",
                    help="regex for commands that touch a device, such as its host name or IP (default: none)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if bool(a.ref) == bool(a.transcript):
        ap.error("give either a chat (<ref>) or --transcript <file>")
    if a.transcript:
        return from_transcript(a, out)
    now = datetime.now(timezone.utc)
    chat = load(a.ref, a.days, a.agent)

    # ---- read every transcript file of the chat (oldest first) and its subagents
    ev, mainp, subs = [], Part("main"), {}
    for recs in chat.main:
        scan(recs, mainp, ev, a.device_re, True)
    for aid, (meta, recs) in chat.subs.items():
        subs[aid] = Part(meta.get("description") or aid, meta)
        scan(recs, subs[aid], [], a.device_re, False)
    ev.sort(key=lambda e: e[0] or datetime.min.replace(tzinfo=timezone.utc))

    # ---- steps: cut at every outside input, at a subagent wake after >= 20 min, and after > 60 min idle
    cuts, last_cut, prev_t = [], None, None
    for t, kind, _ in ev:
        if t is None:
            continue
        hard = kind in ("TASK-BRIEF", "USER") or kind.startswith("MESSAGE from")
        soft = kind in ("WAKE", "SUBAGENT-REPORT") and last_cut and t - last_cut >= timedelta(minutes=20)
        idle = prev_t and t - prev_t > timedelta(minutes=60)
        if not cuts or hard or soft or idle:
            if not cuts or t > cuts[-1]:
                cuts.append(t)
                last_cut = t
        prev_t = t
    if not cuts:
        sys.exit(f"{chat.sid}: no messages found in this chat")

    def step_at(t):
        return max(0, bisect.bisect_right(cuts, t) - 1)

    # ---- which step spawned or resumed each subagent
    owner = defaultdict(list)  # agent id -> [(t, step)]
    spawn_desc = {}
    for t, kind, txt in ev:
        if kind in ("AGENT-ID", "AGENT-RESUMED") and t:
            owner[txt].append((t, step_at(t)))
    for aid, part in subs.items():
        if aid not in owner and part.first:
            owner[aid].append((part.first, step_at(part.first)))

    # ---- costs per step
    n = len(cuts)
    c5, cw, tk = [0.0] * n, [0.0] * n, [0] * n
    agent_cost = defaultdict(lambda: [0.0, 0.0, 0])
    step_agent = [defaultdict(lambda: [0.0, 0.0, 0]) for _ in range(n)]
    for r in chat.costs:
        x5, xw = r.five or 0.0, r.week or 0.0
        if r.agent and owner.get(r.agent):
            hist = [s for (t0, s) in owner[r.agent] if t0 <= r.ts] or [owner[r.agent][0][1]]
            s = hist[-1]
        else:
            s = step_at(r.ts)
        c5[s] += x5
        cw[s] += xw
        tk[s] += r.tokens
        if r.agent:
            step_agent[s][r.agent][0] += x5 * 100
            step_agent[s][r.agent][1] += xw * 100
            step_agent[s][r.agent][2] += r.tokens
            agent_cost[r.agent][0] += x5
            agent_cost[r.agent][1] += xw
            agent_cost[r.agent][2] += r.tokens
    steps = []
    for i, st in enumerate(cuts):
        en = cuts[i + 1] if i + 1 < n else (mainp.last or st)
        steps.append({"id": i + 1, "start": st.astimezone(LOCAL).isoformat(), "end": en.astimezone(LOCAL).isoformat(),
                      "five_hour_pct": c5[i] * 100, "weekly_pct": cw[i] * 100, "tokens": tk[i], "agents": dict(step_agent[i])})
    agents = []
    for aid, part in subs.items():
        hist = owner.get(aid) or []
        agents.append({"id": aid, "name": part.label, "type": part.meta.get("agentType"), "model": part.meta.get("model"),
                       "spawn_step": hist[0][1] + 1 if hist else None, "resumed_steps": sorted({s + 1 for _, s in hist[1:]}),
                       "first": part.first.astimezone(LOCAL).isoformat() if part.first else None,
                       "last": part.last.astimezone(LOCAL).isoformat() if part.last else None,
                       "active_h": round(part.active.total_seconds() / 3600, 2),
                       "places": dict(part.places), "tests": part.tests, "experiments": part.exps,
                       "errors": part.errors, "tool_calls": sum(part.tools.values()), "limit_stops": len(part.stops),
                       "five_hour_pct": agent_cost[aid][0] * 100, "weekly_pct": agent_cost[aid][1] * 100,
                       "tokens": agent_cost[aid][2]})
    agents.sort(key=lambda x: x["first"] or "")
    facts = {"agent": chat.agent, "unit": chat.unit, "sid": chat.sid, "title": chat.title, "transcripts": [p.name for p in chat.files],
             "first": mainp.first.astimezone(LOCAL).isoformat() if mainp.first else None,
             "last": mainp.last.astimezone(LOCAL).isoformat() if mainp.last else None,
             "main_active_h": round(mainp.active.total_seconds() / 3600, 2),
             "main_places": dict(mainp.places), "main_tests": mainp.tests, "main_experiments": mainp.exps,
             "main_errors": mainp.errors, "main_tool_calls": sum(mainp.tools.values()),
             "five_hour_pct": sum(c5) * 100, "weekly_pct": sum(cw) * 100, "tokens": sum(tk),
             "steps": steps, "agents": agents, "generated": now.astimezone(LOCAL).isoformat()}

    # ---- digest text, one section per step, then the subagents spawned in it
    by_step = defaultdict(list)
    for e in ev:
        if e[1] in ("AGENT-ID", "AGENT-RESUMED") or e[0] is None:
            continue
        by_step[step_at(e[0])].append(e)
    ag_by_step = defaultdict(list)
    for ag in agents:
        ag_by_step[(ag["spawn_step"] or 1) - 1].append(ag)

    def step_text(i):
        s = steps[i]
        L = [f"## S{i + 1} {hm(cuts[i])} → {hm(datetime.fromisoformat(s['end']))}"]
        runs = 0
        for t, kind, txt in by_step[i]:
            if kind.startswith(("RUN[", "EXPERIMENT[", "TEST[")):
                runs += 1
                if runs > 12:
                    continue
            L.append(f"- {hm(t)} {kind}: {txt}" if txt else f"- {hm(t)} {kind}")
        if runs > 12:
            L.append(f"- … {runs - 12} more commands in this step")
        for ag in ag_by_step[i]:
            part = subs[ag["id"]]
            L.append(f"- SUBAGENT '{ag['name']}' ({ag['type']}, {ag['model']}): ran {hm(part.first)} → {hm(part.last)}, "
                     f"active {ag['active_h']} h, commands by place {ag['places']}, tests {ag['tests']}, experiments {ag['experiments']}, "
                     f"errors {ag['errors']}/{ag['tool_calls']}, limit stops {ag['limit_stops']}, resumed in steps {ag['resumed_steps'] or '-'}; "
                     f"final message: {clip(part.final, 900)}")
        return "\n".join(L) + "\n"

    head = (f"# Chat: {chat.title} ({NAMES[chat.agent]} {chat.sid})\n"
            f"Span {hm(mainp.first)} → {hm(mainp.last)}; main chat active {facts['main_active_h']} h; "
            f"{len(agents)} subagents; main commands by place {dict(mainp.places)}; tests {mainp.tests}; experiments {mainp.exps}.\n"
            "Kinds: TASK-BRIEF = task from the session that started this chat; USER = the person; MESSAGE from X = another chat "
            "(a manager may quote the person's words); SAYS = the chat's own text; SPAWN = subagent created with its instructions; "
            "SEND = message the chat sent (to a subagent = resume or new instructions); TEST / EXPERIMENT / RUN [place] = commands; "
            "WAKE = a background job or subagent finished; ASKS-USER / END-OF-TURN = question or recap shown to the person.\n\n")
    texts = [step_text(i) for i in range(n)]
    names = write_digest(out, head, texts, a.max_chars)
    facts["digest_files"], facts["digest_chars"] = names, len(head) + sum(map(len, texts))
    (out / "steps.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    cost = (f"{facts['five_hour_pct']:.1f} % of a 5-hour limit, {facts['weekly_pct']:.2f} % of a weekly limit" if chat.unit == "limits"
            else f"{facts['tokens']} tokens")
    print(f"{chat.title} ({NAMES[chat.agent]} {chat.sid}): {n} steps, {len(agents)} subagents, digest {facts['digest_chars']} chars "
          f"in {len(names)} file(s): {', '.join(names)}; total {cost}")


if __name__ == "__main__":
    main()
