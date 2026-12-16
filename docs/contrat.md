# Le contrat d'un agent

Le contrat dit ce que l'agent a le droit de faire et ce qu'il transporte. Il est écrit par l'équipe (la skill `lgpact-create` le remplit par un interrogatoire, `lgpact contract` en propose un brouillon d'après le code) et il vit dans `lgpact.toml`, table `[contrat]` (ou `[tool.lgpact.contrat]` dans `pyproject.toml`). Sans contrat, lgpact reconnaît les effets de bord et les données personnelles par leur nom ; avec un contrat, il compare le code à ce qui est déclaré.

```toml
[contrat]
agent = "frais"
objectif = "Valider les notes de frais avec une personne dans la boucle, puis rembourser."
duree_fil_jours = 30                 # durée maximale d'un fil en pause

[[contrat.effets]]
appel = "paiements.rembourser"       # l'appel tel qu'il est écrit dans le code (fin du nom pointé)
description = "Rembourse le salarié sur son compte"
approbation = true                   # true : une interruption doit précéder, dans un nœud en amont
idempotent = false                   # false : une clé d'idempotence est attendue
sensible = true                      # lu, vérifié par aucune règle

[[contrat.effets]]
outil = "envoyer_email"              # ou le nom d'un outil : `appel` ou `outil`, l'un des deux
description = "Prévient le salarié de la décision"
approbation = true
idempotent = false

[contrat.donnees]
cles_personnelles = ["salarie", "montant"]  # clés d'état qui portent des données de personnes
retention_jours = 30
traces_masquees = true

[contrat.evaluation]
jeu = "evals/cas.jsonl"
en_ci = true
suite = "evals/contrat"              # tâches d'évaluation : evals/contrat/tasks/<tâche>/Task.md

[contrat.versions]
langgraph = "1.3"
```

## Ce que lgpact en fait

| Déclaration | Vérification |
|---|---|
| `effets[].appel` | L'appel est un effet de bord, quel que soit son nom : LGA201 (avant `interrupt()` dans le même nœud), et LGA203 et LGA204 selon `idempotent` et `approbation`. |
| `effets[].outil` | L'effet est un outil du projet (fonction ou classe `@tool`, `StructuredTool`, `Tool`), exécuté par un appel qui ne le nomme pas (`tools_by_name[nom]`, `tool.invoke(args)`, `ToolNode`). LGA204 et LGA203 le suivent jusqu'à ces appels et jusque dans son corps ; ce qui ne se décide pas sort en LGA003. |
| `effets[].approbation` | `true` : LGA204 exige une interruption en amont et devient bloquante : un seul chemin qui atteint l'effet sans passer par l'interruption ferme la porte. `false` : l'appel en est dispensé. Omis : l'heuristique par nom décide, en avertissement. |
| `effets[].idempotent` | `false` : LGA203 exige une clé d'idempotence passée à l'appel. `true` : l'appel en est dispensé. Omis : l'heuristique par nom décide. |
| `donnees.cles_personnelles` | Ces clés, et elles seules, sont des données personnelles pour LGA301, LGA304 et LGA305. Dans la fonction d'un nœud, une variable locale qui dérive de l'une d'elles la porte aussi (LGA304, LGA305). |
| `donnees.retention_jours`, `duree_fil_jours` | LGA302 : le checkpointer doit avoir une rétention, au moins égale à la durée d'un fil. Dès que `retention_jours` est déclaré, seule une purge observable compte. |
| `donnees.traces_masquees` | LGA303 et LGA305 deviennent bloquantes. |
| `evaluation.jeu`, `evaluation.en_ci` | LGA601 et LGA602 vérifient ce fichier et ce passage en CI. |
| `evaluation.suite` | LGA605 cherche dans ce dossier les tâches qui couvrent les effets déclarés `approbation = true` ou `idempotent = false`. |
| Effet présent dans le code mais absent du contrat | LGA701, effet non déclaré. |
| Effet déclaré mais introuvable dans le code | LGA702, contrat périmé. |
| Effet déclaré, présent dans le code, mais rattaché à aucun nœud | LGA003 « effet déclaré non vérifié » : aucune règle de rejeu ne s'y applique, et le rapport le dit. |

## Ce qu'il faut savoir avant de l'écrire

- **`approbation` et `idempotent` ont trois états.** `true`, `false`, ou omis. Omis, le contrat ne se prononce pas et la règle se comporte comme sans contrat : LGA204 vise tout effet reconnu à son nom, LGA203 tout effet reconnu sauf les requêtes en lecture. Écrire `approbation = false` ou `idempotent = true` dispense donc l'appel de la règle : c'est une décision, pas une valeur par défaut.
- **L'appel se déclare par la fin de son nom pointé.** `client.query` couvre `self.client.query` et `entrepot.client.query`, pas `autre_client.query`. Quand deux déclarations correspondent, la plus longue l'emporte. Une chaîne d'appels se déclare sans ses arguments : `service.users().messages().send().execute`.
- **`sensible` et `[contrat.versions]` sont lus, mais aucune règle ne les vérifie.** Ils documentent l'agent. `agent` et `objectif` aussi : `agent` sert de titre dans la sortie de `lgpact contract`.
- **Un outil se déclare par son nom.** Quand le nœud exécute `tools_by_name[tool_call["name"]].invoke(...)`, `appel = "tool.invoke"` couvre tous les outils d'un coup : envoyer un e-mail et lire l'agenda reçoivent la même décision. `outil = "send_email_tool"` déclare un outil précis, avec les mêmes champs. lgpact lit les outils du projet (fonctions et classes `@tool`, `StructuredTool`, `Tool`), la liste d'où le nœud tire le sien (liste littérale, `bind_tools`, `ToolNode`, dictionnaire `tools_by_name`, fonction qui reçoit des noms d'outils) et les filtres par nom du nœud (`if tool_call["name"] in hitl_tools`, `== "…"`, `not in`). Avec `approbation = true`, l'outil doit arriver à l'appel qui l'exécute après un `interrupt()` du même passage (écrit avant lui, dans un bloc qui le contient) ou après un nœud d'approbation en amont ; sinon LGA204 est bloquante. Avec `idempotent = false`, la clé est cherchée dans les appels du corps de l'outil. Un `appel` déclaré qui se trouve dans le corps d'un outil (`service.users().messages().send().execute` dans `send_email_tool`) est vérifié de la même façon, par les nœuds qui exécutent l'outil.
- **Ce que lgpact ne peut pas décider, il le dit (LGA003).** « Outil non vérifié » : la liste d'outils ou un filtre par nom n'a pas pu être lu, l'`interrupt()` qui précède est dans une branche, ou le corps de l'outil n'est pas dans le projet. « Effet déclaré non vérifié » : l'effet (`appel` ou `outil`) existe dans le code, mais aucun nœud lu ne l'exécute, directement ou par un outil. Dans les deux cas, LGA201, LGA203 et LGA204 n'ont pas été appliquées à cet effet : le vérifier à la main, puis poser une dérogation justifiée.
- **Une clé inconnue est une erreur de configuration.** Une faute de frappe (`aprobation`), un type inattendu (`duree_fil_jours = "30"`), un effet sans `appel` ni `outil`, avec les deux, ou déclaré deux fois : lgpact s'arrête avec le code de sortie 2 et nomme la clé.
- **`cles_sensibles` est ignorée dès que le contrat déclare `cles_personnelles`.** La liste du contrat remplace l'heuristique par nom et ses compléments ; une liste vide déclare qu'aucune clé n'est personnelle. Avec `cles_personnelles`, LGA304 ne cherche plus les résultats bruts à leur nom (`rows`, `resultats`) : seulement les clés déclarées.
- **Un jeu d'évaluation déclaré sans `en_ci = true` dispense de LGA602.** Le contrat dit alors que ce jeu ne passe pas en CI.
- **`traces_masquees` omis vaut `false`** : LGA303 reste un avertissement.
- **`approbation = true` ferme la porte dès qu'une arête saute l'interruption.** lgpact parcourt les arêtes lues (arêtes simples, `path_map`, annotations `Literal`, `Command(goto=...)`) : si un chemin part de START et atteint le nœud de l'effet sans passer par un nœud qui interrompt, LGA204 est bloquante et le message écrit ce chemin. Une destination qu'il n'a pas pu lire (LGA404) ne compte pas comme un chemin.
- **La clé d'idempotence doit arriver dans l'appel.** `idempotent = false` attend une clé passée à l'appel déclaré : `client.query(sql, job_id=cle_idempotence)`, `payer(montant, idempotency_key=...)`, un en-tête `Idempotency-Key`, ou une variable qui en dérive. Une variable `cle_idempotence` calculée mais jamais passée, ou une clé qui vaut `None` ou une chaîne vide, laisse LGA203 en place. Un upsert, un `ON CONFLICT` ou un test « déjà fait » dans une condition en tiennent lieu.
- **`retention_jours` se vérifie.** Sans contrat, LGA302 se tait dès qu'un fichier parle de purge ou de rétention. Avec `retention_jours`, il faut une purge observable : `checkpointer.ttl` dans langgraph.json, un TTL passé au checkpointer ou écrit dans un fichier de configuration, ou un appel de purge (`delete_thread`, `prune`, `DELETE FROM checkpoints`) au niveau d'un module ou dans une fonction que le projet appelle, ou qu'un fichier de CI, un Makefile ou un script nomme. Une fonction de purge que rien n'appelle ne compte pas. Le checkpointer est suivi quand il arrive par un paramètre (`construire(checkpointer)`) : lgpact remonte aux appels hors tests et à la fonction qui le construit ; s'il n'y arrive pas, LGA003 « checkpointer non identifié » le dit.
- **Une donnée personnelle se suit par sa provenance, pas par le nom de la variable.** Dans la fonction d'un nœud, `email = state["email_input"]`, puis `auteur, sujet = parse(email)`, puis `texte = f"{sujet}…"` : `texte` dérive de `email_input` (affectation, appel, f-string, indice, dépaquetage, `liste.append(...)`). Si `email_input` est une clé personnelle, LGA305 signale `interrupt(texte)` et LGA304 signale `logger.info(texte)`, en citant la clé et la variable. Ce qui passe par une empreinte ou un masque (`hash`, `len`, `masquer`, `anonymiser`…) ne propage rien. L'analyse s'arrête à la fonction du nœud : une donnée qui traverse une fonction appelée est suivie par sa valeur de retour, pas à l'intérieur.
- **Les environnements d'évaluation sont hors du champ des données personnelles.** Les fichiers sous la suite déclarée (`[contrat.evaluation] suite`), sous `evals/**/tasks/` et sous `evals/**/commun/` portent des données synthétiques : LGA301, LGA304 et LGA305 ne s'y appliquent pas (états, journaux et `interrupt()` des graphes écrits là). Les autres règles s'y appliquent comme ailleurs.
- **`traces_masquees` couvre aussi la valeur passée à `interrupt()`.** Elle part dans le champ d'erreur de la trace, que `hide_inputs` et `hide_outputs` ne masquent pas. LGA305 la signale quand elle cite une clé de `cles_personnelles` ou une variable qui en dérive, sauf si le projet masque ce champ (`anonymizer=` du client LangSmith, traceur qui remplace `_get_stacktrace`). Dans tous les cas, un test qui intercepte l'envoi réel est la seule preuve.
- **Chaque effet à risque a sa tâche d'évaluation.** Les évaluations de l'agent sont des tâches Harbor dans `evals/<suite>/tasks/<tâche>/`. Le `Task.md` de chaque tâche nomme l'effet couvert par une ligne `Effet du contrat : client.query` (la fin du nom pointé, comme au contrat, ou le nom de l'outil pour un effet déclaré par `outil` ; plusieurs effets se séparent par des virgules). Un effet déclaré `approbation = true` ou `idempotent = false` qu'aucun `Task.md` ne nomme produit LGA605, un avertissement. `suite` est facultative : sans elle, lgpact cherche dans tous les `evals/*/tasks/*/Task.md` ; avec elle, dans ce dossier seulement, et une suite introuvable est signalée. lgpact vérifie que la tâche existe et dit ce qu'elle couvre ; il ne la lance pas.
- **Le contrat n'est pas une preuve.** `retention_jours` ou une dérogation qui parle de purge ne comptent pas comme une purge trouvée dans le projet, et un nom d'appel écrit au contrat ne compte pas comme une trace configurée.

## `lgpact contract` : partir du code existant

```bash
lgpact contract [CHEMIN]            # écrit le brouillon sur la sortie standard
lgpact contract [CHEMIN] --write    # l'ajoute au fichier de configuration
```

Sur un projet sans contrat, la commande lit le code comme `check` (sans rien exécuter) et écrit une table `[contrat]` valide. Chaque ligne porte un commentaire qui dit d'où elle vient :

- « observé dans le code » : l'appel, le nœud et la ligne où il a été vu, les outils dont le corps contient un effet de bord (un bloc `outil = "…"` chacun, avec les nœuds qui l'exécutent), l'interruption en amont, la clé d'idempotence, les clés d'état reconnues à leur nom, la rétention de `langgraph.json`, le jeu d'évaluation, la suite de tâches d'évaluation (`suite = "evals/<suite>"`, dès qu'un `Task.md` existe), les versions du fichier de verrouillage ;
- « à confirmer par l'équipe » : ce que le code ne dit pas (objectif, durée d'un fil, description de chaque effet) et tout ce que l'équipe doit relire.

```toml
[[contrat.effets]]
appel = "virement.payer"  # observé dans le code (paiement)
description = "Vu dans le nœud « rembourser », src/frais/agent.py:55"  # à confirmer par l'équipe : dire ce que fait l'appel
approbation = true  # observé dans le code : une interruption précède sur tous les chemins ; à confirmer par l'équipe
idempotent = false  # observé dans le code : clé d'idempotence passée à l'appel, donc attendue ; à confirmer par l'équipe
# sensible = true  # à confirmer par l'équipe (lu, vérifié par aucune règle)
```

Une observation qui dispenserait d'une règle reste en commentaire. Si aucune interruption ne précède l'appel, la ligne est `# approbation = false` : la décommenter, c'est décider que cet appel n'a pas besoin de validation humaine. Il en va de même pour `# idempotent = false` quand aucune clé n'est passée à l'appel, pour `# cles_personnelles = []` quand aucune clé d'état n'est reconnue, et pour `jeu` et `en_ci` quand aucune CI ne lance le jeu. `suite` est écrite dès que des tâches existent ; sinon elle reste en commentaire (`# suite = "evals/<suite>"`). Conséquence : `contract --write` suivi de `check` ne produit ni LGA701 ni LGA702 et garde les constats d'avant, LGA305 compris : une valeur passée à `interrupt()` qui dérive d'une clé écrite dans `cles_personnelles` reste signalée, même quand la variable locale qui la porte s'appelle autrement (`email_markdown` dérivé de `state["email_input"]`) ; seul le message change, il cite la clé déclarée. Trois exceptions. Dès que `cles_personnelles` est écrite, LGA304 ne signale plus un résultat brut reconnu à son seul nom (`rows`), et LGA305 ne signale plus une variable reconnue à son seul nom qui ne dérive d'aucune clé déclarée ; la ligne le rappelle en commentaire. Un effet que le brouillon déclare `approbation = true` ou `idempotent = false` (parce qu'il les a observés) produit LGA605 tant qu'aucune tâche d'évaluation ne le nomme. Et un outil à effet de bord qu'aucun nœud lu n'exécute est déclaré quand même : il produit LGA003 « effet déclaré non vérifié ».

L'en-tête du brouillon liste ce que lgpact n'a pas pu lire : parties non auditées (LGA003), nœuds d'outils dont la liste n'a pas pu être lue (`ToolNode(outils)` avec une liste construite ailleurs), appels qui exécutent un outil non identifié, sous-graphes et agents préfabriqués, états lus en partie. Les effets de ces parties sont à déclarer à la main.

`--write` ajoute le brouillon à `lgpact.toml`, qu'il crée au besoin ; si la configuration de lgpact vit dans `pyproject.toml`, il l'écrit là, sous `[tool.lgpact.contrat]`. S'il existe déjà un contrat, rien n'est écrit et la commande sort avec le code 2.

Sur un projet qui a déjà un contrat, `lgpact contract` (sans `--write`) montre les écarts entre ce qui est déclaré et ce qui est observé : effets nouveaux (avec le bloc à coller), outils à effet de bord que le contrat ne déclare ni par `outil` ni par leurs appels, effets disparus, clés personnelles reconnues à leur nom mais absentes de `cles_personnelles`, clés déclarées qui ne sont plus dans aucun état, tâches d'évaluation trouvées alors que le contrat ne déclare pas `suite` (avec la ligne à ajouter).

## `lgpact migrate` : écrire la migration additive

```bash
lgpact migrate --base REF [--head REF] [CHEMIN] [--sortie FICHIER]
```

`lgpact diff` ferme la porte quand un nœud disparaît (LGA101) ou quand une clé d'état est renommée (LGA102 ; une clé seulement retirée donne un avertissement). `lgpact migrate` écrit le changement qui la rouvre sans rien retirer, en Markdown, sans modifier le projet. Code de sortie : 0, qu'il y ait quelque chose à migrer ou non ; 2 en cas d'erreur d'usage.

- **Nœud renommé (LGA101).** L'ancien nom est gardé comme nœud qui exécute la nouvelle fonction, avec les mêmes arêtes sortantes, recopiées dans la syntaxe du fichier et avec la ligne où les insérer. Le renommage est celui que `lgpact diff` annonce (« renommé en … ? ») : les deux commandes partagent la même déduction (un nœud ajouté qui exécute la même fonction, ou le même corps sous un autre nom), et le fragment cite la fonction telle qu'elle existe dans la révision migrée.
- **Nœud supprimé (LGA101).** Le `add_node`, les arêtes sortantes et, si elle a disparu, la fonction sont repris tels qu'ils étaient dans la révision de référence.
- **Le bon fichier.** Plusieurs fichiers peuvent définir un graphe du même nom (`agent_builder`). Un graphe se reconnaît à son fichier, sa portée et sa variable, jamais à son seul nom : le fragment est écrit pour le fichier où le nœud a disparu, et le titre de chaque section le nomme.
- **Pas de doublon.** Si le fichier de la révision migrée contient déjà un `add_node` de l'ancien nom sur ce graphe (dans une fonction auxiliaire que lgpact n'a pas suivie, par exemple), aucun fragment n'est proposé : l'ajouter enregistrerait le nœud deux fois. Le document dit quel appel il a trouvé et quoi vérifier.
- **Dérogation.** L'ancien nœud n'a plus d'arête entrante : la dérogation LGA402 est écrite, prête à coller, avec la date de retrait dans la justification. Son `endroit` nomme le fichier et le nœud (`src/agent.py:valider`) : le nom seul couvrirait les nœuds homonymes des autres fichiers. Quand un autre graphe du même fichier a un nœud de ce nom, le graphe s'ajoute (`src/agent.py:graphe:valider`).
- **Clé d'état (LGA102).** La clé est redéclarée avec son type précédent, non requise : telle quelle dans un `TypedDict` déclaré `total=False`, `NotRequired[...]` dans un `TypedDict` total, `... | None = None` dans un modèle Pydantic ou une dataclass. Suit la note de double lecture.
- **LGA103, LGA104, graphe disparu.** Pas de migration automatique : le document dit pourquoi et quoi faire à la main.

La date de retrait est le jour de la commande plus `contrat.duree_fil_jours` (30 jours sans contrat) : passé ce délai, plus aucun fil commencé avant le déploiement ne peut être en pause.

Une fois le fragment appliqué, le même code porte deux noms de nœud. Les règles ne le signalent qu'une fois, sous le nom que le graphe atteint, en citant l'autre (« aussi enregistré sous … ») ; une dérogation posée sur l'un des deux noms couvre le constat.

Le rapport Markdown de `lgpact diff` renvoie à cette commande, dans une section « Migration proposée », dès qu'il contient LGA101 ou LGA102. Les fragments sont déduits du code lu sans l'exécuter : ils se relisent avant d'être fusionnés. `demo/scenario_migration` montre le résultat sur un exemple (`v2_additive` est la même migration, écrite à la main).

## `lgpact diff` : ce que le changement introduit

```bash
lgpact diff --base REF [--head REF] [CHEMIN] [--gate new|all]
```

Un projet qui vient d'adopter un contrat porte souvent une dette : des constats bloquants qui existaient avant. `lgpact check` les montre tous et ferme la porte tant qu'il en reste. `lgpact diff` sert à relire un changement : il audite la révision de référence et la révision comparée avec les mêmes règles et la même configuration (celle de la révision comparée), et marque chaque constat :

- **nouveau** : il n'existe pas dans la référence, ou il n'y bloquait pas (avertissement devenu bloquant, dérogation qui ne le couvre plus). Les constats de compatibilité (LGA101 à LGA106) sont nouveaux par définition ;
- **hérité** : il existe déjà dans la référence, au même endroit. Deux constats sont le même quand ils ont la même règle, le même fichier, le même nœud (un nœud renommé, ou gardé sous son ancien nom, reste le même), la même clé et le même appel. Le numéro de ligne ne compte pas : déplacer du code ne crée pas de constat nouveau.

Par défaut, la porte de `diff` ne se ferme que pour un constat bloquant **nouveau**. Les constats hérités sont montrés à part, résumés par règle avec leur nombre, et la dernière ligne dit combien sont nouveaux et combien hérités. `--gate all` ferme la porte pour tout constat bloquant, hérité ou non. Le champ existe dans tous les formats : `"origine": "nouveau" | "herite"` et `"porte_sur"` en JSON, `baselineState` (`new`, `unchanged`) en SARIF, une section « Hérités de … » en Markdown et dans le terminal.

La configuration de la révision comparée s'applique aux deux côtés. Durcir le contrat sans toucher au code (déclarer `traces_masquees = true`, par exemple) ne crée donc aucun constat nouveau : les constats que ce durcissement rend bloquants existaient déjà dans le code de référence, `diff` les dit hérités, et c'est `lgpact check` qui ferme la porte.

## `lgpact diff --threads` : les fils réellement en cours

```bash
lgpact diff --base REF --threads checkpoints.sqlite
CHECKPOINT_DB=postgresql://... lgpact diff --base REF --threads env:CHECKPOINT_DB
```

`diff` dit qu'un changement peut perdre des fils ; avec la base du checkpointer, il les compte. Pour chaque nœud attendu, le rapport donne le nombre de fils, combien attendent une réponse humaine, et si la version comparée a encore ce nœud :

- **LGA106 bloquant** : des fils attendent un nœud que ce changement retire ;
- **LGA106 avertissement** : des fils attendent un nœud absent aussi de la révision de base. Un déploiement précédent les a déjà bloqués. Ils repartent si un nœud de ce nom revient et si la réponse humaine est donnée de nouveau ;
- **LGA003** : des fils attendent un nœud qu'aucun graphe lu n'a (un autre agent dans la même base), ou n'ont pas pu être lus.

Une dérogation sur LGA101 ne couvre pas LGA106 : « plus aucun fil n'attend ce nœud » se vérifie ainsi avant de retirer un ancien nœud. À l'inverse, zéro fil ne lève pas LGA101 : la base lue peut être celle d'un autre environnement.

La lecture se fait en lecture seule, sur une seule photo de la base, et les rapports ne contiennent ni contenu de conversation, ni identifiant de fil, ni adresse. Utiliser un compte Postgres limité à `SELECT`, et `env:NOM` plutôt que l'adresse dans la commande, pour que le mot de passe ne reste pas dans l'historique. Postgres demande l'extra `postgres` (`lgpact[postgres]`) ; la GitHub Action l'installe. Pour lire une base SQLite en mode WAL, SQLite peut laisser à côté deux fichiers annexes, `-wal` et `-shm`.

Vérifié avec LangGraph 0.3 à 1.3. Les fils écrits par LangGraph 0.2, et les états chiffrés en SQLite, sont comptés comme illisibles. Avec le checkpointer SQLite 2.x, un nœud déjà terminé pendant que son voisin attend compte lui aussi. Les nœuds des agents préfabriqués (`create_agent`) sont comptés, pas comparés.

## Dérogations : dire l'endroit

`endroit` accepte, du plus large au plus étroit : `*` (toute la règle), un fichier ou un motif de fichiers (`src/outils/*.py`), un nœud (`valider`), une clé (`salaire`), un graphe, `graphe:nœud`, `fichier.py:nœud`, `fichier.py:graphe:nœud`, `fichier.py:clé`, `fichier.py:ligne`. Un nom de nœud seul couvre tous les nœuds de ce nom, dans tous les fichiers : préférer `fichier.py:nœud`.
