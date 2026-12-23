# Setup, for the agent

You were given the link to this repository and asked to set it up.

1. **Get the files.** Clone the repository to a temporary folder outside the project, or download it.
2. **Choose the skills.** The user named some: take those. Otherwise take all that work in your agent (table in [README.md](README.md)).
   `chat-review` always goes together with `chat-usage`.
3. **Copy each folder `skills/<name>`** into the skills folder of your agent. Use the one for all projects unless the user asks for one project.

   | Agent | All projects | This project |
   |---|---|---|
   | Claude Code | `~/.claude/skills/` | `.claude/skills/` |
   | Codex, Gemini CLI, Antigravity CLI, Cursor | `~/.agents/skills/` | `.agents/skills/` |
   | Any other | your skills folder, or `~/.agents/skills/` | `.agents/skills/` |

   A folder with the same name exists: show the difference and ask before replacing it.
   If the write is refused, say which folder to allow and stop.
4. **Check** (only for `chat-usage` and `chat-review`; Python 3.10 or newer, on some systems the command is `python3`):
   `python <skills folder>/chat-usage/scripts/chat_usage.py --help` and
   `python <skills folder>/chat-review/scripts/review_digest.py --help` print their usage.
5. **Tell the user** what was copied and where, that a new session may be needed to see the skills, and one example question per skill.

Limits: during setup change only the skills folder. Do not touch global settings, permissions or hooks, and do not read the user's chats.

**Undo:** delete the copied folders.

**Claude Code as a plugin** (all skills, all projects):

```
/plugin marketplace add <the repository link>
/plugin install general-agent-skills@general-agent-skills
```
