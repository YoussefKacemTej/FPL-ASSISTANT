# Convenience targets (Git Bash / macOS / Linux). Windows PowerShell users: run the commands directly.
.PHONY: run test lint fmt types clean package theme fixtures

run:      ; streamlit run app.py
test:     ; python -m pytest --cov
lint:     ; ruff check . && ruff format --check .
fmt:      ; ruff check . --fix && ruff format .
types:    ; mypy
theme:    ; python scripts/sync_theme.py
fixtures: ; python scripts/record_fixtures.py
package:  ; python scripts/package.py
clean:
	rm -rf dist .pytest_cache .ruff_cache .mypy_cache .coverage htmlcov
	find . -name __pycache__ -type d -not -path "./.venv/*" -prune -exec rm -rf {} +
