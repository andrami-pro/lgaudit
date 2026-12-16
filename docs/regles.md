# Règles de lgpact

Document généré par `lgpact rules --format markdown` : ne pas modifier à la main.

Gravité par défaut : *bloquant* ferme la porte, *avertissement* la laisse ouverte. Les deux se changent par règle dans la configuration (`[tool.lgpact.gravites]`).

| Code | Famille | Gravité | Titre |
|---|---|---|---|
| [LGA001](#lga001) | configuration | bloquant | Dérogation sans justification |
| [LGA002](#lga002) | configuration | avertissement | Dérogation qui ne couvre aucun constat |
| [LGA003](#lga003) | configuration | avertissement | Partie du projet non auditée |
| [LGA101](#lga101) | compatibilité | bloquant | Nœud supprimé ou renommé *(comparaison)* |
| [LGA102](#lga102) | compatibilité | avertissement | Clé d'état supprimée ou renommée *(comparaison)* |
| [LGA103](#lga103) | compatibilité | bloquant | Type de clé rétréci ou clé devenue obligatoire *(comparaison)* |
| [LGA104](#lga104) | compatibilité | bloquant | Réducteur ajouté, retiré ou changé *(comparaison)* |
| [LGA105](#lga105) | compatibilité | avertissement | Arête retirée vers un nœud qui interrompt *(comparaison)* |
| [LGA106](#lga106) | compatibilité | bloquant | Fils en cours sur un nœud que cette version n'a pas *(comparaison)* |
| [LGA201](#lga201) | rejeu | bloquant | Effet de bord avant interrupt() |
| [LGA202](#lga202) | rejeu | bloquant | Interruption sans checkpointer |
| [LGA203](#lga203) | rejeu | avertissement | Effet de bord sans clé d'idempotence |
| [LGA204](#lga204) | rejeu | avertissement | Effet de bord sensible sans approbation humaine |
| [LGA205](#lga205) | rejeu | avertissement | Validation humaine posée sur un outil que l'agent n'a pas |
| [LGA301](#lga301) | données personnelles | bloquant | Donnée personnelle persistée sans purge |
| [LGA302](#lga302) | données personnelles | bloquant | Checkpointer persistant sans rétention |
| [LGA303](#lga303) | données personnelles | avertissement | Traces sans masquage |
| [LGA304](#lga304) | données personnelles | avertissement | Résultat brut dans un journal |
| [LGA305](#lga305) | données personnelles | avertissement | Donnée personnelle passée à interrupt() avec des traces actives |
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
| [LGA605](#lga605) | présence | avertissement | Effet du contrat sans évaluation |
| [LGA701](#lga701) | contrat | avertissement | Effet de bord non déclaré au contrat |
| [LGA702](#lga702) | contrat | avertissement | Effet déclaré introuvable dans le code |

## LGA001

**Dérogation sans justification** · famille configuration · gravité par défaut : bloquant

Une dérogation doit dire pourquoi la règle ne s'applique pas ici.

Une dérogation est une décision d'équipe écrite : elle désactive une règle à un endroit précis. Sans justification, personne ne peut relire la décision ni savoir quand la retirer. lgpact refuse donc une dérogation dont le champ `justification` est vide : elle ferme la porte au lieu de l'ouvrir.

**Correction** : Ajouter `justification = "…"` (et idéalement `auteur` et `date`) à la dérogation, ou la supprimer.

**Pour le PO et le DPO** : Une exception à une règle de sécurité a été posée sans explication écrite.

## LGA002

**Dérogation qui ne couvre aucun constat** · famille configuration · gravité par défaut : avertissement

Cette dérogation ne s'applique plus à rien : elle peut être retirée.

Une dérogation qui ne correspond à aucun constat est souvent le reste d'un ancien problème corrigé, ou une faute de frappe dans `regle` ou `endroit`. La laisser en place masquerait un vrai constat futur au même endroit.

**Correction** : Supprimer la dérogation, ou corriger son code de règle ou son endroit.

**Pour le PO et le DPO** : Une exception devenue inutile traîne dans la configuration.

## LGA003

**Partie du projet non auditée** · famille configuration · gravité par défaut : avertissement

lgpact n'a pas pu lire cette partie de l'agent : l'absence de constat n'y prouve rien.

lgpact modélise les graphes construits avec `StateGraph`. Il ne lit pas l'API fonctionnelle (`@entrypoint`, `@task`), ni un graphe dont aucun nœud n'a pu être résolu. Des agents préfabriqués (`create_agent`, `create_react_agent`, `create_deep_agent`), il lit les outils, l'approbation humaine et le checkpointer ; « agent lu en partie » dit ce qui lui a échappé : outils venus d'un autre paquet ou d'un serveur MCP, middleware du projet, `interrupt_on` calculé, et les données que garde un checkpointer persistant. Un checkpointer reçu en paramètre est suivi jusqu'à l'endroit où le projet le construit (appels hors tests, valeur rendue par une fonction du projet, annotation du paramètre) ; quand cette piste s'arrête, le constat « checkpointer non identifié » dit que LGA301 et LGA302 n'ont pas pu s'appliquer au graphe. Quand le projet importe langgraph, langchain ou deepagents sans qu'aucun graphe ne soit lu, aucune règle de rejeu, de données ou d'hygiène ne s'applique : la porte reste ouverte sans que rien n'ait été vérifié. Ce constat le dit, dans tous les formats de rapport. Avec un contrat, deux autres cas : « effet déclaré non vérifié », quand un effet du contrat (`appel` ou `outil`) existe dans le code mais n'a pu être rattaché à aucun nœud, donc à aucune règle de rejeu ; et « outil non vérifié », quand un outil déclaré `approbation = true` ou `idempotent = false` passe par un appel que lgpact ne sait pas trancher (liste d'outils ou filtre par nom illisible, `interrupt()` dans une branche, corps de l'outil hors du projet). C'est un avertissement, sauf dans deux cas où une porte ouverte serait un faux vert, et où il bloque : un fichier de l'agent n'a pas pu être lu (syntaxe refusée par le Python qui lance lgpact, fichier trop gros) ; ou, dans `lgpact diff`, un graphe n'est plus lisible en entier et des nœuds de la base ne s'y retrouvent pas. `[gravites] LGA003 = "bloquant"` le fait bloquer dans tous les cas, pour qu'une CI refuse un audit partiel.

**Correction** : Vérifier cette partie à la main (effets de bord avant `interrupt()`, checkpointer, rétention), ou l'écrire avec `StateGraph` pour que lgpact la lise. Pour un checkpointer non identifié : annoter le paramètre avec sa classe (`PostgresSaver`, `InMemorySaver`) ou le construire dans une fonction du projet. Une fois vérifiée, poser une dérogation justifiée.

**Pour le PO et le DPO** : Une partie de l'agent n'a pas été contrôlée par l'outil : un rapport sans alerte ne la couvre pas.

## LGA101

**Nœud supprimé ou renommé** · famille compatibilité · gravité par défaut : bloquant · seulement dans `lgpact diff`

Les fils en pause sur ce nœud ne pourront plus reprendre.

Un fil en cours sauvegarde, dans son point de reprise, le nom du prochain nœud à exécuter. Si ce nœud disparaît (suppression ou renommage), la reprise échoue : la documentation LangGraph admet qu'il n'existe ni épinglage de version ni index des fils en cours. Les fils en attente d'un humain sont les premiers touchés.

**Correction** : Garder l'ancien nœud le temps que les fils en cours se terminent (il peut rediriger vers le nouveau), ou migrer les fils avant le déploiement, puis le retirer dans une version ultérieure. `lgpact migrate --base REF` écrit le fragment à ajouter.

**Pour le PO et le DPO** : Des conversations en cours (par exemple en attente de validation) seront bloquées après la mise en production.

## LGA102

**Clé d'état supprimée ou renommée** · famille compatibilité · gravité par défaut : avertissement · seulement dans `lgpact diff`

Les points de reprise existants contiennent encore cette clé ; le code ne la connaît plus.

Supprimer une clé est compatible pour LangGraph : un fil repris ignore l'ancienne valeur, et le graphe continue (documentation « Graph migrations », vérifié avec LangGraph 1.3.3). Le risque est le renommage, vu comme une suppression suivie d'un ajout : la valeur des fils en cours reste sous l'ancien nom, et un nœud qui lit la nouvelle clé la trouve vide ou échoue (`KeyError`). D'où un avertissement pour une clé retirée, et un constat bloquant pour une clé renommée : une seule clé retirée et une seule clé ajoutée du même type. Si ce n'est pas un renommage, posez une dérogation ; `[gravites]` fixe une gravité unique pour les deux cas.

**Correction** : Ajouter la nouvelle clé à côté de l'ancienne, lire les deux pendant la transition, puis retirer l'ancienne quand plus aucun fil ne l'utilise. `lgpact migrate --base REF` écrit la clé à redéclarer.

**Pour le PO et le DPO** : Si une information a été renommée, les conversations en cours peuvent la perdre.

## LGA103

**Type de clé rétréci ou clé devenue obligatoire** · famille compatibilité · gravité par défaut : bloquant · seulement dans `lgpact diff`

Des valeurs déjà sauvegardées peuvent ne plus être valides.

Si le type d'une clé accepte moins de valeurs qu'avant (par exemple `str | None` devient `str`), ou si une clé facultative devient obligatoire, un fil repris peut porter une valeur ou une absence que le nouveau code refuse (validation Pydantic, `KeyError`).

**Correction** : Élargir le type plutôt que le rétrécir, donner une valeur par défaut, ou migrer les points de reprise.

**Pour le PO et le DPO** : Les conversations en cours risquent d'échouer à la reprise à cause d'un changement de format.

## LGA104

**Réducteur ajouté, retiré ou changé** · famille compatibilité · gravité par défaut : bloquant · seulement dans `lgpact diff`

La façon de fusionner cette clé change pour des fils déjà commencés.

Le réducteur (`Annotated[list, operator.add]`, `add_messages`…) décide comment une mise à jour se combine avec la valeur existante. Le changer en cours de vie d'un fil peut doubler, écraser ou perdre des valeurs déjà accumulées (historique de messages, journal).

**Correction** : Introduire une nouvelle clé avec le nouveau réducteur et migrer, plutôt que de changer le réducteur en place.

**Pour le PO et le DPO** : L'historique des conversations en cours peut être dupliqué ou perdu.

## LGA105

**Arête retirée vers un nœud qui interrompt** · famille compatibilité · gravité par défaut : avertissement · seulement dans `lgpact diff`

Un chemin vers un point de validation humaine a disparu.

Retirer une arête qui menait à un nœud contenant une interruption change le parcours des fils en pause et peut contourner une validation humaine. Ce n'est pas toujours une erreur, mais c'est à vérifier.

**Correction** : Vérifier que la validation humaine reste sur tous les chemins qui en ont besoin.

**Pour le PO et le DPO** : Une étape de validation humaine n'est peut-être plus sur le chemin de certaines demandes.

## LGA106

**Fils en cours sur un nœud que cette version n'a pas** · famille compatibilité · gravité par défaut : bloquant · seulement dans `lgpact diff`

Le checkpointer contient en ce moment des fils qui attendent ce nœud.

Cette règle ne s'applique que si `lgpact diff --threads` reçoit la base du checkpointer. LGA101 dit qu'un changement peut perdre des fils ; celle-ci les compte. Avec LangGraph 1.3.3, un fil repris alors que son nœud n'existe plus se termine sans erreur et sans exécuter l'étape. Il n'est pas effacé : son point de reprise reste dans la base, et il repart si un nœud de ce nom revient et si la réponse humaine est donnée de nouveau. Exception : pour un nœud de sous-graphe, le graphe appelant continue sans lui et l'étape est perdue pour de bon. La règle avertit donc aussi pour les fils qui attendent un nœud absent des deux versions : un déploiement précédent les a déjà bloqués. Une dérogation posée sur LGA101 ne couvre pas LGA106. Seuls des comptes par nœud sont lus, jamais le contenu des conversations (ADR 0005).

**Correction** : Garder l'ancien nœud jusqu'à ce que ces fils soient terminés (`lgpact migrate --base REF` écrit le fragment), ou attendre qu'ils le soient avant de déployer.

**Pour le PO et le DPO** : Des demandes en cours, comptées dans la base, seront bloquées si cette version est mise en production.

## LGA201

**Effet de bord avant interrupt()** · famille rejeu · gravité par défaut : bloquant

À la reprise, le nœud repart du début : cet effet de bord sera répété.

Quand un humain répond à `interrupt()`, LangGraph réexécute le nœud depuis sa première ligne. Tout ce qui est placé avant l'interruption est rejoué : un paiement, un envoi, une écriture ou une requête facturée se produit deux fois (cas reproduit de double paiement, issue langgraph #9185 ; appels d'outils longs rejoués, #7417). Une fonction `@task` de LangGraph n'est pas rejouée : son résultat est enregistré, et la reprise le relit (vérifié avec LangGraph 1.3.3), sauf si l'interruption est dans la tâche elle-même ou si `.func` est appelée directement. Un appel dont le nom évoque un effet n'est pas signalé quand tout le corps de la fonction a été lu et ne fait que calculer. Un nom trop courant (`create`, `post`, `commit`) compte quand le récepteur vient d'un client HTTP, d'une base SQL ou d'un service connu (Stripe, Twilio, Slack, AWS, GitHub, Jira, Notion). Un outil qui interrompt lui-même est vérifié aussi : `ToolNode` le relance depuis le début. Un appel à Stripe avec une `idempotency_key` que la reprise recalcule à l'identique n'est pas signalé ; Stripe peut oublier une clé vieille de 24 heures : au-delà, l'appel rejoué peut refaire le paiement.

**Correction** : Déplacer l'effet de bord après `interrupt()`, ou dans un nœud séparé placé après le nœud d'approbation, ou le mettre dans une fonction `@task` (`from langgraph.func import task`), ou le rendre idempotent avec une clé enregistrée dans l'état.

**Pour le PO et le DPO** : Une action réelle (paiement, envoi, requête facturée) peut être exécutée deux fois quand un humain valide.

## LGA202

**Interruption sans checkpointer** · famille rejeu · gravité par défaut : bloquant

`interrupt()` ou `interrupt_before/after` ne peut pas fonctionner sans checkpointer.

Pour mettre un fil en pause, LangGraph doit sauvegarder son état. Sans `checkpointer` au `compile`, l'interruption lève une erreur à l'exécution, ou la validation humaine ne peut jamais reprendre. Les sous-graphes héritent du checkpointer du parent, et LangGraph Platform en fournit un : ces cas ne sont pas signalés. Un checkpointer posé après `compile()` (`agent.checkpointer = saver`) ou passé par `compile(**options)` compte aussi : quand lgpact ne peut pas l'identifier, il le dit avec LGA003. Un agent préfabriqué qui demande une validation (`HumanInTheLoopMiddleware`, `interrupt_on`, un outil qui appelle `interrupt()`) suit la même règle : la pause a lieu, puis la reprise échoue (« Cannot use Command(resume=...) without checkpointer », langchain 1.7.0). Un sous-agent exécuté dans un outil ou un nœud hérite du checkpointer de l'agent qui l'appelle : il n'est pas signalé.

**Correction** : Passer un checkpointer à `compile(checkpointer=...)` ou à `create_agent(checkpointer=...)` (PostgresSaver en production, InMemorySaver en test).

**Pour le PO et le DPO** : La validation humaine prévue dans le parcours ne peut pas fonctionner telle quelle.

## LGA203

**Effet de bord sans clé d'idempotence** · famille rejeu · gravité par défaut : avertissement

Si le nœud est rejoué (reprise, nouvelle tentative), l'effet se répète.

Un nœud peut s'exécuter plus d'une fois : reprise après une erreur, politique de nouvelle tentative, rejeu après interruption. Un effet de bord sans clé d'idempotence peut alors se produire plusieurs fois. La clé ne compte que si elle arrive dans l'appel de l'effet : un argument, positionnel ou nommé, dont le nom ou la valeur est une clé (`idempotency_key=`, `job_id=cle_idempotence`, `request_id`…), directement ou par une variable qui en dérive. Une clé qui vaut `None` ou une chaîne vide, ou une variable `cle_idempotence` calculée mais jamais passée à l'appel, ne protège de rien : le constat le dit. En tiennent lieu un upsert, un `ON CONFLICT` ou un `MERGE` écrits dans une requête ou un nom d'appel, et un test « déjà fait » dans une condition ; un commentaire ou une docstring ne comptent pas. Un nœud qui a plusieurs effets sans clé reçoit un constat par appel distinct. Avec un contrat, `idempotent = false` sur un effet déclaré attend cette clé, et `idempotent = true` lève le constat ; sur un effet déclaré par `outil`, la clé est cherchée dans les appels du corps de l'outil.

**Correction** : Calculer une clé d'idempotence (par exemple à partir du thread_id et de l'étape) et la passer au service appelé, dans l'appel lui-même, ou tester dans l'état que l'action n'a pas déjà eu lieu.

**Pour le PO et le DPO** : En cas d'incident technique, une action réelle peut être répétée.

## LGA204

**Effet de bord sensible sans approbation humaine** · famille rejeu · gravité par défaut : avertissement

Une exécution de requête, un envoi ou une écriture a lieu sans validation humaine en amont.

Pour un agent qui exécute des requêtes, envoie des messages ou écrit des données, une validation humaine avant l'action est la barrière la plus simple contre une erreur du modèle. lgpact cherche un nœud contenant `interrupt()` ou un `interrupt_before` sur tous les chemins qui mènent au nœud. Avec un contrat, `approbation = true` sur un effet déclaré exige cette validation : un seul chemin qui atteint l'effet sans passer par l'interruption (une arête qui saute le nœud d'approbation) rend le constat bloquant, et le message écrit ce chemin. `approbation = false` lève le constat. Un effet déclaré par `outil` (ou un `appel` écrit dans le corps d'un outil) est suivi jusqu'aux appels qui exécutent l'outil (`tools_by_name[nom]`, `tool.invoke`, `ToolNode`) : quand le nœud filtre par nom (`if tool_call["name"] in hitl_tools`), l'outil doit atteindre son appel après un `interrupt()` du même passage, ou après un nœud d'approbation en amont. Ce qui ne se décide pas sort en LGA003 « outil non vérifié ». Dans un agent préfabriqué, la validation est l'entrée d'`interrupt_on` qui porte le nom de l'outil ; un outil à effet sensible sans cette entrée est signalé.

**Correction** : Ajouter un nœud d'approbation avec `interrupt()` avant l'action, au moins quand elle est coûteuse ou sensible, et retirer toute arête qui mène à l'action sans passer par lui.

**Pour le PO et le DPO** : Une action réelle est déclenchée par l'agent sans qu'un humain puisse la valider.

## LGA205

**Validation humaine posée sur un outil que l'agent n'a pas** · famille rejeu · gravité par défaut : avertissement

`interrupt_on` nomme un outil inconnu : la validation ne se déclenche jamais.

`HumanInTheLoopMiddleware(interrupt_on={...})` et `create_deep_agent(interrupt_on={...})` associent une validation à un nom d'outil. Quand aucun outil ne porte ce nom, LangChain ne lève pas d'erreur : la pause n'a pas lieu et l'outil s'exécute (vérifié avec langchain 1.7.0 et deepagents 0.7.53). Deux causes courantes : une faute de frappe (`sendEmail` pour `send_email`), ou le nom de la fonction Python quand le décorateur en donne un autre (`@tool("envoyer")`). Le constat bloque quand le nom écrit ressemble à celui d'un outil de l'agent qui s'exécute sans validation. Sinon c'est un avertissement : une entrée restée après le retrait d'un outil est sans danger. La règle se tait quand la liste des outils n'a pas pu être lue en entier, et quand le nom est celui d'un outil d'un autre agent du projet (dictionnaire commun).

**Correction** : Écrire dans `interrupt_on` le nom exact de l'outil, tel que le modèle l'appelle (`outil.name`), ou retirer l'entrée si l'outil n'existe plus.

**Pour le PO et le DPO** : Une action que l'équipe croit soumise à validation part sans que personne ne la valide.

## LGA301

**Donnée personnelle persistée sans purge** · famille données personnelles · gravité par défaut : bloquant

Cette clé d'état porte une donnée personnelle et le checkpointer la conserve sans limite de durée.

Chaque point de reprise est une copie complète de l'état. Une clé comme `salaire`, `email` ou `date_naissance` se retrouve donc stockée à chaque étape de chaque conversation, sans politique de purge détectée (TTL, suppression des fils, rétention). Le RGPD impose une durée de conservation limitée et justifiée. Sans contrat, la clé est reconnue à son nom ; quand le contrat déclare `donnees.cles_personnelles`, ces clés, et elles seules, sont concernées.

**Correction** : Ne garder dans l'état que des identifiants ou des agrégats, et configurer une purge (TTL du checkpointer, suppression des fils terminés, `delete_thread`).

**Pour le PO et le DPO** : Des données personnelles sont conservées dans les sauvegardes de conversation sans durée limite (RGPD).

## LGA302

**Checkpointer persistant sans rétention** · famille données personnelles · gravité par défaut : bloquant

Les points de reprise sont stockés durablement sans politique de purge détectée.

Un checkpointer Postgres, SQLite fichier, Redis… garde tous les points de reprise de tous les fils, indéfiniment par défaut. Ils contiennent les questions, les réponses et les résultats. Sans TTL ni purge, la base grossit et les données restent au-delà de toute durée de conservation. Quand le contrat déclare `duree_fil_jours`, la rétention doit aussi être au moins égale à cette durée, là où elle se lit sans exécuter le code (`checkpointer.ttl.default_ttl` de langgraph.json, `donnees.retention_jours` du contrat) : sinon un fil en pause est purgé avant sa reprise. Sans contrat, un indice écrit dans le projet suffit (`ttl`, `purge`, `retention`, `delete_thread`…). Quand le contrat déclare `donnees.retention_jours`, la promesse se vérifie : seule compte une purge observable, c'est-à-dire le TTL de langgraph.json, un TTL passé au checkpointer ou écrit dans un fichier de configuration, ou un appel de purge (`delete_thread`, `prune`, `DELETE FROM checkpoints`) placé au niveau d'un module ou dans une fonction que le projet appelle ou qu'un fichier de CI, un Makefile ou un script nomme. Une fonction de purge que rien n'appelle, une constante `RETENTION_JOURS` ou un commentaire ne comptent pas. Un checkpointer reçu en paramètre est suivi jusqu'à sa construction (voir LGA003).

**Correction** : Configurer une rétention : TTL du checkpointer (LangGraph Platform : `checkpointer.ttl` dans langgraph.json), tâche planifiée qui supprime les fils terminés (`delete_thread`), ou les deux.

**Pour le PO et le DPO** : Les conversations sont sauvegardées sans date d'effacement prévue (RGPD : durée de conservation).

## LGA303

**Traces sans masquage** · famille données personnelles · gravité par défaut : avertissement

Les traces envoient le contenu des entrées et sorties sans masquage.

LangSmith, Langfuse ou OpenTelemetry enregistrent par défaut le texte complet des entrées et sorties de chaque étape : questions, requêtes générées, résultats. Pour des données RH, c'est un transfert de données personnelles vers un outil tiers. Quand le contrat déclare `traces_masquees = true`, ce constat est bloquant. lgpact cherche ici qu'un masquage est configuré, pas qu'il couvre tout : le champ d'erreur d'une trace échappe au masquage des entrées et des sorties (LGA305).

**Correction** : Activer le masquage (`LANGSMITH_HIDE_INPUTS` / `LANGSMITH_HIDE_OUTPUTS`, anonymiseur, `mask=` de Langfuse) ou n'envoyer que des métadonnées. Masquer les entrées et les sorties ne suffit pas : le champ d'erreur n'est pas couvert, et c'est là que part la valeur passée à `interrupt()` (LGA305). Écrire un test qui intercepte l'envoi réel et y cherche une donnée personnelle connue.

**Pour le PO et le DPO** : Les outils de suivi reçoivent le contenu des échanges, données personnelles comprises.

## LGA304

**Résultat brut dans un journal** · famille données personnelles · gravité par défaut : avertissement

Un journal ou une trace écrit un résultat brut plutôt qu'une empreinte.

Écrire les lignes renvoyées par une requête dans un journal copie les données hors du système qui les protège (droits d'accès, masquage). Pour la traçabilité, une empreinte (hash) et un nombre de lignes suffisent à prouver ce qui a été renvoyé. Sans contrat, un résultat brut se reconnaît à son nom (`rows`, `resultats`…) ; quand le contrat déclare `donnees.cles_personnelles`, ce sont ces clés, et elles seules, qui sont cherchées dans les journaux. Dans la fonction d'un nœud, une variable locale qui dérive d'une telle clé d'état (affectation, appel, f-string, indice, dépaquetage) compte comme elle. Les environnements d'évaluation (la suite déclarée au contrat, `evals/**/tasks/`, `evals/**/commun/`) portent des données synthétiques : ils sont exclus.

**Correction** : Journaliser `hash` et `len` du résultat plutôt que son contenu.

**Pour le PO et le DPO** : Les journaux techniques contiennent des données qui devraient rester dans la base.

## LGA305

**Donnée personnelle passée à interrupt() avec des traces actives** · famille données personnelles · gravité par défaut : avertissement

La valeur passée à `interrupt()` part dans le champ d'erreur des traces, hors du masquage.

`interrupt(valeur)` met le fil en pause en levant `GraphInterrupt`. Le traceur de LangChain enregistre cette exception comme l'erreur du nœud, sous la forme `repr(erreur)` suivie de la pile d'appels : le champ `error` de la trace contient donc `GraphInterrupt((Interrupt(value={...}),))`, avec la valeur entière. `hide_inputs` et `hide_outputs` du client LangSmith, comme `LANGSMITH_HIDE_INPUTS` et `LANGSMITH_HIDE_OUTPUTS`, ne s'appliquent qu'aux entrées et aux sorties : le champ d'erreur part tel quel (reproduit en interceptant l'envoi, avec langsmith 0.16.12, langchain-core 1.9.5 et langgraph 1.3.3). lgpact signale un `interrupt()` dont la valeur cite une clé personnelle (clé d'état lue, clé de dictionnaire, attribut, ou l'état entier) quand des traces sont activées. Sans contrat la clé est reconnue à son nom ; avec `donnees.cles_personnelles`, ce sont ces clés, et elles seules. Le nom d'une variable ne décide pas : dans la fonction du nœud, une variable locale qui dérive d'une clé personnelle de l'état (`texte = formater(state["email"])`, par affectation, appel, f-string, indice ou dépaquetage) porte cette donnée, et le constat cite la clé d'origine et la variable. Les graphes des environnements d'évaluation (la suite déclarée au contrat, `evals/**/tasks/`, `evals/**/commun/`) sont exclus : leurs données sont synthétiques. Quand le contrat déclare `traces_masquees = true`, le constat est bloquant. Il est levé quand le projet masque le champ d'erreur : `anonymizer=` du client LangSmith (appliqué aussi à l'erreur), ou un traceur qui remplace `_get_stacktrace`. Ce qui passe par une empreinte ou un masque (`hash`, `len`, `masquer`…) n'est pas compté. Pour Langfuse et OpenTelemetry le mécanisme n'a pas été vérifié : le constat est émis par prudence, le test demandé ci-dessous tranche.

**Correction** : Ne passer à `interrupt()` qu'un identifiant et ce que le valideur doit lire sans donnée de personne (l'interface relit le reste dans l'état, par `get_state`), ou masquer le champ d'erreur : `Client(anonymizer=...)` côté LangSmith, ou un traceur dont `_get_stacktrace` ne rend que le type de l'erreur et la pile (méthode interne de langchain-core, à surveiller à chaque montée de version). Dans tous les cas, écrire un test qui intercepte l'envoi réel (la requête HTTP du client de traces), fait passer un fil par l'interruption et vérifie qu'aucune donnée personnelle connue ne figure dans ce qui part.

**Pour le PO et le DPO** : La demande de validation envoyée à l'humain est copiée, en clair, dans l'outil de suivi, même quand le masquage est activé.

## LGA401

**Cycle sans compteur ni garde** · famille hygiène du graphe · gravité par défaut : avertissement

Une boucle du graphe ne montre aucun compteur ni condition d'arrêt chiffrée.

Une boucle (autocorrection, agent ↔ outils) qui ne s'arrête que sur la décision du modèle peut tourner jusqu'à `recursion_limit` : coût, latence et erreur finale. lgpact cherche une comparaison numérique dans les fonctions de routage du cycle ou un compteur dans l'état.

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

lgpact lance `pip-audit` sur les versions de `langchain*`/`langgraph*` trouvées dans le lockfile ou les fichiers de dépendances. Un avis de gravité critique ferme la porte. Si `pip-audit` n'est pas disponible ou ne peut pas joindre sa base, le constat est « non vérifié » : jamais un faux vert.

**Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

**Pour le PO et le DPO** : Une bibliothèque utilisée par l'agent a une faille de sécurité connue.

## LGA601

**Aucun jeu d'évaluation** · famille présence · gravité par défaut : avertissement

Aucun jeu d'évaluation n'a été trouvé dans le projet.

Sans jeu d'évaluation (questions de référence et réponses attendues), un changement de prompt, de modèle ou de graphe ne peut pas être mesuré avant la mise en production. lgpact cherche un dossier `evals/`, des fichiers `*eval*` ou l'usage de LangSmith `evaluate`, openevals, agentevals, deepeval, ragas.

**Correction** : Créer un petit jeu d'évaluation (20 à 50 cas) et une commande qui le lance.

**Pour le PO et le DPO** : La qualité des réponses n'est pas mesurée avant chaque mise en production.

## LGA602

**Évaluations absentes de la CI** · famille présence · gravité par défaut : avertissement

Des évaluations existent mais aucune CI ne les lance.

Des évaluations lancées seulement à la main finissent par ne plus l'être. lgpact cherche leur mention dans les fichiers de CI (GitHub Actions, GitLab CI…) ou dans une cible `make` appelée par la CI.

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

## LGA605

**Effet du contrat sans évaluation** · famille présence · gravité par défaut : avertissement

Un effet à risque déclaré au contrat n'est couvert par aucune tâche d'évaluation.

Les évaluations de l'agent sont des tâches Harbor rangées dans `evals/<suite>/tasks/<tâche>/`. Le `Task.md` de chaque tâche nomme l'effet qu'elle couvre par une ligne `Effet du contrat : <appel>` (plusieurs appels se séparent par des virgules). Pour chaque `[[contrat.effets]]` déclaré `approbation = true` ou `idempotent = false`, lgpact cherche au moins un `Task.md` qui le nomme, par la fin du nom pointé comme dans le code, ou par le nom de l'outil pour un effet déclaré par `outil`. Il cherche dans `[contrat.evaluation] suite` si elle est déclarée, sinon dans tous les `evals/*/tasks/*/Task.md` du projet. La règle vérifie que la tâche existe et dit ce qu'elle couvre ; elle ne la lance pas et ne lit pas son vérificateur. Sans contrat, elle ne produit rien.

**Correction** : Écrire une tâche pour cet effet (au moins « approuvé, exécuté une seule fois » et « rejeté, jamais exécuté ») et ajouter à son `Task.md` la ligne `Effet du contrat : <appel>`.

**Pour le PO et le DPO** : Une action à risque de l'agent n'est vérifiée par aucun scénario de test de bout en bout.

## LGA701

**Effet de bord non déclaré au contrat** · famille contrat · gravité par défaut : avertissement

Le code fait une action que le contrat de l'agent ne mentionne pas.

Le contrat (`[contrat]` de lgpact.toml) liste les effets de bord que l'agent a le droit de produire. lgpact reconnaît ici, par son nom, un appel qui exécute une requête, envoie, paie ou écrit, et aucune entrée `[[contrat.effets]]` ne lui correspond. Soit le contrat est en retard sur le code, soit l'agent fait quelque chose que l'équipe n'a pas décidé. Sans contrat, cette règle ne produit rien.

**Correction** : Ajouter une entrée `[[contrat.effets]]` avec `appel = "…"` (fin du nom pointé) et dire si elle demande une approbation et une clé d'idempotence, ou retirer l'appel du code.

**Pour le PO et le DPO** : L'agent fait une action réelle qui ne figure pas dans la liste validée par l'équipe.

## LGA702

**Effet déclaré introuvable dans le code** · famille contrat · gravité par défaut : avertissement

Le contrat déclare un effet de bord qu'aucun appel du code ne produit : il est périmé.

Un effet déclaré se retrouve dans le code par la fin de son nom pointé (`client.query` correspond à `self.client.query`). Si aucun appel ne correspond, l'appel a été renommé ou supprimé, ou le contrat contient une faute de frappe. Dans les trois cas, les vérifications attachées à cet effet (approbation, idempotence, rejeu) ne s'appliquent plus à rien. Un effet déclaré par `outil` se retrouve par le nom de l'outil : une fonction ou une classe `@tool`, un `StructuredTool`, ou à défaut ce nom écrit en clair dans le code.

**Correction** : Corriger `appel` (ou `outil`) pour qu'il reprenne le nom écrit dans le code, ou retirer l'entrée du contrat.

**Pour le PO et le DPO** : La liste des actions autorisées de l'agent ne correspond plus à ce qu'il fait.

