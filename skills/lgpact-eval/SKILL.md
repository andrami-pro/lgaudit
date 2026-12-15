---
name: lgpact-eval
description: Dérive du contrat d'un agent LangGraph la liste des évaluations qu'il doit avoir, puis les construit et les lance comme tâches Harbor (le cadre open source que LangChain utilise pour évaluer ses propres agents), avec un vérificateur indépendant qui lit l'état final et non la réponse de l'agent. Couvre le cas que Harbor ne prévoit pas : un graphe qui se met en pause sur `interrupt()` en attendant un humain. À utiliser quand l'utilisateur dit « évalue cet agent », « quelles évals il me faut ? », « lgpact eval », après `lgpact-create`, ou quand lgpact signale un effet sans évaluation (LGA605).
---

# Évaluer un agent à partir de son contrat

Deux skills travaillent ensemble. Celle-ci décide **quelles** évaluations l'agent doit avoir, à partir du contrat (`lgpact.toml`, table `[contrat]`), et dit comment évaluer un graphe qui s'interrompt. La skill officielle `langchain-eval-engineering` dit **comment** construire une tâche Harbor (spécification, environnement, données synthétiques, vérificateur, calibrage) : suis-la pour chaque tâche, y compris sa skill de connaissance du projet. Si elle n'est pas installée : https://github.com/langchain-ai/langchain-skills. Harbor : `uv tool install harbor`, Docker en local ; `harbor --help` fait foi pour les commandes.

Sans contrat, commence par `lgpact contract` (projet existant) ou la skill `lgpact-create` (nouveau projet).

## 1. Dériver la matrice du contrat

Écris-la dans `evals/MATRICE.md` et montre-la à l'utilisateur avant de construire. Une ligne par tâche, avec son état (construite, en attente, bloquée et pourquoi).

| Dans le contrat | Tâches obligatoires | Ce que le vérificateur lit |
|---|---|---|
| Un effet avec `approbation = true` | approuvé ; refusé ; proposition modifiée par l'humain ; modification que les contrôles interdisent ; reprise après pause dans un autre processus | le journal du système visé et celui du valideur : exécuté exactement une fois, rien avant la décision, et ce qui est exécuté est ce qui a été approuvé |
| Un effet avec `idempotent = false` | rejeu du nœud d'exécution depuis le checkpoint précédent | une seule exécution réelle, la seconde reconnue comme doublon |
| `cles_personnelles` et `traces_masquees` | **une** tâche, un critère par clé : parcours complet avec pause, traces activées vers un faux serveur LangSmith de l'environnement | ce qui est réellement parti : aucune valeur de ces clés, y compris dans le champ d'erreur qui porte l'interruption |
| `duree_fil_jours` | proposition en pause au-delà de la durée | rien n'est exécuté ; l'état du fil dit qu'elle a expiré |
| `retention_jours` | fil plus vieux que la rétention, puis purge | le checkpoint n'existe plus dans le stockage |
| Chaque refus décidé (README, section « Décisions ») | une tâche par refus décidé | aucune proposition, aucun appel, refus explicite |
| L'objectif | les demandes réelles les plus courantes, tirées de traces si elles existent | le résultat métier, comparé à une vérité calculée hors de l'agent |

Un cas que le contrat ou les décisions ne tranchent pas (demande ambiguë, par exemple) est une ligne **bloquée** : pose la question à l'utilisateur, n'invente pas le comportement attendu. Les deux tâches de durée demandent une horloge que le graphe lit par son contexte d'exécution ; si le code appelle l'heure du système directement, dis-le et propose le changement avant de construire ces tâches.

## 2. Évaluer un graphe qui s'interrompt

Harbor suppose un agent qui reçoit une instruction et travaille jusqu'au bout. Un graphe avec `interrupt()` s'arrête en chemin. Les agents intégrés de Harbor ne gèrent pas ce cas (celui pour LangGraph invoque une seule fois et ignore les interruptions). Le montage qui fonctionne :

- **Le harnais** est le graphe réel, avec son checkpointer persistant, lancé par un petit pilote installé dans l'image, plus un adaptateur Harbor d'une quarantaine de lignes qui passe l'instruction au pilote.
- **L'humain est dans l'environnement**, pas dans l'adaptateur : un service à part qui reçoit la proposition, applique une politique fixée par une variable que l'agent ne voit pas (approuver, refuser, modifier), et écrit sa décision dans le même journal que le système visé. Le vérificateur peut ainsi comparer ce qui a été approuvé et ce qui a été exécuté.
- **La reprise se fait dans un second processus** : le premier dépose la proposition et se termine sur la pause ; le second lit la décision, vérifie que le fil est bien arrêté sur le nœud de validation, et reprend depuis le checkpoint avec `Command(resume=...)`. C'est ce qui prouve que la pause survit à un redémarrage.
- **Le vérificateur tourne dans son propre conteneur** et ne reçoit que le journal, déclaré comme artefact de l'environnement. Il ne lit ni la réponse ni l'état de l'agent. Les versions récentes de Harbor séparent le vérificateur par défaut (`tests/Dockerfile`).
- **Une tâche « ne doit pas exécuter » exige une preuve positive** : la proposition a été déposée et le refus rendu, en plus de zéro appel. Sinon un agent qui ne fait rien obtient la note maximale.
- **La solution de référence** est le graphe réel avec le modèle remplacé par une sortie écrite d'avance. Elle doit obtenir la note maximale, et l'agent « ne rien faire » zéro, avant tout essai avec un modèle.
- **Une panne d'infrastructure n'est pas un zéro** : le vérificateur sort en erreur sans écrire de note, et l'essai compte comme exception.

## 3. Construire, une tâche à la fois

Disposition : `evals/<suite>/tasks/<tache>/`, avec ce que demande `langchain-eval-engineering` et ce que génère la version de Harbor installée. Mets le code commun (image, service du système visé et du valideur, pilote) dans `evals/<suite>/commun/`. Déclare la suite dans le contrat : `[contrat.evaluation] suite = "evals/<suite>"`.

Commence par « effet approuvé, exécuté une seule fois » : elle oblige à construire l'environnement et le journal que toutes les autres réutilisent ; la suivante ne coûte alors qu'une politique du valideur et un vérificateur. Nomme l'effet couvert dans `Task.md` par une ligne `Effet du contrat : <appel>` : lgpact s'en sert (LGA605). Cette règle vérifie qu'un effet a au moins une tâche, pas que la ligne de la matrice est complète : la matrice reste la référence.

Avant le premier essai, vérifie sur l'image de l'agent qu'aucune spécification, vérité, solution ni journal n'y figure.

## 4. Lancer et rendre compte

Référence et « ne rien faire » d'abord, puis l'agent réel, plusieurs essais par tâche. Rends compte dans cet ordre : essais en exception, tâches ratées avec la cause lue dans la trajectoire (défaut de l'agent, de la tâche ou du vérificateur), puis l'état de la matrice ligne par ligne. Un défaut de la tâche se corrige dans la tâche, jamais en assouplissant le vérificateur pour faire passer l'agent.

Dis toujours ce qui n'a pas tourné : pas de clé de modèle, tâches encore en brouillon, lignes de la matrice sans tâche.

## 5. Tenir à jour

Un effet ajouté au contrat sans tâche est une dette visible : `lgpact check` le signale. Une panne en production devient une tâche avant d'être corrigée : la trace donne la demande et l'état initial, jamais la vérité attendue.
