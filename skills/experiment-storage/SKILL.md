---
name: experiment-storage
description: Where and how to store ML experiment outputs - one folder per experiment named <task>-<model-or-version>-<variant>-<YYYYMMDD> with images/, metadata/, metrics/, configs/ and logs/, the same path locally and on the training server. Use before any training, fine-tuning, inference, evaluation, threshold sweep or dataset build that writes results, when choosing an output or log path, when moving or cleaning experiment folders, or when asked how experiments are stored, even if the user only says "run it" or "save the results".
---

# Experiment storage

Every run that produces results gets its own experiment folder. Nothing goes into ad-hoc dump folders.

## Roots

The project's instruction file (`CLAUDE.md`, `AGENTS.md`) names its roots:

- the local root;
- the remote root on the training server, if there is one;
- where weights worth keeping go (a bucket or registry).

Never guess a root. If they are missing, ask before the first run and add them to that file, not here.

## Layout

```text
<root>/<project>/<task>-<model-or-version>-<variant>-<YYYYMMDD>/
├── images/      generated images only
├── metadata/    run description, inputs, code version, monitor-handoff.md
├── metrics/     metrics json/csv
├── configs/     config snapshots, data yamls
└── logs/        stdout/stderr logs
```

- Name: lowercase letters, digits and hyphens; `unknown` for a part that does not apply.
- The same `<project>/<experiment-name>` path locally and on the server.
- Large shared inputs (built datasets) may live outside; `metadata/` then records their absolute path.

Example: `experiments/<project>/tile-map-v3-random300-20260710/images/`.

## With a training server

- Heavy compute runs on the server. Images, frames, videos, datasets and weights stay in the remote experiment folder.
- Locally keep code, configs, metadata, metrics and logs. Big files are local only while the task needs them.
- When the task ends: copy the big files still needed to the server, confirm the copy and the metadata needed to recreate them, then
  delete the local copies and say what was moved where.

Without a server everything stays under the local root, in the same layout.

## Forbidden

- New output in `output/`, `run/` or the repository root.
- Generated images inside a code checkout.
- Source or input images mixed into `images/`.

## Long-running jobs

Logs go to `logs/`. A note for whoever checks the job later (process id, log path, expected outputs, how to resume) goes to
`metadata/monitor-handoff.md`.

## Weights

Copy a checkpoint worth keeping to the project's weights location before any server cleanup.

## Check after a change

- `metadata/` names the right code, inputs, weights and output folder.
- After moving an experiment, the absolute paths in its metadata and reports are updated.
