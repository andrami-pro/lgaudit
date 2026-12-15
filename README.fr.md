<h1 align="center">lgpact</h1>

<p align="center"><b>Repérer, avant la fusion, les changements LangGraph qui cassent en silence les fils en pause.</b></p>

<p align="center">
  <a href="https://github.com/andrami-pro/lgpact/actions/workflows/ci.yml"><img src="https://github.com/andrami-pro/lgpact/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-3776ab" alt="Python 3.11 à 3.13">
  <img src="https://img.shields.io/badge/LangGraph-StateGraph-1c3c3c" alt="LangGraph StateGraph">
  <img src="https://img.shields.io/badge/hors%20ligne-aucun%20LLM%20dans%20la%20porte-2e7d32" alt="Hors ligne, aucun LLM dans la porte">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-blue" alt="Licence MIT"></a>
</p>

<p align="center"><a href="README.md">English version</a> · <a href="docs/regles.md">Règles</a> · <a href="docs/contrat.md">Contrat de l'agent</a> · <a href="GLOSSARY.md">Glossaire</a> · <a href="#périmètre">Périmètre et limites</a></p>

<p align="center"><img src="docs/img/gate.fr.svg" alt="Terminal animé : lgpact diff ferme la porte de CI sur un nœud renommé, lgpact migrate écrit la correction additive, la branche corrigée rouvre la porte" width="900"></p>

## Le problème

Un agent LangGraph qui demande une validation humaine se met en pause sur `interrupt()`. Le fil attend dans le checkpointer pendant des heures ou des jours. Entre-temps, une nouvelle version du graphe est déployée. Deux changements ordinaires cassent alors ces fils :

**1. Renommer le nœud sur lequel un fil est en pause.** Avec LangGraph 1.3.3, le fil repris se termine sans exécuter l'étape, sans erreur, et la réponse humaine est perdue :

```text
$ uv run --with "langgraph==1.3.3" python demo/paused_threads.py
same graph                                   result={'request': 'refund #42 -> approved', 'note': 'drafted'}  emails_sent=2
node renamed review -> approve               result={'request': 'refund #42', 'note': 'drafted'}  emails_sent=1
renamed, old name kept (lgpact migrate)      result={'request': 'refund #42 -> approved', 'note': 'drafted'}  emails_sent=2
state key 'note' removed                     result={'request': 'refund #42 -> approved'}  emails_sent=2
```

**2. Placer un effet de bord avant `interrupt()`.** À la reprise, LangGraph rejoue le nœud depuis le début : l'effet s'exécute deux fois (`emails_sent=2` ci-dessus). Un e-mail, un paiement ou une requête facturée part deux fois. LangGraph [le documente](https://docs.langchain.com/oss/python/langgraph/interrupts#side-effects-called-before-interrupt-must-be-idempotent), mais rien ne l'arrête en revue.

Les tests le voient rarement : ils démarrent des fils neufs, pas des fils mis en pause par la version précédente.

## Ce que fait lgpact

- **`lgpact diff`** compare la pull request à sa base. Il reconstruit les deux graphes depuis le code, sans l'exécuter, et ferme la porte (code 1) sur ce qui casse les fils en pause : nœud supprimé ou renommé, clé d'état renommée ou rétrécie, réducteur changé, effet de bord déplacé avant `interrupt()`. Seuls les constats **nouveaux** ferment la porte : la dette existante est signalée, pas bloquante.
- **`lgpact migrate`** écrit la correction additive : garder l'ancien nom du nœud comme alias pour les fils en pause, avec une dérogation datée pour le retirer quand ils sont terminés. La troisième ligne de la sortie ci-dessus, c'est cette correction.
- **`lgpact check`** audite tout un projet : rejeu, données personnelles dans les points de reprise et les traces, hygiène du graphe, versions vulnérables de `langchain*`/`langgraph*`. 30 règles déterministes à code stable (`LGA201`).
- **Le contrat de l'agent** (`[contrat]` dans `lgpact.toml`) déclare les effets de bord que l'agent peut produire, ceux qui exigent une validation humaine ou une clé d'idempotence, les clés d'état qui portent des données personnelles et leur durée de conservation. lgpact confronte le code au contrat, et six skills pour agents de code l'écrivent et le tiennent à jour.

<p align="center"><img src="docs/img/contrat.fr.svg" alt="Le contrat de l'agent au centre : construire, adopter et changer l'écrivent ; mesurer, la porte de CI et expliquer le lisent ou le font respecter" width="860"></p>

## Trouvé dans le cours officiel de LangChain

lgpact a été lancé sur [`langchain-ai/agents-from-scratch`](https://github.com/langchain-ai/agents-from-scratch) (commit `603fc7a`), le cours officiel dont l'assistant e-mail utilise `interrupt()` pour la revue humaine. Dans `interrupt_handler`, `tool.invoke` s'exécute dans la même boucle `for tool_call in ...` que `interrupt()`. Quand le modèle propose deux appels d'outil à valider dans un même message, le premier outil (par exemple `write_email`) s'exécute de nouveau quand le nœud reprend pour la seconde validation : **LGA201**, bloquant. Rapport complet : [demo/public/rapport-agents-from-scratch.md](demo/public/rapport-agents-from-scratch.md).

C'est un constat sur un dépôt pédagogique, pas une critique : il montre le type de bug pour lequel lgpact est fait, sur du code écrit par l'équipe LangGraph.

## Démarrage rapide

```bash
uvx --from "git+https://github.com/andrami-pro/lgpact" lgpact --lang fr check chemin/du/projet
uvx --from "git+https://github.com/andrami-pro/lgpact" lgpact --lang fr diff --base origin/main
```

Python 3.11+. lgpact n'importe jamais votre projet : ni dépendances, ni secrets, ni réseau (sauf `pip-audit` pour LGA501, signalé « non vérifié » hors ligne, jamais en faux vert). La sortie est en anglais par défaut ; `--lang fr` ou `LGPACT_LANG=fr` la passe en français.

**En CI**, sur chaque pull request :

```yaml
permissions:
  contents: read
  security-events: write   # envoi SARIF vers code scanning
jobs:
  lgpact:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: andrami-pro/lgpact@v0
```

L'Action compare la PR à sa branche de base, écrit le rapport Markdown dans le résumé du job et envoie le SARIF. Entrées : `path`, `base`, `config`, `args`, `upload-sarif`, `fail-on-gate`. Sortie : `porte` (`ouverte` / `fermee`).

## Comment ça marche

<p align="center"><img src="docs/img/fonctionnement.fr.svg" alt="Dépôt et révision de base, lecture statique de l'AST, modèle du graphe et contrat, 30 règles déterministes en 8 familles, porte avec code 0 ou 1, rapports" width="860"></p>

Rien de votre projet n'est exécuté. lgpact analyse les fichiers Python, reconstruit chaque `StateGraph` (nœuds, arêtes, clés d'état, réducteurs, interruptions, checkpointer), lit la révision de base avec `git archive` pour `diff`, applique les règles et rend un code de sortie exploitable par la CI. Aucun modèle ne participe à la porte : le même code donne le même résultat ([ADR 0001](docs/adr/0001-regles-deterministes-sans-modele.md)).

Rapports : `terminal`, `markdown` (une partie technique, une partie pour le PO et le DPO, et un diagramme Mermaid de chaque graphe avec les nœuds concernés en couleur), `json` (schéma stable) et `sarif`.

<details>
<summary><b>Les 30 règles</b></summary>

| Famille | Règles | Bloquantes par défaut |
|---|---|---|
| Compatibilité (`diff`) | LGA101 nœud supprimé ou renommé · LGA102 clé d'état supprimée ou renommée · LGA103 type rétréci ou clé devenue obligatoire · LGA104 réducteur changé · LGA105 arête retirée vers un nœud qui interrompt | 101, 103, 104 |
| Rejeu | LGA201 effet de bord avant `interrupt()` (ou dans la même boucle) · LGA202 interruption sans checkpointer · LGA203 effet de bord sans clé d'idempotence · LGA204 effet sensible sans validation humaine en amont | 201, 202 |
| Données personnelles | LGA301 donnée personnelle persistée sans purge · LGA302 checkpointer persistant sans rétention · LGA303 traces sans masquage · LGA304 résultat brut dans un journal · LGA305 donnée personnelle passée à `interrupt()` avec des traces actives | 301, 302 |
| Hygiène du graphe | LGA401 cycle sans garde · LGA402 nœud inaccessible · LGA403 nœud sans chemin vers END · LGA404 arête conditionnelle sans `path_map` · LGA405 cycle sans `recursion_limit` | aucune |
| Dépendances | LGA501 version `langchain*`/`langgraph*` avec un avis de sécurité | critiques seulement |
| Présence | LGA601 pas de jeu d'évaluation · LGA602 évals absentes de la CI · LGA603 pas de télémétrie · LGA604 classe de modèle codée en dur · LGA605 effet du contrat sans éval | aucune |
| Contrat | LGA701 effet de bord non déclaré au contrat · LGA702 effet déclaré introuvable dans le code | aucune |
| Configuration | LGA001 dérogation sans justification · LGA002 dérogation qui ne couvre rien · LGA003 partie du projet non auditée | 001 |

Chaque règle, avec son explication et sa correction : [docs/regles.md](docs/regles.md), ou `lgpact --lang fr explain LGA201`.

</details>

<details>
<summary><b>Le contrat de l'agent et les six skills</b></summary>

```toml
[contrat]
agent = "frais"
objectif = "Valider les notes de frais avec une personne dans la boucle."
duree_fil_jours = 30            # durée maximale d'un fil en pause

[[contrat.effets]]
appel = "paiements.rembourser"
approbation = true              # une interrupt() en amont sur tous les chemins
idempotent = false              # exige une clé d'idempotence
sensible = true

[contrat.donnees]
cles_personnelles = ["salarie", "montant", "commentaire"]
retention_jours = 30
traces_masquees = true
```

`lgpact contract` propose un contrat à partir du code existant, ou compare le contrat au code. Les skills, au format `SKILL.md` partagé par Claude Code et Pi (`make install-skills`) :

| Skill | Quand |
|---|---|
| `lgpact-create` | Construire un agent : interroge l'équipe sur les effets de bord, les validations, les données personnelles et la durée des fils, puis écrit le contrat et un squelette qui passe la porte |
| `lgpact-adopt` | Mettre sous contrat un projet existant : lgpact propose, l'équipe confirme ligne à ligne |
| `lgpact-change` | Ajouter un outil, renommer un nœud, changer l'état : le contrat d'abord, puis le code, puis la migration |
| `lgpact-eval` | Dériver du contrat les évals nécessaires et les lancer comme tâches [Harbor](https://github.com/harbor-framework/harbor), y compris pour un graphe qui se met en pause sur `interrupt()` |
| `lgpact-audit` | Lancer l'audit et parcourir les constats |
| `lgpact-explain` | Expliquer un constat à partir du code réel et proposer une correction minimale |

Voir [docs/contrat.md](docs/contrat.md).

</details>

<details>
<summary><b>Configuration, dérogations, GitLab CI et pre-commit</b></summary>

`[tool.lgpact]` dans `pyproject.toml`, ou `lgpact.toml` :

```toml
[tool.lgpact]
exclure = ["notebooks/**"]

[tool.lgpact.gravites]
LGA204 = "bloquant"        # bloquant | avertissement | desactivee

[[tool.lgpact.derogations]]
regle = "LGA402"
endroit = "valider"         # fichier, fichier:ligne, nœud, clé d'état ou motif
justification = "Ancien nom gardé pour les fils en pause ; à retirer après le 2027-01-31."
auteur = "équipe agents"
date = "2026-12-14"
```

Une dérogation sans justification est elle-même un constat bloquant (LGA001). Les dérogations appliquées figurent dans chaque rapport.

**GitLab CI** :

```yaml
lgpact:
  image: python:3.12
  script:
    - pip install "lgpact[deps] @ git+https://github.com/andrami-pro/lgpact"
    - git fetch origin "$CI_MERGE_REQUEST_TARGET_BRANCH_NAME"
    - lgpact --lang fr diff --base "origin/$CI_MERGE_REQUEST_TARGET_BRANCH_NAME" --rapport sarif=gl-sast-lgpact.sarif --rapport markdown=lgpact.md
  artifacts:
    when: always
    paths: [lgpact.md, gl-sast-lgpact.sarif]
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
```

**pre-commit** :

```yaml
- repo: https://github.com/andrami-pro/lgpact
  rev: v0.2.0
  hooks:
    - id: lgpact
```

</details>

## Périmètre

lgpact sert surtout aux équipes qui font tourner des agents `StateGraph` avec `interrupt()` et un checkpointer persistant, quand les fils de validation durent plus longtemps qu'un déploiement. Ce qu'il ne fait pas :

- **Il ne voit pas à l'intérieur** de `create_agent` / `create_react_agent` (ni de leur middleware), ni de l'API fonctionnelle (`@entrypoint`, `@task`). Il le dit avec LGA003 au lieu de donner un faux vert.
- **Les effets de bord sont reconnus à leur nom** (HTTP, e-mail, requêtes, paiements, écritures, en français et en anglais). Un appel inconnu lui échappe ; le contrat permet de le déclarer.
- **Un premier `check` sur un projet est bavard** : comptez quelques dizaines d'avertissements, surtout des rappels. En CI, utilisez `diff` : seuls les constats nouveaux ferment la porte.
- Analyse statique : un graphe assemblé à partir de données d'exécution peut être incomplet. Ce qui ne peut pas être résolu est marqué inconnu et ne produit jamais de constat bloquant. `--import` (sur demande, exécute votre code) comble les trous.

## Développement

```bash
uv sync --all-extras
make gate     # ruff, pytest, et lgpact sur son propre scénario de démo
```

`demo/scenario_migration/generer.sh` reconstruit le dépôt de l'animation : la branche `cassante` renomme un nœud et ferme la porte, la branche `additive` fait le même changement avec la migration et la garde ouverte. L'animation et les captures sont générées depuis la vraie sortie par `docs/img/animer.py` et `docs/img/captures.py`.

Décisions : [ADR 0001](docs/adr/0001-regles-deterministes-sans-modele.md) règles déterministes, aucun modèle dans la porte · [ADR 0002](docs/adr/0002-auditer-et-garder-pas-creer.md) auditer et garder · [ADR 0003](docs/adr/0003-lecture-statique-par-defaut.md) lecture statique par défaut.

Licence : MIT.
