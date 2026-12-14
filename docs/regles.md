# Règles de lgaudit

Document généré par `lgaudit rules --format markdown` : ne pas modifier à la main.

Gravité par défaut : *bloquant* ferme la porte, *avertissement* la laisse ouverte. Les deux se changent par règle dans la configuration (`[tool.lgaudit.gravites]`).

| Code | Famille | Gravité | Titre |
|---|---|---|---|
| [LGA001](#lga001) | configuration | bloquant | Dérogation sans justification |
| [LGA002](#lga002) | configuration | avertissement | Dérogation qui ne couvre aucun constat |
| [LGA101](#lga101) | compatibilité | bloquant | Nœud supprimé ou renommé *(comparaison)* |
| [LGA102](#lga102) | compatibilité | bloquant | Clé d'état supprimée ou renommée *(comparaison)* |
| [LGA103](#lga103) | compatibilité | bloquant | Type de clé rétréci ou clé devenue obligatoire *(comparaison)* |
| [LGA104](#lga104) | compatibilité | bloquant | Réducteur ajouté, retiré ou changé *(comparaison)* |
| [LGA105](#lga105) | compatibilité | avertissement | Arête retirée vers un nœud qui interrompt *(comparaison)* |
| [LGA201](#lga201) | rejeu | bloquant | Effet de bord avant interrupt() |
| [LGA202](#lga202) | rejeu | bloquant | Interruption sans checkpointer |
| [LGA203](#lga203) | rejeu | avertissement | Effet de bord sans clé d'idempotence |
| [LGA204](#lga204) | rejeu | avertissement | Effet de bord sensible sans approbation humaine |
| [LGA301](#lga301) | données personnelles | bloquant | Donnée personnelle persistée sans purge |
| [LGA302](#lga302) | données personnelles | bloquant | Checkpointer persistant sans rétention |
| [LGA303](#lga303) | données personnelles | avertissement | Traces sans masquage |
| [LGA304](#lga304) | données personnelles | avertissement | Résultat brut dans un journal |
| [LGA401](#lga401) | hygiène du graphe | avertissement | Cycle sans compteur ni garde |
| [LGA402](#lga402) | hygiène du graphe | avertissement | Nœud inaccessible |
| [LGA403](#lga403) | hygiène du graphe | avertissement | Nœud sans chemin vers END |
| [LGA404](#lga404) | hygiène du graphe | avertissement | Arête conditionnelle sans path_map |
| [LGA405](#lga405) | hygiène du graphe | avertissement | Graphe cyclique sans recursion_limit |
| [LGA501](#lga501) | dépendances | avertissement | Dépendance LangChain/LangGraph vulnérable |
| [LGA601](#lga601) | présence | avertissement | Aucun jeu d'évaluation |
| [LGA602](#lga602) | présence | avertissement | Évaluations absentes de la CI |
| [LGA603](#lga603) | présence | avertissement | Aucune télémétrie |
| [LGA604](#lga604) | présence | avertissement | Modèle codé en dur |

## LGA001

**Dérogation sans justification** · famille configuration · gravité par défaut : bloquant

Une dérogation doit dire pourquoi la règle ne s'applique pas ici.

Une dérogation est une décision d'équipe écrite : elle désactive une règle à un endroit précis. Sans justification, personne ne peut relire la décision ni savoir quand la retirer. lgaudit refuse donc une dérogation dont le champ `justification` est vide : elle ferme la porte au lieu de l'ouvrir.

**Correction** : Ajouter `justification = "…"` (et idéalement `auteur` et `date`) à la dérogation, ou la supprimer.

**Pour le PO et le DPO** : Une exception à une règle de sécurité a été posée sans explication écrite.

## LGA002

**Dérogation qui ne couvre aucun constat** · famille configuration · gravité par défaut : avertissement

Cette dérogation ne s'applique plus à rien : elle peut être retirée.

Une dérogation qui ne correspond à aucun constat est souvent le reste d'un ancien problème corrigé, ou une faute de frappe dans `regle` ou `endroit`. La laisser en place masquerait un vrai constat futur au même endroit.

**Correction** : Supprimer la dérogation, ou corriger son code de règle ou son endroit.

**Pour le PO et le DPO** : Une exception devenue inutile traîne dans la configuration.

## LGA101

**Nœud supprimé ou renommé** · famille compatibilité · gravité par défaut : bloquant · seulement dans `lgaudit diff`

Les fils en pause sur ce nœud ne pourront plus reprendre.

Un fil en cours sauvegarde, dans son point de reprise, le nom du prochain nœud à exécuter. Si ce nœud disparaît (suppression ou renommage), la reprise échoue : la documentation LangGraph admet qu'il n'existe ni épinglage de version ni index des fils en cours. Les fils en attente d'un humain sont les premiers touchés.

**Correction** : Garder l'ancien nœud le temps que les fils en cours se terminent (il peut rediriger vers le nouveau), ou migrer les fils avant le déploiement, puis le retirer dans une version ultérieure.

**Pour le PO et le DPO** : Des conversations en cours (par exemple en attente de validation) seront bloquées après la mise en production.

## LGA102

**Clé d'état supprimée ou renommée** · famille compatibilité · gravité par défaut : bloquant · seulement dans `lgaudit diff`

Les points de reprise existants contiennent encore cette clé ; le code ne la connaît plus.

L'état sauvegardé d'un fil en cours garde l'ancienne clé. Au mieux sa valeur est perdue en silence, au pire un nœud qui lit la nouvelle clé échoue sur un fil repris. Un renommage est vu comme une suppression suivie d'un ajout.

**Correction** : Ajouter la nouvelle clé à côté de l'ancienne, lire les deux pendant la transition, puis retirer l'ancienne quand plus aucun fil ne l'utilise.

**Pour le PO et le DPO** : Une information mémorisée par les conversations en cours sera perdue ou provoquera des erreurs.

## LGA103

**Type de clé rétréci ou clé devenue obligatoire** · famille compatibilité · gravité par défaut : bloquant · seulement dans `lgaudit diff`

Des valeurs déjà sauvegardées peuvent ne plus être valides.

Si le type d'une clé accepte moins de valeurs qu'avant (par exemple `str | None` devient `str`), ou si une clé facultative devient obligatoire, un fil repris peut porter une valeur ou une absence que le nouveau code refuse (validation Pydantic, `KeyError`).

**Correction** : Élargir le type plutôt que le rétrécir, donner une valeur par défaut, ou migrer les points de reprise.

**Pour le PO et le DPO** : Les conversations en cours risquent d'échouer à la reprise à cause d'un changement de format.

## LGA104

**Réducteur ajouté, retiré ou changé** · famille compatibilité · gravité par défaut : bloquant · seulement dans `lgaudit diff`

La façon de fusionner cette clé change pour des fils déjà commencés.

Le réducteur (`Annotated[list, operator.add]`, `add_messages`…) décide comment une mise à jour se combine avec la valeur existante. Le changer en cours de vie d'un fil peut doubler, écraser ou perdre des valeurs déjà accumulées (historique de messages, journal).

**Correction** : Introduire une nouvelle clé avec le nouveau réducteur et migrer, plutôt que de changer le réducteur en place.

**Pour le PO et le DPO** : L'historique des conversations en cours peut être dupliqué ou perdu.

## LGA105

**Arête retirée vers un nœud qui interrompt** · famille compatibilité · gravité par défaut : avertissement · seulement dans `lgaudit diff`

Un chemin vers un point de validation humaine a disparu.

Retirer une arête qui menait à un nœud contenant une interruption change le parcours des fils en pause et peut contourner une validation humaine. Ce n'est pas toujours une erreur, mais c'est à vérifier.

**Correction** : Vérifier que la validation humaine reste sur tous les chemins qui en ont besoin.

**Pour le PO et le DPO** : Une étape de validation humaine n'est peut-être plus sur le chemin de certaines demandes.

## LGA201

**Effet de bord avant interrupt()** · famille rejeu · gravité par défaut : bloquant

À la reprise, le nœud repart du début : cet effet de bord sera répété.

Quand un humain répond à `interrupt()`, LangGraph réexécute le nœud depuis sa première ligne. Tout ce qui est placé avant l'interruption est rejoué : un paiement, un envoi, une écriture ou une requête facturée se produit deux fois (cas reproduit de double paiement, issue langgraph #9185 ; appels d'outils longs rejoués, #7417).

**Correction** : Déplacer l'effet de bord après `interrupt()`, ou dans un nœud séparé placé après le nœud d'approbation, ou le rendre idempotent avec une clé enregistrée dans l'état.

**Pour le PO et le DPO** : Une action réelle (paiement, envoi, requête facturée) peut être exécutée deux fois quand un humain valide.

## LGA202

**Interruption sans checkpointer** · famille rejeu · gravité par défaut : bloquant

`interrupt()` ou `interrupt_before/after` ne peut pas fonctionner sans checkpointer.

Pour mettre un fil en pause, LangGraph doit sauvegarder son état. Sans `checkpointer` au `compile`, l'interruption lève une erreur à l'exécution, ou la validation humaine ne peut jamais reprendre. Les sous-graphes héritent du checkpointer du parent, et LangGraph Platform en fournit un : ces cas ne sont pas signalés.

**Correction** : Passer un checkpointer à `compile(checkpointer=...)` (PostgresSaver en production, InMemorySaver en test).

**Pour le PO et le DPO** : La validation humaine prévue dans le parcours ne peut pas fonctionner telle quelle.

## LGA203

**Effet de bord sans clé d'idempotence** · famille rejeu · gravité par défaut : avertissement

Si le nœud est rejoué (reprise, nouvelle tentative), l'effet se répète.

Un nœud peut s'exécuter plus d'une fois : reprise après une erreur, politique de nouvelle tentative, rejeu après interruption. Un effet de bord sans clé d'idempotence visible (identifiant d'opération, upsert, contrôle « déjà fait ») peut alors se produire plusieurs fois.

**Correction** : Calculer une clé d'idempotence (par exemple à partir du thread_id et de l'étape), la passer au service appelé ou vérifier dans l'état que l'action n'a pas déjà eu lieu.

**Pour le PO et le DPO** : En cas d'incident technique, une action réelle peut être répétée.

## LGA204

**Effet de bord sensible sans approbation humaine** · famille rejeu · gravité par défaut : avertissement

Une exécution de requête, un envoi ou une écriture a lieu sans validation humaine en amont.

Pour un agent qui exécute des requêtes, envoie des messages ou écrit des données, une validation humaine avant l'action est la barrière la plus simple contre une erreur du modèle. lgaudit cherche un nœud contenant `interrupt()` ou un `interrupt_before` sur tous les chemins qui mènent au nœud.

**Correction** : Ajouter un nœud d'approbation avec `interrupt()` avant l'action, au moins quand elle est coûteuse ou sensible.

**Pour le PO et le DPO** : Une action réelle est déclenchée par l'agent sans qu'un humain puisse la valider.

## LGA301

**Donnée personnelle persistée sans purge** · famille données personnelles · gravité par défaut : bloquant

Cette clé d'état porte une donnée personnelle et le checkpointer la conserve sans limite de durée.

Chaque point de reprise est une copie complète de l'état. Une clé comme `salaire`, `email` ou `date_naissance` se retrouve donc stockée à chaque étape de chaque conversation, sans politique de purge détectée (TTL, suppression des fils, rétention). Le RGPD impose une durée de conservation limitée et justifiée.

**Correction** : Ne garder dans l'état que des identifiants ou des agrégats, et configurer une purge (TTL du checkpointer, suppression des fils terminés, `delete_thread`).

**Pour le PO et le DPO** : Des données personnelles sont conservées dans les sauvegardes de conversation sans durée limite (RGPD).

## LGA302

**Checkpointer persistant sans rétention** · famille données personnelles · gravité par défaut : bloquant

Les points de reprise sont stockés durablement sans politique de purge détectée.

Un checkpointer Postgres, SQLite fichier, Redis… garde tous les points de reprise de tous les fils, indéfiniment par défaut. Ils contiennent les questions, les réponses et les résultats. Sans TTL ni purge, la base grossit et les données restent au-delà de toute durée de conservation.

**Correction** : Configurer une rétention : TTL du checkpointer (LangGraph Platform : `checkpointer.ttl` dans langgraph.json), tâche planifiée qui supprime les fils terminés (`delete_thread`), ou les deux.

**Pour le PO et le DPO** : Les conversations sont sauvegardées sans date d'effacement prévue (RGPD : durée de conservation).

## LGA303

**Traces sans masquage** · famille données personnelles · gravité par défaut : avertissement

Les traces envoient le contenu des entrées et sorties sans masquage.

LangSmith, Langfuse ou OpenTelemetry enregistrent par défaut le texte complet des entrées et sorties de chaque étape : questions, requêtes générées, résultats. Pour des données RH, c'est un transfert de données personnelles vers un outil tiers.

**Correction** : Activer le masquage (`LANGSMITH_HIDE_INPUTS` / `LANGSMITH_HIDE_OUTPUTS`, anonymiseur, `mask=` de Langfuse) ou n'envoyer que des métadonnées.

**Pour le PO et le DPO** : Les outils de suivi reçoivent le contenu des échanges, données personnelles comprises.

## LGA304

**Résultat brut dans un journal** · famille données personnelles · gravité par défaut : avertissement

Un journal ou une trace écrit un résultat brut plutôt qu'une empreinte.

Écrire les lignes renvoyées par une requête dans un journal copie les données hors du système qui les protège (droits d'accès, masquage). Pour la traçabilité, une empreinte (hash) et un nombre de lignes suffisent à prouver ce qui a été renvoyé.

**Correction** : Journaliser `hash` et `len` du résultat plutôt que son contenu.

**Pour le PO et le DPO** : Les journaux techniques contiennent des données qui devraient rester dans la base.

## LGA401

**Cycle sans compteur ni garde** · famille hygiène du graphe · gravité par défaut : avertissement

Une boucle du graphe ne montre aucun compteur ni condition d'arrêt chiffrée.

Une boucle (autocorrection, agent ↔ outils) qui ne s'arrête que sur la décision du modèle peut tourner jusqu'à `recursion_limit` : coût, latence et erreur finale. lgaudit cherche une comparaison numérique dans les fonctions de routage du cycle ou un compteur dans l'état.

**Correction** : Ajouter un compteur dans l'état (`tentatives`) et une comparaison dans la fonction de routage.

**Pour le PO et le DPO** : Une boucle de l'agent n'a pas de limite claire : risque de coût et de lenteur.

## LGA402

**Nœud inaccessible** · famille hygiène du graphe · gravité par défaut : avertissement

Aucun chemin ne mène de START à ce nœud.

Un nœud déclaré mais jamais atteint est du code mort, ou le signe d'une arête oubliée.

**Correction** : Relier le nœud ou le supprimer.

**Pour le PO et le DPO** : Une étape prévue de l'agent n'est jamais exécutée.

## LGA403

**Nœud sans chemin vers END** · famille hygiène du graphe · gravité par défaut : avertissement

Depuis ce nœud, l'exécution ne peut jamais se terminer.

Si aucun chemin ne mène à END (ni à un nœud final), un fil qui passe par ce nœud tourne jusqu'à `recursion_limit` et finit en erreur.

**Correction** : Ajouter une arête de sortie vers END ou vers un nœud final.

**Pour le PO et le DPO** : Certaines demandes ne peuvent jamais aboutir.

## LGA404

**Arête conditionnelle sans path_map** · famille hygiène du graphe · gravité par défaut : avertissement

Les destinations de ce routage sont invisibles pour l'audit et pour le dessin.

Sans `path_map` (ni annotation `Literal[...]` sur la fonction de routage), LangGraph ne sait pas où l'arête peut mener avant l'exécution : le diagramme est incomplet et les vérifications de chemin (accessibilité, approbation en amont) deviennent incertaines.

**Correction** : Passer la liste des destinations en troisième argument de `add_conditional_edges`, ou annoter la fonction avec `-> Literal["a", "b"]`.

**Pour le PO et le DPO** : Une partie du parcours de l'agent n'est pas lisible sur le schéma.

## LGA405

**Graphe cyclique sans recursion_limit** · famille hygiène du graphe · gravité par défaut : avertissement

Le graphe contient une boucle et aucune `recursion_limit` explicite n'est configurée.

La limite par défaut de LangGraph s'applique en silence. Une valeur explicite, choisie pour le cas d'usage, documente le budget de l'agent et évite une erreur tardive et coûteuse.

**Correction** : Passer `config={"recursion_limit": N}` à l'invocation ou via `.with_config(recursion_limit=N)`.

**Pour le PO et le DPO** : La limite de boucles de l'agent n'est pas choisie explicitement.

## LGA501

**Dépendance LangChain/LangGraph vulnérable** · famille dépendances · gravité par défaut : avertissement

Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.

lgaudit lance `pip-audit` sur les versions de `langchain*`/`langgraph*` trouvées dans le lockfile ou les fichiers de dépendances. Un avis de gravité critique ferme la porte. Si `pip-audit` n'est pas disponible ou ne peut pas joindre sa base, le constat est « non vérifié » : jamais un faux vert.

**Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

**Pour le PO et le DPO** : Une bibliothèque utilisée par l'agent a une faille de sécurité connue.

## LGA601

**Aucun jeu d'évaluation** · famille présence · gravité par défaut : avertissement

Aucun jeu d'évaluation n'a été trouvé dans le projet.

Sans jeu d'évaluation (questions de référence et réponses attendues), un changement de prompt, de modèle ou de graphe ne peut pas être mesuré avant la mise en production. lgaudit cherche un dossier `evals/`, des fichiers `*eval*` ou l'usage de LangSmith `evaluate`, openevals, agentevals, deepeval, ragas.

**Correction** : Créer un petit jeu d'évaluation (20 à 50 cas) et une commande qui le lance.

**Pour le PO et le DPO** : La qualité des réponses n'est pas mesurée avant chaque mise en production.

## LGA602

**Évaluations absentes de la CI** · famille présence · gravité par défaut : avertissement

Des évaluations existent mais aucune CI ne les lance.

Des évaluations lancées seulement à la main finissent par ne plus l'être. lgaudit cherche leur mention dans les fichiers de CI (GitHub Actions, GitLab CI…) ou dans une cible `make` appelée par la CI.

**Correction** : Lancer les évaluations dans la CI, au moins une version rapide et gratuite (modèle simulé ou cassette).

**Pour le PO et le DPO** : Les tests de qualité existent mais ne protègent pas automatiquement la mise en production.

## LGA603

**Aucune télémétrie** · famille présence · gravité par défaut : avertissement

Aucune configuration de traces (LangSmith, Langfuse, OpenTelemetry) n'a été trouvée.

Sans traces, un incident en production ne peut pas être reconstitué : quelle question, quel chemin, quel coût. Les traces doivent être masquées pour des données personnelles (voir LGA303).

**Correction** : Configurer LangSmith, Langfuse ou un export OpenTelemetry, avec masquage.

**Pour le PO et le DPO** : En cas de problème, il sera difficile de comprendre ce que l'agent a fait.

## LGA604

**Modèle codé en dur** · famille présence · gravité par défaut : avertissement

Une classe de modèle d'un fournisseur est instanciée directement dans le code.

Instancier `ChatOpenAI(...)`, `ChatAnthropic(...)`… lie le code à un fournisseur : changer de modèle (coût, souveraineté, interdiction d'un fournisseur) demande une modification du code. `init_chat_model("fournisseur:modele")` lu depuis la configuration, ou un modèle injecté, évite cela.

**Correction** : Utiliser `init_chat_model` avec un nom de modèle venu de la configuration, ou injecter le modèle.

**Pour le PO et le DPO** : Changer de fournisseur de modèle demande de modifier le code.

