# lgpact — spécification de la version 0.1

Spécification issue de la séance de cadrage du 2026-12-14. Le vocabulaire est celui de `GLOSSARY.md` ; les décisions de fond sont dans `docs/adr/`. À lire en entier avant d'écrire du code.

## 1. Le problème

Une équipe qui a des agents LangGraph en production dispose d'outils officiels pour **créer** un projet (skills LangChain, documentation MCP) et pour **observer** après coup (LangSmith, Langfuse). Elle n'a rien de mûr pour **auditer** le code et **bloquer en CI** les changements qui cassent la production. Les douleurs les plus citées (veille du 2026-12-14, document de travail non publié, sources dedans) :

1. Un nœud renommé ou une clé d'état supprimée casse les fils en cours ; la documentation officielle admet qu'il n'y a ni épinglage de version ni index des fils en cours.
2. Après `interrupt()`, la reprise rejoue le nœud depuis le début : un effet de bord placé avant l'interruption se répète (cas reproduit de double paiement, issue langgraph #9185 ; long tool calls rejoués, #7417).
3. Les points de reprise et les traces contiennent des données personnelles sans politique de purge ni masquage.
4. La qualité est la barrière n° 1 (enquête LangChain) mais seule une minorité d'équipes a des évals branchées.
5. Cadence de versions élevée et avis de sécurité sur les paquets LangChain/LangGraph en 2026.

Les linters LangGraph existants sont de jeunes projets d'un seul auteur ; l'outil le plus proche côté traces (LangSmith Engine) est propriétaire et travaille après coup. Il y a donc une place pour une porte déterministe, open source, indépendante du fournisseur de modèle.

## 2. Ce que lgpact est, et n'est pas

- C'est une **CLI Python** (`lgpact`) avec des règles déterministes (ADR 0001), qui lit le code sans l'exécuter (ADR 0003) et rend une porte par code de sortie.
- La CLI ne génère **pas** de code (ADR 0004, qui remplace l'ADR 0002) : la création d'un agent passe par la skill `lgpact-create`, qui écrit le contrat puis un squelette qui doit passer la porte.
- Le modèle n'intervient que dans des **skills** (créer, adopter, changer, évaluer, auditer, expliquer), jamais dans la porte ; elles marchent dans Claude Code et dans Pi (même format `SKILL.md`), donc avec n'importe quel fournisseur, y compris Mistral.

## 3. Utilisateurs

- **L'ingénieur de l'équipe** : le lance en local et en CI, lit les constats techniques, pose des dérogations. Utilisateur principal.
- **Le PO et le DPO** : lisent la partie « Pour le PO et le DPO » du rapport (risques RGPD, traçabilité, ce qui bloque et pourquoi), sans code.

## 4. Commandes

```
lgpact check [CHEMIN] [--format terminal|markdown|json|sarif] [--sortie FICHIER] [--import]
lgpact diff --base REF [--head REF] [CHEMIN] [--gate new|all] [...mêmes options]
lgpact contract [CHEMIN] [--write]              # proposer le contrat, ou le comparer au code
lgpact migrate --base REF [--head REF] [CHEMIN] # écrire la migration additive (LGA101, LGA102)
lgpact rules            # liste les règles avec code, famille, gravité par défaut, explication
lgpact explain LGA201   # explication longue d'une règle, en français
```

- Code de sortie : 0 porte ouverte, 1 porte fermée (au moins un constat bloquant non couvert par une dérogation), 2 erreur d'usage, 3 arrêt avant la fin, sans verdict.
- `diff` extrait le modèle du graphe aux deux révisions git (via `git archive`, sans toucher l'arbre de travail) et applique les règles de compatibilité. Il applique les règles normales aux deux révisions, avec la configuration de `head`, et marque chaque constat de `head` **nouveau** ou **hérité** (déjà présent dans la base). Deux constats sont le même quand ils ont la même règle, le même fichier, le même nœud, la même clé et le même appel ; le numéro de ligne ne compte pas, un nœud renommé ou gardé sous son ancien nom reste le même. Un constat de compatibilité (LGA1xx) est nouveau par définition ; un constat qui bloque dans `head` et ne bloquait pas dans la base aussi.
- La porte de `diff` se ferme pour un constat bloquant **nouveau** (`--gate new`, défaut) : sur un projet adopté avec une dette, elle dit ce que le changement relu introduit. `--gate all` la ferme pour tout constat bloquant, hérité ou non. `check` ne change pas : il ferme pour tous. Les graphes des deux révisions s'apparient par fichier, portée et variable, jamais par leur seul nom.
- Configuration : `[tool.lgpact]` dans `pyproject.toml` ou `lgpact.toml` : gravités surchargées, chemins exclus, liste des clés sensibles en plus, et **dérogations** (`regle`, `endroit`, `justification` obligatoire, `auteur`, `date`). `endroit` : fichier, motif de fichiers, `fichier:ligne`, nœud, clé, graphe, `graphe:nœud`, `fichier:nœud`, `fichier:graphe:nœud`. Une dérogation sans justification est elle-même un constat bloquant.

## 5. Le modèle du graphe (extraction statique)

À partir de l'AST Python : appels `StateGraph(...)` (et `MessagesState`), `add_node`, `add_edge`, `add_conditional_edges` (avec ou sans `path_map`), `add_sequence`, `set_entry_point`/`START`, `END`, `compile(checkpointer=..., interrupt_before/after=...)`, classes d'état (`TypedDict`, Pydantic, dataclass) avec types et réducteurs `Annotated[..., réducteur]`, fonctions de nœud et ce qu'elles contiennent (`interrupt(...)`, appels qui ressemblent à des effets de bord, `Command(goto=...)`), sous-graphes passés comme nœuds, outils du projet (`@tool`, `StructuredTool`, listes passées à `bind_tools`, `ToolNode` ou à un dictionnaire `tools_by_name`) et appels qui les exécutent, provenance des variables locales d'un nœud par rapport aux clés d'état, `recursion_limit`, configuration des traces (variables `LANGSMITH_*`, `LANGFUSE_*`, OpenTelemetry) et des modèles (`init_chat_model`, classes `Chat*` en dur). Ce qui ne peut pas être résolu statiquement est marqué « inconnu » : aucun défaut n'en est deviné. LGA003 le signale, et bloque quand un fichier de l'agent n'a pas pu être lu ou quand la comparaison ne retrouve plus des nœuds de la base. `--import` complète par `graph.get_graph()` quand l'équipe l'autorise.

## 6. Catalogue des règles v0.1

Gravité par défaut entre crochets. Chaque règle : code, titre, explication courte et longue en français, endroit (fichier, ligne, nœud ou clé), correction suggérée, et au moins un test positif et un test négatif sur un petit graphe d'exemple.

**Compatibilité (comparaison seulement)**
- LGA101 [bloquant] Nœud supprimé ou renommé : les fils en pause sur ce nœud ne peuvent plus reprendre.
- LGA102 [avertissement ; bloquant pour un renommage] Clé d'état supprimée ou renommée.
- LGA103 [bloquant] Type d'une clé rétréci, ou clé devenue obligatoire.
- LGA104 [bloquant] Réducteur ajouté, retiré ou changé sur une clé existante.
- LGA105 [avertissement] Arête retirée vers un nœud qui contient une interruption.
- LGA106 [bloquant] Fils en cours, comptés dans le checkpointer (`--threads`), sur un nœud que la version comparée n'a pas. Avertissement quand la base de comparaison ne l'a pas non plus.

**Rejeu**
- LGA201 [bloquant] Effet de bord placé avant `interrupt()` dans le même nœud.
- LGA202 [bloquant] `interrupt()` ou `interrupt_before/after` sans checkpointer au `compile`.
- LGA203 [avertissement] Effet de bord sans clé d'idempotence passée à l'appel (une clé nulle ou jamais passée ne compte pas) ; un constat par appel distinct du nœud.
- LGA204 [avertissement] Effet de bord sensible (exécution de requête, envoi, écriture) sans nœud d'approbation humaine en amont ; bloquant quand le contrat déclare l'effet `approbation = true` et qu'un chemin saute l'interruption. Un effet déclaré par `outil` est suivi jusqu'aux appels qui exécutent l'outil (`tools_by_name[nom]`, `tool.invoke`, `ToolNode`) et aux filtres par nom du nœud ; l'indécidable sort en LGA003.
- LGA205 [avertissement] `interrupt_on` d'un agent préfabriqué nomme un outil que l'agent n'a pas : la validation ne se déclenche jamais. Bloquant quand le nom ressemble à celui d'un de ses outils.

**Données personnelles**
- LGA301 [bloquant] Clé d'état au nom de donnée personnelle (liste FR/EN extensible : salaire, rémunération, nir, numéro de sécurité sociale, iban, email, téléphone, adresse, date de naissance, santé, arrêt maladie, handicap…) persistée par un checkpointer sans politique de purge détectée.
- LGA302 [bloquant] Checkpointer persistant (Postgres, SQLite fichier, Redis…) sans politique de rétention ou de purge détectée.
- LGA303 [avertissement] Traces activées sans masquage du contenu des entrées et sorties.
- LGA304 [avertissement] Journal ou trace qui écrit des résultats bruts plutôt qu'une empreinte.
- LGA305 [avertissement, bloquant si le contrat déclare `traces_masquees = true`] Donnée personnelle dans la valeur passée à `interrupt()` alors que des traces sont actives : elle part dans le champ d'erreur, hors du masquage des entrées et sorties.

**Hygiène du graphe**
- LGA401 [avertissement] Cycle sans compteur ni garde visible dans l'état.
- LGA402 [avertissement] Nœud inaccessible depuis `START`.
- LGA403 [avertissement] Nœud sans chemin vers `END`.
- LGA404 [avertissement] Arête conditionnelle sans `path_map` : destinations invisibles pour l'audit et pour le dessin.
- LGA405 [avertissement] Graphe cyclique sans `recursion_limit` explicite.

**Dépendances**
- LGA501 [avertissement, bloquant si gravité critique] Version de `langchain*`/`langgraph*` touchée par un avis de sécurité connu (via `pip-audit` sur le fichier de dépendances ou le lockfile, hors ligne si possible ; si `pip-audit` est indisponible, constat « non vérifié », jamais un faux vert).

**Présence**
- LGA601 [avertissement] Aucun jeu d'évaluation détecté.
- LGA602 [avertissement] Évals présentes mais non lancées en CI.
- LGA603 [avertissement] Aucune télémétrie configurée.
- LGA604 [avertissement] Modèle codé en dur (classe `Chat*` d'un fournisseur) au lieu d'un modèle passé par configuration (`init_chat_model` ou injection) : changer de fournisseur demande de toucher au code.
- LGA605 [avertissement] Avec un contrat : effet déclaré `approbation = true` ou `idempotent = false` qu'aucune tâche d'évaluation (`evals/<suite>/tasks/<tâche>/Task.md`, ligne `Effet du contrat : <appel>`) ne nomme.

## 7. Rapports

- **Terminal** : résumé par famille, constats triés par gravité, porte en dernière ligne. Dans `diff` : les constats nouveaux en détail, les constats hérités dans une section à part, résumés par règle avec leur nombre, et la dernière ligne dit combien sont nouveaux et combien hérités.
- **Markdown, en français** : en-tête (projet, révision, date, porte) ; « Pour l'équipe technique » (constats avec endroit, explication, correction, dérogations appliquées et leur justification) ; « Pour le PO et le DPO » (en langage non technique : risques RGPD, traçabilité, ce qui bloque la mise en production et pourquoi) ; le **diagramme Mermaid** du graphe généré par lgpact, nœuds touchés par un constat mis en évidence.
- **JSON** stable et documenté ; **SARIF** pour l'onglet sécurité de GitHub/GitLab. Dans `diff`, chaque constat porte son origine : `"origine": "nouveau" | "herite"` en JSON (avec `"porte_sur": "nouveaux" | "tous"` et les deux décomptes dans `resume`), `baselineState` `new` ou `unchanged` en SARIF, une section « Hérités de … » en Markdown.
- Messages en français, codes de règle en anglais technique (`LGA201`).

## 8. Intégrations

- `action.yml` (GitHub Action composite) : `uses: andrami-pro/lgpact@v0` lance `check` et `diff` contre la branche cible, publie le SARIF et le rapport en résumé de job. L'entrée `gate` (`new` par défaut, `all`) choisit ce qui ferme la porte de la comparaison.
- Exemple GitLab CI dans la documentation.
- `pre-commit` hook.
- Skills dans `skills/` : `lgpact-explain` (prend un constat JSON, explique en français, propose un correctif minimal, ne modifie rien sans accord) et `lgpact-audit` (lance l'audit et parcourt les constats avec l'utilisateur). Format `SKILL.md` compatible Claude Code et Pi ; `make install-skills` les copie dans `~/.claude/skills/` et `~/.pi/agent/skills/`.

## 9. Preuves attendues pour la démo

1. `lgpact check` sur un projet LangGraph privé (lecture seule, rapport non publié) : constats réels, rapport Markdown et diagramme.
2. `lgpact check` sur un dépôt LangGraph **public** choisi par la mission (exemple officiel LangChain ou projet connu, licence ouverte, qui utilise `interrupt` et un checkpointer), cloné dans `demo/`, avec justification du choix.
3. `lgpact diff` sur un scénario reproductible (`demo/scenario_migration/`) : un nœud renommé et une clé supprimée entre deux commits ferment la porte ; la même évolution faite de façon additive la laisse ouverte.
4. La skill `lgpact-explain` lancée une fois dans Pi avec un modèle Mistral (preuve de l'indépendance du fournisseur), sortie archivée dans `demo/`.
5. `docs/demo.md` : script de démonstration de 5 minutes en français.

## 10. Hors périmètre v0.1

Génération de projet, banc d'évals multi-modèles, export OpenTelemetry, interface web, Archify, publication PyPI.
