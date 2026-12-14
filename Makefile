.PHONY: gate lint test demo regles install-skills

gate: lint test demo  ## La porte du projet : ruff, pytest, et lgaudit sur ses propres exemples

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest

demo:  ## Le scénario de migration : main propre, cassante fermée (1), additive ouverte (0)
	demo/scenario_migration/generer.sh > /dev/null
	uv run lgaudit check demo/scenario_migration/depot --sans-reseau > /dev/null
	uv run lgaudit diff --base main --head cassante demo/scenario_migration/depot --sans-reseau > /dev/null; test $$? -eq 1
	uv run lgaudit diff --base main --head additive demo/scenario_migration/depot --sans-reseau > /dev/null
	uv run lgaudit check . --sans-reseau > /dev/null
	@echo "demo : porte attendue sur chaque exemple"

regles:  ## Régénère docs/regles.md depuis le catalogue
	uv run lgaudit rules --format markdown > docs/regles.md

install-skills:  ## Copie les skills dans Claude Code et Pi
	mkdir -p $(HOME)/.claude/skills $(HOME)/.pi/agent/skills
	cp -r skills/lgaudit-expliquer skills/lgaudit-auditer $(HOME)/.claude/skills/
	cp -r skills/lgaudit-expliquer skills/lgaudit-auditer $(HOME)/.pi/agent/skills/
