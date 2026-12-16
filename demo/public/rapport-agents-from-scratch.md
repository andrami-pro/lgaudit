# Rapport lgpact : agents-from-scratch

| | |
|---|---|
| Projet | `agents-from-scratch` |
| Révision | `603fc7a` |
| Date | 2026-12-16 15:20 CET |
| Type | audit |
| Porte | **fermée** : 7 constat(s) bloquant(s), 33 avertissement(s), 0 dérogation(s) |
| Outil | lgpact 0.2.4, règles déterministes, code lu sans être exécuté |

## En bref

| Famille | Bloquants | Avertissements | Dérogations |
|---|---:|---:|---:|
| compatibilité | 0 | 0 | 0 |
| rejeu | 3 | 9 | 0 |
| données personnelles | 3 | 7 | 0 |
| hygiène du graphe | 0 | 9 | 0 |
| dépendances | 1 | 7 | 0 |
| présence | 0 | 1 | 0 |

Graphes lus : 10 · fichiers Python : 33

## Pour l'équipe technique

### Bloquants (7)

#### LGA201 · Effet de bord avant interrupt()

- **Endroit** : `src/email_assistant/email_assistant_hitl.py:199 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Le nœud « interrupt_handler » appelle `tool.invoke` (outil) avant `interrupt()` ou dans la même boucle : à la reprise, le nœud repart du début et ces appels sont rejoués.
- **Pourquoi** : À la reprise, le nœud repart du début : cet effet de bord sera répété.
- **Correction** : Déplacer l'effet de bord après `interrupt()`, ou dans un nœud séparé placé après le nœud d'approbation, ou le mettre dans une fonction `@task` (`from langgraph.func import task`), ou le rendre idempotent avec une clé enregistrée dans l'état.

#### LGA201 · Effet de bord avant interrupt()

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory.py:269 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Le nœud « interrupt_handler » appelle `tool.invoke` (outil) avant `interrupt()` ou dans la même boucle : à la reprise, le nœud repart du début et ces appels sont rejoués.
- **Pourquoi** : À la reprise, le nœud repart du début : cet effet de bord sera répété.
- **Correction** : Déplacer l'effet de bord après `interrupt()`, ou dans un nœud séparé placé après le nœud d'approbation, ou le mettre dans une fonction `@task` (`from langgraph.func import task`), ou le rendre idempotent avec une clé enregistrée dans l'état.

#### LGA201 · Effet de bord avant interrupt()

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory_gmail.py:270 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Le nœud « interrupt_handler » appelle `tool.invoke` (outil) avant `interrupt()` ou dans la même boucle : à la reprise, le nœud repart du début et ces appels sont rejoués.
- **Pourquoi** : À la reprise, le nœud repart du début : cet effet de bord sera répété.
- **Correction** : Déplacer l'effet de bord après `interrupt()`, ou dans un nœud séparé placé après le nœud d'approbation, ou le mettre dans une fonction `@task` (`from langgraph.func import task`), ou le rendre idempotent avec une clé enregistrée dans l'état.

#### LGA301 · Donnée personnelle persistée sans purge

- **Endroit** : `src/email_assistant/cron.py:12 · graphe graph · clé email`
- **Constat** : La clé d'état « email » (JobKickoff) ressemble à une donnée personnelle et elle est copiée dans chaque point de reprise, sans purge détectée.
- **Pourquoi** : Cette clé d'état porte une donnée personnelle et le checkpointer la conserve sans limite de durée.
- **Correction** : Ne garder dans l'état que des identifiants ou des agrégats, et configurer une purge (TTL du checkpointer, suppression des fils terminés, `delete_thread`).

#### LGA301 · Donnée personnelle persistée sans purge

- **Endroit** : `src/email_assistant/schemas.py:23 · graphe overall_workflow · clé email_input`
- **Constat** : La clé d'état « email_input » (State) ressemble à une donnée personnelle et elle est copiée dans chaque point de reprise, sans purge détectée.
- **Pourquoi** : Cette clé d'état porte une donnée personnelle et le checkpointer la conserve sans limite de durée.
- **Correction** : Ne garder dans l'état que des identifiants ou des agrégats, et configurer une purge (TTL du checkpointer, suppression des fils terminés, `delete_thread`).

#### LGA302 · Checkpointer persistant sans rétention

- **Endroit** : `langgraph.json`
- **Constat** : LangGraph Platform conserve les points de reprise de 6 graphe(s) déployé(s) dans Postgres, et langgraph.json ne configure pas `checkpointer.ttl` (aucune autre purge trouvée).
- **Pourquoi** : Les points de reprise sont stockés durablement sans politique de purge détectée.
- **Correction** : Configurer une rétention : TTL du checkpointer (LangGraph Platform : `checkpointer.ttl` dans langgraph.json), tâche planifiée qui supprime les fils terminés (`delete_thread`), ou les deux.

#### LGA501 · Dépendance LangChain/LangGraph vulnérable

- **Endroit** : `uv.lock`
- **Constat** : langchain-core 0.3.63 : 6 avis de sécurité (PYSEC-2026-1518 (high), PYSEC-2026-373 (critical), PYSEC-2026-2562 (low), PYSEC-2026-2563 (moderate), PYSEC-2026-2564 (high), PYSEC-2026-2193 (high)) ; version qui les corrige tous : 1.3.3.
- **Pourquoi** : Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.
- **Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

### Avertissements (33)

#### LGA203 · Effet de bord sans clé d'idempotence

- **Endroit** : `src/email_assistant/cron.py:53 · graphe graph · nœud ingest_emails`
- **Constat** : Le nœud « ingest_emails » a un effet de bord (`client.runs.delete` via `fetch_and_process_emails`, ecriture) sans clé d'idempotence passée à l'appel.
- **Pourquoi** : Si le nœud est rejoué (reprise, nouvelle tentative), l'effet se répète.
- **Correction** : Calculer une clé d'idempotence (par exemple à partir du thread_id et de l'étape) et la passer au service appelé, dans l'appel lui-même, ou tester dans l'état que l'action n'a pas déjà eu lieu.

#### LGA203 · Effet de bord sans clé d'idempotence

- **Endroit** : `src/email_assistant/email_assistant.py:55 · graphe agent_builder · nœud environment`
- **Constat** : Le nœud « environment » a un effet de bord (`tool.invoke`, outil) sans clé d'idempotence passée à l'appel.
- **Pourquoi** : Si le nœud est rejoué (reprise, nouvelle tentative), l'effet se répète.
- **Correction** : Calculer une clé d'idempotence (par exemple à partir du thread_id et de l'étape) et la passer au service appelé, dans l'appel lui-même, ou tester dans l'état que l'action n'a pas déjà eu lieu.

#### LGA203 · Effet de bord sans clé d'idempotence

- **Endroit** : `src/email_assistant/email_assistant_hitl.py:199 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Le nœud « interrupt_handler » a un effet de bord (`tool.invoke`, outil) sans clé d'idempotence passée à l'appel.
- **Pourquoi** : Si le nœud est rejoué (reprise, nouvelle tentative), l'effet se répète.
- **Correction** : Calculer une clé d'idempotence (par exemple à partir du thread_id et de l'étape) et la passer au service appelé, dans l'appel lui-même, ou tester dans l'état que l'action n'a pas déjà eu lieu.

#### LGA203 · Effet de bord sans clé d'idempotence

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory.py:269 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Le nœud « interrupt_handler » a un effet de bord (`tool.invoke`, outil) sans clé d'idempotence passée à l'appel.
- **Pourquoi** : Si le nœud est rejoué (reprise, nouvelle tentative), l'effet se répète.
- **Correction** : Calculer une clé d'idempotence (par exemple à partir du thread_id et de l'étape) et la passer au service appelé, dans l'appel lui-même, ou tester dans l'état que l'action n'a pas déjà eu lieu.

#### LGA203 · Effet de bord sans clé d'idempotence

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory_gmail.py:270 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Le nœud « interrupt_handler » a un effet de bord (`tool.invoke`, outil) sans clé d'idempotence passée à l'appel.
- **Pourquoi** : Si le nœud est rejoué (reprise, nouvelle tentative), l'effet se répète.
- **Correction** : Calculer une clé d'idempotence (par exemple à partir du thread_id et de l'étape) et la passer au service appelé, dans l'appel lui-même, ou tester dans l'état que l'action n'a pas déjà eu lieu.

#### LGA203 · Effet de bord sans clé d'idempotence

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory_gmail.py:475 · graphe agent_builder · nœud mark_as_read_node`
- **Constat** : Le nœud « mark_as_read_node » a un effet de bord (`service.users().messages().modify(userId='me', id=message_id, body={'removeLabelIds': ['UNREAD']}).execute` via `mark_as_read`, ecriture) sans clé d'idempotence passée à l'appel.
- **Pourquoi** : Si le nœud est rejoué (reprise, nouvelle tentative), l'effet se répète.
- **Correction** : Calculer une clé d'idempotence (par exemple à partir du thread_id et de l'étape) et la passer au service appelé, dans l'appel lui-même, ou tester dans l'état que l'action n'a pas déjà eu lieu.

#### LGA204 · Effet de bord sensible sans approbation humaine

- **Endroit** : `src/email_assistant/cron.py:53 · graphe graph · nœud ingest_emails`
- **Constat** : Le nœud « ingest_emails » déclenche `client.runs.delete` (ecriture) sans nœud d'approbation humaine sur tous les chemins qui y mènent.
- **Pourquoi** : Une exécution de requête, un envoi ou une écriture a lieu sans validation humaine en amont.
- **Correction** : Ajouter un nœud d'approbation avec `interrupt()` avant l'action, au moins quand elle est coûteuse ou sensible, et retirer toute arête qui mène à l'action sans passer par lui.

#### LGA204 · Effet de bord sensible sans approbation humaine

- **Endroit** : `src/email_assistant/email_assistant.py:55 · graphe agent_builder · nœud environment`
- **Constat** : Le nœud « environment » déclenche `tool.invoke` (outil) sans nœud d'approbation humaine sur tous les chemins qui y mènent.
- **Pourquoi** : Une exécution de requête, un envoi ou une écriture a lieu sans validation humaine en amont.
- **Correction** : Ajouter un nœud d'approbation avec `interrupt()` avant l'action, au moins quand elle est coûteuse ou sensible, et retirer toute arête qui mène à l'action sans passer par lui.

#### LGA204 · Effet de bord sensible sans approbation humaine

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory_gmail.py:475 · graphe agent_builder · nœud mark_as_read_node`
- **Constat** : Le nœud « mark_as_read_node » déclenche `service.users().messages().modify(userId='me', id=message_id, body={'removeLabelIds': ['UNREAD']}).execute` (ecriture) sans nœud d'approbation humaine sur tous les chemins qui y mènent.
- **Pourquoi** : Une exécution de requête, un envoi ou une écriture a lieu sans validation humaine en amont.
- **Correction** : Ajouter un nœud d'approbation avec `interrupt()` avant l'action, au moins quand elle est coûteuse ou sensible, et retirer toute arête qui mène à l'action sans passer par lui.

#### LGA303 · Traces sans masquage

- **Endroit** : `.env.example:2`
- **Constat** : Des traces sont activées ou prévues (LANGSMITH_TRACING, LANGSMITH_API_KEY, LANGCHAIN_TRACING_V2) sans masquage des entrées et sorties.
- **Pourquoi** : Les traces envoient le contenu des entrées et sorties sans masquage.
- **Correction** : Activer le masquage (`LANGSMITH_HIDE_INPUTS` / `LANGSMITH_HIDE_OUTPUTS`, anonymiseur, `mask=` de Langfuse) ou n'envoyer que des métadonnées. Masquer les entrées et les sorties ne suffit pas : le champ d'erreur n'est pas couvert, et c'est là que part la valeur passée à `interrupt()` (LGA305). Écrire un test qui intercepte l'envoi réel et y cherche une donnée personnelle connue.

#### LGA305 · Donnée personnelle passée à interrupt() avec des traces actives

- **Endroit** : `src/email_assistant/email_assistant_hitl.py:132 · graphe overall_workflow · nœud triage_interrupt_handler`
- **Constat** : Le nœud « triage_interrupt_handler » passe « email_markdown », « email_thread », « email_input » (par la variable `request`) à `interrupt()` : la valeur part dans le champ d'erreur des traces (LANGSMITH_TRACING), que le masquage des entrées et des sorties ne couvre pas.
- **Pourquoi** : La valeur passée à `interrupt()` part dans le champ d'erreur des traces, hors du masquage.
- **Correction** : Ne passer à `interrupt()` qu'un identifiant et ce que le valideur doit lire sans donnée de personne (l'interface relit le reste dans l'état, par `get_state`), ou masquer le champ d'erreur : `Client(anonymizer=...)` côté LangSmith, ou un traceur dont `_get_stacktrace` ne rend que le type de l'erreur et la pile (méthode interne de langchain-core, à surveiller à chaque montée de version). Dans tous les cas, écrire un test qui intercepte l'envoi réel (la requête HTTP du client de traces), fait passer un fil par l'interruption et vérifie qu'aucune donnée personnelle connue ne figure dans ce qui part.

#### LGA305 · Donnée personnelle passée à interrupt() avec des traces actives

- **Endroit** : `src/email_assistant/email_assistant_hitl.py:248 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Le nœud « interrupt_handler » passe « original_email_markdown », « email_input » (par la variable `request`) à `interrupt()` : la valeur part dans le champ d'erreur des traces (LANGSMITH_TRACING), que le masquage des entrées et des sorties ne couvre pas.
- **Pourquoi** : La valeur passée à `interrupt()` part dans le champ d'erreur des traces, hors du masquage.
- **Correction** : Ne passer à `interrupt()` qu'un identifiant et ce que le valideur doit lire sans donnée de personne (l'interface relit le reste dans l'état, par `get_state`), ou masquer le champ d'erreur : `Client(anonymizer=...)` côté LangSmith, ou un traceur dont `_get_stacktrace` ne rend que le type de l'erreur et la pile (méthode interne de langchain-core, à surveiller à chaque montée de version). Dans tous les cas, écrire un test qui intercepte l'envoi réel (la requête HTTP du client de traces), fait passer un fil par l'interruption et vérifie qu'aucune donnée personnelle connue ne figure dans ce qui part.

#### LGA305 · Donnée personnelle passée à interrupt() avec des traces actives

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory.py:186 · graphe overall_workflow · nœud triage_interrupt_handler`
- **Constat** : Le nœud « triage_interrupt_handler » passe « email_markdown », « email_thread », « email_input » (par la variable `request`) à `interrupt()` : la valeur part dans le champ d'erreur des traces (LANGSMITH_TRACING), que le masquage des entrées et des sorties ne couvre pas.
- **Pourquoi** : La valeur passée à `interrupt()` part dans le champ d'erreur des traces, hors du masquage.
- **Correction** : Ne passer à `interrupt()` qu'un identifiant et ce que le valideur doit lire sans donnée de personne (l'interface relit le reste dans l'état, par `get_state`), ou masquer le champ d'erreur : `Client(anonymizer=...)` côté LangSmith, ou un traceur dont `_get_stacktrace` ne rend que le type de l'erreur et la pile (méthode interne de langchain-core, à surveiller à chaque montée de version). Dans tous les cas, écrire un test qui intercepte l'envoi réel (la requête HTTP du client de traces), fait passer un fil par l'interruption et vérifie qu'aucune donnée personnelle connue ne figure dans ce qui part.

#### LGA305 · Donnée personnelle passée à interrupt() avec des traces actives

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory.py:318 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Le nœud « interrupt_handler » passe « original_email_markdown », « email_input » (par la variable `request`) à `interrupt()` : la valeur part dans le champ d'erreur des traces (LANGSMITH_TRACING), que le masquage des entrées et des sorties ne couvre pas.
- **Pourquoi** : La valeur passée à `interrupt()` part dans le champ d'erreur des traces, hors du masquage.
- **Correction** : Ne passer à `interrupt()` qu'un identifiant et ce que le valideur doit lire sans donnée de personne (l'interface relit le reste dans l'état, par `get_state`), ou masquer le champ d'erreur : `Client(anonymizer=...)` côté LangSmith, ou un traceur dont `_get_stacktrace` ne rend que le type de l'erreur et la pile (méthode interne de langchain-core, à surveiller à chaque montée de version). Dans tous les cas, écrire un test qui intercepte l'envoi réel (la requête HTTP du client de traces), fait passer un fil par l'interruption et vérifie qu'aucune donnée personnelle connue ne figure dans ce qui part.

#### LGA305 · Donnée personnelle passée à interrupt() avec des traces actives

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory_gmail.py:187 · graphe overall_workflow · nœud triage_interrupt_handler`
- **Constat** : Le nœud « triage_interrupt_handler » passe « email_markdown », « email_id », « email_thread », « email_input » (par la variable `request`) à `interrupt()` : la valeur part dans le champ d'erreur des traces (LANGSMITH_TRACING), que le masquage des entrées et des sorties ne couvre pas.
- **Pourquoi** : La valeur passée à `interrupt()` part dans le champ d'erreur des traces, hors du masquage.
- **Correction** : Ne passer à `interrupt()` qu'un identifiant et ce que le valideur doit lire sans donnée de personne (l'interface relit le reste dans l'état, par `get_state`), ou masquer le champ d'erreur : `Client(anonymizer=...)` côté LangSmith, ou un traceur dont `_get_stacktrace` ne rend que le type de l'erreur et la pile (méthode interne de langchain-core, à surveiller à chaque montée de version). Dans tous les cas, écrire un test qui intercepte l'envoi réel (la requête HTTP du client de traces), fait passer un fil par l'interruption et vérifie qu'aucune donnée personnelle connue ne figure dans ce qui part.

#### LGA305 · Donnée personnelle passée à interrupt() avec des traces actives

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory_gmail.py:319 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Le nœud « interrupt_handler » passe « original_email_markdown », « email_input » (par la variable `request`) à `interrupt()` : la valeur part dans le champ d'erreur des traces (LANGSMITH_TRACING), que le masquage des entrées et des sorties ne couvre pas.
- **Pourquoi** : La valeur passée à `interrupt()` part dans le champ d'erreur des traces, hors du masquage.
- **Correction** : Ne passer à `interrupt()` qu'un identifiant et ce que le valideur doit lire sans donnée de personne (l'interface relit le reste dans l'état, par `get_state`), ou masquer le champ d'erreur : `Client(anonymizer=...)` côté LangSmith, ou un traceur dont `_get_stacktrace` ne rend que le type de l'erreur et la pile (méthode interne de langchain-core, à surveiller à chaque montée de version). Dans tous les cas, écrire un test qui intercepte l'envoi réel (la requête HTTP du client de traces), fait passer un fil par l'interruption et vérifie qu'aucune donnée personnelle connue ne figure dans ce qui part.

#### LGA401 · Cycle sans compteur ni garde

- **Endroit** : `src/email_assistant/email_assistant.py:49 · graphe agent_builder · nœud environment`
- **Constat** : Boucle environment ↔ llm_call sans compteur dans l'état ni comparaison chiffrée dans le routage.
- **Pourquoi** : Une boucle du graphe ne montre aucun compteur ni condition d'arrêt chiffrée.
- **Correction** : Ajouter un compteur dans l'état (`tentatives`) et une comparaison dans la fonction de routage.

#### LGA401 · Cycle sans compteur ni garde

- **Endroit** : `src/email_assistant/email_assistant_hitl.py:179 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Boucle interrupt_handler ↔ llm_call sans compteur dans l'état ni comparaison chiffrée dans le routage.
- **Pourquoi** : Une boucle du graphe ne montre aucun compteur ni condition d'arrêt chiffrée.
- **Correction** : Ajouter un compteur dans l'état (`tentatives`) et une comparaison dans la fonction de routage.

#### LGA401 · Cycle sans compteur ni garde

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory.py:249 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Boucle interrupt_handler ↔ llm_call sans compteur dans l'état ni comparaison chiffrée dans le routage.
- **Pourquoi** : Une boucle du graphe ne montre aucun compteur ni condition d'arrêt chiffrée.
- **Correction** : Ajouter un compteur dans l'état (`tentatives`) et une comparaison dans la fonction de routage.

#### LGA401 · Cycle sans compteur ni garde

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory_gmail.py:250 · graphe agent_builder · nœud interrupt_handler`
- **Constat** : Boucle interrupt_handler ↔ llm_call sans compteur dans l'état ni comparaison chiffrée dans le routage.
- **Pourquoi** : Une boucle du graphe ne montre aucun compteur ni condition d'arrêt chiffrée.
- **Correction** : Ajouter un compteur dans l'état (`tentatives`) et une comparaison dans la fonction de routage.

#### LGA402 · Nœud inaccessible

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory_gmail.py:472 · graphe overall_workflow · nœud mark_as_read_node`
- **Constat** : Le nœud « mark_as_read_node » n'est accessible depuis START par aucun chemin.
- **Pourquoi** : Aucun chemin ne mène de START à ce nœud.
- **Correction** : Relier le nœud ou le supprimer.

#### LGA405 · Graphe cyclique sans recursion_limit

- **Endroit** : `src/email_assistant/email_assistant.py:92 · graphe agent_builder`
- **Constat** : Le graphe « agent_builder » contient une boucle et aucune `recursion_limit` n'est configurée dans le projet.
- **Pourquoi** : Le graphe contient une boucle et aucune `recursion_limit` explicite n'est configurée.
- **Correction** : Passer `config={"recursion_limit": N}` à l'invocation ou via `.with_config(recursion_limit=N)`.

#### LGA405 · Graphe cyclique sans recursion_limit

- **Endroit** : `src/email_assistant/email_assistant_hitl.py:379 · graphe agent_builder`
- **Constat** : Le graphe « agent_builder » contient une boucle et aucune `recursion_limit` n'est configurée dans le projet.
- **Pourquoi** : Le graphe contient une boucle et aucune `recursion_limit` explicite n'est configurée.
- **Correction** : Passer `config={"recursion_limit": N}` à l'invocation ou via `.with_config(recursion_limit=N)`.

#### LGA405 · Graphe cyclique sans recursion_limit

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory.py:490 · graphe agent_builder`
- **Constat** : Le graphe « agent_builder » contient une boucle et aucune `recursion_limit` n'est configurée dans le projet.
- **Pourquoi** : Le graphe contient une boucle et aucune `recursion_limit` explicite n'est configurée.
- **Correction** : Passer `config={"recursion_limit": N}` à l'invocation ou via `.with_config(recursion_limit=N)`.

#### LGA405 · Graphe cyclique sans recursion_limit

- **Endroit** : `src/email_assistant/email_assistant_hitl_memory_gmail.py:498 · graphe agent_builder`
- **Constat** : Le graphe « agent_builder » contient une boucle et aucune `recursion_limit` n'est configurée dans le projet.
- **Pourquoi** : Le graphe contient une boucle et aucune `recursion_limit` explicite n'est configurée.
- **Correction** : Passer `config={"recursion_limit": N}` à l'invocation ou via `.with_config(recursion_limit=N)`.

#### LGA501 · Dépendance LangChain/LangGraph vulnérable

- **Endroit** : `uv.lock`
- **Constat** : langchain 0.3.25 : 2 avis de sécurité (PYSEC-2026-2192 (moderate), PYSEC-2026-2555 (high)) ; version qui les corrige tous : 1.3.9.
- **Pourquoi** : Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.
- **Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

#### LGA501 · Dépendance LangChain/LangGraph vulnérable

- **Endroit** : `uv.lock`
- **Constat** : langchain-openai 0.3.19 : 1 avis de sécurité (PYSEC-2026-76 (low)) ; version qui les corrige tous : 1.1.14.
- **Pourquoi** : Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.
- **Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

#### LGA501 · Dépendance LangChain/LangGraph vulnérable

- **Endroit** : `uv.lock`
- **Constat** : langchain-text-splitters 0.3.8 : 2 avis de sécurité (PYSEC-2026-1520 (high), PYSEC-2026-77 (moderate)) ; version qui les corrige tous : 1.1.2.
- **Pourquoi** : Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.
- **Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

#### LGA501 · Dépendance LangChain/LangGraph vulnérable

- **Endroit** : `uv.lock`
- **Constat** : langgraph 0.4.8 : 1 avis de sécurité (PYSEC-2026-83 (moderate)) ; version qui les corrige tous : 1.0.10.
- **Pourquoi** : Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.
- **Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

#### LGA501 · Dépendance LangChain/LangGraph vulnérable

- **Endroit** : `uv.lock`
- **Constat** : langgraph-api 0.2.40 : 3 avis de sécurité (PYSEC-2026-3858 (moderate), PYSEC-2026-3857 (moderate), CVE-2026-118668 (high)) ; version qui les corrige tous : 0.15.0.
- **Pourquoi** : Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.
- **Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

#### LGA501 · Dépendance LangChain/LangGraph vulnérable

- **Endroit** : `uv.lock`
- **Constat** : langgraph-checkpoint 2.0.26 : 3 avis de sécurité (PYSEC-2026-1527 (high), PYSEC-2026-2574 (moderate), PYSEC-2026-2573 (moderate)) ; version qui les corrige tous : 4.1.1.
- **Pourquoi** : Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.
- **Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

#### LGA501 · Dépendance LangChain/LangGraph vulnérable

- **Endroit** : `uv.lock`
- **Constat** : langgraph-sdk 0.1.70 : 3 avis de sécurité (PYSEC-2026-2194 (moderate), PYSEC-2026-2575 (moderate), PYSEC-2026-4240 (high)) ; version qui les corrige tous : 0.4.4.
- **Pourquoi** : Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.
- **Correction** : Mettre à jour vers une version corrigée (`fix_versions` du constat).

#### LGA602 · Évaluations absentes de la CI

- **Endroit** : `.github/workflows/claude-code-review.yml`
- **Constat** : Évaluations trouvées (src/email_assistant/eval, src/email_assistant/eval/evaluate_triage.py) mais aucun fichier de CI (.github/workflows/claude-code-review.yml, .github/workflows/claude.yml) ne les lance.
- **Pourquoi** : Des évaluations existent mais aucune CI ne les lance.
- **Correction** : Lancer les évaluations dans la CI, au moins une version rapide et gratuite (modèle simulé ou cassette).

## Pour le PO et le DPO

Cette partie résume les risques sans jargon. Chaque point renvoie à un code de règle que l'équipe technique retrouve plus haut.

### Ce qui bloque la mise en production

- Une action réelle (paiement, envoi, requête facturée) peut être exécutée deux fois quand un humain valide. (LGA201, 3 endroit(s))
- Des données personnelles sont conservées dans les sauvegardes de conversation sans durée limite (RGPD). (LGA301, 2 endroit(s))
- Les conversations sont sauvegardées sans date d'effacement prévue (RGPD : durée de conservation). (LGA302, 1 endroit(s))
- Une bibliothèque utilisée par l'agent a une faille de sécurité connue. (LGA501, 1 endroit(s))

### Données personnelles (RGPD)

- Des données personnelles sont conservées dans les sauvegardes de conversation sans durée limite (RGPD). (LGA301, 2 endroit(s))
- Les conversations sont sauvegardées sans date d'effacement prévue (RGPD : durée de conservation). (LGA302, 1 endroit(s))
- Les outils de suivi reçoivent le contenu des échanges, données personnelles comprises. (LGA303, 1 endroit(s))
- La demande de validation envoyée à l'humain est copiée, en clair, dans l'outil de suivi, même quand le masquage est activé. (LGA305, 6 endroit(s))
- Ces règles lisent les noms de clés, la persistance et la configuration des traces ; elles ne remplacent pas une analyse d'impact (AIPD) ni la revue du registre de traitements.

### Contrôle humain, qualité et traçabilité

- Une action réelle (paiement, envoi, requête facturée) peut être exécutée deux fois quand un humain valide. (LGA201, 3 endroit(s))
- Une action réelle est déclenchée par l'agent sans qu'un humain puisse la valider. (LGA204, 3 endroit(s))
- Les tests de qualité existent mais ne protègent pas automatiquement la mise en production. (LGA602, 1 endroit(s))

### Points d'attention (n'empêchent pas la mise en production)

- En cas d'incident technique, une action réelle peut être répétée. (LGA203, 6 endroit(s))
- Une boucle de l'agent n'a pas de limite claire : risque de coût et de lenteur. (LGA401, 4 endroit(s))
- Une étape prévue de l'agent n'est jamais exécutée. (LGA402, 1 endroit(s))
- La limite de boucles de l'agent n'est pas choisie explicitement. (LGA405, 4 endroit(s))
- Une bibliothèque utilisée par l'agent a une faille de sécurité connue. (LGA501, 7 endroit(s))

## Graphes

Nœuds en rouge : constat bloquant ; en orange : avertissement ; hexagone : le nœud peut interrompre (validation humaine) ; flèches pointillées : routage conditionnel.

### graph

`src/email_assistant/cron.py:65` · état : `JobKickoff` (8 clés) · checkpointer : plateforme

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_ingest_emails["ingest_emails"]
    n___start__ --> n_ingest_emails
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
    class n_ingest_emails avertissement
```

### agent_builder

`src/email_assistant/email_assistant.py:72` · état : `State` (3 clés) · checkpointer : plateforme · sous-graphe

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_llm_call["llm_call"]
    n_environment["environment"]
    n___start__ --> n_llm_call
    n_environment --> n_llm_call
    n_llm_call -.-> n_environment
    n_llm_call -.-> n___end__
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
    class n_environment avertissement
    class n_llm_call avertissement
```

### overall_workflow

`src/email_assistant/email_assistant.py:155` · état : `State` (3 clés) · checkpointer : plateforme

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_triage_router["triage_router"]
    n_response_agent[["response_agent"]]
    n___start__ --> n_triage_router
    n_triage_router -.->|"Command"| n_response_agent
    n_triage_router -.->|"Command"| n___end__
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
```

### agent_builder

`src/email_assistant/email_assistant_hitl.py:361` · état : `State` (3 clés) · checkpointer : plateforme · sous-graphe

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_llm_call["llm_call"]
    n_interrupt_handler{{"interrupt_handler"}}
    n___start__ --> n_llm_call
    n_llm_call -.-> n_interrupt_handler
    n_llm_call -.-> n___end__
    n_interrupt_handler -.->|"Command"| n_llm_call
    n_interrupt_handler -.->|"Command"| n___end__
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
    class n_interrupt_handler bloquant
    class n_llm_call avertissement
```

### overall_workflow

`src/email_assistant/email_assistant_hitl.py:383` · état : `State` (3 clés) · checkpointer : plateforme

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_triage_router["triage_router"]
    n_triage_interrupt_handler{{"triage_interrupt_handler"}}
    n_response_agent[["response_agent"]]
    n___start__ --> n_triage_router
    n_triage_router -.->|"Command"| n_triage_interrupt_handler
    n_triage_router -.->|"Command"| n_response_agent
    n_triage_router -.->|"Command"| n___end__
    n_triage_interrupt_handler -.->|"Command"| n_response_agent
    n_triage_interrupt_handler -.->|"Command"| n___end__
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
    class n_triage_interrupt_handler avertissement
```

### agent_builder

`src/email_assistant/email_assistant_hitl_memory.py:472` · état : `State` (3 clés) · checkpointer : plateforme · sous-graphe

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_llm_call["llm_call"]
    n_interrupt_handler{{"interrupt_handler"}}
    n___start__ --> n_llm_call
    n_llm_call -.-> n_interrupt_handler
    n_llm_call -.-> n___end__
    n_interrupt_handler -.->|"Command"| n_llm_call
    n_interrupt_handler -.->|"Command"| n___end__
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
    class n_interrupt_handler bloquant
    class n_llm_call avertissement
```

### overall_workflow

`src/email_assistant/email_assistant_hitl_memory.py:494` · état : `State` (3 clés) · checkpointer : plateforme

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_triage_router["triage_router"]
    n_triage_interrupt_handler{{"triage_interrupt_handler"}}
    n_response_agent[["response_agent"]]
    n___start__ --> n_triage_router
    n_triage_router -.->|"Command"| n_triage_interrupt_handler
    n_triage_router -.->|"Command"| n_response_agent
    n_triage_router -.->|"Command"| n___end__
    n_triage_interrupt_handler -.->|"Command"| n_response_agent
    n_triage_interrupt_handler -.->|"Command"| n___end__
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
    class n_triage_interrupt_handler avertissement
```

### agent_builder

`src/email_assistant/email_assistant_hitl_memory_gmail.py:478` · état : `State` (3 clés) · checkpointer : plateforme · sous-graphe

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_llm_call["llm_call"]
    n_interrupt_handler{{"interrupt_handler"}}
    n_mark_as_read_node["mark_as_read_node"]
    n___start__ --> n_llm_call
    n_mark_as_read_node --> n___end__
    n_llm_call -.-> n_interrupt_handler
    n_llm_call -.-> n_mark_as_read_node
    n_interrupt_handler -.->|"Command"| n_llm_call
    n_interrupt_handler -.->|"Command"| n___end__
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
    class n_interrupt_handler bloquant
    class n_llm_call avertissement
    class n_mark_as_read_node avertissement
```

### overall_workflow

`src/email_assistant/email_assistant_hitl_memory_gmail.py:502` · état : `State` (3 clés) · checkpointer : plateforme

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_triage_router["triage_router"]
    n_triage_interrupt_handler{{"triage_interrupt_handler"}}
    n_response_agent[["response_agent"]]
    n_mark_as_read_node["mark_as_read_node"]
    n___start__ --> n_triage_router
    n_mark_as_read_node --> n___end__
    n_triage_router -.->|"Command"| n_triage_interrupt_handler
    n_triage_router -.->|"Command"| n_response_agent
    n_triage_router -.->|"Command"| n___end__
    n_triage_interrupt_handler -.->|"Command"| n_response_agent
    n_triage_interrupt_handler -.->|"Command"| n___end__
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
    class n_mark_as_read_node avertissement
    class n_triage_interrupt_handler avertissement
```

### workflow

`src/email_assistant/langgraph_101.py:45` · état : `MessagesState` (1 clés) · checkpointer : plateforme

```mermaid
flowchart TD
    n___start__(["START"])
    n___end__(["END"])
    n_call_llm["call_llm"]
    n_run_tool["run_tool"]
    n___start__ --> n_call_llm
    n_run_tool --> n___end__
    n_call_llm -.-> n_run_tool
    n_call_llm -.-> n___end__
    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000
    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000
```

## Limites de cet audit

- Le code est lu sans être exécuté (ADR 0003) : un graphe construit de façon très dynamique peut être incomplet. Aucun défaut n'est deviné à partir de ce qui n'est pas résolu ; ce qui n'a pas été lu est listé ci-dessous (LGA003).
- Les effets de bord et les données personnelles sont repérés par leur nom dans le code.
