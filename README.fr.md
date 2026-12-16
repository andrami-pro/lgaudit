<h1 align="center">lgpact</h1>

<p align="center"><b>Construire des agents LangGraph sous contrat, et protéger les fils en pause à chaque changement.</b></p>

<p align="center">
  <a href="https://github.com/andrami-pro/lgpact/actions/workflows/ci.yml"><img src="https://github.com/andrami-pro/lgpact/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-3776ab" alt="Python 3.11 à 3.14">
  <img src="https://img.shields.io/badge/LangGraph-StateGraph%20%2B%20agents%20pr%C3%A9fabriqu%C3%A9s-1c3c3c" alt="LangGraph StateGraph et agents préfabriqués">
  <img src="https://img.shields.io/badge/hors%20ligne-aucun%20LLM%20dans%20la%20porte-2e7d32" alt="Hors ligne, aucun LLM dans la porte">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-blue" alt="Licence MIT"></a>
</p>

<p align="center"><a href="README.md">English version</a> · <a href="#construire-un-agent">Construire un agent</a> · <a href="docs/regles.md">Règles</a> · <a href="docs/contrat.md">Contrat de l'agent</a> · <a href="GLOSSARY.md">Glossaire</a> · <a href="#périmètre">Périmètre et limites</a></p>

<p align="center"><img src="docs/img/gate.fr.svg" alt="Terminal animé : lgpact diff ferme la porte de CI sur un nœud renommé, lgpact migrate écrit la correction additive, la branche corrigée rouvre la porte" width="900"></p>

## Le problème

Un agent LangGraph qui demande une validation humaine se met en pause sur `interrupt()`. Le fil attend dans le checkpointer pendant des heures ou des jours. Entre-temps, une nouvelle version du graphe est déployée. Deux changements ordinaires cassent alors ces fils :

**1. Renommer le nœud sur lequel un fil est en pause.** Avec LangGraph 1.3.3, le fil repris se termine sans exécuter l'étape, sans erreur, et la réponse humaine est perdue :

```text
$ uv run --with "langgraph==1.3.3" python demo/paused_threads.py
same graph                               answer=approved  emails_sent=2
node renamed review -> approve           answer=LOST      emails_sent=1
renamed + old name kept (lgpact migrate) answer=approved  emails_sent=2
state key 'note' removed                 answer=approved  emails_sent=2
```

**2. Placer un effet de bord avant `interrupt()`.** À la reprise, LangGraph rejoue le nœud depuis le début : l'effet s'exécute deux fois (`emails_sent=2` ci-dessus : un e-mail à la mise en pause, un autre à la reprise). Un e-mail, un paiement ou une requête facturée part deux fois. LangGraph [le documente](https://docs.langchain.com/oss/python/langgraph/interrupts#side-effects-called-before-interrupt-must-be-idempotent), mais rien ne l'arrête en revue.

Les tests le voient rarement : ils démarrent des fils neufs, pas des fils mis en pause par la version précédente.

Un troisième échec n'a besoin d'aucun déploiement :

**3. Mal écrire le nom d'un outil dans la liste des validations.** Dans un agent `create_agent`, la validation est posée par nom d'outil. Si l'outil s'appelle `send_email` et que la liste dit `sendEmail`, LangChain 1.7.0 ne lève aucune erreur, l'agent ne se met jamais en pause et l'e-mail part sans validation :

```text
$ uv run --with "langchain==1.7.0" --with "langgraph==1.3.3" python demo/misspelled_approval.py
approval on send_email   paused=yes  emails_sent=0
approval on sendEmail    paused=NO   emails_sent=1
```

lgpact ferme la porte sur ce cas (LGA205, validation humaine posée sur un outil que l'agent n'a pas).

## Ce que fait lgpact

- **`lgpact diff`** compare la pull request à sa base. Il reconstruit les deux graphes depuis le code, sans l'exécuter, et ferme la porte (code 1) sur ce qui casse les fils en pause : nœud supprimé ou renommé, clé d'état renommée ou rétrécie, réducteur changé, effet de bord déplacé avant `interrupt()`. Seuls les constats **nouveaux** ferment la porte : la dette existante est signalée, pas bloquante.
- **`lgpact diff --threads`** lit aussi votre checkpointer (SQLite ou Postgres, en lecture seule) et compte les fils que ce changement perdrait en ce moment : « 6 fils en cours attendent le nœud `valider`, dont 4 une réponse humaine ». Il donne des comptes par nœud, jamais un identifiant de fil ni le contenu d'une conversation.
- **`lgpact migrate`** écrit la correction additive : garder l'ancien nom du nœud comme alias pour les fils en pause, avec une dérogation datée pour le retirer quand ils sont terminés. La troisième ligne de la sortie ci-dessus, c'est cette correction.
- **`lgpact check`** audite tout un projet, graphes `StateGraph` et agents préfabriqués (`create_agent`, `create_react_agent`, `create_deep_agent`) : rejeu, validations humaines qui ne se déclenchent jamais, données personnelles dans les points de reprise et les traces, hygiène du graphe, versions vulnérables de `langchain*`/`langgraph*`. 32 règles déterministes à code stable (`LGA201`).
- **Le contrat de l'agent** (`[contrat]` dans `lgpact.toml`) déclare les effets de bord que l'agent peut produire, ceux qui exigent une validation humaine ou une clé d'idempotence, les clés d'état qui portent des données personnelles et leur durée de conservation. lgpact confronte le code au contrat, et six skills pour agents de code l'écrivent et le tiennent à jour, à commencer par [la construction d'un nouvel agent](#construire-un-agent).

<p align="center"><img src="docs/img/contrat.fr.svg" alt="Le contrat de l'agent au centre : construire, adopter et changer l'écrivent ; mesurer, la porte de CI et expliquer le lisent ou le font respecter" width="860"></p>

## Construire un agent

lgpact aide aussi à **démarrer** un agent LangGraph, pour qu'il naisse avec les garanties que la porte vérifie au lieu d'être corrigé après coup. C'est le rôle de **`lgpact-create`**, une skill pour agents de code (Claude Code, Pi, ou tout agent qui lit le format `SKILL.md`). Il n'y a pas de commande `lgpact create` : l'agent de code fait le travail, lgpact vérifie le résultat.

**Installer les skills** (copiées dans `~/.claude/skills/` et `~/.pi/agent/skills/`) :

```bash
git clone https://github.com/andrami-pro/lgpact && cd lgpact && make install-skills
```

**Puis demander à l'agent de code**, avec vos mots ou par `/lgpact-create` dans Claude Code :

```text
Construis-moi un agent LangGraph qui valide les notes de frais, avec un manager dans la boucle.
```

**Ce qui se passe, dans l'ordre.** Aucune ligne de code n'est écrite avant que vous ayez accepté le contrat.

| Étape | Ce que fait la skill |
|---|---|
| 1. Interrogatoire en quatre tours | **Métier** : qui utilise l'agent, quelles actions touchent le monde extérieur et ce qui se passe si l'une part deux fois, quelles données personnelles le traversent. **Contrôle** : qui approuve chaque action, que faire d'un refus, combien de temps un fil peut rester en pause. **Forme** : workflow ou boucle d'outils, checkpointer et rétention, modèle. **Preuve** : quelles évaluations le contrat exige. Chaque question arrive avec une réponse recommandée, qu'un « oui » accepte. |
| 2. Vérifier l'API | Lit la documentation LangChain actuelle et les paquets installés avant d'écrire, sur les points où la mémoire d'un modèle est souvent périmée (reprise, rétention des points de reprise, masquage des traces). |
| 3. Écrire le contrat | `[contrat]` dans `lgpact.toml` : effets de bord, validations, idempotence, données personnelles, rétention. Les décisions sans champ dans le contrat vont dans une section « Décisions » du README du projet. |
| 4. Écrire le squelette | Un nœud par responsabilité ; chaque action validée s'exécute dans son propre nœud, **après** l'`interrupt()` ; clés d'idempotence ; purge testée si le checkpointer n'a pas de TTL ; `lgpact diff` en CI. |
| 5. Prouver | Tests du vrai chemin du graphe avec un modèle factice (rien ne s'exécute avant la validation, une action validée s'exécute une fois après la reprise), vérification qu'aucune donnée personnelle n'arrive dans les traces LangSmith, `lgpact check` ouvert sans dérogation, et une casse volontaire (effet déplacé avant `interrupt()`) qui doit fermer la porte. |

La skill répond dans votre langue. Les évaluations avec un vrai modèle sont une étape à part (`lgpact-eval`, tâches [Harbor](https://github.com/harbor-framework/harbor)) qui demande une clé de modèle et Docker ; la skill le dit quand elles n'ont pas été lancées.

**Ensuite, le même contrat garde chaque changement.** Construire et garder, c'est le même outil :

```text
lgpact-create   interrogatoire → contrat → squelette → tests, porte ouverte
lgpact-change   le contrat d'abord → le code → lgpact diff → lgpact migrate tant que des fils sont en pause
CI              lgpact diff à chaque pull request : un nouveau constat bloquant ferme la porte
```

Un agent existe déjà ? `lgpact-adopt` lit le code, propose le contrat, et l'équipe le confirme ligne par ligne.

## Trouvé dans le cours officiel de LangChain

lgpact a été lancé sur [`langchain-ai/agents-from-scratch`](https://github.com/langchain-ai/agents-from-scratch) (commit `603fc7a`), le cours officiel dont l'assistant e-mail utilise `interrupt()` pour la revue humaine. Dans `interrupt_handler`, `tool.invoke` s'exécute dans la même boucle `for tool_call in ...` que `interrupt()`. Quand le modèle propose deux appels d'outil à valider dans un même message, le premier outil (par exemple `write_email`) s'exécute de nouveau quand le nœud reprend pour la seconde validation : **LGA201**, bloquant. Rapport complet : [demo/public/rapport-agents-from-scratch.md](demo/public/rapport-agents-from-scratch.md).

C'est un constat sur un dépôt pédagogique, pas une critique : il montre le type de bug pour lequel lgpact est fait, sur du code écrit par l'équipe LangGraph.

## Démarrage rapide

```bash
uvx --from "git+https://github.com/andrami-pro/lgpact" lgpact --lang fr check chemin/du/projet
uvx --from "git+https://github.com/andrami-pro/lgpact" lgpact --lang fr diff --base origin/main
```

Python 3.11+. Lancez lgpact avec un Python au moins aussi récent que celui du projet : un fichier à la syntaxe trop récente ne peut pas être lu, et LGA003 le dit. lgpact n'importe jamais votre projet : ni dépendances, ni secrets, ni réseau (sauf `pip-audit` pour LGA501, signalé « non vérifié » hors ligne, jamais en faux vert). La sortie est en anglais par défaut ; `--lang fr` ou `LGPACT_LANG=fr` la passe en français.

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

**Contre les fils que vous avez vraiment**, avant un déploiement, avec un compte Postgres limité à `SELECT` :

```bash
export CHECKPOINT_DB=postgresql://...
uvx --from "lgpact[postgres] @ git+https://github.com/andrami-pro/lgpact" lgpact --lang fr diff --base origin/main --threads env:CHECKPOINT_DB
```

Il trouve aussi les fils qu'un renommage passé a déjà bloqués. Ils sont toujours dans la base, et repartent si vous remettez l'ancien nœud et si la réponse humaine est donnée de nouveau. Zéro fil trouvé n'ouvre pas une porte que le code a fermée : la base peut être celle d'un autre environnement. Détails : [docs/contrat.md](docs/contrat.md).

## Comment ça marche

<p align="center"><img src="docs/img/fonctionnement.fr.svg" alt="Dépôt et révision de base, lecture statique de l'AST, modèle du graphe et contrat, 32 règles déterministes en 8 familles, porte avec code 0 ou 1, rapports" width="860"></p>

Rien de votre projet n'est exécuté. lgpact analyse les fichiers Python, reconstruit chaque `StateGraph` (nœuds, arêtes, clés d'état, réducteurs, interruptions, checkpointer), lit les outils, la validation humaine et le checkpointer des agents préfabriqués, lit la révision de base avec `git archive` pour `diff`, applique les règles et rend un code de sortie exploitable par la CI (0 porte ouverte, 1 porte fermée, 2 erreur d'usage, 3 arrêt sans verdict). Aucun modèle ne participe à la porte : le même code donne le même résultat ([ADR 0001](docs/adr/0001-regles-deterministes-sans-modele.md)).

Rapports : `terminal`, `markdown` (une partie technique, une partie pour le PO et le DPO, et un diagramme Mermaid de chaque graphe avec les nœuds concernés en couleur), `json` (schéma stable) et `sarif`.

<details>
<summary><b>Les 32 règles</b></summary>

| Famille | Règles | Bloquantes par défaut |
|---|---|---|
| Compatibilité (`diff`) | LGA101 nœud supprimé ou renommé · LGA102 clé d'état supprimée ou renommée · LGA103 type rétréci ou clé devenue obligatoire · LGA104 réducteur changé · LGA105 arête retirée vers un nœud qui interrompt · LGA106 fils en cours sur un nœud que cette version n'a pas (`--threads`) | 101, 103, 104 · 102 pour un renommage · 106 quand ce changement retire le nœud |
| Rejeu | LGA201 effet de bord avant `interrupt()` (ou dans la même boucle) · LGA202 interruption sans checkpointer · LGA203 effet de bord sans clé d'idempotence · LGA204 effet sensible sans validation humaine en amont · LGA205 validation humaine posée sur un outil que l'agent n'a pas | 201, 202 · 205 quand le nom est celui d'un outil mal écrit |
| Données personnelles | LGA301 donnée personnelle persistée sans purge · LGA302 checkpointer persistant sans rétention · LGA303 traces sans masquage · LGA304 résultat brut dans un journal · LGA305 donnée personnelle passée à `interrupt()` avec des traces actives | 301, 302 |
| Hygiène du graphe | LGA401 cycle sans garde · LGA402 nœud inaccessible · LGA403 nœud sans chemin vers END · LGA404 arête conditionnelle sans `path_map` · LGA405 cycle sans `recursion_limit` | aucune |
| Dépendances | LGA501 version `langchain*`/`langgraph*` avec un avis de sécurité | critiques seulement |
| Présence | LGA601 pas de jeu d'évaluation · LGA602 évals absentes de la CI · LGA603 pas de télémétrie · LGA604 classe de modèle codée en dur · LGA605 effet du contrat sans éval | aucune |
| Contrat | LGA701 effet de bord non déclaré au contrat · LGA702 effet déclaré introuvable dans le code | aucune |
| Configuration | LGA001 dérogation sans justification · LGA002 dérogation qui ne couvre rien · LGA003 partie du projet non auditée | 001 · 003 quand un fichier de l'agent ou un graphe comparé n'a pas pu être lu |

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
  rev: v0.2.4
  hooks:
    - id: lgpact
```

</details>

## Périmètre

lgpact sert surtout aux équipes qui font tourner des agents `StateGraph` avec `interrupt()` et un checkpointer persistant, quand les fils de validation durent plus longtemps qu'un déploiement. Il vérifie aussi la validation humaine des agents préfabriqués. Ce qu'il ne fait pas :

- **Les agents préfabriqués sont lus en partie.** Dans `create_agent`, `create_react_agent` et `create_deep_agent`, lgpact vérifie les outils, la validation humaine (`interrupt_on`) et le checkpointer. Il ne lit pas vos propres middleware, les outils d'un serveur MCP ou d'un autre paquet, ni les données que l'agent garde, et `lgpact diff` ne compare pas ces agents.
- **Il ne lit pas l'API fonctionnelle** (`@entrypoint`, `@task`). Dans les deux cas, LGA003 dit ce qui n'a pas été vérifié au lieu de donner un faux vert.
- **Une double exécution lui échappe.** Quand un outil agit, puis appelle un sous-agent qui se met en pause pour validation, la reprise relance l'outil depuis le début et son action a lieu deux fois. Placez l'action après l'appel au sous-agent, ou dans un outil séparé.
- **Les effets de bord sont reconnus à leur nom** (HTTP, e-mail, requêtes, paiements, écritures, en français, en anglais et en espagnol), ou à la bibliothèque dont ils viennent (clients HTTP, bases SQL, Stripe, Twilio, Slack, AWS, GitHub, Jira, Notion). Un appel inconnu lui échappe ; le contrat permet de le déclarer.
- **Un premier `check` sur un projet est bavard** : sur 12 projets LangGraph publics, la version 0.2.4 a donné entre 0 et 113 constats, avec une médiane de 16, presque tous des avertissements (avis de sécurité des dépendances non comptés). En CI, utilisez `diff` : seuls les constats nouveaux ferment la porte.
- **`--threads` dépend du format de stockage de LangGraph.** Il est vérifié avec LangGraph 0.3 à 1.3. Les fils écrits par la 0.2, ou chiffrés en SQLite, sont comptés comme illisibles, et ceux des agents préfabriqués sont comptés sans être comparés.
- Analyse statique : un graphe assemblé à partir de données d'exécution peut être incomplet. Aucun défaut n'est deviné à partir de ce qui n'est pas résolu : LGA003 le signale, et ferme la porte quand un fichier de l'agent n'a pas pu être lu ou quand `diff` ne retrouve plus les nœuds de la base. `--import` (sur demande, exécute votre code) comble les trous.

## Développement

```bash
uv sync --all-extras
make gate     # ruff, pytest, et lgpact sur son propre scénario de démo
```

`demo/scenario_migration/generer.sh` reconstruit le dépôt de l'animation : la branche `cassante` renomme un nœud et ferme la porte, la branche `additive` fait le même changement avec la migration et la garde ouverte. L'animation et les captures sont générées depuis la vraie sortie par `docs/img/animer.py` et `docs/img/captures.py`.

Décisions : [ADR 0001](docs/adr/0001-regles-deterministes-sans-modele.md) règles déterministes, aucun modèle dans la porte · [ADR 0004](docs/adr/0004-creer-adopter-garder-sous-contrat.md) créer sous contrat et garder, sans générateur de code dans la CLI · [ADR 0003](docs/adr/0003-lecture-statique-par-defaut.md) lecture statique par défaut.

Licence : MIT.
