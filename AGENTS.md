# agent-skills

General skills for coding agents, one folder each in `skills/`.

- Asked to set this up, connect or install it: follow [SETUP.md](SETUP.md).
- Asked to use one of the skills right away: read its `SKILL.md` and follow it.
- Asked to change it: the content lives only in `skills/`. `CLAUDE.md`, `GEMINI.md` and `.claude-plugin/` only point to it.
  Run `python -m unittest discover tests` after a change to a script. Keep every skill usable in every agent: what one agent lacks gets a way
  around in the skill's text, and a row in [docs/agents.md](docs/agents.md).
- Never commit a user's data: chat reports, transcripts, names, addresses, tokens.
