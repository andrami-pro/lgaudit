---
name: lgpact-adopt
description: Met sous contrat un projet LangGraph qui existe déjà. lgpact propose le contrat en lisant le code, puis l'équipe confirme ou corrige chaque ligne ; à la fin le projet a un contrat, une porte en CI utilisable le jour même et la liste de ce qui reste à corriger. À utiliser quand l'utilisateur dit « adopte lgpact sur ce projet », « mets ce dépôt sous contrat », « lgpact adopt », ou arrive sur un projet LangGraph qu'il n'a pas écrit.
---

# Mettre un projet existant sous contrat

Ne réécris rien. Le but est que le contrat dise la vérité sur le code d'aujourd'hui, puis que les écarts deviennent visibles. Format du contrat : `docs/contrat.md` du dépôt lgpact.

## 1. Photographier

- `lgpact check --format json --sortie avant.json` (hors du dépôt) : l'état avant contrat. Note le nombre de constats par règle.
- `lgpact contract` : le contrat proposé. Chaque ligne dit « observé dans le code » ou « à confirmer par l'équipe ».

## 2. Compléter ce que lgpact n'a pas lu

L'en-tête du contrat proposé liste ce qui n'a pas été lu. Cherche toi-même les effets manquants, dans cet ordre :

- **Les outils.** Un projet qui exécute ses outils par `tool.invoke` ou `tools_by_name[...]` a un seul appel pour des actions très différentes. Déclare chaque outil qui agit par son nom (`outil = "send_email"`), pas l'appel générique : envoyer un e-mail et lire un agenda n'ont pas le même contrat.
- **Le corps des outils et des fonctions d'aide** : appels à une API, à une base, à un stockage.
- **Les tâches planifiées et scripts** qui lancent ou suppriment des exécutions.
- **Les agents préfabriqués et sous-graphes** nommés dans l'en-tête.

## 3. Confirmer avec l'équipe, effet par effet

Une ligne en commentaire n'est pas déclarée : la règle garde son heuristique. Pour chaque effet, ouvre le code à l'endroit cité, puis pose la question avec ta recommandation :

- **`objectif`** : ce que l'agent doit faire, en une phrase de l'équipe.
- **`description`** : ce que fait l'appel et ce que coûte une double exécution.
- **`approbation`** : une personne doit-elle valider avant ? `true` l'exige partout, `false` en dispense. Ne décommente jamais `false` de toi-même.
- **`idempotent`** : l'appel peut-il être rejoué sans dommage (une écriture par clé fixe l'est) ? `false` exige une clé d'idempotence.
- Un appel proposé qui n'est pas un effet (lecture locale, calcul) : retire-le et dis pourquoi.
- Un effet dont l'équipe n'a pas parlé : laisse `approbation` en commentaire et signale-le comme question ouverte.

Puis les données : `cles_personnelles` (une fois déclarées, elles seules comptent ; ce sont des clés d'état, lgpact suit lui-même les variables qui en dérivent), `retention_jours`, `duree_fil_jours`, `traces_masquees`. Ces quatre valeurs sont des décisions : ne les invente pas.

## 4. Écrire et comparer

`lgpact contract --write`, applique les décisions de l'équipe, puis `lgpact check`. Compare les nombres par règle avec la photographie. Chaque différence s'explique par une ligne du contrat ; montre le tableau. Deux cas à signaler à part :

- un constat disparu parce qu'une ligne dispense la règle : l'équipe doit le savoir ;
- un constat disparu **sans** ligne qui l'explique : c'est un défaut de lgpact, pas une bonne nouvelle. Dis-le et ne le compte pas comme réglé.

## 5. Classer ce qui reste

Quatre piles, à montrer telles quelles :

1. **À corriger maintenant** : ce qui peut faire un dommage aujourd'hui (effet rejoué à la reprise, validation contournable, donnée personnelle qui part dans les traces).
2. **À planifier** : rétention, clés d'idempotence, évaluations manquantes (skill `lgpact-eval`), hygiène du graphe.
3. **Contrat à corriger** : une ligne dont la valeur déclarée est fausse au vu du code. On corrige le contrat, avec l'accord de l'équipe.
4. **Candidats à dérogation** : tu les listes ; la justification, l'auteur et la date de fin sont écrits par l'équipe. Sans eux, pas de dérogation.

N'édite aucun code sans accord.

## 6. Brancher la porte

`lgpact diff --base origin/main` sur chaque demande de fusion, et le hook pre-commit. La porte de `diff` ne se ferme que sur les constats bloquants **nouveaux** : la dette héritée reste affichée mais ne bloque pas, ce qui rend la porte utilisable dès l'adoption. Le contrat doit être fusionné dans la branche de base avant que `diff` puisse s'y référer. Propose une date pour traiter la première pile, et `lgpact check` (qui compte tout) comme indicateur de la dette restante.
