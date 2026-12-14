# Rapport de la session de construction de lgaudit v0.1

Session du 2026-12-14 au 2026-12-15. Ce document dit ce qui est vert, ce qui ne l'est pas, ce qui a changé par rapport à la spécification, et comment lancer la démo.

## État : tout le périmètre v0.1 est livré

| Attendu | État | Preuve |
|---|---|---|
| `lgaudit check` sur un projet privé et sur un dépôt public, rapport Markdown FR avec partie PO/DPO et diagramme Mermaid | Fait | `demo/public/rapport-agents-from-scratch.md` ; rapport du projet privé dans `demo/prive/` (non publié, ignoré par git) |
| `lgaudit diff` sur `demo/scenario_migration/` : porte fermée en version cassante, ouverte en version additive | Fait | `make demo`, `tests/test_demo.py`, job `action` de la CI |
| Les 23 règles de la spécification, test positif et négatif pour chacune ; pytest et ruff verts | Fait (+ LGA001 et LGA002 pour les dérogations) | 131 tests, ruff propre, CI verte sur Python 3.11, 3.12, 3.13 |
| Skills `lgaudit-expliquer` et `lgaudit-auditer` installées pour Claude Code et Pi ; `lgaudit-expliquer` lancée dans Pi avec Mistral | Fait, avec un écart (voir plus bas) | `demo/pi-mistral/` |
| Dépôt public MIT, README EN, README.fr.md, docs/regles.md, docs/demo.md, action.yml, CI verte, tag v0.1.0 | Fait | https://github.com/andrami-pro/lgaudit |
| Ce rapport | Fait | |

Rien n'a été coupé : LGA501 (dépendances), la famille présence et la skill `lgaudit-auditer` sont livrées.

## Résultats, tels que sortis des commandes

Tests et qualité (local et CI) :

```
$ make gate
All checks passed!
131 passed in 0.65s
demo : porte attendue sur chaque exemple
```

Scénario de migration :

```
$ lgaudit diff --base main --head cassante demo/scenario_migration/depot --sans-reseau     # code 1
BLOQUANT LGA101 Nœud supprimé ou renommé
  Le nœud « valider » a été supprimé ou renommé (renommé en « approuver » ?). Des fils peuvent être en pause sur ce nœud (interruption).
BLOQUANT LGA102 Clé d'état supprimée ou renommée
  La clé d'état « commentaire » (EtatDemande) a été supprimée ou renommée.
Porte fermée : 2 constat(s) bloquant(s), 0 avertissement(s), 0 dérogation(s).

$ lgaudit diff --base main --head additive demo/scenario_migration/depot --sans-reseau     # code 0
Porte ouverte : 0 constat bloquant, 1 avertissement(s), 1 dérogation(s).

$ lgaudit check demo/scenario_migration/depot --sans-reseau                                  # code 0
Porte ouverte : 0 constat bloquant, 0 avertissement(s), 0 dérogation(s).
```

Dépôt public `langchain-ai/agents-from-scratch` (MIT, révision `603fc7a`), choisi parce qu'il est officiel (cours LangChain), sous licence ouverte, et qu'il utilise `interrupt()` pour la validation humaine avec un checkpointer fourni par LangGraph Platform :

```
$ lgaudit check demo/public/agents-from-scratch                                              # code 1
Porte fermée : 7 constat(s) bloquant(s), 27 avertissement(s), 0 dérogation(s).
```

Bloquants : LGA201 ×3 (outil exécuté dans la même boucle que `interrupt()` dans `interrupt_handler`, vérifié à la main dans le code), LGA301 ×2 (`email`, `email_input`), LGA302 ×1 (pas de `checkpointer.ttl`, vérifié contre la documentation LangSmith actuelle), LGA501 ×1 (`langchain-core 0.3.63`, avis critique CVE-2025-68664, gravité confirmée par OSV/GHSA). Avertissements : LGA501 ×7, LGA203 ×6, LGA401 ×4, LGA405 ×4, LGA204 ×3, LGA303, LGA402, LGA602.

Projet LangGraph privé (text-to-SQL avec validation humaine), audité en lecture seule, laboratoire pédagogique exclu par une configuration locale :

```
Porte ouverte : 0 constat bloquant, 2 avertissement(s), 0 dérogation(s).
```

Les deux avertissements sont réels : traces LangSmith prévues sans masquage (LGA303), boucle d'autocorrection sans `recursion_limit` explicite (LGA405). La validation humaine est bien placée avant l'exécution de la requête : aucun LGA201.

## Écarts et décisions prises pendant la session

- **Mistral dans Pi** : le premier essai, avec `mistralai/mistral-medium-3-5` via OpenRouter, a été refusé par OpenRouter (erreur 402, crédit insuffisant). La skill a tourné avec `mistralai/mistral-large-4-1t-a52b` servi par le fournisseur NVIDIA de Pi : c'est toujours un modèle Mistral, chez un autre hébergeur. Relecture de la sortie : l'explication et la correction principale sont justes ; l'« alternative plus courte » qu'elle propose ne marcherait pas (noté dans `demo/pi-mistral/README.md`).
- **Faux positifs corrigés après le premier passage sur le dépôt public** : des fonctions pures prises pour des envois (`parse_email`, `format_email_markdown`), des appels de modèle pris pour des appels d'outils (`llm_with_tools.invoke`), des écritures en mémoire à clé (`store.put`) comptées comme sensibles, LGA302 répété pour chaque graphe déployé, une clé d'état partagée signalée quatre fois. Chaque correction a un test.
- **Faux négatif corrigé** : un effet de bord placé dans la même boucle qu'`interrupt()` (rejoué au tour suivant) n'était pas vu ; il l'est maintenant (`precede` gère les boucles et `continue`).
- **TTL de LangGraph Platform** : seule `checkpointer.ttl` compte comme purge (`store.ttl` ne purge pas les points de reprise), d'après la documentation actuelle.
- **Historique git** : avant la première publication, les commits ont été réécrits avec l'adresse noreply de GitHub du compte, et la spécification ne cite plus de chemins locaux privés.
- **Pas de publication PyPI**, comme décidé. Installation : `pip install "lgaudit[deps] @ git+https://github.com/andrami-pro/lgaudit"`.

## Limites connues

- Lecture statique : un graphe construit dynamiquement peut être incomplet ; l'inconnu ne produit jamais de constat bloquant. `--import` est testé avec un graphe simulé, pas encore sur un projet réel avec ses dépendances.
- Effets de bord et données personnelles reconnus par leur nom : il reste des faux positifs possibles (par exemple `df.query` compté comme requête) et des oublis.
- LGA203 peut viser le même appel que LGA201 : deux angles du même risque, à regrouper peut-être dans une version suivante.
- Les règles LGA401 et LGA405 signalent toute boucle agent ↔ outils classique ; à calibrer pendant un pilote.

## Démo

Script minuté : [docs/demo.md](docs/demo.md). Préparation :

```bash
uv sync --all-extras
demo/scenario_migration/generer.sh
demo/public/cloner.sh
uv run lgaudit check demo/public/agents-from-scratch --sans-reseau
uv run lgaudit diff --base main --head cassante demo/scenario_migration/depot --sans-reseau
uv run lgaudit diff --base main --head additive demo/scenario_migration/depot --sans-reseau
```

## Suites possibles

1. Piloter en avertissement sur un dépôt réel pendant deux semaines, noter les faux positifs, puis choisir les règles qui ferment la porte.
2. Regrouper LGA201 et LGA203 quand ils visent le même appel.
3. Essayer `--import` sur un projet réel et sur des graphes `create_agent`.
