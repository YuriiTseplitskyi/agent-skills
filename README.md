# agent-skills

General skills for coding agents: Claude Code, Codex, Gemini CLI, Antigravity, Cursor (now Grok Build) and any agent that reads Markdown files. Take
all of them or one.

| Skill | You get |
|---|---|
| [chat-review](skills/chat-review/SKILL.md) | a report of one chat: what was decided, by whom, what the subagents did, what is still open |
| [chat-usage](skills/chat-usage/SKILL.md) | how much of the usage limits one chat used, and what in it used them |
| [llm-council](skills/llm-council/SKILL.md) | a decision looked at by 3 or 5 independent agents, then a short recommendation; you choose |
| [experiment-storage](skills/experiment-storage/SKILL.md) | one clear folder per ML experiment instead of scattered outputs |

## In your agent

| | Claude Code | Codex | Gemini CLI | Antigravity | Cursor (Grok Build) | Other |
|---|---|---|---|---|---|---|
| chat-review | full | full | full, cost in tokens | from a written transcript | from `grok export` | from an export |
| chat-usage | % of the limits | % of the limits | tokens | its own `/usage` | its own `/usage` | its own command |
| llm-council | yes | yes | yes | yes | yes | yes, with or without subagents |
| experiment-storage | yes | yes | yes | yes | yes | yes |

What was tested and what comes from the docs: [docs/agents.md](docs/agents.md).

`chat-review` needs `chat-usage` next to it. Both only read the chat files on your computer and send nothing anywhere; the report page
loads one web font.

## Connect it

Give your agent the link to this repository and say one of:

> Set this up for me, for all projects.

> Install only llm-council from this repository.

It follows [SETUP.md](SETUP.md). Then ask in your own words:

> What happened in the chat "Garden planner"?

> How much of my weekly limit did this chat use?

> Which of these two laptops should I buy? Ask the council.

## Related

- [agent-chat-manager](https://github.com/YuriiTseplitskyi/agent-chat-manager): one chat that runs all the others.
- [agent-scheduled-tasks](https://github.com/YuriiTseplitskyi/agent-scheduled-tasks): recipes for tasks on a schedule.

## Test

Python 3.10+, no packages to install:

```
python -m unittest discover tests
```

## Licence

[MIT](LICENSE)
