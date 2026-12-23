# What was tested

Checked 2026-12-23 on Windows 11 with Python 3.14.

| Test | Result |
|---|---|
| `tests/`: both chat skills on a made-up chat, with and without the desktop app's records | pass |
| `chat-usage` on 2 real chats: same percentages as the version in daily use | pass |
| `chat-review` on 2 real chats: digest of one, report page of the other (29 blocks add up to the chat total) | pass |
| Plugin install into an empty Claude Code 2.1.333 configuration | pass |

The four skills have been in use in Claude Code; the texts here were made general afterwards.

**Not tested:** the general versions of `llm-council` and `experiment-storage` in a real task; the model pass of `chat-review` from this
repository; setup by an agent from the Git link; Codex, Gemini CLI, Antigravity, Cursor; macOS and Linux.

`chat-usage` and `chat-review` read Claude Code's own files, so they do not work on chats of other agents. The other two are plain
instructions.
