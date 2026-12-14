---
name: lgaudit-expliquer
description: Explique en français un constat de lgaudit (auditeur de projets LangGraph) et propose un correctif minimal, sans rien modifier sans accord. À utiliser quand l'utilisateur colle un constat lgaudit (JSON ou ligne du terminal, code LGAxxx), demande « explique-moi LGA201 », « pourquoi lgaudit bloque ? », ou veut corriger un constat précis.
---

# Expliquer un constat lgaudit

lgaudit a déjà décidé : ses règles sont déterministes. Ton rôle est d'expliquer le constat à partir du code réel et de proposer la plus petite correction possible. Tu ne rejuges pas la règle et tu ne lances pas d'autre audit.

## Entrée

Un constat lgaudit, sous l'une de ces formes :
- un objet JSON tiré de `lgaudit check --format json` (`code`, `message`, `endroit.fichier`, `endroit.ligne`, `endroit.noeud`, `endroit.cle`, `correction`) ;
- quelques lignes du rapport terminal ou Markdown ;
- un simple code (`LGA201`) et un fichier.

S'il manque le fichier ou la ligne, demande-les une seule fois, puis travaille avec ce que tu as.

## Étapes

1. Lis la règle : `lgaudit explain <CODE>`. Si la commande n'existe pas, appuie-toi sur le champ `explication` du JSON.
2. Lis le code à l'endroit du constat : la fonction entière du nœud, ou la classe d'état pour une clé, et ce qui l'appelle si c'est utile. Ne lis pas tout le dépôt.
3. Écris l'explication, en français, dans cet ordre et sans titre superflu :
   - **Ce que lgaudit a vu** : une phrase, avec le fichier et la ligne.
   - **Ce qui peut arriver** : un scénario concret tiré de CE code (« l'utilisateur valide, le nœud repart du début, `client.query` s'exécute une deuxième fois et la requête est facturée deux fois »). Pas de généralités.
   - **Correction minimale** : un diff court qui ne touche que ce qui est nécessaire. Pour LGA201 : déplacer l'effet après `interrupt()` ou dans un nœud placé après l'approbation. Pour LGA101/LGA102 : la version additive (garder l'ancien nom le temps que les fils en cours se terminent).
   - **Si l'équipe assume le risque** : le bloc de dérogation prêt à coller dans `pyproject.toml`, avec une justification à compléter :
     ```toml
     [[tool.lgaudit.derogations]]
     regle = "LGA201"
     endroit = "nom_du_noeud"
     justification = "À compléter : pourquoi ce n'est pas un risque ici."
     auteur = ""
     date = ""
     ```
4. Termine par une seule question : « Je fais la correction ? ». N'édite aucun fichier avant un oui explicite.
5. Après la correction, relance `lgaudit check` (ou `lgaudit diff --base <ref>`) et montre la ligne de la porte.

## Règles de conduite

- Vocabulaire de lgaudit : constat, règle, porte, dérogation, fil en cours, rejeu, effet de bord. Pas de « finding » ni de « gate ».
- Si le constat te semble faux (un faux positif), dis-le, explique pourquoi en citant le code, et propose une dérogation justifiée plutôt qu'un contournement.
- N'invente pas de version de LangGraph ni d'API : si tu as un doute sur une signature, dis-le.
- Ne copie jamais de données réelles (lignes de résultats, données personnelles) dans ta réponse.
