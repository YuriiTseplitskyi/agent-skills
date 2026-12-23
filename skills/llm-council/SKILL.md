---
name: llm-council
description: Decide a question with a council of independent subagents - three for a moderate question, five for a hard one - that each look at it from a different direction (evidence check, pre-mortem, an option not on the table, rules and past decisions, an outsider who lives with the result), then give the user a short summary and the choice. Use when a decision with real options is needed, at work or in private life - which approach, tool, design, parameter, purchase or next step to pick - when the user asks the agent to decide, advise or give its own opinion ("which is better", "what would you choose"), and when the agent itself reaches a choice with consequences mid-task. Not for facts (check them), simple choices (ask the user directly) or trivial internals.
---

# LLM council

Seat prompts: [references/seats.md](references/seats.md). The size follows the difficulty: 3 seats for a moderate question, 5 for a hard one.

Why it works this way (from public councils and research on debate, voting and judge bias):

- Five personas on one model mostly say the same thing. Seats differ here by **what they read and
  what they must produce**, not by a name: one runs checks on the data, one only sees a plain
  summary, one must build an option nobody listed, one must quote the project's rules.
- Independent first answers carry most of the gain; free debate rounds add little and make agents
  drift to the majority, even a wrong one. So: one blind round, at most one cross-check round in
  which a seat may change its pick only on new evidence.
- LLM judges prefer long, first-listed and their own answers. No "rank by quality"; claims are
  checked, not voted on.

## 1. Sort the decision

| Kind | Examples | What to do |
|---|---|---|
| Fact | "does the new version handle all files", "how many rows have labels" | Not a decision: check it (query, script, log) and answer. |
| Already decided | a rule in the instruction files, a skill, the tracker, the user's earlier words | Follow it, quote the source in one line. |
| Trivial | names, file layout, plot colours: no effect on results | Decide; mention it in one line if visible. |
| Simple | an obvious default, 2-3 options, cheap to undo, the user answers in seconds | Ask the user one short question, your pick first with a one-line reason. No council. |
| Moderate | real options with no obvious default, but all of: undone within hours; touches only this task's own work (an analysis, an artifact or report, a tool or process design, an experiment plan, a sample size); no effect on production, a release, a client or other people; no paid or heavy job over ~1 h; or the user asks for advice on such a choice | Small council (3 seats, below), then the user. |
| Hard | any of: changes production, a release or results others rely on; hard to undo (a deletion, a contract, a large purchase, a promise to someone); costs days of work or real money; sets a policy or standing rule; or the user asks for a full council | Council of 5 (below), then the user. |

When the user asks the agent to decide or advise, the stakes pick moderate or hard. Unsure between
simple and moderate → moderate; between moderate and hard → hard. A cheap, reversible choice that
one short experiment would settle is simple: propose the experiment instead. Never convene a
council to back an answer already chosen. Parameters the agent sets itself (threshold, overlap, batch
size, sample size) are stated with their value and a one-line reason before use.

**Size and mode** (parameter, set here):

- **Small** (moderate questions) = one blind round, 3 seats: 1 evidence auditor, 3 alternative
  builder, 4 rules and precedent. They keep what a reversible choice most needs: facts checked,
  the option nobody listed, and the user's own earlier decisions (seat 4 often ends it with
  "already decided"). Dropped: pre-mortem (its value is in choices that are hard to undo; seat 1
  adds one failure line per option instead) and outsider (nobody outside the task lives with a
  moderate result). No cross-check.
- **Standard** (hard questions) = one blind round, all 5 seats.
- **Full** (hard questions that are hard to undo) = Standard + cross-check (5 more turns of the
  same agents): a production rollout, an expensive job, a policy, a commitment to other people.

Before the council runs, state in one line its size, seats and why, e.g. "Council: Small
(3: evidence, alternative, rules): undone within an hour, touches nothing in production."

## 2. Gather, then write the brief

Look at the real thing first: data, code, logs, the task and its comments. Numbers in the brief
come from what was checked now, each with its source; unknowns are marked unknown.

The brief (one text, given to seats 1-4; Small: seats 1, 3, 4):

- **Question** in one sentence; the **options** known so far, in random order, labelled neutrally.
- **Goal**: what "good" means (metric, effect, deadline, budget, who uses the result).
- **Facts** with numbers and sources (path, query, run id).
- **Where to look**: repo, data and results paths, documents, the tracker task, the instruction files.
- Nothing about which option you prefer. Before sending, reread it once for leaks: loaded
  words ("simply", "obviously"), the favourite listed first or described at more length.

Seat 5 (Standard and Full only) gets a separate plain-language version (section 3).

## 3. Council: seats in parallel

Start all seats of the chosen size (Small: 1, 3, 4; Standard and Full: 1-5) in **one message**
as fresh subagents (never a fork, which inherits this chat's leanings), each with its prompt from
`references/seats.md` and the brief. Wait for all of them. Keep each one's id for the cross-check.

How to start a seat, best first:

1. The agent's own general subagents: the Agent tool with `general-purpose` in Claude Code and
   Grok Build, `self` in Antigravity, subagent threads in Codex, `generalist` in Gemini CLI. Ask for them in words
   when there is no tool name you know.
2. The agent's headless command, one run per seat: `claude -p`, `codex exec`, `gemini -p`, `agy -p`, `grok -p`.
3. Neither: write the seats yourself one after another, each from its own prompt only, and tell the
   user that the seats were not independent.

| # | Seat | Reads | Must produce |
|---|---|---|---|
| 1 | Evidence auditor | everything; runs read-only checks | claims table (FACT / INFERENCE / ASSUMPTION / UNKNOWN, source, verified), the one missing measurement and its cost |
| 2 | Pre-mortem | brief, operating docs, risk lists, past failures | per option: "it failed 3 months later, why", likelihood, early signal, cheap guard, how hard to undo |
| 3 | Alternative builder | brief, code and data as needed | the strongest option not on the list (incl. "measure X first", "do nothing", a mix), with cost, time, expected effect; the cheapest option that meets the goal |
| 4 | Rules and precedent | all instruction files, skills, tracker task and comments, memory | every rule and past user decision that bears on it, quoted with source; options that break one; what the user's own past choices point to; "already decided" if so |
| 5 | Outsider | only the plain summary | the view of whoever lives with the result: what is unclear, what they would object to, what they need to see |

Models (parameter): seats 1-4 on the chat's own model; seat 5 may run on a cheaper one. Do not move seats to a weaker model to save tokens:
mixing in weaker answers lowers quality. Every seat is read-only (no edits, jobs, messages,
tracker writes) and answers in at most 450 words (parameter: room for a table and evidence, not
essays).

**Full mode — cross-check.** Continue each seat (same subagent, its context kept; when it cannot be continued, start it again with its
own answer in the prompt):
give it the other four answers, shuffled and relabelled A-D, without seat names. It names the
weakest factual claim and the biggest omission among them, rechecks one claim if it can, and
keeps or changes its pick; a change must name the new evidence, never "the others agree".

## 4. Chair (this chat)

1. Merge the claims. A FACT the evidence auditor verified beats any argument. If one unverified
   fact decides the question, check it now yourself.
2. Note seats that added nothing new; do not count them as votes.
3. Keep a split a split: two good options with different risks is the finding, not something to
   smooth over. The chair may side with a minority that holds the better evidence.
4. If "measure X first" is cheap and would decide it, it is an option in its own right.
5. Write kill criteria: what result later would mean the choice was wrong.

## 5. Ask the user

In the user's language, short, no per-seat essays:

```
**Decision: <question>**  (council: <Small 3|Standard 5|Full 5>)
| Option | Gives | Risk | Undo | Evidence |
I recommend: <option>: <2-3 lines with the key numbers>.
All agree: <one line>. They split on: <one line, which seat and why>.
What would change this: <kill criteria>. First step: <one step>.
```

Then ask for the choice (recommendation first) and wait.
Do not act before the answer unless the user said to decide yourself; then take the
recommendation and say so. With nobody to ask (a scheduled run), take the safe, reversible option,
record why and ask in the report. Per-seat answers are shown only if the user asks.

## 6. Record

Where the user or the project tracks work (a task comment, a notes file; ask once if unknown):
question, options, recommendation, the user's choice, the prediction and kill criteria, and when
to look again. A rule that comes out of it goes into the matching instruction file or skill,
with the user's yes. When the review point comes, say whether the prediction held.

## Limits

- Small ≈ 3 agent runs (moderate decisions); Standard ≈ 5 runs, Full ≈ 10 turns (hard decisions
  only); one council per decision, re-run only on new facts.
- The council advises; the user decides. It never overrides a rule or the user's earlier decision:
  seat 4 finding one ends the council.
