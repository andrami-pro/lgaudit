---
name: lgpact-adopt
description: Met sous contrat un projet LangGraph qui existe déjà. lgpact propose le contrat en lisant le code, puis l'équipe confirme ou corrige chaque ligne ; à la fin le projet a un contrat, une porte en CI et la liste de ce qui reste à corriger. À utiliser quand l'utilisateur dit « adopte lgpact sur ce projet », « mets ce dépôt sous contrat », « lgpact adopt », ou arrive sur un projet LangGraph qu'il n'a pas écrit.
---

# Mettre un projet existant sous contrat

Ne réécris rien. Le but est que le contrat dise la vérité sur le code d'aujourd'hui, puis que les écarts deviennent visibles.

## 1. Photographier

- `lgpact check --format json --sortie /tmp/lgpact-avant.json` : l'état avant contrat. Garde le nombre de constats par règle.
- `lgpact contract` : le contrat proposé. Chaque ligne dit « observé dans le code » ou « à confirmer par l'équipe ». L'en-tête liste ce que lgpact n'a pas pu lire (agents préfabriqués, `ToolNode`, API fonctionnelle) : lis ces fichiers toi-même et complète les effets à la main.

## 2. Confirmer avec l'équipe, effet par effet

Une ligne en commentaire n'est pas déclarée : la règle garde son heuristique. Pour chaque effet proposé, ouvre le code à l'endroit cité, puis pose la question avec ta recommandation :

- **`description`** : ce que fait l'appel et ce que coûte une double exécution.
- **`approbation`** : une personne doit-elle valider avant ? `true` l'exige partout, `false` en dispense. Ne décommente jamais `false` de toi-même.
- **`idempotent`** : l'appel peut-il être rejoué sans dommage ? `false` exige une clé d'idempotence.
- Un appel proposé qui n'est pas un effet (lecture locale, calcul) : retire-le et dis pourquoi.

Puis les données : `cles_personnelles` (une fois déclarées, elles seules comptent ; ajoute les clés qui recopient une donnée personnelle, comme une requête générée ou la valeur passée à `interrupt()`), `retention_jours`, `duree_fil_jours`, `traces_masquees`. Ces quatre valeurs sont des décisions : ne les invente pas.

## 3. Écrire et comparer

`lgpact contract --write`, applique les corrections de l'équipe, puis `lgpact check`. Compare avec la photographie : chaque constat apparu ou disparu s'explique par une ligne du contrat. Un constat disparu parce qu'une ligne dispense la règle se signale à l'équipe.

## 4. Classer ce qui reste

Trois piles, dans cet ordre : ce qui se corrige maintenant (effet avant `interrupt()`, validation contournable), ce qui se planifie (rétention, évaluations manquantes : voir la skill `lgpact-eval`), ce qui se déroge avec une justification écrite par l'équipe et une date de fin. N'édite aucun code sans accord.

## 5. Brancher

La porte en CI (`lgpact diff --base origin/main` sur chaque demande de fusion) et le hook pre-commit. Si la porte est fermée aujourd'hui, propose de commencer en avertissement sur les règles concernées (`[gravites]`), avec une date pour repasser en bloquant.
