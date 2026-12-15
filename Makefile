.PHONY: gate lint test demo regles install-skills

gate: lint test demo  ## La porte du projet : ruff, pytest, et lgpact sur ses propres exemples

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	uv run pytest

demo:  ## Le scénario de migration : main propre, cassante fermée (1), additive ouverte (0)
	demo/scenario_migration/generer.sh > /dev/null
	uv run lgpact check demo/scenario_migration/depot --sans-reseau > /dev/null
	uv run lgpact diff --base main --head cassante demo/scenario_migration/depot --sans-reseau > /dev/null; test $$? -eq 1
	uv run lgpact diff --base main --head additive demo/scenario_migration/depot --sans-reseau > /dev/null
	uv run lgpact check . --sans-reseau > /dev/null
	@echo "demo : porte attendue sur chaque exemple"

regles:  ## Régénère docs/regles.md (français) et docs/rules.md (anglais) depuis le catalogue
	uv run lgpact --lang fr rules --format markdown > docs/regles.md
	uv run lgpact --lang en rules --format markdown > docs/rules.md

install-skills:  ## Copie les skills dans Claude Code et Pi
	mkdir -p $(HOME)/.claude/skills $(HOME)/.pi/agent/skills
	cp -r skills/lgpact-explain skills/lgpact-audit skills/lgpact-create skills/lgpact-eval skills/lgpact-adopt skills/lgpact-change $(HOME)/.claude/skills/
	cp -r skills/lgpact-explain skills/lgpact-audit skills/lgpact-create skills/lgpact-eval skills/lgpact-adopt skills/lgpact-change $(HOME)/.pi/agent/skills/
