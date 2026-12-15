---
name: lgpact-create
description: Construit un nouvel agent LangGraph avec l'utilisateur, par un interrogatoire en tours (effets de bord, validations humaines, données personnelles, durée des fils, évaluation), puis écrit le contrat de l'agent dans lgpact.toml et un squelette qui passe la porte lgpact. À utiliser quand l'utilisateur dit « construisons un agent », « nouveau projet LangGraph », « crée-moi un agent qui… », « lgpact create », ou veut ajouter un graphe à un projet existant.
---

# Créer un agent LangGraph sous contrat

Le résultat est en trois pièces, dans cet ordre : le **contrat** (`lgpact.toml`, table `[contrat]`), le **squelette** qui le respecte, et la **preuve** (tests, porte lgpact, envoi réel inspecté). Tu n'écris aucun code avant que l'utilisateur ait accepté le contrat. Réponds dans la langue de l'utilisateur ; les clés du contrat restent en français.

## 1. Interroger, par tours

Pose dans un même tour toutes les questions dont les prérequis sont réglés, numérotées, chacune avec ta réponse recommandée et formulée pour que « oui » l'accepte. Attends les réponses, puis pose le tour suivant. Les faits (versions installées, API actuelle, schéma d'une base) se cherchent, ils ne se demandent pas. Si l'utilisateur a tout donné d'avance, liste quand même les questions restées sans réponse, avec ta décision pour chacune, avant le contrat.

**Tour 1, le métier**
- Qui parle à l'agent, et que doit-il avoir entre les mains quand l'agent a fini (format, longueur, pièces) ?
- Quelles actions touchent le monde extérieur ? Une ligne par action : lecture ou écriture, système visé, conséquence si elle est faite deux fois, plafond de coût par appel.
- Quelles données de personnes traversent l'agent : la question, les résultats, les pièces jointes, et les valeurs recopiées ailleurs (un nom dans une requête SQL, dans la proposition soumise à validation) ?
- Ces données ont-elles le droit de partir chez le fournisseur du modèle ? Si non, les résultats ne repassent pas par le modèle.
- Tout utilisateur voit-il tout, ou l'accès dépend-il de qui demande ?

**Tour 2, le contrôle** (dépend du tour 1)
- Pour chaque action : qui l'approuve, que voit cette personne, peut-elle modifier la proposition ?
- Proposition refusée : l'agent s'arrête, ou reformule avec le motif ? Proposition modifiée : elle repasse par les mêmes contrôles automatiques avant exécution (recommandé : oui, toujours).
- Combien de temps un fil peut-il rester en pause, et que se passe-t-il à l'échéance (recommandé : la proposition expire et rien ne s'exécute) ?
- Demande ambiguë, hors périmètre ou interdite : l'agent demande une précision, refuse en expliquant, ou transmet à quelqu'un ?
- Un fil porte-t-il une seule demande ou une conversation entière ?

**Tour 3, la forme** (dépend du tour 2)
- Architecture : workflow explicite (`StateGraph`), agent à boucle d'outils, ou les deux. Une demande explicite de l'utilisateur prime sur le choix par défaut de la skill `langchain-build-agent`. Un contrôle obligatoire avant une action se met dans le workflow ou dans la revue d'appels d'outils du harnais, jamais dans le prompt.
- Persistance et déploiement : quel checkpointer, quelle rétention et comptée depuis quand (création ou dernière activité), LangGraph Platform ou non.
- Modèle et fournisseur : passés par configuration, avec un modèle factice pour les tests.

**Tour 4, la preuve** (dépend du tour 3)
- Les évaluations se dérivent du contrat, pas de l'inspiration : la skill `lgpact-eval` donne la matrice (une série de tâches par effet, par clé personnelle, par refus décidé). Montre la matrice et fais choisir les tâches à construire tout de suite.
- Les demandes réelles les plus courantes, pour évaluer le résultat métier. Vise 20 cas avant la mise en service ; 6 à 10 suffisent pour le squelette.
- Ce qui est tracé dans LangSmith et ce qui est masqué.

## 2. Vérifier l'API avant d'écrire

Lis la documentation officielle pour chaque capacité retenue, avec le serveur MCP `docs-langchain` (`search_docs_by_lang_chain`) s'il est connecté, sinon https://docs.langchain.com/llms.txt, et vérifie les signatures dans les paquets installés. Épingle les versions stables actuelles. Si une réponse de l'utilisateur contredit la documentation, dis-le avant d'écrire. Points où la mémoire d'un modèle est souvent périmée ou fausse :

- **Interruption et reprise** : la forme actuelle de `invoke` et de la lecture des interruptions.
- **Rétention** : le TTL des checkpoints n'existe que sur l'Agent Server (`checkpointer.ttl` dans `langgraph.json`). Avec un checkpointer open source (SQLite, Postgres), il n'y a aucune purge : il faut l'écrire et la tester.
- **Masquage des traces** : masquer les entrées et les sorties ne masque pas tout. La valeur passée à `interrupt()` part dans la trace par un autre champ. Voir la preuve exigée en 5.
- **Sortie structurée** : la méthode par défaut dépend du fournisseur ; vérifie-la pour le modèle choisi.

## 3. Écrire le contrat

Format : `docs/contrat.md` du dépôt lgpact. Une clé inconnue dans `[contrat]` est une erreur de configuration : n'invente pas de champ.

- Chaque effet porte le nom de l'appel tel qu'il sera écrit dans le code (`appel = "client.query"`), pour que lgpact le reconnaisse sans deviner.
- `cles_personnelles` contient aussi les clés qui recopient une donnée personnelle (la requête générée, la proposition soumise à validation).
- Les décisions qui n'ont pas de champ (refus, expiration, qui approuve, modèle, accès) vont dans le README du projet, section « Décisions », une ligne chacune avec sa raison.

Montre le contrat et les décisions à l'utilisateur et attends son accord.

## 4. Écrire le squelette

- Un nœud par responsabilité.
- Un effet avec `approbation = true` s'exécute dans un nœud **distinct et situé après** le nœud qui appelle `interrupt()`. Rien de facturé ni d'irréversible avant `interrupt()` dans le même nœud : à la reprise, le nœud repart du début.
- Clé d'idempotence d'un effet non idempotent : dérivée du fil, de l'étape **et du contenu** (deux demandes dans un même fil ne doivent pas se confondre). Pour une lecture facturée, l'identifiant de tâche du système visé joue ce rôle.
- Une proposition modifiée par l'humain repasse par les contrôles automatiques, dans le nœud qui exécute.
- Rétention : celle du contrat, par le TTL de la plateforme ou par une purge écrite et testée.
- `recursion_limit` explicite si le graphe a un cycle.
- Le client et le modèle arrivent par le contexte d'exécution du graphe, pas par des variables globales.
- CI : les tests, et `uvx --from "git+https://github.com/andrami-pro/lgpact" lgpact diff --base origin/main` sur chaque demande de fusion.
- Ne fais ni `git init` ni commit sans accord.

## 5. Prouver

Une porte ouverte ne prouve rien à elle seule. Les quatre preuves, montrées telles quelles :

1. **Tests du vrai chemin du graphe**, avec le modèle factice : rien ne s'exécute avant l'approbation ; action approuvée exécutée une seule fois ; action refusée non exécutée ; reprise et rejeu du nœud d'exécution sans seconde exécution ; proposition expirée non exécutée ; purge au-delà de la rétention.
2. **Envoi réel inspecté** : un test intercepte ce qui part vers LangSmith pendant un parcours complet avec pause, et vérifie qu'aucune valeur des clés personnelles n'y figure, y compris dans le champ d'erreur qui porte l'interruption.
3. **Porte lgpact** : `lgpact check` ouvert, sans dérogation.
4. **Casse volontaire** : déplace l'effet avant `interrupt()` dans une copie, vérifie que la porte se ferme, puis supprime la copie. Si la porte reste ouverte, le contrat ne décrit pas le code : corrige `appel`.

Distingue deux évaluations. Celle du **graphe** (contrôles, validation, exécution) tourne en CI avec le modèle factice. Celle de **l'agent réel** se fait avec la skill `lgpact-eval` : des tâches Harbor dans un environnement contrôlé, avec un vérificateur qui lit l'état final. Elle demande une clé de modèle et Docker ; dis clairement qu'elle n'a pas été faite si c'est le cas.

Termine par la liste de ce qui n'a pas été vérifié (modèle réel, système de production, CI jamais lancée).

## Ensuite, à chaque changement

Le contrat est la référence. Un nouvel outil qui écrit quelque part s'ajoute d'abord au contrat (avec sa validation), puis au code. Un renommage de nœud ou de clé passe par `lgpact diff`, et se fait par ajout tant que des fils sont en pause.
