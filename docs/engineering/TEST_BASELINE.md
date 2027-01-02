# Test Baseline (Phase 0 — `3bdb0d9`)

- **Test framework:** `pytest` (global Python 3.14.2; note `.venv` does not include `pytest`).
- **Baseline result (prior verified run at `3bdb0d9`):** **242 passed, 0 failed** in `56.32s`.
- **Command convention (Windows):**
  ```powershell
  python -m pytest tests -q --tb=short --basetemp="C:\Users\khaled Rabbah\.gemini\antigravity\brain\32ba9ed5-89c7-447c-bc62-ed2bc69279d3\scratch\pt_run"
  ```
- **Test suite footprint:** 45 files, 4,446 LOC under `tests/`.
- **Build smoke test baseline (`3bdb0d9`):** `dist\ANIMUSVAULT\ANIMUSVAULT.exe` (`24.82 MB`), `Alive: True | Title: 'ANIMUSVAULT' | Bridge9898: True`.
- **CI gates (`.github/workflows/ci.yml`):** AST syntax check, dependency boundary check (0 lower→`ui/`, 0 `engine`→`bridge`), `node --check` on extension JS, pytest suite.
