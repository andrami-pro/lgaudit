# lgaudit

Outil qui audite un projet LangGraph existant et garde sa maintenance : il lit le code, signale ce qui casse ou expose, et bloque la CI quand un changement met la production en danger.

## Langage

**Projet audité** :
Un dépôt de code qui construit au moins un graphe LangGraph et que lgaudit inspecte sans le modifier.
_Éviter_ : cible, application

**Audit** :
L'inspection d'un projet audité à un instant donné, qui produit des constats.
_Éviter_ : scan, analyse, review

**Comparaison** :
L'inspection de deux versions d'un même projet audité, qui produit les constats de compatibilité entre elles.
_Éviter_ : diff de graphe, migration check

**Règle** :
Une exigence vérifiable, identifiée par un code stable (`LGA101`), qui produit un constat quand elle n'est pas respectée.
_Éviter_ : check, lint, test

**Famille** :
Un groupe de règles qui protègent contre le même risque (compatibilité, rejeu, données personnelles, hygiène, dépendances, présence).
_Éviter_ : catégorie, module

**Constat** :
Le résultat d'une règle non respectée, à un endroit précis du projet audité, avec sa gravité.
_Éviter_ : finding, erreur, alerte, issue

**Gravité** :
Le niveau d'un constat : *bloquant* (la porte se ferme) ou *avertissement* (signalé, la porte reste ouverte).
_Éviter_ : sévérité, priorité

**Porte** :
La décision finale d'un audit ou d'une comparaison, ouverte ou fermée, rendue par le code de sortie.
_Éviter_ : gate, statut, verdict

**Dérogation** :
La décision écrite d'une équipe de ne pas appliquer une règle à un endroit, toujours accompagnée d'une justification que le rapport affiche.
_Éviter_ : exception, ignore, suppression

## Le graphe vu par l'audit

**Modèle du graphe** :
Ce que lgaudit sait d'un graphe : ses nœuds, ses arêtes, son état, ses interruptions et sa persistance, extrait du code.
_Éviter_ : AST, topologie

**Fil en cours** :
Une conversation dont l'état est sauvegardé par le checkpointer et qui peut reprendre plus tard, par exemple en pause en attendant un humain.
_Éviter_ : thread, session

**Rejeu** :
La réexécution d'un nœud depuis son début lors d'une reprise, qui répète tout ce que le nœud a fait avant de s'interrompre.
_Éviter_ : replay, retry

**Effet de bord** :
Une action d'un nœud qui laisse une trace hors de l'état : écrire, envoyer, payer, exécuter une requête facturée.
_Éviter_ : side effect, action externe

**Donnée personnelle** :
Une information qui se rapporte à une personne identifiable, au sens du RGPD, qu'elle soit dans l'état, dans les points de reprise ou dans les traces.
_Éviter_ : PII, donnée sensible
