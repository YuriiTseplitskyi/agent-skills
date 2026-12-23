# Setup, for the agent

You were given the link to this repository and asked to set it up.

1. **Get the files.** Clone the repository to a temporary folder outside the project, or download it.
2. **Choose the skills.** The user named some: take those. Otherwise take all four.
   `chat-review` always goes together with `chat-usage`.
3. **Copy each folder `skills/<name>`** into the skills folder of your agent. Use the one for all projects unless the user asks for one project.

   | Agent | All projects | This project |
   |---|---|---|
   | Claude Code | `~/.claude/skills/` | `.claude/skills/` |
   | Codex | `~/.agents/skills/` | `.agents/skills/` |
   | Gemini CLI, Antigravity CLI | `~/.agents/skills/` | `.agents/skills/` |
   | Cursor (Grok Build) | `~/.agents/skills/` | `.agents/skills/` |
   | Any other | your skills folder, or `~/.agents/skills/` | `.agents/skills/` |

   A folder with the same name exists: show the difference and ask before replacing it.
   If the write is refused, say which folder to allow and stop.
   No skills support: skip the copy, keep the clone, and read `skills/<name>/SKILL.md` directly.
4. **Check** (only for `chat-usage` and `chat-review`; Python 3.10 or newer, on some systems the command is `python3`):
   `python <skills folder>/chat-usage/scripts/chat_usage.py --help` and
   `python <skills folder>/chat-review/scripts/review_digest.py --help` print their usage.
5. **Tell the user** what was copied and where, that a new session may be needed to see the skills, what your agent gets from each skill (table
   "In your agent" in [README.md](README.md)), and one example question per skill.

Limits: during setup change only the skills folder. Do not touch global settings, permissions or hooks, and do not read the user's chats.

**Undo:** delete the copied folders.

**Gemini CLI from Git:** `gemini skills install <the repository link> --path skills/<name>`, once per skill.

**Claude Code as a plugin** (all skills, all projects):

```
/plugin marketplace add <the repository link>
/plugin install general-agent-skills@general-agent-skills
```
