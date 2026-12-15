---
name: lgpact-change
description: Accompagne un changement sur un agent LangGraph sous contrat (nouvel outil, nouveau nœud, renommage, clé d'état retirée, changement de modèle ou de version), en mettant le contrat à jour avant le code et en écrivant la migration pour les fils en pause. À utiliser quand l'utilisateur dit « ajoute un outil à l'agent », « renomme ce nœud », « je change l'état du graphe », « lgpact change », quand `lgpact diff` ferme la porte, ou avant de fusionner un changement de graphe.
---

# Changer un agent sans casser ce qui tourne

Ordre fixe : contrat, code, évaluations, porte.

## 1. Dire ce qui change, dans le contrat d'abord

- **Nouvel effet** (outil ou appel qui écrit, envoie, paie, ou lit en étant facturé) : ajoute son bloc `[[contrat.effets]]` et fais décider `approbation` et `idempotent` par l'utilisateur avant d'écrire l'appel.
- **Nouvelle donnée de personne dans l'état**, y compris recopiée (requête générée, valeur passée à `interrupt()`) : ajoute la clé à `cles_personnelles`.
- **Rien de tout cela** : le contrat ne bouge pas, dis-le.

## 2. Écrire le changement

Les règles de construction sont celles de la skill `lgpact-create`, section 4. Vérifie l'API dans la documentation officielle (MCP `docs-langchain`) pour toute capacité que le projet n'utilisait pas encore, à la version installée.

## 3. Protéger les fils en pause

`lgpact diff --base origin/main`. Si un nœud a été renommé ou supprimé, ou une clé d'état retirée :

- `lgpact migrate --base origin/main` écrit les fragments à remettre (ancien nom gardé comme nœud, clé redéclarée) et la dérogation datée. Applique-les avec l'accord de l'utilisateur, puis relance `diff` : la porte doit s'ouvrir.
- Type resserré ou réducteur changé : pas de migration automatique. Explique le risque sur les fils en cours et propose soit d'attendre leur fin, soit d'écrire une migration des checkpoints.
- Si aucun fil ne peut être en pause (pas de checkpointer persistant, ou service pas encore en production), dis-le et propose une dérogation justifiée plutôt qu'une migration inutile.

## 4. Mettre les évaluations à niveau

Un effet nouveau ou modifié demande ses tâches (skill `lgpact-eval`, matrice du contrat). Relance la suite : une tâche qui passait et ne passe plus se lit en entier avant toute correction.

## 5. Fermer

`lgpact contract` ne doit montrer aucun écart entre le contrat et le code ; `lgpact diff` ouvert ; tests verts. Montre les trois sorties. Dans la demande de fusion : ce qui a changé dans le contrat, la migration appliquée, la date de retrait de l'ancien nom.
