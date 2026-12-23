---
name: chat-usage
description: How much of the usage limits one agent chat (session) used - percent of the 5-hour and weekly limits for Claude Code and Codex, tokens for Gemini CLI, the agent's own usage command elsewhere - split into the main chat and each subagent. Use when the user asks how much of the limit a chat or task used, what ate the limit, or wants to compare chats by use. Read-only. Not for the account's live total and not for dollar costs.
---

# Chat usage

| Agent | What you get | From |
|---|---|---|
| Claude Code | % of the 5-hour and weekly limit, per window, day, model and subagent | its transcripts, calibrated by the desktop app's usage history |
| Codex | % of the 5-hour and weekly limit, tokens, per window and subagent | the limit readings Codex saves after each request |
| Gemini CLI | tokens per chat and subagent; no % of a limit | its session files; limits: `/stats model` |
| Antigravity | no script | `/usage` in the chat, `agy usage` in a terminal: the whole account, not one chat |
| Cursor (Grok Build) | no script | `/usage` in the chat |
| Any other | no script | the agent's own usage command or page |

For the last three rows: run or ask the user to run the command before and after the work. The difference is the chat's use only when nothing
else ran in between; say so.

## Steps

Needs Python 3.10 or newer, no packages. `<skill>` is this skill's folder.

1. **Name the chat(s).** Any of:
   - its id: `local_…` of the Claude desktop app, or the uuid in the transcript's file name (Codex shows it in `/status`);
   - a task ID (`ABC-12`): matches chat titles that start with it;
   - words of the title, quoted. A chat without a title goes by its first message.
2. **Run** (reads the last 35 days, up to half a minute):
   ```bash
   python <skill>/scripts/chat_usage.py <ref> [<ref> ...] [--agent auto|claude|codex|gemini] [--children] [--days 35] [--json]
   ```
   `auto` searches every agent found on this computer. `--children` (Claude Code) adds the chats this one started.
3. **Report** in the user's language:
   - the total: `X % of a 5-hour limit` (100 % = one full window; a chat over several windows can pass 100 %) and `Y % of a weekly limit`,
     or the tokens when there is no %;
   - the windows where the chat mattered most, and limit stops it took part in;
   - main chat vs subagents when subagents are a large share.
   Repeat the notes under the tables and every WARNING line.
4. Not found, or many matches: say so and ask for the task ID or the id.

## How it counts

**Claude Code.** Each request is weighted by its API-equivalent price per token (cache included). A 5-hour window starts at the first request after the
previous one ended, or is taken from a limit stop. Its size comes from the app's usage history, or from the spend up to a stop. With neither, a
constant is used and the script prints a WARNING. The weekly reset comes from the latest weekly stop; with none, the script assumes Monday and
prints a WARNING.

**Codex.** Every rise of the used % is split between the requests made since the rise before it, by their tokens. Readings go in steps of 1 %, so a
chat can be off by about 1 point.

**Both.** Use on the web, a phone or another computer fills the same limit but is not seen here, so a chat's share can be a little too high.

## Settings (environment variables, all optional)

| Variable | Use |
|---|---|
| `CODEX_HOME`, `GEMINI_CLI_HOME` | the agents' own variables, when their folder was moved |
| `CLAUDE_APP_DATA` | folder with the Claude desktop app's records (`claude-code-sessions/`, `plan-usage-history.json`), when it is not found by itself |
| `CHAT_USAGE_WEEK_RESET` | Claude Code: one of your weekly resets, ISO time (`2026-01-05T19:00:00+00:00`) |
| `CHAT_USAGE_5H_USD`, `CHAT_USAGE_WEEK_USD` | Claude Code: your plan's fallback size of a full window |

Claude model prices are in `PRICES` in `scripts/usage_core.py`; add a new model there (unknown models count as Opus).

## Limits

- Only chats on this computer; deleted chats are gone.
- The files are internal to each agent and can change with an update. A new agent is one more reader in `scripts/sources.py`.

## Rules

- Read-only. Use only what the count needs; never print other fields of the agents' files.
