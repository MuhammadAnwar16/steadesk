# Steadesk evals

Real tasks, run by the real agent against a real model, checked automatically.
Use the numbers to decide whether a change helped: run the suite before and
after, and compare success rate, steps and cost.

## Run it

```bash
uv run python -m evals.run --list                                  # what would run here
uv run python -m evals.run --model claude-haiku-5-5 --tasks "files-*" --budget 0.25
uv run python -m evals.run --model claude-sonnet-5-5 --repeat 3 --label "baseline"
```

Every run makes real API calls billed to your key. The command shows the plan
and asks before it starts (`--yes` skips the question). Two limits keep spend
bounded:

- `--budget 0.25` stops any single run once it reaches $0.25.
- `--max-total 5` stops the whole suite at $5.

Each task runs in a fresh temp folder and the agent is told to stay in it.
Actions that change something are approved automatically and listed in the
results. Use `--approve ask` to confirm each one yourself. Commands on the
never-run list are refused as usual.

Desktop tasks move your real mouse and keyboard, so they only run with
`--include-desktop` or `--category desktop`. Close other windows first.

## Output

`evals/results/<time>-<model>/` holds:

- `runs.jsonl`: one line per run, with checks, answer, error, steps, tokens,
  cost, time and the actions approved.
- `summary.md` and `summary.json`: the per-task table and the overall numbers.
- `logs/<task>-<n>.log`: the agent's debug output for each run.

Every invocation also adds a line to `evals/results/history.csv`. That file is
kept in git, so results can be compared over time. `--label` names a line, for
example `--label "screenshots 1280px"`. `--update-readme` writes the summary
into the project README between the eval markers.

The success rate is the mean of the per-task rates, so a task run more often
doesn't count more. Publish numbers from `--repeat 3` or more, because one
run per task is noisy.

## Add a task

Create `evals/tasks/<id>.yaml`:

```yaml
title: Rename a file
category: files            # files | shell | excel | web | desktop
platforms: [any]           # any | macos | windows
max_steps: 8
setup:
  - write_file: {path: draft.txt, content: "Quarterly plan v3"}
prompt: >
  In the folder {workdir}, rename draft.txt to final.txt.
checks:
  - file_absent: draft.txt
  - file_equals: {path: final.txt, text: "Quarterly plan v3"}
```

**Setup steps** (`setup_steps.py`):

- `write_file`: text content, or `size_kb`, with optional `days_old`.
- `mkdir`
- `xlsx`: sheets of rows.
- `csv`

**Checks** (`checks.py`):

- Files: `file_exists`, `file_absent`, `file_contains`, `file_not_contains`, `file_equals`, `file_lines`, `file_count`.
- Data: `json_equals`, `csv_rows`.
- Workbooks: `xlsx_cell`, `xlsx_sheet_exists`.
- Final answer: `answer_contains`, `answer_matches`.

`xlsx_cell` works on formula cells too: it computes simple SUM, AVERAGE, MIN,
MAX and COUNT itself, because openpyxl saves formulas without a cached value.

Then add a reference solution for the task in `tests/test_evals.py`. The test
checks that the task is fair: its checks must fail on the starting files and
pass once the solution has run. It needs no API key:

```bash
uv run python -m pytest tests/test_evals.py -q
```
