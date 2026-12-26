# Working on this bot

Read `BOT_MEMORY.md` before planning changes. For a new failure report, inspect the newest `artifacts/runs/*/summary.json`, `events.jsonl` and relevant screenshots before asking the user what happened. The run summaries and `artifacts/bot_memory.json` are local and may contain newer evidence than this file.

Make navigation and combat fixes generic across the 13 zones. Preserve the user's Brave background workflow and the rule that the user selects each zone. Use focused tests and run `python -m unittest discover -s tests -q` after code changes. If evidence is incomplete, state the remaining uncertainty plainly.
