---
name: lgpact-change
description: Accompagne un changement sur un agent LangGraph sous contrat (nouvel outil, nouveau nœud, renommage, clé d'état retirée, changement de modèle ou de version), en mettant le contrat à jour avant le code et en écrivant la migration pour les fils en pause. À utiliser quand l'utilisateur dit « ajoute un outil à l'agent », « renomme ce nœud », « je change l'état du graphe », « lgpact change », quand `lgpact diff` ferme la porte, ou avant de fusionner un changement de graphe.
---

# Changer un agent sans casser ce qui tourne

Ordre fixe : contrat, code, fils en pause, évaluations, clôture. La base de comparaison est la branche où vit le contrat (`origin/main` en général ; sinon nomme-la).

## 1. Dire ce qui change, dans le contrat d'abord

- **Nouvel outil ou appel qui agit** (écrit, envoie, paie, supprime, ou lit en étant facturé) : ajoute son bloc `[[contrat.effets]]`, par `outil = "<nom>"` quand le projet exécute ses outils par un appel générique, sinon par `appel`. Fais décider `approbation` et `idempotent` par l'utilisateur avant d'écrire le code ; pour une action irréversible, recommande `approbation = true`.
- **Nouvelle donnée de personne dans l'état** : ajoute la clé à `cles_personnelles`.
- **Rien de tout cela** : le contrat ne bouge pas, dis-le.

Fais un commit du contrat seul : `lgpact contract` doit alors signaler l'effet comme déclaré mais introuvable. C'est la preuve que le contrat précède le code.

## 2. Écrire le changement

- Le code ajouté suit les règles de construction de la skill `lgpact-create`, section 4 (effet dans un nœud distinct après l'interruption, clé d'idempotence, contrôles rejoués), même si le code existant ne les suit pas. Ne réécris pas l'existant sans accord ; signale l'écart.
- Un outil soumis à validation ne doit pas pouvoir être appelé par un chemin sans revue : vérifie les autres graphes du projet qui partagent la même liste d'outils.
- API : la documentation officielle décrit la version actuelle. Si le projet épingle une version plus ancienne, le code source du paquet installé fait foi ; n'utilise que ce que cette version expose.

## 3. Protéger les fils en pause

`lgpact diff --base <base>`. La porte ne se ferme que sur les constats bloquants nouveaux ; les hérités sont listés à part. Si un nœud a été renommé ou supprimé, ou une clé d'état retirée :

- `lgpact migrate --base <base>` écrit les fragments à remettre et la dérogation datée. **Relis la proposition avant de l'appliquer** : bon fichier, fonction qui existe dans la version actuelle, pas de nœud déjà déclaré sous ce nom. Si elle est fausse, écris la migration à la main sur le même principe (ancien nom gardé comme nœud sur la fonction actuelle) et signale le défaut.
- La dérogation est signée par l'équipe (`auteur`) et vise le fichier et le nœud, pas un nom seul.
- Type resserré ou réducteur changé : pas de migration automatique. Explique le risque et propose d'attendre la fin des fils ou d'écrire une migration des checkpoints.
- Si l'équipe peut donner un accès en lecture à la base du checkpointer, `lgpact diff --base <base> --threads env:NOM` compte les fils qui attendent chaque nœud. Demande l'accord avant de lire une base de production, et ne fais jamais écrire son adresse dans un fichier ou dans la conversation.
- Si aucun fil ne peut être en pause (pas de checkpointer persistant, ou service pas encore en production), propose une dérogation justifiée plutôt qu'une migration inutile.

## 4. Mettre les évaluations à niveau

Ajoute à `evals/MATRICE.md` les lignes de l'effet nouveau ou modifié (skill `lgpact-eval`) et construis-les si Docker et une clé de modèle sont disponibles. Sinon les lignes restent « en attente » : le changement peut se clore, mais dis-le explicitement, l'avertissement « effet sans évaluation » reste ouvert.

## 5. Clore

Montre les sorties telles quelles :

- `lgpact diff` : aucun constat bloquant nouveau ;
- `lgpact contract` : aucun écart nouveau par rapport à la base ;
- `lgpact migrate` : rien à migrer ;
- les tests du projet, ou la raison pour laquelle ils n'ont pas tourné.

Puis **casse volontairement** le changement dans une copie (effet avant l'interruption, chemin qui évite la validation, clé retirée) et vérifie que la porte se ferme. Si elle reste ouverte, le contrat ne décrit pas le code.

Dans la demande de fusion : ce qui a changé dans le contrat, la migration appliquée et sa date de retrait, les lignes de la matrice encore en attente.
