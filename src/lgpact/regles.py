"""Les règles : du code déterministe qui lit le modèle du graphe et produit des constats (ADR 0001)."""

from __future__ import annotations

import fnmatch
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from lgpact import heuristiques as h
from lgpact.catalogue import AVERTISSEMENT, BLOQUANT, PAR_CODE
from lgpact.config import Configuration, Contrat, Derogation, EffetDeclare, sans_arguments
from lgpact.langue import t
from lgpact.modele import END, INCONNU, START, EffetDeBord, Endroit, ExecutionOutil, Graphe, Illisible, Projet
from lgpact.provenance import ETAT_ENTIER


@dataclass
class Constat:
    code: str
    message: str
    endroit: Endroit
    gravite: str = ""
    correction: str = ""
    details: dict = field(default_factory=dict)
    derogation: Derogation | None = None
    origine: str = ""  # dans `lgpact diff` : « nouveau » ou « herite » (déjà présent dans la base)

    @property
    def regle(self):
        return PAR_CODE[self.code]

    @property
    def bloque(self) -> bool:
        return self.gravite == BLOQUANT and self.derogation is None


def constat(code: str, message: str, endroit: Endroit, **details) -> Constat:
    regle = PAR_CODE[code]
    return Constat(code, message, endroit, regle.gravite, regle.correction, details)


# =========================================================================== audit


def auditer(projet: Projet, config: Configuration) -> list[Constat]:
    from lgpact.regles_agents import regles_agents

    constats: list[Constat] = []
    for g in projet.graphes:
        constats += regles_rejeu(g, config.contrat)
        constats += regles_donnees_graphe(g, projet, config)
        constats += regles_interruption_tracee(g, projet, config)
        constats += regles_hygiene(g, projet)
    constats += regles_rejeu_outils(projet)
    constats += regles_agents(projet, config)
    constats += regles_donnees_projet(projet, config)
    constats += regles_presence(projet, config.contrat, config.source)
    constats += regles_contrat(projet, config)
    constats += regles_outils(projet, config)
    constats += regles_non_audite(projet)
    return constats


# --------------------------------------------------------------------------- nœuds de même fonction


def alias_des_noeuds(g: Graphe) -> dict[str, list[str]]:
    """Les nœuds enregistrés sur la même fonction qu'un autre : nom principal -> autres noms.

    Une migration additive garde l'ancien nom d'un nœud renommé (`add_node("ancien", fonction)`) : le
    même code porte alors deux noms, et un constat sur ce code se dit une fois, en citant les deux.
    Le nom principal est le premier que le graphe atteint depuis START.
    """
    groupes: dict[tuple[str, int, str], list[str]] = {}
    for nom, noeud in g.noeuds.items():
        fn = noeud.fonction
        if fn is None or not fn.empreinte or noeud.sous_graphe or noeud.outils:
            continue
        groupes.setdefault((fn.fichier, fn.ligne, fn.nom), []).append(nom)
    alias: dict[str, list[str]] = {}
    atteints: set[str] | None = None
    for noms in groupes.values():
        if len(noms) < 2:
            continue
        if atteints is None:
            atteints = parcours(g.cibles(connues_seulement=False), START)
        principal = next((n for n in noms if n in atteints), noms[0])
        alias[principal] = [n for n in noms if n != principal]
    return alias


def guillemets(nom: str) -> str:
    """Un nom cité dans un message : « nom » en français, “nom” en anglais."""
    return t(f"« {nom} »", f"“{nom}”")


def designer(nom: str, alias: dict[str, list[str]]) -> str:
    """« a », ou « a » (aussi enregistré sous « b ») quand la même fonction porte deux noms de nœud."""
    autres = alias.get(nom)
    if not autres:
        return guillemets(nom)
    noms = ", ".join(guillemets(a) for a in autres)
    return t(f"« {nom} » (aussi enregistré sous {noms})", f"“{nom}” (also registered as {noms})")


def avec_alias(c: Constat, nom: str, alias: dict[str, list[str]]) -> Constat:
    if alias.get(nom):
        c.details["alias"] = list(alias[nom])
    return c


# --------------------------------------------------------------------------- rejeu


def attend_cle(e: EffetDeBord, contrat: Contrat | None) -> bool:
    """LGA203 : cet effet doit-il montrer une clé d'idempotence ? Le contrat tranche s'il se prononce."""
    declare = contrat.effet(e.appel) if contrat and e.declare else None
    if declare and declare.idempotent is not None:
        return not declare.idempotent
    # Une lecture rejouée coûte mais ne corrompt rien : sans contrat, LGA203 vise ce qui écrit, envoie ou paie.
    return e.reconnu and e.categorie != "requete"


def attend_approbation(e: EffetDeBord, contrat: Contrat | None) -> bool:
    """LGA204 : cet effet doit-il être précédé d'une validation humaine ?"""
    declare = contrat.effet(e.appel) if contrat and e.declare else None
    if declare and declare.approbation is not None:
        return declare.approbation
    return e.reconnu


def regles_rejeu_outils(projet: Projet) -> list[Constat]:
    """LGA201 dans le corps d'un outil qui interrompt lui-même : `ToolNode` repart du début à la reprise."""
    constats: list[Constat] = []
    for outil in projet.outils.values():
        rejoues = [e for e in outil.fonction.effets if e.sensible] if outil.fonction else []
        if not rejoues:
            continue
        appels = ", ".join(
            dict.fromkeys(f"`{e.appel}`" + (f" (via `{e.via}`)" if e.via else "") for e in rejoues)
        )
        categories = ", ".join(sorted({h.libelle_categorie(e.categorie) for e in rejoues}))
        lignes = sorted({e.ligne for e in rejoues})
        constats.append(
            constat(
                "LGA201",
                t(
                    f"L'outil `{outil.nom}` appelle {appels} ({categories}) avant son `interrupt()` : à la "
                    "reprise, l'outil repart du début et ces appels sont rejoués.",
                    f"Tool `{outil.nom}` calls {appels} ({categories}) before its `interrupt()`: on resume, "
                    "the tool restarts from the top and these calls run again.",
                ),
                Endroit(rejoues[0].fichier, lignes[0], cle=outil.nom),
                appels=[e.appel for e in rejoues],
                lignes=lignes,
                categorie=rejoues[0].categorie,
                outil=outil.nom,
            )
        )
    return constats


def regles_rejeu(g: Graphe, contrat: Contrat | None = None) -> list[Constat]:
    constats: list[Constat] = []
    alias = alias_des_noeuds(g)
    secondaires = {a for autres in alias.values() for a in autres}
    for nom, noeud in g.noeuds.items():
        fn = noeud.fonction
        if fn is None or nom in secondaires:
            continue
        qui = designer(nom, alias)
        rejoues = [e for e in fn.effets if e.sensible]
        if rejoues:
            # Un constat par nœud : la correction (déplacer après interrupt()) est la même pour tous les appels.
            appels = list(
                dict.fromkeys(f"`{e.appel}`" + (f" (via `{e.via}`)" if e.via else "") for e in rejoues)
            )
            categories = ", ".join(sorted({h.libelle_categorie(e.categorie) for e in rejoues}))
            lignes = sorted({e.ligne for e in rejoues})
            boucle = any(e.ligne > min(fn.interruptions) for e in rejoues)
            c = constat(
                "LGA201",
                t(
                    f"Le nœud {qui} appelle {', '.join(appels)} ({categories}) avant `interrupt()`"
                    + (" ou dans la même boucle" if boucle else "")
                    + " : à la reprise, le nœud repart du début et ces appels sont rejoués.",
                    f"Node {qui} calls {', '.join(appels)} ({categories}) before `interrupt()`"
                    + (" or in the same loop" if boucle else "")
                    + ": on resume, the node restarts from the top and these calls run again.",
                ),
                Endroit(rejoues[0].fichier, lignes[0], noeud=nom, graphe=g.nom),
                appels=[e.appel for e in rejoues],
                lignes=lignes,
                categorie=rejoues[0].categorie,
            )
            constats.append(avec_alias(c, nom, alias))
        # La clé ne compte que passée à l'appel de l'effet, et non nulle (un contrôle « déjà fait »,
        # un upsert ou un `ON CONFLICT` dans le nœud en tiennent lieu).
        sensibles = [e for e in fn.effets_tous if attend_cle(e, contrat) and e.cle != "passee"]
        if sensibles and not fn.idempotence:
            # Un constat par appel distinct : chacun se corrige à part, par sa propre clé.
            distincts: dict[str, EffetDeBord] = {}
            for e in sensibles:
                distincts.setdefault(sans_arguments(e.appel), e)
            for e in distincts.values():
                exigee = cle_exigee(e, contrat)
                c = constat(
                    "LGA203",
                    t(
                        f"Le nœud {qui} a un effet de bord (`{e.appel}`"
                        + (f" via `{e.via}`" if e.via else "")
                        + f", {e.categorie}) "
                        + (
                            f"dont la clé d'idempotence est nulle (`{e.cle_texte}` vaut `None` ou une "
                            "chaîne vide)"
                            if e.cle == "nulle"
                            else "sans clé d'idempotence passée à l'appel"
                        )
                        + (
                            f", alors que le contrat déclare `{e.declare}` non idempotent." if exigee else "."
                        ),
                        f"Node {qui} has a side effect (`{e.appel}`"
                        + (f" via `{e.via}`" if e.via else "")
                        + f", {h.libelle_categorie(e.categorie)}) "
                        + (
                            f"whose idempotency key is null (`{e.cle_texte}` is `None` or an empty string)"
                            if e.cle == "nulle"
                            else "with no idempotency key passed to the call"
                        )
                        + (f", but the contract declares `{e.declare}` non-idempotent." if exigee else "."),
                    ),
                    Endroit(e.fichier, e.ligne, noeud=nom, graphe=g.nom),
                    appel=e.appel,
                    categorie=e.categorie,
                    cle=e.cle or "absente",
                )
                constats.append(avec_alias(c, nom, alias))
    # LGA202 : interruption sans checkpointer
    interruptions = g.interruptions | ({"*"} if "*" in g.interrupt_before + g.interrupt_after else set())
    if interruptions and g.compile and g.checkpointer.genre == "absent" and not g.sous_graphe:
        constats.append(
            constat(
                "LGA202",
                t(
                    f"Le graphe « {g.nom} » interrompt ({', '.join(sorted(interruptions))}) mais `compile()` "
                    "ne reçoit aucun checkpointer.",
                    f"Graph “{g.nom}” interrupts ({', '.join(sorted(interruptions))}) but `compile()` gets "
                    "no checkpointer.",
                ),
                Endroit(g.fichier, g.compile_ligne or g.ligne, graphe=g.nom),
            )
        )
    # LGA204 : effet sensible sans approbation humaine en amont
    sans_validation = noeuds_sans_approbation(g)
    for nom, noeud in g.noeuds.items():
        fn = noeud.fonction
        if fn is None or nom in secondaires:
            continue
        sensibles = [e for e in fn.effets_tous if attend_approbation(e, contrat)]
        if not sensibles:
            continue
        # La même fonction sous deux noms : il suffit qu'un des deux soit atteint sans validation.
        atteint = next((n for n in [nom, *alias.get(nom, [])] if n in sans_validation), None)
        if atteint is not None:
            # Un effet que le contrat soumet à approbation passe devant : c'est lui qui ferme la porte.
            exiges = [e for e in sensibles if approbation_exigee(e, contrat)]
            premier = (exiges or sensibles)[0]
            chemin = " → ".join(chemin_sans_approbation(g, atteint)) if exiges else ""
            c = constat(
                "LGA204",
                t(
                    f"Le nœud {designer(nom, alias)} déclenche `{premier.appel}` ({premier.categorie}) sans "
                    "nœud d'approbation humaine sur tous les chemins qui y mènent"
                    + (
                        f", alors que le contrat déclare `{premier.declare}` soumis à approbation "
                        f"(chemin sans interruption : {chemin})."
                        if exiges
                        else "."
                    ),
                    f"Node {designer(nom, alias)} triggers `{premier.appel}` "
                    f"({h.libelle_categorie(premier.categorie)}) without a human-approval node on every "
                    "path leading to it"
                    + (
                        f", but the contract requires approval for `{premier.declare}` "
                        f"(path without an interrupt: {chemin})."
                        if exiges
                        else "."
                    ),
                ),
                Endroit(premier.fichier, premier.ligne, noeud=nom, graphe=g.nom),
                appel=premier.appel,
                categorie=premier.categorie,
            )
            if exiges:
                c.gravite = BLOQUANT  # le contrat exige l'approbation : un chemin qui la saute ferme la porte
            constats.append(avec_alias(c, nom, alias))
    return constats


def cle_exigee(e: EffetDeBord, contrat: Contrat | None) -> bool:
    """Le contrat déclare cet effet `idempotent = false`."""
    declare = contrat.effet(e.appel) if contrat and e.declare else None
    return bool(declare and declare.idempotent is False)


def approbation_exigee(e: EffetDeBord, contrat: Contrat | None) -> bool:
    """Le contrat déclare cet effet `approbation = true`."""
    declare = contrat.effet(e.appel) if contrat and e.declare else None
    return bool(declare and declare.approbation)


def noeuds_d_approbation(g: Graphe) -> set[str]:
    if "*" in g.interrupt_before:
        return set(g.noeuds)
    return set(g.interruptions)


def noeuds_sans_approbation(g: Graphe) -> set[str]:
    """Nœuds qu'un chemin atteint depuis START sans passer par une validation humaine."""
    approbations = noeuds_d_approbation(g)
    sorties = g.cibles(connues_seulement=True)
    # Un nœud qui interrompt porte lui-même la validation (sa mise en ordre relève de LGA201).
    return {
        nom
        for nom in g.noeuds
        if nom not in approbations and accessible_sans(sorties, START, nom, approbations - {nom})
    }


def chemin_sans(sorties: dict[str, set[str]], depart: str, cible: str, interdits: set[str]) -> list[str]:
    """Le plus court chemin de `depart` à `cible` qui évite les nœuds interdits ; vide s'il n'y en a pas."""
    precedent: dict[str, str] = {}
    vus = {depart}
    file = deque([depart])
    while file:
        courant = file.popleft()
        for suivant in sorted(sorties.get(courant, ())):
            if suivant == cible:
                chemin = [cible, courant]
                while chemin[-1] in precedent:
                    chemin.append(precedent[chemin[-1]])
                return chemin[::-1]
            if suivant in vus or suivant in interdits:
                continue
            vus.add(suivant)
            precedent[suivant] = courant
            file.append(suivant)
    return []


def accessible_sans(sorties: dict[str, set[str]], depart: str, cible: str, interdits: set[str]) -> bool:
    return bool(chemin_sans(sorties, depart, cible, interdits))


def chemin_sans_approbation(g: Graphe, nom: str) -> list[str]:
    """Le chemin qui atteint ce nœud sans interruption, écrit pour un lecteur (START → a → b)."""
    chemin = chemin_sans(g.cibles(connues_seulement=True), START, nom, noeuds_d_approbation(g) - {nom})
    return ["START" if n == START else n for n in chemin]


# --------------------------------------------------------------------------- données personnelles


def retention_declaree(config: Configuration | None) -> int | None:
    return config.contrat.donnees.retention_jours if config and config.contrat else None


def purges_trouvees(projet: Projet, config: Configuration | None) -> list[str]:
    """Ce qui compte comme une purge. Sans contrat, un indice écrit dans le projet suffit.

    Quand le contrat déclare `retention_jours`, la promesse se vérifie : seule compte une purge
    observable (TTL configuré, appel de purge exécuté ou planifié), pas un mot dans un nom ou un commentaire.
    """
    return projet.purges_observees if retention_declaree(config) is not None else projet.purge


def regles_donnees_graphe(g: Graphe, projet: Projet, config: Configuration) -> list[Constat]:
    constats: list[Constat] = []
    if g.sous_graphe or not g.compile:
        return constats
    genre = g.checkpointer.genre
    if genre not in {"persistant", "plateforme"} or purges_trouvees(projet, config):
        return constats
    if genre == "persistant":  # le cas plateforme est signalé une fois, sur langgraph.json
        declaree = retention_declaree(config)
        non_appelee = projet.purges_non_appelees[0] if projet.purges_non_appelees else ""
        if declaree is None:
            suite = t(
                "aucune politique de rétention ou de purge n'a été trouvée dans le projet.",
                "no retention or purge policy was found in the project.",
            )
        else:
            suite = t(
                f"le contrat déclare une rétention de {declaree} jour(s), mais aucune purge observable "
                "n'a été trouvée : ni TTL configuré, ni appel de purge (`delete_thread`, `DELETE FROM "
                "checkpoints`…) exécuté ou planifié"
                + (
                    f" (une fonction de purge existe, {non_appelee}, mais rien ne l'appelle)."
                    if non_appelee
                    else "."
                ),
                f"the contract declares a retention of {declaree} day(s), but no observable purge was "
                "found: no TTL configured, and no purge call (`delete_thread`, `DELETE FROM "
                "checkpoints`…) run or scheduled"
                + (
                    f" (a purge function exists, {non_appelee}, but nothing calls it)."
                    if non_appelee
                    else "."
                ),
            )
        constats.append(
            constat(
                "LGA302",
                t(
                    f"Le graphe « {g.nom} » utilise un checkpointer persistant ({g.checkpointer.texte}) et {suite}",
                    f"Graph “{g.nom}” uses a persistent checkpointer ({g.checkpointer.texte}) and {suite}",
                ),
                Endroit(g.fichier, g.checkpointer.ligne or g.compile_ligne, graphe=g.nom),
            )
        )
    declarees = config.contrat.donnees.cles_personnelles if config.contrat else None
    # Un environnement d'évaluation porte des données synthétiques : pas de donnée personnelle à y chercher.
    synthetique = g.fichier in projet.environnements_evaluation
    if g.etat is not None and not synthetique:
        for cle in g.etat.cles.values():
            # Avec un contrat, les clés déclarées, et elles seules, sont des données personnelles.
            if declarees is not None:
                personnelle = cle.nom in declarees
                motif = t(
                    "est déclarée donnée personnelle par le contrat",
                    "is declared personal data by the contract",
                )
            else:
                personnelle = h.est_donnee_personnelle(cle.nom, config.cles_sensibles)
                motif = t("ressemble à une donnée personnelle", "looks like personal data")
            if personnelle:
                constats.append(
                    constat(
                        "LGA301",
                        t(
                            f"La clé d'état « {cle.nom} » ({g.etat.nom}) {motif} et elle est "
                            "copiée dans chaque point de reprise, sans purge détectée.",
                            f"State key “{cle.nom}” ({g.etat.nom}) {motif} and is copied into every "
                            "checkpoint, with no purge detected.",
                        ),
                        Endroit(g.etat.fichier, cle.ligne, cle=cle.nom, graphe=g.nom),
                    )
                )
    return constats


def retention_trop_courte(projet: Projet, config: Configuration) -> list[Constat]:
    """LGA302 : une rétention plus courte que la durée d'un fil purge des fils encore en pause."""
    contrat = config.contrat
    if contrat is None or contrat.duree_fil_jours is None:
        return []
    duree = contrat.duree_fil_jours
    if projet.retention_jours is not None and projet.retention_jours < duree:
        return [
            constat(
                "LGA302",
                t(
                    f"La rétention des points de reprise ({projet.retention_jours:g} jour(s), "
                    f"{projet.retention_source}) est plus courte que la durée d'un fil déclarée au contrat "
                    f"({duree} jours) : un fil en pause serait purgé avant sa reprise.",
                    f"Checkpoint retention ({projet.retention_jours:g} day(s), {projet.retention_source}) "
                    f"is shorter than the thread duration declared in the contract ({duree} days): a paused "
                    "thread would be purged before it resumes.",
                ),
                Endroit(projet.retention_source),
                retention_jours=projet.retention_jours,
                duree_fil_jours=duree,
            )
        ]
    declaree = contrat.donnees.retention_jours
    durables = any(
        g.checkpointer.genre in {"persistant", "plateforme"} and not g.sous_graphe for g in projet.graphes
    )
    if projet.retention_jours is None and declaree is not None and declaree < duree and durables:
        return [
            constat(
                "LGA302",
                t(
                    f"Le contrat déclare une rétention de {declaree} jour(s), plus courte que la durée d'un "
                    f"fil ({duree} jours) : un fil en pause serait purgé avant sa reprise.",
                    f"The contract declares a retention of {declaree} day(s), shorter than the thread "
                    f"duration ({duree} days): a paused thread would be purged before it resumes.",
                ),
                Endroit(config.source),
                retention_jours=declaree,
                duree_fil_jours=duree,
            )
        ]
    return []


def regles_donnees_projet(projet: Projet, config: Configuration | None = None) -> list[Constat]:
    config = config or Configuration()
    constats: list[Constat] = retention_trop_courte(projet, config)
    deployes = sorted(
        g.nom for g in projet.graphes if g.checkpointer.genre == "plateforme" and not g.sous_graphe
    )
    if deployes and not purges_trouvees(projet, config):
        constats.append(
            constat(
                "LGA302",
                t(
                    f"LangGraph Platform conserve les points de reprise de {len(deployes)} graphe(s) "
                    "déployé(s) dans Postgres, et langgraph.json ne configure pas `checkpointer.ttl` (aucune "
                    "autre purge trouvée).",
                    f"LangGraph Platform keeps the checkpoints of {len(deployes)} deployed graph(s) in "
                    "Postgres, and langgraph.json does not set `checkpointer.ttl` (no other purge found).",
                ),
                Endroit("langgraph.json"),
                graphes=deployes,
            )
        )
    if projet.traces and not projet.masquage:
        fichier, ligne = endroit_de_l_indice(projet.traces[0])
        promis = bool(config.contrat and config.contrat.donnees.traces_masquees)
        indices = ", ".join(x.split(" ")[-1].strip("()") for x in projet.traces[:3])
        c = constat(
            "LGA303",
            t(
                f"Des traces sont activées ou prévues ({indices}) sans masquage des entrées et sorties"
                + (", alors que le contrat déclare des traces masquées." if promis else "."),
                f"Tracing is enabled or planned ({indices}) without masking inputs and outputs"
                + (", but the contract declares masked traces." if promis else "."),
            ),
            Endroit(fichier, ligne),
            indices=projet.traces[:10],
        )
        if promis:
            c.gravite = BLOQUANT  # le contrat promet le masquage : son absence ferme la porte
        constats.append(c)
    declarees = bool(config.contrat and config.contrat.donnees.cles_personnelles is not None)
    for endroit, variable in projet.journaux_bruts:
        constats.append(
            constat(
                "LGA304",
                t(
                    f"Un journal ou une trace écrit « {endroit.cle} » tel quel"
                    + (f" (par la variable `{variable}`, qui en dérive)" if variable else "")
                    + ", sans empreinte"
                    + (" : le contrat déclare cette clé donnée personnelle." if declarees else "."),
                    f"A log or trace writes “{endroit.cle}” as is"
                    + (f" (through the variable `{variable}`, derived from it)" if variable else "")
                    + ", unhashed"
                    + (": the contract declares this key personal data." if declarees else "."),
                ),
                Endroit(endroit.fichier, endroit.ligne),
                valeur=endroit.cle,
            )
        )
    return constats


def endroit_de_l_indice(indice: str) -> tuple[str, int]:
    """« src/app.py:12 (LANGSMITH_TRACING) » → (« src/app.py », 12)."""
    fichier, _, reste = indice.partition(":")
    ligne = reste.split(" ")[0]
    return fichier, int(ligne) if ligne.isdigit() else 0


def regles_interruption_tracee(g: Graphe, projet: Projet, config: Configuration) -> list[Constat]:
    """LGA305 : une donnée personnelle passée à `interrupt()` part dans le champ d'erreur des traces."""
    if not projet.traces or projet.masquage_erreurs or g.fichier in projet.environnements_evaluation:
        return []
    contrat = config.contrat
    declarees = contrat.donnees.cles_personnelles if contrat else None
    promis = bool(contrat and contrat.donnees.traces_masquees)

    def personnelle(nom: str) -> bool:
        if declarees is not None:
            return nom in declarees
        return h.est_donnee_personnelle(nom, config.cles_sensibles)

    constats: list[Constat] = []
    alias = alias_des_noeuds(g)
    secondaires = {a for autres in alias.values() for a in autres}
    for nom, noeud in g.noeuds.items():
        fn = noeud.fonction
        if nom in secondaires or (fn and fn.fichier in projet.environnements_evaluation):
            continue
        for charge in fn.charges if fn else []:
            cles = [n for n in charge.noms if personnelle(n)]
            # Une variable locale qui dérive d'une clé personnelle de l'état la porte, quel que soit son nom.
            par: dict[str, str] = {}
            for variable, origines in charge.derivees.items():
                for origine in origines:
                    if origine != ETAT_ENTIER and personnelle(origine) and origine not in cles:
                        cles.append(origine)
                        par[origine] = variable
            if charge.etat_entier and g.etat is not None:
                cles += [c for c in g.etat.cles if personnelle(c) and c not in cles]
            if not cles:
                continue
            cites = [
                guillemets(k)
                + (
                    t(f" (par la variable `{par[k]}`)", f" (through the variable `{par[k]}`)")
                    if k in par
                    else ""
                )
                for k in cles
            ]
            trace = projet.traces[0].split(" ")[-1].strip("()")
            c = constat(
                "LGA305",
                t(
                    f"Le nœud {designer(nom, alias)} passe {', '.join(cites)} à `interrupt()`"
                    + (" (l'état entier)" if charge.etat_entier else "")
                    + f" : la valeur part dans le champ d'erreur des traces ({trace}), que le masquage des "
                    "entrées et des sorties ne couvre pas"
                    + (
                        ", alors que le contrat déclare des traces masquées."
                        if promis
                        else " ; le contrat déclare ces clés données personnelles."
                        if declarees is not None
                        else "."
                    ),
                    f"Node {designer(nom, alias)} passes {', '.join(cites)} to `interrupt()`"
                    + (" (the whole state)" if charge.etat_entier else "")
                    + f": the value lands in the error field of traces ({trace}), which input and output "
                    "masking does not cover"
                    + (
                        ", but the contract declares masked traces."
                        if promis
                        else "; the contract declares these keys personal data."
                        if declarees is not None
                        else "."
                    ),
                ),
                Endroit(fn.fichier, charge.ligne, noeud=nom, graphe=g.nom),
                cles=cles,
                indices=projet.traces[:10],
            )
            if promis:
                c.gravite = BLOQUANT  # le contrat promet des traces masquées : cette fuite ferme la porte
            constats.append(avec_alias(c, nom, alias))
    return constats


# --------------------------------------------------------------------------- hygiène


def composantes_fortes(sorties: dict[str, set[str]]) -> list[set[str]]:
    """Tarjan itératif : composantes fortement connexes."""
    indice: dict[str, int] = {}
    bas: dict[str, int] = {}
    pile: list[str] = []
    sur_pile: set[str] = set()
    resultat: list[set[str]] = []
    compteur = 0
    for depart in sorties:
        if depart in indice:
            continue
        travail = [(depart, iter(sorted(sorties.get(depart, ()))))]
        indice[depart] = bas[depart] = compteur
        compteur += 1
        pile.append(depart)
        sur_pile.add(depart)
        while travail:
            noeud, enfants = travail[-1]
            avance = False
            for enfant in enfants:
                if enfant not in sorties:
                    continue
                if enfant not in indice:
                    indice[enfant] = bas[enfant] = compteur
                    compteur += 1
                    pile.append(enfant)
                    sur_pile.add(enfant)
                    travail.append((enfant, iter(sorted(sorties.get(enfant, ())))))
                    avance = True
                    break
                if enfant in sur_pile:
                    bas[noeud] = min(bas[noeud], indice[enfant])
            if avance:
                continue
            travail.pop()
            if travail:
                parent = travail[-1][0]
                bas[parent] = min(bas[parent], bas[noeud])
            if bas[noeud] == indice[noeud]:
                composante = set()
                while True:
                    x = pile.pop()
                    sur_pile.discard(x)
                    composante.add(x)
                    if x == noeud:
                        break
                resultat.append(composante)
    return resultat


MOTS_COMPTEUR = {
    "tentatives",
    "tentative",
    "attempts",
    "attempt",
    "retries",
    "retry",
    "iterations",
    "iteration",
    "count",
    "compteur",
    "steps",
    "remaining",
    "boucles",
    "tours",
    "essais",
    "loops",
    "loop",
}


def cycles(g: Graphe) -> list[set[str]]:
    sorties = g.cibles(connues_seulement=True)
    sorties = {n: {c for c in s if c in g.noeuds} for n, s in sorties.items() if n in g.noeuds}
    return [c for c in composantes_fortes(sorties) if len(c) > 1 or any(n in sorties.get(n, ()) for n in c)]


def regles_hygiene(g: Graphe, projet: Projet) -> list[Constat]:
    constats: list[Constat] = []
    if not g.noeuds:
        return constats
    boucles = cycles(g)
    compteur_etat = bool(g.etat and any(set(h.mots(c)) & MOTS_COMPTEUR for c in g.etat.cles))
    for boucle in boucles:
        gardes = [c for c in g.conditionnelles if c.source in boucle and c.garde]
        if not gardes and not compteur_etat:
            premier = sorted(boucle)[0]
            noeud = g.noeuds[premier]
            constats.append(
                constat(
                    "LGA401",
                    t(
                        f"Boucle {' ↔ '.join(sorted(boucle))} sans compteur dans l'état ni comparaison chiffrée "
                        "dans le routage.",
                        f"Loop {' ↔ '.join(sorted(boucle))} with no counter in the state and no numeric "
                        "comparison in the routing.",
                    ),
                    Endroit(noeud.fichier, noeud.ligne, noeud=premier, graphe=g.nom),
                    noeuds=sorted(boucle),
                )
            )
    if boucles and not projet.recursion_limit:
        constats.append(
            constat(
                "LGA405",
                t(
                    f"Le graphe « {g.nom} » contient une boucle et aucune `recursion_limit` n'est configurée "
                    "dans le projet.",
                    f"Graph “{g.nom}” contains a loop and no `recursion_limit` is set in the project.",
                ),
                Endroit(g.fichier, g.compile_ligne or g.ligne, graphe=g.nom),
                noeuds=sorted(set().union(*boucles)),
            )
        )
    # Accessibilité : avec les destinations inconnues comptées comme « partout » (aucun faux constat).
    larges = g.cibles(connues_seulement=False)
    if not g.inconnu:
        atteints = parcours(larges, START)
        for nom, noeud in g.noeuds.items():
            if nom not in atteints:
                constats.append(
                    constat(
                        "LGA402",
                        t(
                            f"Le nœud « {nom} » n'est accessible depuis START par aucun chemin.",
                            f"Node “{nom}” cannot be reached from START by any path.",
                        ),
                        Endroit(noeud.fichier, noeud.ligne, noeud=nom, graphe=g.nom),
                    )
                )
        inverses: dict[str, set[str]] = {}
        for source, cibles_ in larges.items():
            for c in cibles_:
                inverses.setdefault(c, set()).add(source)
        # Un nœud sans arête sortante termine l'exécution : il compte comme une sortie.
        finaux = {END} | {n for n in g.noeuds if not larges.get(n)}
        vers_fin: set[str] = set()
        for f in finaux:
            vers_fin |= parcours(inverses, f)
        for nom, noeud in g.noeuds.items():
            if nom not in vers_fin and nom in atteints:
                constats.append(
                    constat(
                        "LGA403",
                        t(
                            f"Depuis le nœud « {nom} », aucun chemin ne mène à END.",
                            f"No path leads from node “{nom}” to END.",
                        ),
                        Endroit(noeud.fichier, noeud.ligne, noeud=nom, graphe=g.nom),
                    )
                )
    for c in g.conditionnelles:
        if not c.path_map:
            constats.append(
                constat(
                    "LGA404",
                    t(
                        f"L'arête conditionnelle depuis « {c.source} » (`{c.fonction}`) n'a ni `path_map` ni "
                        "annotation `Literal` : ses destinations sont invisibles.",
                        f"The conditional edge from “{c.source}” (`{c.fonction}`) has neither a `path_map` nor "
                        "a `Literal` annotation: its destinations are invisible.",
                    ),
                    Endroit(g.fichier, c.ligne, noeud=c.source, graphe=g.nom),
                )
            )
    return constats


def parcours(sorties: dict[str, set[str]], depart: str) -> set[str]:
    vus = {depart}
    file = deque([depart])
    while file:
        for s in sorties.get(file.popleft(), ()):
            if s not in vus:
                vus.add(s)
                file.append(s)
    return vus


# --------------------------------------------------------------------------- présence


def effets_a_evaluer(contrat: Contrat) -> list[tuple[str, str]]:
    """Les effets du contrat qu'une évaluation doit couvrir, avec la raison : (appel, « approbation exigée »)."""
    attendus = []
    for effet in contrat.effets:
        raisons = [t("approbation exigée", "approval required")] if effet.approbation else []
        raisons += (
            [t("clé d'idempotence attendue", "idempotency key expected")] if effet.idempotent is False else []
        )
        if raisons:
            attendus.append((effet.nom, t(" et ", " and ").join(raisons)))
    return attendus


def regles_couverture(projet: Projet, contrat: Contrat, source: str) -> list[Constat]:
    """LGA605 : chaque effet à risque du contrat est nommé par au moins une tâche d'évaluation."""
    couverts = {
        declare.nom
        for nommes in projet.taches.values()
        for nomme in nommes
        if (declare := contrat.nomme(nomme)) is not None
    }
    suite = contrat.evaluation.suite.removeprefix("./").rstrip("/")
    racine = Path(projet.racine)
    if suite and not (racine / suite).is_dir():
        ou = t(
            f"la suite déclarée au contrat (`{suite}`) est introuvable",
            f"the suite declared in the contract (`{suite}`) cannot be found",
        )
    elif suite:
        ou = t(
            f"aucun `Task.md` de `{suite}/tasks/` ne le nomme", f"no `Task.md` in `{suite}/tasks/` names it"
        )
    else:
        ou = t(
            "aucun `Task.md` sous `evals/*/tasks/` ne le nomme",
            "no `Task.md` under `evals/*/tasks/` names it",
        )
    # lgpact lit la ligne attendue dans le Task.md sous ses deux formes (française et anglaise).
    return [
        constat(
            "LGA605",
            t(
                ("L'outil" if contrat.outil(appel) else "L'effet")
                + f" `{appel}` ({raison} au contrat) n'a pas d'évaluation : {ou} "
                f"(ligne attendue : `Effet du contrat : {appel}`).",
                ("The tool" if contrat.outil(appel) else "The side effect")
                + f" `{appel}` ({raison} by the contract) has no evaluation: {ou} "
                f"(expected line: `Contract effect: {appel}`).",
            ),
            Endroit(source, cle=appel),
            appel=appel,
            taches=sorted(projet.taches),
        )
        for appel, raison in effets_a_evaluer(contrat)
        if appel not in couverts
    ]


def regles_presence(projet: Projet, contrat: Contrat | None = None, source: str = "") -> list[Constat]:
    constats: list[Constat] = []
    if not projet.graphes:
        return constats
    if contrat:
        constats += regles_couverture(projet, contrat, source)
    jeu = contrat.evaluation.jeu.removeprefix("./").rstrip("/") if contrat else ""
    if jeu and not (Path(projet.racine) / jeu).exists():
        constats.append(
            constat(
                "LGA601",
                t(
                    f"Le jeu d'évaluation déclaré au contrat (`{jeu}`) est introuvable.",
                    f"The eval set declared in the contract (`{jeu}`) cannot be found.",
                ),
                Endroit(),
            )
        )
    elif jeu and contrat.evaluation.en_ci and not projet.evals_en_ci:
        constats.append(
            constat(
                "LGA602",
                t(
                    f"Le contrat déclare que `{jeu}` passe en CI, mais "
                    + (
                        f"aucun fichier de CI ({', '.join(projet.fichiers_ci[:3])}) ne lance d'évaluation."
                        if projet.fichiers_ci
                        else "le projet n'a aucune CI."
                    ),
                    f"The contract declares that `{jeu}` runs in CI, but "
                    + (
                        f"no CI file ({', '.join(projet.fichiers_ci[:3])}) runs an evaluation."
                        if projet.fichiers_ci
                        else "the project has no CI."
                    ),
                ),
                Endroit(projet.fichiers_ci[0] if projet.fichiers_ci else ""),
            )
        )
    elif jeu:
        pass  # le jeu déclaré existe : rien à chercher par le nom
    elif not projet.evals:
        constats.append(
            constat(
                "LGA601",
                t(
                    "Aucun jeu d'évaluation trouvé (dossier evals/, fichiers *eval*, "
                    "LangSmith evaluate, openevals…).",
                    "No eval set found (evals/ folder, *eval* files, LangSmith evaluate, openevals…).",
                ),
                Endroit(),
            )
        )
    elif projet.fichiers_ci and not projet.evals_en_ci:
        constats.append(
            constat(
                "LGA602",
                t(
                    f"Évaluations trouvées ({', '.join(projet.evals[:3])}) mais aucun "
                    f"fichier de CI ({', '.join(projet.fichiers_ci[:3])}) ne les lance.",
                    f"Evaluations found ({', '.join(projet.evals[:3])}) but no CI file "
                    f"({', '.join(projet.fichiers_ci[:3])}) runs them.",
                ),
                Endroit(projet.fichiers_ci[0]),
            )
        )
    elif not projet.fichiers_ci:
        constats.append(
            constat(
                "LGA602",
                t(
                    f"Évaluations trouvées ({', '.join(projet.evals[:3])}) mais le projet n'a aucune CI.",
                    f"Evaluations found ({', '.join(projet.evals[:3])}) but the project has no CI.",
                ),
                Endroit(),
            )
        )
    if not projet.traces:
        constats.append(
            constat(
                "LGA603",
                t(
                    "Aucune configuration LangSmith, Langfuse ou OpenTelemetry trouvée.",
                    "No LangSmith, Langfuse or OpenTelemetry configuration found.",
                ),
                Endroit(),
            )
        )
    for endroit, classe in projet.modeles_en_dur:
        constats.append(
            constat(
                "LGA604",
                t(
                    f"`{classe}(...)` instancié directement : le fournisseur est codé en dur.",
                    f"`{classe}(...)` instantiated directly: the provider is hardcoded.",
                ),
                Endroit(endroit.fichier, endroit.ligne),
                classe=classe,
            )
        )
    return constats


# --------------------------------------------------------------------------- contrat


def regles_contrat(projet: Projet, config: Configuration) -> list[Constat]:
    """Le code comparé au contrat : effets non déclarés (LGA701), effets déclarés introuvables (LGA702)."""
    contrat = config.contrat
    if contrat is None:
        return []
    constats: list[Constat] = []
    vus: set[str] = set()
    for g in projet.graphes:
        for nom, noeud in g.noeuds.items():
            for e in noeud.fonction.effets_tous if noeud.fonction else []:
                if e.declare or not e.reconnu or e.appel in vus or outils_tous_declares(e, projet, contrat):
                    continue
                vus.add(e.appel)  # un constat par appel : il se règle par une seule ligne au contrat
                constats.append(
                    constat(
                        "LGA701",
                        t(
                            f"Le nœud « {nom} » appelle `{e.appel}`"
                            + (f" (via `{e.via}`)" if e.via else "")
                            + f" ({e.categorie}), un effet de bord que le contrat ne déclare pas.",
                            f"Node “{nom}” calls `{e.appel}`"
                            + (f" (via `{e.via}`)" if e.via else "")
                            + f" ({h.libelle_categorie(e.categorie)}), a side effect the contract does not "
                            "declare.",
                        ),
                        Endroit(e.fichier, e.ligne, noeud=nom, graphe=g.nom),
                        appel=e.appel,
                        categorie=e.categorie,
                    )
                )
    for effet in contrat.effets:
        if effet.appel and effet.appel not in projet.appels_declares:
            constats.append(
                constat(
                    "LGA702",
                    t(
                        f"Le contrat déclare l'effet `{effet.appel}`, mais aucun appel de ce nom n'existe dans "
                        "le code.",
                        f"The contract declares the side effect `{effet.appel}`, but no call by that name exists "
                        "in the code.",
                    ),
                    Endroit(config.source, cle=effet.appel),
                    appel=effet.appel,
                )
            )
    return constats


# --------------------------------------------------------------------------- outils


def effets_de_l_outil(projet: Projet, nom: str) -> list[EffetDeBord]:
    """Les effets de bord lus dans le corps d'un outil du projet (reconnus à leur nom, ou déclarés)."""
    outil = projet.outils.get(nom)
    return [e for e in outil.fonction.effets_tous if e.sensible] if outil and outil.fonction else []


def agents_qui_executent(projet: Projet, nom: str) -> list[str]:
    """Les agents préfabriqués qui ont cet outil ; LGA204 y est vérifiée par `regles_agents`."""
    return sorted({p.nom for a in projet.agents for p in [a, *a.sous_agents] if nom in p.outils})


def outils_tous_declares(e: EffetDeBord, projet: Projet, contrat: Contrat) -> bool:
    """`tool.invoke(...)` : tous les outils que cet appel peut exécuter sont-ils couverts par le contrat ?

    Vrai quand la liste est lue en entier et que chaque outil est déclaré par `outil = "…"`, ou n'a
    aucun effet de bord dans son corps, ou n'a que des effets déclarés par `appel`.
    """
    site = e.execution
    if e.categorie != "outil" or site is None or not site.connus or not contrat.outils:
        return False
    for nom in site.noms:
        if contrat.outil(nom) is not None:
            continue
        outil = projet.outils.get(nom)
        # Un corps hors du projet (`StructuredTool` sur une fonction importée) : on ne sait pas ce qu'il fait.
        if outil is None or outil.fonction is None:
            return False
        if any(not x.declare for x in effets_de_l_outil(projet, nom)):
            return False
    return True


def raison_par_defaut() -> str:
    return t("outil choisi à l'exécution", "tool chosen at run time")


@dataclass
class Execution:
    """Un endroit où un nœud exécute un outil."""

    graphe: Graphe
    noeud: str
    fichier: str
    site: ExecutionOutil


def executions(projet: Projet) -> list[Execution]:
    """Tous les endroits où un nœud exécute un outil : `ToolNode`, ou `….invoke(...)` dans sa fonction."""
    trouvees: list[Execution] = []
    for g in projet.graphes:
        secondaires = {a for autres in alias_des_noeuds(g).values() for a in autres}
        for nom, noeud in g.noeuds.items():
            if nom in secondaires:
                continue
            if noeud.outils:
                lus = noeud.outils_noms
                site = ExecutionOutil(
                    noeud.ligne,
                    noms=lus or [],
                    connus=lus is not None,
                    raison=""
                    if lus is not None
                    else t(
                        "la liste d'outils du `ToolNode` n'a pas pu être lue",
                        "the `ToolNode` tool list could not be read",
                    ),
                )
                trouvees.append(Execution(g, nom, noeud.fichier, site))
            for e in noeud.fonction.effets_tous if noeud.fonction else []:
                if e.execution is not None:
                    trouvees.append(Execution(g, nom, e.fichier, e.execution))
                elif e.categorie == "outil":
                    site = ExecutionOutil(
                        e.ligne,
                        raison=t(
                            f"l'outil est exécuté dans `{e.via}`, une fonction appelée par le nœud",
                            f"the tool runs inside `{e.via}`, a function the node calls",
                        ),
                    )
                    trouvees.append(Execution(g, nom, e.fichier, site))
    return trouvees


def approuve_en_amont(g: Graphe, nom: str) -> bool:
    """Tout chemin de START à ce nœud passe par une interruption placée avant lui."""
    if "*" in g.interrupt_before or nom in g.interrupt_before:
        return True
    autres = noeuds_d_approbation(g) - {nom}
    return not accessible_sans(g.cibles(connues_seulement=True), START, nom, autres)


def approbation_de_l_execution(x: Execution) -> bool | None:
    """L'outil exécuté ici l'est-il après une validation humaine ? None : indécidable."""
    if x.site.interruption == "oui" or approuve_en_amont(x.graphe, x.noeud):
        return True
    return None if x.site.interruption == "indecis" else False


def regles_outils(projet: Projet, config: Configuration) -> list[Constat]:
    """Les effets que le contrat déclare et qui passent par un outil choisi à l'exécution.

    Un effet déclaré par `outil = "…"`, ou par un `appel` écrit dans le corps d'un outil, n'est attaché
    à aucun nœud par son nom : il l'est par les appels qui exécutent l'outil (`tools_by_name[nom]`,
    `tool.invoke`, `ToolNode`). Ce qui ne peut pas être décidé sort en LGA003, jamais en silence.
    """
    contrat = config.contrat
    if contrat is None or not (projet.graphes or projet.agents):
        return []
    constats: list[Constat] = []
    sites = executions(projet)
    attaches = {
        e.declare
        for g in projet.graphes
        for n in g.noeuds.values()
        for e in (n.fonction.effets_tous if n.fonction else [])
        if e.declare
    }
    for effet in contrat.effets:
        if effet.outil:
            constats += _verifier_outil(projet, config, effet, effet.outil, sites)
        elif effet.appel in projet.appels_declares and effet.appel not in attaches:
            porteurs = [
                nom
                for nom in projet.outils
                if any(e.declare == effet.appel for e in effets_de_l_outil(projet, nom))
            ]
            verifies = [
                nom
                for nom in porteurs
                if agents_qui_executent(projet, nom) or any(x.site.possible(nom) is not False for x in sites)
            ]
            for nom in verifies:
                constats += _verifier_outil(projet, config, effet, nom, sites)
            if not verifies:
                ou = projet.appels_vus.get(effet.appel, "")
                fichier, ligne = endroit_de_l_indice(ou)
                dans = (
                    t(
                        f" Il est dans le corps de l'outil `{porteurs[0]}`, qu'aucun nœud n'exécute de façon "
                        "lisible.",
                        f" It sits in the body of the tool `{porteurs[0]}`, which no node runs in a readable way.",
                    )
                    if porteurs
                    else ""
                )
                constats.append(
                    constat(
                        "LGA003",
                        t(
                            f"Effet déclaré non vérifié : `{effet.appel}` existe dans le code ({ou}) mais lgpact "
                            f"ne l'a rattaché à aucun nœud.{dans} LGA201, LGA203 et LGA204 n'y sont pas vérifiées.",
                            f"Declared side effect not verified: `{effet.appel}` exists in the code ({ou}) but "
                            f"lgpact did not tie it to any node.{dans} LGA201, LGA203 and LGA204 are not checked "
                            "on it.",
                        ),
                        Endroit(fichier, ligne, cle=effet.appel),
                        appel=effet.appel,
                    )
                )
    # Un même appel peut être vu par l'outil et par un effet de son corps : un seul constat.
    uniques: dict[tuple, Constat] = {}
    for c in constats:
        cle = (c.code, c.endroit.fichier, c.endroit.ligne, c.endroit.noeud, c.details.get("outil"))
        uniques.setdefault(cle, c)
    return list(uniques.values())


def _verifier_outil(
    projet: Projet, config: Configuration, effet: EffetDeclare, nom: str, sites: list[Execution]
) -> list[Constat]:
    """LGA204, LGA203, LGA702 et LGA003 pour un outil : déclaré lui-même, ou porteur d'un `appel` déclaré."""
    constats: list[Constat] = []
    outil = projet.outils.get(nom)
    declare = effet.designation  # « l'outil `x` » ou « l'effet `service.send` »
    # l'outil porte un effet déclaré par `appel`
    par_l_appel = t(f", qui appelle `{effet.appel}`", f", which calls `{effet.appel}`") if effet.appel else ""
    if outil is None and nom not in projet.outils_cites:
        return [
            constat(
                "LGA702",
                t(
                    f"Le contrat déclare l'outil `{nom}`, mais aucun outil de ce nom n'est défini ni cité dans "
                    "le code.",
                    f"The contract declares the tool `{nom}`, but no tool by that name is defined or referenced "
                    "in the code.",
                ),
                Endroit(config.source, cle=nom),
                appel=nom,
            )
        ]
    ou = f"{outil.fichier}:{outil.ligne}" if outil else projet.outils_cites[nom]
    fichier, ligne = endroit_de_l_indice(ou)
    certains = [x for x in sites if x.site.possible(nom) is True]
    possibles = [x for x in sites if x.site.possible(nom) is None]
    agents = agents_qui_executent(projet, nom)
    if not certains and not possibles and not agents:
        return [
            constat(
                "LGA003",
                t(
                    f"Effet déclaré non vérifié : l'outil `{nom}` existe dans le code ({ou}) mais lgpact ne "
                    "l'a rattaché à aucun nœud : ni `ToolNode`, ni appel `….invoke(...)` d'un nœud ne "
                    "l'exécute de façon lisible. LGA201, LGA203 et LGA204 n'y sont pas vérifiées.",
                    f"Declared side effect not verified: the tool `{nom}` exists in the code ({ou}) but lgpact "
                    "did not tie it to any node: no `ToolNode` and no `….invoke(...)` call in a node runs it "
                    "in a readable way. LGA201, LGA203 and LGA204 are not checked on it.",
                ),
                Endroit(fichier, ligne, cle=nom),
                appel=nom,
                outil=nom,
            )
        ]
    if effet.approbation:
        for x in certains:
            verdict = approbation_de_l_execution(x)
            if verdict is True:
                continue
            endroit = Endroit(x.fichier, x.site.ligne, noeud=x.noeud, graphe=x.graphe.nom)
            if verdict is None:
                constats.append(
                    constat(
                        "LGA003",
                        t(
                            f"Outil non vérifié : le nœud « {x.noeud} » exécute l'outil `{nom}`{par_l_appel} "
                            "après un `interrupt()` qui ne le précède que sur certains chemins du nœud (il "
                            f"est dans une branche), alors que le contrat déclare {declare} soumis à "
                            "approbation : LGA204 n'a pas pu trancher.",
                            f"Tool not verified: node “{x.noeud}” runs the tool `{nom}`{par_l_appel} after an "
                            "`interrupt()` that precedes it on only some paths through the node (it sits in a "
                            f"branch), but the contract requires approval for {declare}: LGA204 could not "
                            "decide.",
                        ),
                        endroit,
                        appel=nom,
                        outil=nom,
                    )
                )
                continue
            interne = x.graphe.noeuds[x.noeud].interrompt
            chemin = "" if interne else " → ".join(chemin_sans_approbation(x.graphe, x.noeud))
            c = constat(
                "LGA204",
                t(
                    f"Le nœud « {x.noeud} » exécute l'outil `{nom}`{par_l_appel} sans validation humaine, "
                    f"alors que le contrat déclare {declare} soumis à approbation : "
                    + (
                        "le filtre par nom du nœud laisse cet outil atteindre un appel qu'aucun "
                        "`interrupt()` ne précède."
                        if interne
                        else f"aucune interruption ne précède cet appel (chemin sans interruption : {chemin})."
                    ),
                    f"Node “{x.noeud}” runs the tool `{nom}`{par_l_appel} without human approval, but the "
                    f"contract requires approval for {declare}: "
                    + (
                        "the node's name filter lets this tool reach a call that no `interrupt()` precedes."
                        if interne
                        else f"no interrupt precedes this call (path without an interrupt: {chemin})."
                    ),
                ),
                endroit,
                appel=nom,
                outil=nom,
                categorie="outil",
            )
            c.gravite = BLOQUANT  # le contrat exige l'approbation : un appel qui la saute ferme la porte
            constats.append(c)
        for x in possibles:
            if approbation_de_l_execution(x) is True:
                continue
            constats.append(
                constat(
                    "LGA003",
                    t(
                        f"Outil non vérifié : le contrat déclare {declare} soumis à approbation, mais le nœud "
                        f"« {x.noeud} » exécute sans validation humaine un outil que lgpact n'a pas pu "
                        f"identifier ({x.site.raison or raison_par_defaut()}) : `{nom}` y passe "
                        "peut-être. LGA204 n'a pas pu trancher.",
                        f"Tool not verified: the contract requires approval for {declare}, but node "
                        f"“{x.noeud}” runs, without human approval, a tool lgpact could not identify "
                        f"({x.site.raison or raison_par_defaut()}): `{nom}` may be among them. LGA204 could "
                        "not decide.",
                    ),
                    Endroit(x.fichier, x.site.ligne, noeud=x.noeud, graphe=x.graphe.nom),
                    appel=nom,
                    outil=nom,
                )
            )
    if effet.idempotent is False:
        vises = [e for e in effets_de_l_outil(projet, nom) if not effet.appel or e.declare == effet.appel]
        fonction = outil.fonction if outil else None
        if fonction is None or not vises:
            raison = (
                t("son corps n'est pas dans le projet", "its body is not in the project")
                if fonction is None
                else t(
                    "aucun effet de bord n'a été reconnu dans son corps",
                    "no side effect was recognized in its body",
                )
            )
            constats.append(
                constat(
                    "LGA003",
                    t(
                        f"Outil non vérifié : le contrat déclare l'outil `{nom}` non idempotent, mais {raison} "
                        "(déclarer l'appel réel par `appel = \"…\"` le rend lisible) : la clé d'idempotence "
                        "attendue par LGA203 n'a pas pu y être cherchée.",
                        f"Tool not verified: the contract declares the tool `{nom}` non-idempotent, but "
                        f'{raison} (declaring the real call with `appel = "…"` makes it readable): the '
                        "idempotency key LGA203 expects could not be looked for.",
                    ),
                    Endroit(fichier, ligne, cle=nom),
                    appel=nom,
                    outil=nom,
                )
            )
        elif not fonction.idempotence:
            distincts: dict[str, EffetDeBord] = {}
            for e in vises:
                if e.cle != "passee":
                    distincts.setdefault(sans_arguments(e.appel), e)
            executants = sorted({x.noeud for x in certains}) or agents or sorted({x.noeud for x in possibles})
            for e in distincts.values():
                par_qui = ", ".join(guillemets(n) for n in executants)
                constats.append(
                    constat(
                        "LGA203",
                        t(
                            f"L'outil `{nom}` a un effet de bord (`{e.appel}`"
                            + (f" via `{e.via}`" if e.via else "")
                            + f", {e.categorie}) "
                            + (
                                f"dont la clé d'idempotence est nulle (`{e.cle_texte}` vaut `None` ou une "
                                "chaîne vide)"
                                if e.cle == "nulle"
                                else "sans clé d'idempotence passée à l'appel"
                            )
                            + f", alors que le contrat déclare {declare} non idempotent (outil exécuté par "
                            f"{par_qui}).",
                            f"Tool `{nom}` has a side effect (`{e.appel}`"
                            + (f" via `{e.via}`" if e.via else "")
                            + f", {h.libelle_categorie(e.categorie)}) "
                            + (
                                f"whose idempotency key is null (`{e.cle_texte}` is `None` or an empty string)"
                                if e.cle == "nulle"
                                else "with no idempotency key passed to the call"
                            )
                            + f", but the contract declares {declare} non-idempotent (tool run by {par_qui}).",
                        ),
                        Endroit(e.fichier, e.ligne, cle=nom),
                        appel=e.appel,
                        outil=nom,
                        categorie=e.categorie,
                        cle=e.cle or "absente",
                    )
                )
    return constats


# --------------------------------------------------------------------------- non audité


ILLISIBLES_DETAILLES = 5  # au-delà, la cause est commune (version de Python) : un seul constat


def fichiers_illisibles(projet: Projet) -> list[Constat]:
    """Les fichiers Python non lus : bloquant pour ceux de l'agent, avertissement pour les autres."""
    # La syntaxe d'abord : c'est la cause que le constat commun doit citer.
    critiques = sorted((f for f in projet.illisibles if f.critique), key=lambda f: not f.syntaxe)
    autres = [f for f in projet.illisibles if not f.critique]
    groupes = [[f] for f in critiques] if len(critiques) <= ILLISIBLES_DETAILLES else [critiques]
    return [constat_illisibles(g) for g in [*groupes, autres] if g]


def constat_illisibles(fichiers: list[Illisible]) -> Constat:
    premier, n = fichiers[0], len(fichiers)
    noms = ", ".join(f.chemin for f in fichiers[:3]) + ("…" if n > 3 else "")
    if not premier.critique:
        message = t(
            f"{n} fichier(s) Python non lu(s), sans lien direct avec un graphe : {noms}. "
            f"Premier cas : {premier.raison}.",
            f"{n} Python file(s) not read, with no direct link to a graph: {noms}. "
            f"First case: {premier.raison}.",
        )
    elif n == 1:
        message = t(
            f"Fichier de l'agent non lu : {premier.raison}. Aucune règle ne s'y applique.",
            f"Agent file not read: {premier.raison}. No rule applies to it.",
        )
    else:
        message = t(
            f"{n} fichiers de l'agent non lus : {noms}. Aucune règle ne s'y applique. "
            f"Premier cas : {premier.raison}.",
            f"{n} agent files not read: {noms}. No rule applies to them. First case: {premier.raison}.",
        )
    c = constat(
        "LGA003",
        message,
        Endroit(premier.chemin),
        empreinte=",".join(sorted(f.empreinte for f in fichiers)),
        fichiers=[f.chemin for f in fichiers],
    )
    if premier.critique:
        c.gravite = BLOQUANT
    c.correction = (
        t(
            "Corriger le fichier ou, s'il utilise une syntaxe plus récente, lancer lgpact avec la version de "
            "Python du projet (`uvx --python X.Y`, entrée `python-version` de l'Action). Un fichier qui n'a "
            "pas à être audité s'exclut avec `exclure`.",
            "Fix the file or, if it uses newer syntax, run lgpact with the project's Python version "
            "(`uvx --python X.Y`, the Action's `python-version` input). Exclude a file that should not be "
            "audited with `exclure`.",
        )
        if premier.syntaxe
        else t(
            "Découper le fichier ou le rendre lisible, ou l'exclure avec `exclure` s'il n'a pas à être audité.",
            "Split the file or make it readable, or exclude it with `exclure` if it should not be audited.",
        )
    )
    return c


def regles_non_audite(projet: Projet) -> list[Constat]:
    """LGA003 : ce que lgpact n'a pas lu ne doit jamais passer pour un vert."""
    constats = [constat("LGA003", message, endroit) for endroit, message in projet.non_modelises]
    constats += fichiers_illisibles(projet)
    for g in projet.graphes:
        if g.noeuds and g.inconnu:
            constats.append(
                constat(
                    "LGA003",
                    t(
                        f"Graphe lu en partie : des nœuds ou des arêtes de « {g.nom} » n'ont pas pu être résolus.",
                        f"Graph read in part: some nodes or edges of “{g.nom}” could not be resolved.",
                    ),
                    Endroit(g.fichier, g.ligne, graphe=g.nom),
                    valeur="graphe partiel",
                )
            )
        if not g.noeuds:
            constats.append(
                constat(
                    "LGA003",
                    t(
                        f"Le graphe « {g.nom} » a été trouvé mais aucun de ses nœuds n'a pu être lu : "
                        "aucune règle ne s'y applique.",
                        f"Graph “{g.nom}” was found but none of its nodes could be read: no rule applies to it.",
                    ),
                    Endroit(g.fichier, g.ligne, graphe=g.nom),
                )
            )
        elif g.compile and not g.sous_graphe and g.checkpointer.genre == "inconnu":
            constats.append(
                constat(
                    "LGA003",
                    t(
                        f"Checkpointer non identifié : le graphe « {g.nom} » est compilé avec "
                        f"`{g.checkpointer.texte}`, que lgpact n'a pas su relier à une classe de checkpointer. "
                        "La rétention (LGA302) et les données persistées (LGA301) n'y sont pas vérifiées.",
                        f"Unidentified checkpointer: graph “{g.nom}” is compiled with `{g.checkpointer.texte}`, "
                        "which lgpact could not link to a checkpointer class. Retention (LGA302) and persisted "
                        "data (LGA301) are not checked on it.",
                    ),
                    Endroit(g.fichier, g.checkpointer.ligne or g.compile_ligne, graphe=g.nom),
                    checkpointer=g.checkpointer.texte,
                )
            )
    if not projet.graphes and not projet.agents and projet.imports_agents and not constats:
        fichiers = projet.imports_agents
        constats.append(
            constat(
                "LGA003",
                t(
                    f"{len(fichiers)} fichier(s) importent langgraph, langchain ou deepagents "
                    f"({', '.join(fichiers[:3])}{'…' if len(fichiers) > 3 else ''}) mais aucun graphe n'a été lu.",
                    f"{len(fichiers)} file(s) import langgraph, langchain or deepagents "
                    f"({', '.join(fichiers[:3])}{'…' if len(fichiers) > 3 else ''}) but no graph was read.",
                ),
                Endroit(fichiers[0]),
                fichiers=fichiers[:20],
            )
        )
    return constats


# =========================================================================== gravités et dérogations


def endroits_possibles(c: Constat) -> set[str]:
    e = c.endroit
    candidats = {x for x in (e.fichier, e.noeud, e.cle, e.graphe) if x}
    if e.fichier and e.ligne:
        candidats.add(f"{e.fichier}:{e.ligne}")
    if e.fichier and e.noeud:
        candidats.add(f"{e.fichier}:{e.noeud}")
    if e.fichier and e.cle:
        candidats.add(f"{e.fichier}:{e.cle}")
    if e.graphe and e.noeud:
        candidats.add(f"{e.graphe}:{e.noeud}")
    if e.graphe and e.cle:
        candidats.add(f"{e.graphe}:{e.cle}")
    if e.fichier and e.graphe and e.noeud:
        candidats.add(f"{e.fichier}:{e.graphe}:{e.noeud}")
    # La même fonction enregistrée sous deux noms de nœud : une dérogation posée sur l'un couvre le constat.
    for autre in c.details.get("alias", []):
        candidats.add(autre)
        if e.fichier:
            candidats.add(f"{e.fichier}:{autre}")
        if e.graphe:
            candidats.add(f"{e.graphe}:{autre}")
    if not candidats:
        candidats.add("projet")
    return candidats


def couvre(d: Derogation, c: Constat) -> bool:
    if d.regle != c.code:
        return False
    if d.endroit in {"", "*"}:
        return True
    candidats = endroits_possibles(c)
    return d.endroit in candidats or (
        bool(c.endroit.fichier) and fnmatch.fnmatch(c.endroit.fichier, d.endroit)
    )


def finaliser(constats: list[Constat], config: Configuration) -> list[Constat]:
    """Applique les gravités configurées et les dérogations ; ajoute LGA001/LGA002."""
    resultat: list[Constat] = []
    vus: set[tuple] = set()
    for c in constats:
        # Un même endroit vu par plusieurs graphes (état partagé) ne fait qu'un constat.
        cle = (c.code, c.endroit.fichier, c.endroit.ligne, c.endroit.noeud, c.endroit.cle, c.message)
        cle_courte = cle[:5] if c.code == "LGA301" else cle
        if cle_courte in vus:
            continue
        vus.add(cle_courte)
        gravite = config.gravites.get(c.code, c.gravite)
        if gravite == "desactivee":
            continue
        c.gravite = gravite
        resultat.append(c)
    for d in config.derogations:
        if d.regle not in PAR_CODE:
            resultat.append(
                constat(
                    "LGA001",
                    t(
                        f"Dérogation pour une règle inconnue « {d.regle} ».",
                        f"Waiver for an unknown rule “{d.regle}”.",
                    ),
                    Endroit(d.source),
                    regle=d.regle,
                )
            )
            continue
        if not d.justification:
            resultat.append(
                constat(
                    "LGA001",
                    t(
                        f"La dérogation {d.regle} @ {d.endroit or '*'} n'a pas de justification : "
                        "elle n'est pas appliquée.",
                        f"Waiver {d.regle} @ {d.endroit or '*'} has no justification: it is not applied.",
                    ),
                    Endroit(d.source),
                    regle=d.regle,
                )
            )
            continue
        for c in resultat:
            if c.derogation is None and couvre(d, c):
                c.derogation = d
                d.utilisee = True
        if not d.utilisee:
            resultat.append(
                constat(
                    "LGA002",
                    t(
                        f"La dérogation {d.regle} @ {d.endroit} ne couvre aucun constat.",
                        f"Waiver {d.regle} @ {d.endroit} covers no finding.",
                    ),
                    Endroit(d.source),
                    regle=d.regle,
                )
            )
    for c in resultat:
        if c.code in {"LGA001", "LGA002"}:
            c.gravite = config.gravites.get(c.code, c.gravite)
    ordre = {BLOQUANT: 0, AVERTISSEMENT: 1}
    resultat.sort(
        key=lambda c: (
            c.derogation is not None,
            ordre.get(c.gravite, 2),
            c.code,
            c.endroit.fichier,
            c.endroit.ligne,
        )
    )
    return resultat


def porte_fermee(constats: list[Constat]) -> bool:
    return any(c.bloque for c in constats)


__all__ = ["INCONNU", "Constat", "auditer", "finaliser", "porte_fermee"]
