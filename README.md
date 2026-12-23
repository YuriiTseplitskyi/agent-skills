# agent-skills

General skills for coding agents. Take all of them or one.

| Skill | You get | Works in |
|---|---|---|
| [chat-review](skills/chat-review/SKILL.md) | a report of one chat: what was decided, by whom, what the subagents did, what is still open | Claude Code |
| [chat-usage](skills/chat-usage/SKILL.md) | how many percent of the 5-hour and weekly limits one chat used, and what in it used them | Claude Code |
| [llm-council](skills/llm-council/SKILL.md) | a decision looked at by 3 or 5 independent agents, then a short recommendation; you choose | any agent, best with subagents |
| [experiment-storage](skills/experiment-storage/SKILL.md) | one clear folder per ML experiment instead of scattered outputs | any agent |

`chat-review` needs `chat-usage` next to it. Both only read the chat files on your computer and send nothing anywhere; the report page
loads one web font.

## Connect it

Give your agent the link to this repository and say one of:

> Set this up for me, for all projects.

> Install only llm-council from this repository.

It follows [SETUP.md](SETUP.md). What was tested: [docs/agents.md](docs/agents.md).

Then ask in your own words:

> What happened in the chat "Garden planner"?

> How much of my weekly limit did this chat use?

> Which of these two laptops should I buy? Ask the council.

## Related

- [agent-chat-manager](https://github.com/YuriiTseplitskyi/agent-chat-manager): one chat that runs all the others.
- [agent-scheduled-tasks](https://github.com/YuriiTseplitskyi/agent-scheduled-tasks): recipes for tasks on a schedule.

## Licence

[MIT](LICENSE)
