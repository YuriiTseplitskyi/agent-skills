---
name: chat-usage
description: How much of the Claude usage limits one Claude Code chat (session) used, in percent of the 5-hour limit and of the weekly limit - total, per window with the limit stops it took part in, split into the main chat and each subagent, per day and per model, optionally with the chats it started. Use when the user asks how much of the limit a chat or task used, what ate the limit, or wants to compare chats by limit use. Read-only. Not for the account's live total and not for dollar costs.
---

# Chat usage in % of the limits

Works for any Claude Code chat on this computer. Needs Python 3.10 or newer, no packages.

## Steps

1. **Name the chat(s).** Any of:
   - a `local_…` id of the desktop app, or a transcript uuid (the file name in `~/.claude/projects/*/`);
   - a task ID (`ABC-12`): matches chat titles that start with it;
   - words of the title, quoted.
2. **Run** (reads the last 35 days, up to half a minute). `<skill>` is this skill's folder:
   ```bash
   python <skill>/scripts/chat_usage.py <ref> [<ref> ...] [--children] [--days 35] [--json]
   ```
   `--children` adds the chats this one started, each with its own %. Several refs give one block each plus a combined line.
3. **Report in percent only**, in the user's language:
   - the total: `X % of a 5-hour limit` (100 % = one full window; a chat over several windows can pass 100 %) and
     `Y % of a weekly limit`;
   - the windows where the chat mattered most, and every limit stop it took part in;
   - main chat vs subagents when subagents are a large share; the model mix.
   Repeat the script's calibration line, and every WARNING line it prints.
4. Not found, or many matches: say so and ask for the task ID or the id.

## How it counts

- Each request is weighted by its API-equivalent price per token (cache reads and writes included). Subagents count toward the
  chat that started them. A chat that spans several transcript files (after /clear, compaction or a restart) is joined.
- A 5-hour window starts at the first request after the previous one ended, floored to 10 minutes. A window that ended in a limit
  stop is taken exactly from its reset time.
- The weekly reset comes from the latest weekly stop in the transcripts. With none, the script assumes Monday and prints a WARNING.
- The size of a window comes from the desktop app's own usage history (the % shown on its usage card), or from the spend up to a
  stop. With neither, a fallback constant is used and the script prints a WARNING.

## Settings (environment variables, all optional)

| Variable | Use |
|---|---|
| `CLAUDE_APP_DATA` | folder with the desktop app's records (`claude-code-sessions/`, `plan-usage-history.json`), when it is not found by itself |
| `CHAT_USAGE_WEEK_RESET` | one of your weekly resets, ISO time (`2026-01-05T19:00:00+00:00`), when the script says it assumed one |
| `CHAT_USAGE_5H_USD`, `CHAT_USAGE_WEEK_USD` | your plan's fallback size of a full window |

Model prices are in `PRICES` in `scripts/usage_core.py`; a new model must be added there (unknown models count as Opus).

## Limits

- Only chats on this computer. Use on the web, a phone or another computer is not seen but fills the same limit.
- Transcripts of deleted chats are gone.
- The files it reads are internal to Claude Code and can change with an update.

## Rules

- Read-only. From the app's session files use only id, title, transcript id, parent chat, creation time and archived flag; never print
  other fields.
