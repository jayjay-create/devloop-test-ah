<!-- devloop: 0.242.0 1664125 -->
# Environment

The program needs Python 3 and nothing else. No services have to be started.

- Run: `python3 ausgaben.py beispiel.csv`
- One year alone: `python3 ausgaben.py beispiel.csv --jahr 2026`
- With the sums over all printed months: `python3 ausgaben.py beispiel.csv --gesamt`
- The numbers as CSV (not together with `--gesamt`):
  `python3 ausgaben.py beispiel.csv --csv`
- The months from newest to oldest, also with `--csv`:
  `python3 ausgaben.py beispiel.csv --neueste`
- Unit tests: `python3 -m unittest`
- Once after cloning, for the checks: `make setup` installs `ruff` and `mypy`
  into `.venv/`.
- All checks: `make check`. They also need `gitleaks` on the search path
  (`brew install gitleaks`).
- After a change of `requirements-dev.txt`: `make setup` again.

## Language

language: German
language-recorded: 2026-12-20

