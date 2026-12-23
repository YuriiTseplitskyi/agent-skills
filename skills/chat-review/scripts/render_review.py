"""Render a chat-review tree as a collapsible HTML page and as Markdown. Read-only except --dir outputs.

  python -I render_review.py --dir <review dir> [--tree tree.json ...] [--outcome outcome.json]
                             [--title "Project: Session report: <chat>"]

<review dir> holds steps.json (from review_digest.py) and the tree JSON file(s) the model pass wrote
(default: tree.json, or tree_part*.json in order). Each block names the steps it covers; the script gives
every step to exactly one block (gaps go to the block before, overlaps to the first), so the block costs add
up to the chat total. Writes report.html and report.md and prints the cost check.

Page shape: the chat title, key-figure tiles, then the blocks in time order (the brief first), closed by default; each block
filled with a muted colour of its type (legend under the task), clear space between blocks, details indented
to the right of their block; cost small in each block header; no report-cost figure, no cost footer.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import datetime
from pathlib import Path

KINDS = {"task": "Task", "decision": "Decision", "analysis": "Analysis", "question": "Question", "blocker": "Blocker",
         "result": "Result", "experiment": "Experiment", "setup": "Setup"}
# muted fill, edge, label ink per block type (light theme only)
COLORS = {"task": ("#f2ede5", "#b5a184", "#5b4a2f"), "decision": ("#e7eef7", "#7f9cc2", "#2c4a72"), "blocker": ("#f6e6e4", "#c48d86", "#7a3129"),
          "question": ("#f7f0da", "#c9ad5f", "#6b5513"), "analysis": ("#e5f0e6", "#88ae8d", "#2f5a36"),
          "result": ("#eee8f4", "#a08fbb", "#4d3a6e"), "experiment": ("#e2eff0", "#7eaaab", "#245759"),
          "setup": ("#eef0f2", "#9aa5af", "#3c4650"), "other": ("#f1f1ee", "#a9a99f", "#45453c")}
BY = {"user": "the user", "manager": "manager", "chat": "chat", "subagent": "subagent"}


def pct(v):
    return f"{v:.1f} %" if v < 10 else f"{v:.0f} %"


def tokens(n):
    return f"{n / 1e6:.1f}M tokens" if n >= 1e6 else f"{n / 1e3:.0f}k tokens" if n >= 1e4 else f"{n} tokens"


def cost(unit, five, week, tok, long=False):
    """What a block used, in the unit the agent's files allow: % of the limits, tokens, or nothing."""
    if unit == "limits":
        return f"{pct(five)} of 5 h · {pct(week)} weekly" if long else f"{pct(five)} · {pct(week)}"
    return tokens(tok) if unit == "tokens" else ""


def e(s):
    return html.escape(str(s or ""), quote=True)


def load_trees(d: Path, names):
    files = [d / n for n in names] if names else ([d / "tree.json"] if (d / "tree.json").exists() else sorted(d.glob("tree_part*.json")))
    if not files:
        sys.exit("no tree.json or tree_part*.json in " + str(d))
    return [json.loads(f.read_text(encoding="utf-8")) for f in files]


def assign(blocks, nsteps):
    """Give each step to one block; return blocks with 'own' step lists, in step order."""
    bl = [b for b in blocks if b.get("steps")]
    for b in bl:
        s = b["steps"] if isinstance(b["steps"], list) else [b["steps"], b["steps"]]
        a, z = int(s[0]), int(s[-1])
        b["_a"], b["_z"] = max(1, min(a, z)), min(nsteps, max(a, z))
    bl.sort(key=lambda b: (b["_a"], b["_z"]))
    owner = {}
    for i, b in enumerate(bl):
        for s in range(b["_a"], b["_z"] + 1):
            owner.setdefault(s, i)
    for s in range(1, nsteps + 1):
        if s not in owner and bl:
            prev = [i for i, b in enumerate(bl) if b["_a"] <= s]
            owner[s] = prev[-1] if prev else 0
    for i, b in enumerate(bl):
        b["own"] = sorted(s for s, o in owner.items() if o == i)
    return [b for b in bl if b["own"]], [b for b in bl if not b["own"]]


def agent_facts(name, agents):
    n = (name or "").lower()
    for a in agents:
        an = (a["name"] or "").lower()
        if n and (n == an or n in an or an in n):
            return a
    return None


def kind_of(b):
    k = (b.get("kind") or "other").lower()
    return k if k in COLORS else "other"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--tree", nargs="*")
    ap.add_argument("--outcome")
    ap.add_argument("--title")
    a = ap.parse_args()
    d = Path(a.dir)
    facts = json.loads((d / "steps.json").read_text(encoding="utf-8"))
    steps = {s["id"]: s for s in facts["steps"]}
    trees = load_trees(d, a.tree)
    out = json.loads(Path(a.outcome).read_text(encoding="utf-8")) if a.outcome else {}
    task = out.get("task") or next((t.get("task") for t in trees if t.get("task")), {}) or {}
    summary = out.get("summary") or trees[-1].get("summary") or ""
    solutions = out.get("solutions") or [x for t in trees for x in t.get("solutions", [])]
    opens = out.get("open") or trees[-1].get("open", [])
    blocks, dropped = assign([b for t in trees for b in t.get("blocks", [])], len(steps))
    for b in blocks:
        b["c5"] = sum(steps[s]["five_hour_pct"] for s in b["own"])
        b["cw"] = sum(steps[s]["weekly_pct"] for s in b["own"])
        b["tk"] = sum(steps[s].get("tokens", 0) for s in b["own"])
        b["t0"] = steps[b["own"][0]]["start"]
        b["t1"] = steps[b["own"][-1]]["end"]
    t5, tw, unit = facts["five_hour_pct"], facts["weekly_pct"], facts.get("unit", "limits")
    s5, sw = sum(b["c5"] for b in blocks), sum(b["cw"] for b in blocks)
    title = a.title or f"Session report: {facts['title']}"
    hm = lambda iso: datetime.fromisoformat(iso).strftime("%m-%d %H:%M") if iso else ""
    agents = facts["agents"]
    span = f"{hm(facts['first'])} → {hm(facts['last'])} · " if facts["first"] else ""
    meta_line = f"{facts['sid']} · {span}snapshot {hm(facts['generated'])}"
    when = lambda b: hm(b["t0"]) or f"S{b['own'][0]}"
    tiles = {"limits": [(pct(t5), "of a 5-hour limit"), (pct(tw), "of a weekly limit")],
             "tokens": [(tokens(facts.get("tokens", 0)).split()[0], "tokens")]}.get(unit, [])
    if facts["main_active_h"] is not None:
        tiles += [(str(len(agents)), "subagents"), (f"{len(blocks)}", "blocks"), (f"{facts['main_active_h']:.1f} h", "main chat active")]
    else:
        tiles += [(f"{len(blocks)}", "blocks"), (f"{len(steps)}", "steps in the transcript")]
    stats_md = " · ".join(f"**{n}** {l}" for n, l in tiles)

    def blk_cost(f, b):
        v = [steps[s].get("agents", {}).get(f["id"], [0, 0, 0]) for s in b["own"]]
        return cost(unit, sum(x[0] for x in v), sum(x[1] for x in v), sum(x[2] for x in v if len(x) > 2), long=True)

    def label(b):
        return KINDS.get(b.get("kind"), (b.get("kind") or "Note").title())

    # ---------- Markdown
    M = [f"# {facts['title']}", "", stats_md, "", meta_line, "",
         f"1. {hm(facts['first'])} **Task** (from {task.get('from', '?')}): {task.get('text', '')}"]
    for i, b in enumerate(blocks, 2):
        spent = cost(unit, b["c5"], b["cw"], b["tk"], long=True)
        M.append(f"{i}. {when(b)} **{label(b)}** ({BY.get(b.get('by'), b.get('by', '?'))}): "
                 f"{b.get('title', '')}" + (f" · {spent}" if spent else ""))
        for it in b.get("details", []):
            if it.get("kind") == "subagents":
                M.append(f"   - Subagents ({len(it.get('items', []))}):")
                for ag in it.get("items", []):
                    f = agent_facts(ag.get("name"), agents)
                    spent = f" · {blk_cost(f, b)} in this block" if f and unit != "none" else ""
                    M.append(f"     - {ag.get('name')} ({ag.get('model') or (f or {}).get('model') or '?'}){spent}: told: {ag.get('told', '')}"
                             + (f" Rules: {ag['rules']}" if ag.get("rules") else "") + f" Returned: {ag.get('returned', '')}")
            else:
                M.append(f"   - {it.get('kind', 'note').title()}: {it.get('text', '')}")
    M += ["", "**Where it ended**", "", summary or "-", "", "**Solutions found**", ""] + [f"- {x}" for x in solutions or ["none"]]
    M += ["", "**Open: blockers and questions**", ""] + [f"- {x}" for x in opens or ["none"]]
    (d / "report.md").write_text("\n".join(M) + "\n", encoding="utf-8")

    # ---------- HTML
    def detail_html(it, b):
        k = it.get("kind", "note")
        if k == "subagents":
            rows = []
            for ag in it.get("items", []):
                f = agent_facts(ag.get("name"), agents)
                head, ran = "", []
                if f:
                    head = f"{e(f.get('model') or ag.get('model'))} · {blk_cost(f, b)} in this block"
                    ran.append(f"{f['active_h']} h active in all; whole run "
                               f"{cost(unit, f['five_hour_pct'], f['weekly_pct'], f.get('tokens', 0), long=True)}")
                    pl = ", ".join(f"{e(p)} {n}" for p, n in sorted(f["places"].items(), key=lambda x: -x[1]))
                    if pl:
                        ran.append("commands: " + pl)
                    if f["tests"] or f["experiments"]:
                        ran.append(f"tests {f['tests']}, experiment runs {f['experiments']}")
                    if f["errors"]:
                        ran.append(f"tool errors {f['errors']}/{f['tool_calls']}")
                    if f["limit_stops"]:
                        ran.append(f"limit stops {f['limit_stops']}")
                elif ag.get("model"):
                    head = e(ag["model"])
                rows.append(f"<details class=ag><summary><span class=agn>{e(ag.get('name'))}</span><span class=agm>{head}</span></summary>"
                            f"<dl><dt>Told</dt><dd>{e(ag.get('told'))}</dd>" + (f"<dt>Rules</dt><dd>{e(ag.get('rules'))}</dd>" if ag.get("rules") else "")
                            + f"<dt>Returned</dt><dd>{e(ag.get('returned'))}</dd>" + (f"<dt>Ran</dt><dd>{'; '.join(ran)}</dd>" if ran else "") + "</dl></details>")
            return f"<div class=it><div class=lab>Subagents ({len(rows)})</div><div class=nest>{''.join(rows)}</div></div>"
        cls = " ans" if k == "answer" else ""
        return f"<div class='it{cls}'><div class=lab>{e(k.title())}</div><div>{e(it.get('text'))}</div></div>"

    used = ["task"]
    items = [f"<li><details class='blk k-task'><summary><span class=tm>{hm(facts['first'])}</span><span class=tag>Task</span>"
             f"<span class=ttl>Task given to this chat<span class=by> · {e(task.get('from', '?'))}</span></span><span class=cost></span>"
             f"</summary><div class=body><div class=it><div>{e(task.get('text'))}</div></div></div></details></li>"]
    for b in blocks:
        k = kind_of(b)
        if k not in used:
            used.append(k)
        det = "".join(detail_html(x, b) for x in b.get("details", []))
        steps_s = f"S{b['own'][0]}" + (f"-S{b['own'][-1]}" if len(b["own"]) > 1 else "")
        items.append(
            f"<li><details class='blk k-{k}'><summary>"
            f"<span class=tm>{when(b)}</span><span class=tag>{e(label(b))}</span>"
            f"<span class=ttl>{e(b.get('title'))}<span class=by> · {e(BY.get(b.get('by'), b.get('by')))}</span></span>"
            f"<span class=cost>{cost(unit, b['c5'], b['cw'], b['tk'])}</span>"
            f"</summary><div class=body>{det or '<div class=it>No further detail.</div>'}"
            f"<div class=stp>{steps_s}{' · ' + hm(b['t0']) + ' → ' + hm(b['t1']) if b['t0'] else ''}</div></div></details></li>")
    css_k = "\n".join(f".k-{k}{{--f:{f};--edge:{ed};--lab:{lb}}}" for k, (f, ed, lb) in COLORS.items())
    legend = "".join(f"<span class='lg k-{k}'><i></i>{e(KINDS.get(k, 'Other'))}</span>" for k in used)
    li = lambda xs: "".join(f"<li>{e(x)}</li>" for x in xs) or "<li>none</li>"
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="claude:search" content="Report of one agent chat session as a chronological tree: the task on top, then each decision, analysis, question, blocker or result in order as a colour-coded collapsible block holding its subagents and their instructions, tests, experiments and where they ran, and the share of the usage limits each block used.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
/* VOICE work: a short story of one chat, details on demand
   IDEA a project logbook: the task, then one coloured card per entry, each opens to its evidence
   PICTURE the chronological tree itself, cards tinted by type
   COLOUR white ground, ink #101418, muted tints per block type (blue decision, red blocker, yellow question, green analysis, purple result)
   TYPE Manrope 700 / 500 / 400
   LAYOUT one column, max 980px; task on top, legend, tree indented under it; rows wrap on phones */
:root{{color-scheme:light;--bg:#fff;--ink:#101418;--mute:#454e5b;--line:#dfe3e8;--panel:#f4f6f8}}
{css_k}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 Manrope,system-ui,sans-serif;overflow-x:clip}}
main{{max-width:980px;margin:0 auto;padding:clamp(20px,4vw,44px) max(4vw,16px)}}
h1{{font-size:clamp(26px,3.4vw,36px);line-height:1.12;letter-spacing:-.02em;margin:0 0 14px;font-weight:700;text-wrap:balance}}
.figs{{display:grid;grid-template-columns:repeat(auto-fit,minmax(8.5em,1fr));gap:10px;margin:0 0 10px}}
.fig{{background:var(--panel);border-radius:10px;padding:10px 14px}}
.fig .n{{font-size:26px;font-weight:700;line-height:1.15;font-variant-numeric:tabular-nums;white-space:nowrap}}
.fig .l{{font-size:13px;color:var(--mute)}}
.fig.key{{background:#e7eef7}}
.meta{{color:var(--mute);font-size:13px;overflow-wrap:anywhere}}
.bar{{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;margin:18px 0 12px}}
.lg{{display:inline-flex;align-items:center;gap:6px;font-size:13px;color:var(--mute)}}
.lg i{{width:14px;height:14px;border-radius:3px;background:var(--f);border:1px solid var(--edge)}}
.sp{{flex:1}}
button{{font:inherit;font-size:14px;border:1px solid var(--line);background:#fff;border-radius:6px;padding:6px 10px;cursor:pointer;min-height:36px}}
button:focus-visible,summary:focus-visible{{outline:2px solid var(--ink);outline-offset:2px}}
ol.tree{{list-style:none;margin:0 0 0 10px;padding:0 0 0 18px;border-left:2px solid var(--line)}}
ol.tree>li{{margin:0 0 12px}}
details.blk{{background:var(--f);border-left:5px solid var(--edge);border-radius:8px}}
details.blk>summary{{list-style:none;display:grid;grid-template-columns:auto auto minmax(0,1fr) auto;gap:4px 10px;align-items:baseline;padding:10px 12px 10px 30px;cursor:pointer;position:relative}}
details.blk>summary::-webkit-details-marker{{display:none}}
details.blk>summary::before{{content:"▸";position:absolute;left:12px;color:var(--lab);font-size:13px}}
details.blk[open]>summary::before{{content:"▾"}}
.tm{{font-size:13px;color:var(--mute);font-variant-numeric:tabular-nums;white-space:nowrap}}
.tag{{font-size:12px;font-weight:700;color:var(--lab);white-space:nowrap}}
.ttl{{font-weight:500}}
.by{{color:var(--mute);font-weight:400;font-size:14px}}
.cost{{font-size:12px;color:var(--mute);font-variant-numeric:tabular-nums;white-space:nowrap}}
.body{{margin:0 12px 0 30px;padding:2px 0 12px 16px;border-left:2px solid var(--edge)}}
.it{{margin:6px 0 10px}}
.lab{{font-size:12px;font-weight:600;color:var(--lab)}}
.ans>div:last-child{{font-style:normal;border-left:3px solid var(--edge);padding-left:10px}}
.nest{{margin-left:6px}}
details.ag{{margin:6px 0 6px 0;background:rgba(255,255,255,.55);border-radius:6px;padding:4px 10px}}
details.ag>summary{{cursor:pointer;display:flex;flex-wrap:wrap;gap:2px 10px}}
details.ag>dl{{margin-left:14px;padding-left:12px;border-left:2px solid var(--edge)}}
.agn{{font-weight:600}}.agm{{color:var(--mute);font-size:13px}}
dl{{margin:6px 0;display:grid;grid-template-columns:6em minmax(0,1fr);gap:4px 10px;font-size:15px}}
dt{{color:var(--mute);font-size:13px}}dd{{margin:0}}
.stp{{font-size:12px;color:var(--mute)}}
h2{{font-size:19px;margin:28px 0 6px}}
ul.end li{{margin:4px 0}}
@media(max-width:600px){{details.blk>summary{{grid-template-columns:auto minmax(0,1fr)}}.ttl,.cost{{grid-column:1/-1}}.body{{margin-left:16px}}ol.tree{{margin-left:4px;padding-left:12px}}dl{{grid-template-columns:minmax(0,1fr)}}}}
</style></head><body><main>
<h1>{e(facts['title'])}</h1>
<div class=figs>{''.join(f"<div class='fig{' key' if i == 0 else ''}'><div class=n>{e(n)}</div><div class=l>{e(l)}</div></div>" for i, (n, l) in enumerate(tiles))}</div>
<div class=meta>{e(meta_line)}</div>
<div class=bar>{legend}<span class=sp></span><button id=ex type=button>Expand all</button><button id=co type=button>Collapse all</button></div>
<ol class=tree>{''.join(items)}</ol>
<h2>Where it ended</h2><p>{e(summary) or '-'}</p>
<h2>Solutions found</h2><ul class=end>{li(solutions)}</ul>
<h2>Open: blockers and questions</h2><ul class=end>{li(opens)}</ul>
</main><script>{{const all=()=>document.querySelectorAll('details');document.getElementById('ex').onclick=()=>all().forEach(x=>x.open=true);document.getElementById('co').onclick=()=>all().forEach(x=>x.open=false);}}</script></body></html>"""
    (d / "report.html").write_text(page, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    check = {"limits": f"blocks sum {s5:.2f} % / {sw:.3f} % vs chat {t5:.2f} % / {tw:.3f} % (diff {abs(s5 - t5) / max(t5, 1e-9) * 100:.2f} %)",
             "tokens": f"blocks sum {sum(b['tk'] for b in blocks)} vs chat {facts.get('tokens', 0)} tokens"}.get(unit, "no cost in a transcript")
    print(f"blocks {len(blocks)} (dropped empty {len(dropped)}); {check}; wrote report.html, report.md")


if __name__ == "__main__":
    main()
