# Agents: what works, what was tested

Checked 2026-12-23. **Tested** = run by us. **Docs** = the official docs or the source code say so, we did not run it. **Not found** = the docs we
read do not mention it.

| | Claude Code | Codex | Gemini CLI | Antigravity CLI | Cursor (Grok Build) |
|---|---|---|---|---|---|
| Skill folder, one project | `.claude/skills/` (docs) | `.agents/skills/` (tested) | `.agents/skills/` (docs) | `.agents/skills/` (docs) | `.agents/skills/` (docs) |
| Chat files on the computer | `~/.claude/projects/` (tested) | `~/.codex/sessions/` (tested) | `~/.gemini/tmp/<project>/chats/`, kept 30 days (docs) | place not found | place not found |
| Export of a chat | not needed | `/export` (docs) | `/chat share chat.md` (docs) | not found: the agent writes the transcript | `grok export <id> chat.md` (docs) |
| Use of one chat | % of both limits (tested) | % of both limits (tested) | tokens (made-up chat only) | not found | not found |
| Limits of the account | app and `/usage` (docs) | `/status`, `/usage` (docs) | `/stats model`, requests per day (docs) | `/usage`, `agy usage` (docs) | `/usage` (docs) |
| Subagents for the council and the review | Agent tool (docs) | subagent threads (tested) | `generalist` (docs) | `self` (docs) | `general-purpose` (docs) |
| Headless command | `claude -p` (docs) | `codex exec` (tested) | `gemini -p` (docs) | `agy -p` (docs) | `grok -p` (docs) |

**Names changed in 2026.** Cursor's documentation now opens as Grok Build. Gemini CLI was replaced by Antigravity CLI for free and Google One
users on 2026-06-18; paid and enterprise access remains.

## What was tested

| Test | Claude Code | Codex CLI 0.167.0-alpha |
|---|---|---|
| Setup by the agent from a local copy of this repository | not run | pass |
| `chat-usage` on real chats | pass, 2 chats: same % as the version in daily use | pass, 16 chats: the shares add up to the rise Codex showed in each of 9 windows |
| `chat-review` on a real chat | digest and page: pass; model pass from this repository: not run | pass, model pass included |
| `chat-review` on a small made-up transcript | not run | pass |
| `llm-council`, small council | not run | pass: 3 separate subagents |
| `experiment-storage` in a real task | not run | not run |
| Plugin install into an empty configuration (version 0.1.0) | pass | not applicable |

`tests/` runs both chat skills on made-up chats of Claude Code, Codex and Gemini CLI and on transcripts (Markdown, JSON, plain text): pass.
Windows 11, Python 3.14, one run each. Codex ran with the user's normal configuration. All four skills come from daily use in Claude Code; the
texts here were made general afterwards.

**Not tested:** Gemini CLI, Antigravity, Cursor and Grok Build themselves; the Gemini CLI reader on a real chat (written from its source code);
a real export file of any agent; macOS and Linux.

## Sources

- Claude Code: [skills](https://code.claude.com/docs/en/skills), [plugins](https://code.claude.com/docs/en/plugins)
- Codex: [skills](https://learn.chatgpt.com/docs/build-skills), [settings](https://learn.chatgpt.com/docs/config-file/config-advanced),
  [commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli)
- Gemini CLI: [sessions](https://geminicli.com/docs/cli/tutorials/session-management/), [subagents](https://geminicli.com/docs/core/subagents/),
  [skills](https://geminicli.com/docs/cli/skills/), [source code](https://github.com/google-gemini/gemini-cli)
- Antigravity: [conversations](https://antigravity.google/docs/cli/conversations/), [plans and usage](https://antigravity.google/docs/plans),
  [subagents](https://antigravity.google/docs/subagents)
- Cursor, Grok Build: [sessions and export](https://docs.grok.com/build/features/sessions), [subagents](https://docs.grok.com/build/features/subagents),
  [skills](https://docs.grok.com/build/agents-window/skills)
