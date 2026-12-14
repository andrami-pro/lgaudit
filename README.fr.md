# lgaudit

**Audit et porte de CI pour les projets LangGraph existants.** lgaudit lit le code sans l'exécuter et ferme la porte de la CI quand un changement casserait les fils en cours, rejouerait un effet de bord après `interrupt()`, conserverait des données personnelles sans politique de purge ou dégraderait le graphe.

[English version](README.md) · [Règles](docs/regles.md) · [Démo en 5 minutes](docs/demo.md) · [Glossaire](GLOSSARY.md)

> **État : v0.1, prototype qui fonctionne, prêt à piloter.** Les règles sont déterministes et testées (un cas positif et un cas négatif pour chacune des 23 règles) et ont été lancées sur un vrai projet LangGraph public. lgaudit n'est pas encore éprouvé en production : on le pilote, on lit les constats, on remonte ce qui manque.

## Pourquoi

Une équipe qui a des agents LangGraph en production dispose d'outils pour **créer** un projet (skills et documentation officielles de LangChain) et pour **observer** après coup (LangSmith, Langfuse). Il lui manque un outil mûr et indépendant du fournisseur qui **audite le code et bloque la fusion** avant qu'un changement ne casse la production :

1. **Un nœud renommé ou une clé d'état supprimée casse les fils en cours.** Un fil en pause garde le nom de son prochain nœud et son état ; LangGraph n'épingle pas de version par fil.
2. **À la reprise, `interrupt()` rejoue le nœud depuis le début.** Ce qui est placé avant (paiement, envoi, requête facturée, appel d'outil) s'exécute deux fois (issues langgraph #9185 et #7417).
3. **Les points de reprise et les traces contiennent des données personnelles**, sans rétention ni masquage par défaut.
4. **Les signaux de qualité manquent en CI** : évals non branchées, télémétrie absente, versions vulnérables de `langchain*`/`langgraph*`.

lgaudit traduit ces risques en **23 règles déterministes** à code stable (`LGA201`), une **porte** (code de sortie 0 ouverte, 1 fermée, 2 erreur d'usage) et des rapports pour l'équipe technique comme pour le PO et le DPO.

## Installation

```bash
pip install "lgaudit[deps] @ git+https://github.com/andrami-pro/lgaudit"
# ou sans installer :
uvx --from "git+https://github.com/andrami-pro/lgaudit" lgaudit --help
```

Python 3.11 ou plus. lgaudit n'importe jamais le projet audité : ni ses dépendances ni ses secrets ne sont nécessaires. L'extra `deps` installe `pip-audit` pour la règle LGA501.

## Utilisation

```bash
lgaudit check                          # audit du dossier courant
lgaudit check chemin/du/projet --format markdown --sortie rapport.md
lgaudit diff --base origin/main        # comparaison de l'arbre de travail avec main : compatibilité + autres règles
lgaudit diff --base v1.2 --head v1.3   # deux révisions (extraites par git archive, l'arbre de travail n'est pas touché)
lgaudit rules                          # liste des règles
lgaudit explain LGA201                 # explication longue
```

Formats : `terminal` (défaut), `markdown` (rapport en français : partie technique, partie « Pour le PO et le DPO », diagramme Mermaid de chaque graphe avec les nœuds touchés en couleur), `json` (schéma stable, `"schema": 1`), `sarif` (onglet sécurité de GitHub ou GitLab). Plusieurs à la fois : `--rapport sarif=lgaudit.sarif --rapport markdown=lgaudit.md`.

Autres options : `--config FICHIER`, `--exclure MOTIF`, `--sans-reseau` (LGA501 « non vérifié », jamais un faux vert), `--sans-dependances`, `--import` (complète le modèle en important les graphes compilés : **exécute** le code du projet, seulement sur demande).

## Ce qui est vérifié

| Famille | Règles | Bloquantes par défaut |
|---|---|---|
| Compatibilité (`diff` seulement) | LGA101 nœud supprimé ou renommé · LGA102 clé d'état supprimée · LGA103 type rétréci ou clé devenue obligatoire · LGA104 réducteur changé · LGA105 arête retirée vers un nœud qui interrompt | 101 à 104 |
| Rejeu | LGA201 effet de bord avant `interrupt()` (ou dans la même boucle) · LGA202 interruption sans checkpointer · LGA203 effet sans clé d'idempotence · LGA204 effet sensible sans approbation humaine en amont | 201, 202 |
| Données personnelles | LGA301 clé personnelle persistée sans purge · LGA302 checkpointer persistant sans rétention (dont LangGraph Platform sans `checkpointer.ttl`) · LGA303 traces sans masquage · LGA304 résultat brut dans un journal | 301, 302 |
| Hygiène du graphe | LGA401 cycle sans compteur · LGA402 nœud inaccessible · LGA403 nœud sans chemin vers END · LGA404 arête conditionnelle sans `path_map` · LGA405 graphe cyclique sans `recursion_limit` | aucune |
| Dépendances | LGA501 version de `langchain*`/`langgraph*` touchée par un avis connu (pip-audit ; bloquant si critique) | critique seulement |
| Présence | LGA601 aucun jeu d'évaluation · LGA602 évals absentes de la CI · LGA603 aucune télémétrie · LGA604 modèle codé en dur | aucune |

Texte complet de chaque règle, correction comprise : [docs/regles.md](docs/regles.md).

## Exemple : le cours officiel `agents-from-scratch`

lgaudit a été lancé sur [`langchain-ai/agents-from-scratch`](https://github.com/langchain-ai/agents-from-scratch) (MIT, révision `603fc7a`), un cours officiel de LangChain : un assistant e-mail qui demande une validation humaine par `interrupt()` et se déploie sur LangGraph Platform. Rapport archivé : [demo/public/rapport-agents-from-scratch.md](demo/public/rapport-agents-from-scratch.md). Les constats les plus parlants :

- **LGA201** : dans `interrupt_handler`, `tool.invoke` s'exécute dans la même boucle `for tool_call in ...` que `interrupt()`. Si le modèle propose deux appels d'outils à valider dans le même message, le premier (par exemple `write_email`) repart quand le nœud reprend pour la deuxième validation.
- **LGA302 / LGA301** : `langgraph.json` ne configure pas `checkpointer.ttl`, et l'état porte `email_input`.
- **LGA501** : le lockfile épingle `langchain-core 0.3.63`, touché par un avis critique de sérialisation (CVE-2025-68664).

Ce sont des constats sur un dépôt pédagogique, pas une critique : ils montrent ce que les règles voient sur du vrai code.

## Configuration

`[tool.lgaudit]` dans `pyproject.toml`, ou un fichier `lgaudit.toml` :

```toml
[tool.lgaudit]
exclure = ["notebooks/**"]
cles_sensibles = ["matricule", "numero_agent"]   # noms de clés personnelles en plus (LGA301)

[tool.lgaudit.gravites]
LGA204 = "bloquant"        # bloquant | avertissement | desactivee

[[tool.lgaudit.derogations]]
regle = "LGA402"
endroit = "valider"         # fichier, fichier:ligne, nœud, clé d'état ou motif de fichier
justification = "Ancien nœud gardé pour les fils en pause ; à retirer après le 2027-01-31."
auteur = "équipe agents"
date = "2026-12-14"
```

Une dérogation sans justification est elle-même un constat bloquant (LGA001) ; une dérogation qui ne couvre plus rien est signalée (LGA002). Chaque rapport affiche les dérogations appliquées et leur justification.

## Intégration continue

GitHub Actions, GitLab CI et pre-commit : voir les exemples du [README anglais](README.md#ci). L'action `andrami-pro/lgaudit@v0` compare la pull request à sa branche cible, écrit le rapport Markdown dans le résumé du job et publie le SARIF dans l'onglet sécurité.

## Skills pour agents de code

`skills/` contient deux skills au format `SKILL.md`, commun à Claude Code et à Pi, donc utilisables avec n'importe quel fournisseur de modèle, Mistral compris :

- `lgaudit-expliquer` : prend un constat, l'explique en français à partir du vrai code, propose un correctif minimal et une dérogation prête à remplir, ne modifie rien sans accord ;
- `lgaudit-auditer` : lance l'audit et parcourt les constats avec l'utilisateur.

`make install-skills` les copie dans `~/.claude/skills/` et `~/.pi/agent/skills/`. Une exécution de `lgaudit-expliquer` dans Pi avec un modèle Mistral est archivée dans [demo/pi-mistral/](demo/pi-mistral/).

## Décisions

- [ADR 0001](docs/adr/0001-regles-deterministes-sans-modele.md) : les règles sont du code déterministe ; le modèle ne fait qu'expliquer.
- [ADR 0002](docs/adr/0002-auditer-et-garder-pas-creer.md) : lgaudit audite et garde, il ne crée pas ; pour créer, [`langchain-ai/langchain-skills`](https://github.com/langchain-ai/langchain-skills).
- [ADR 0003](docs/adr/0003-lecture-statique-par-defaut.md) : le code est lu, pas exécuté, sauf `--import`.

## Limites

- Lecture statique : un graphe très dynamique peut être incomplet. Ce qui n'est pas résolu est marqué inconnu et ne produit **jamais** de constat bloquant ; `--import` peut compléter.
- Effets de bord et données personnelles sont reconnus à leur nom dans le code (vocabulaires français et anglais, extensible pour les données personnelles) : il y aura des faux positifs et des oublis, d'où les dérogations.
- LGA501 a besoin du réseau (pip-audit interroge PyPI et OSV). Sans réseau, le constat dit « non vérifié ».
- Les graphes préconstruits (`create_react_agent`, `create_agent`) sont vus comme des sous-graphes opaques.

## Développement

```bash
uv sync --all-extras
make gate     # ruff, pytest, et lgaudit sur son propre scénario de démonstration
make regles   # régénère docs/regles.md à partir du catalogue
```

Licence : MIT.
