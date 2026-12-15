"""Les règles : du code déterministe qui lit le modèle du graphe et produit des constats (ADR 0001)."""

from __future__ import annotations

import fnmatch
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from lgpact import heuristiques as h
from lgpact.catalogue import AVERTISSEMENT, BLOQUANT, PAR_CODE
from lgpact.config import Configuration, Contrat, Derogation
from lgpact.modele import END, INCONNU, START, EffetDeBord, Endroit, Graphe, Projet


@dataclass
class Constat:
    code: str
    message: str
    endroit: Endroit
    gravite: str = ""
    correction: str = ""
    details: dict = field(default_factory=dict)
    derogation: Derogation | None = None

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
    constats: list[Constat] = []
    for g in projet.graphes:
        constats += regles_rejeu(g, config.contrat)
        constats += regles_donnees_graphe(g, projet, config)
        constats += regles_interruption_tracee(g, projet, config)
        constats += regles_hygiene(g, projet)
    constats += regles_donnees_projet(projet, config)
    constats += regles_presence(projet, config.contrat, config.source)
    constats += regles_contrat(projet, config)
    constats += regles_non_audite(projet)
    return constats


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


def regles_rejeu(g: Graphe, contrat: Contrat | None = None) -> list[Constat]:
    constats: list[Constat] = []
    for nom, noeud in g.noeuds.items():
        fn = noeud.fonction
        if fn is None:
            continue
        rejoues = [e for e in fn.effets if e.sensible]
        if rejoues:
            # Un constat par nœud : la correction (déplacer après interrupt()) est la même pour tous les appels.
            appels = list(
                dict.fromkeys(f"`{e.appel}`" + (f" (via `{e.via}`)" if e.via else "") for e in rejoues)
            )
            categories = ", ".join(sorted({e.categorie for e in rejoues}))
            lignes = sorted({e.ligne for e in rejoues})
            constats.append(
                constat(
                    "LGA201",
                    f"Le nœud « {nom} » appelle {', '.join(appels)} ({categories}) avant `interrupt()`"
                    + (
                        " ou dans la même boucle"
                        if any(e.ligne > min(fn.interruptions) for e in rejoues)
                        else ""
                    )
                    + " : à la reprise, le nœud repart du début et ces appels sont rejoués.",
                    Endroit(rejoues[0].fichier, lignes[0], noeud=nom, graphe=g.nom),
                    appels=[e.appel for e in rejoues],
                    lignes=lignes,
                    categorie=rejoues[0].categorie,
                )
            )
        # La clé ne compte que passée à l'appel de l'effet, et non nulle (un contrôle « déjà fait »,
        # un upsert ou un `ON CONFLICT` dans le nœud en tiennent lieu).
        sensibles = [e for e in fn.effets_tous if attend_cle(e, contrat) and e.cle != "passee"]
        if sensibles and not fn.idempotence:
            premier = sensibles[0]
            constats.append(
                constat(
                    "LGA203",
                    f"Le nœud « {nom} » a un effet de bord (`{premier.appel}`, {premier.categorie}) "
                    + (
                        f"dont la clé d'idempotence est nulle (`{premier.cle_texte}` vaut `None` ou une "
                        "chaîne vide)"
                        if premier.cle == "nulle"
                        else "sans clé d'idempotence passée à l'appel"
                    )
                    + (
                        f", alors que le contrat déclare `{premier.declare}` non idempotent."
                        if premier.declare and not premier.reconnu
                        else "."
                    ),
                    Endroit(premier.fichier, premier.ligne, noeud=nom, graphe=g.nom),
                    appel=premier.appel,
                    categorie=premier.categorie,
                    cle=premier.cle or "absente",
                )
            )
    # LGA202 : interruption sans checkpointer
    interruptions = g.interruptions | ({"*"} if "*" in g.interrupt_before + g.interrupt_after else set())
    if interruptions and g.compile and g.checkpointer.genre == "absent" and not g.sous_graphe:
        constats.append(
            constat(
                "LGA202",
                f"Le graphe « {g.nom} » interrompt ({', '.join(sorted(interruptions))}) mais `compile()` ne reçoit "
                "aucun checkpointer.",
                Endroit(g.fichier, g.compile_ligne or g.ligne, graphe=g.nom),
            )
        )
    # LGA204 : effet sensible sans approbation humaine en amont
    sans_validation = noeuds_sans_approbation(g)
    for nom, noeud in g.noeuds.items():
        fn = noeud.fonction
        if fn is None:
            continue
        sensibles = [e for e in fn.effets_tous if attend_approbation(e, contrat)]
        if not sensibles:
            continue
        if nom in sans_validation:
            # Un effet que le contrat soumet à approbation passe devant : c'est lui qui ferme la porte.
            exiges = [e for e in sensibles if approbation_exigee(e, contrat)]
            premier = (exiges or sensibles)[0]
            c = constat(
                "LGA204",
                f"Le nœud « {nom} » déclenche `{premier.appel}` ({premier.categorie}) sans nœud d'approbation "
                "humaine sur tous les chemins qui y mènent"
                + (
                    f", alors que le contrat déclare `{premier.declare}` soumis à approbation "
                    f"(chemin sans interruption : {' → '.join(chemin_sans_approbation(g, nom))})."
                    if exiges
                    else "."
                ),
                Endroit(premier.fichier, premier.ligne, noeud=nom, graphe=g.nom),
                appel=premier.appel,
                categorie=premier.categorie,
            )
            if exiges:
                c.gravite = BLOQUANT  # le contrat exige l'approbation : un chemin qui la saute ferme la porte
            constats.append(c)
    return constats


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
        if declaree is None:
            suite = "aucune politique de rétention ou de purge n'a été trouvée dans le projet."
        else:
            suite = (
                f"le contrat déclare une rétention de {declaree} jour(s), mais aucune purge observable "
                "n'a été trouvée : ni TTL configuré, ni appel de purge (`delete_thread`, `DELETE FROM "
                "checkpoints`…) exécuté ou planifié"
                + (
                    f" (une fonction de purge existe, {projet.purges_non_appelees[0]}, mais rien ne l'appelle)."
                    if projet.purges_non_appelees
                    else "."
                )
            )
        constats.append(
            constat(
                "LGA302",
                f"Le graphe « {g.nom} » utilise un checkpointer persistant ({g.checkpointer.texte}) et {suite}",
                Endroit(g.fichier, g.checkpointer.ligne or g.compile_ligne, graphe=g.nom),
            )
        )
    declarees = config.contrat.donnees.cles_personnelles if config.contrat else None
    if g.etat is not None:
        for cle in g.etat.cles.values():
            # Avec un contrat, les clés déclarées, et elles seules, sont des données personnelles.
            if declarees is not None:
                personnelle = cle.nom in declarees
                motif = "est déclarée donnée personnelle par le contrat"
            else:
                personnelle = h.est_donnee_personnelle(cle.nom, config.cles_sensibles)
                motif = "ressemble à une donnée personnelle"
            if personnelle:
                constats.append(
                    constat(
                        "LGA301",
                        f"La clé d'état « {cle.nom} » ({g.etat.nom}) {motif} et elle est "
                        "copiée dans chaque point de reprise, sans purge détectée.",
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
                f"La rétention des points de reprise ({projet.retention_jours:g} jour(s), "
                f"{projet.retention_source}) est plus courte que la durée d'un fil déclarée au contrat "
                f"({duree} jours) : un fil en pause serait purgé avant sa reprise.",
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
                f"Le contrat déclare une rétention de {declaree} jour(s), plus courte que la durée d'un fil "
                f"({duree} jours) : un fil en pause serait purgé avant sa reprise.",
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
                f"LangGraph Platform conserve les points de reprise de {len(deployes)} graphe(s) déployé(s) "
                "dans Postgres, et langgraph.json ne configure pas `checkpointer.ttl` (aucune autre purge trouvée).",
                Endroit("langgraph.json"),
                graphes=deployes,
            )
        )
    if projet.traces and not projet.masquage:
        fichier, ligne = endroit_de_l_indice(projet.traces[0])
        promis = bool(config.contrat and config.contrat.donnees.traces_masquees)
        c = constat(
            "LGA303",
            f"Des traces sont activées ou prévues ({', '.join(t.split(' ')[-1].strip('()') for t in projet.traces[:3])}) "
            "sans masquage des entrées et sorties"
            + (", alors que le contrat déclare des traces masquées." if promis else "."),
            Endroit(fichier, ligne),
            indices=projet.traces[:10],
        )
        if promis:
            c.gravite = BLOQUANT  # le contrat promet le masquage : son absence ferme la porte
        constats.append(c)
    for endroit in projet.journaux_bruts:
        constats.append(
            constat(
                "LGA304",
                f"Un journal ou une trace écrit « {endroit.cle} » tel quel, sans empreinte"
                + (
                    " : le contrat déclare cette clé donnée personnelle."
                    if config.contrat and config.contrat.donnees.cles_personnelles is not None
                    else "."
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
    if not projet.traces or projet.masquage_erreurs:
        return []
    contrat = config.contrat
    declarees = contrat.donnees.cles_personnelles if contrat else None
    promis = bool(contrat and contrat.donnees.traces_masquees)

    def personnelle(nom: str) -> bool:
        if declarees is not None:
            return nom in declarees
        return h.est_donnee_personnelle(nom, config.cles_sensibles)

    constats: list[Constat] = []
    for nom, noeud in g.noeuds.items():
        fn = noeud.fonction
        for charge in fn.charges if fn else []:
            cles = [n for n in charge.noms if personnelle(n)]
            if charge.etat_entier and g.etat is not None:
                cles += [c for c in g.etat.cles if personnelle(c) and c not in cles]
            if not cles:
                continue
            c = constat(
                "LGA305",
                f"Le nœud « {nom} » passe {', '.join(f'« {k} »' for k in cles)} à `interrupt()`"
                + (" (l'état entier)" if charge.etat_entier else "")
                + " : la valeur part dans le champ d'erreur des traces "
                f"({projet.traces[0].split(' ')[-1].strip('()')}), que le masquage des entrées et des "
                "sorties ne couvre pas"
                + (
                    ", alors que le contrat déclare des traces masquées."
                    if promis
                    else " ; le contrat déclare ces clés données personnelles."
                    if declarees is not None
                    else "."
                ),
                Endroit(fn.fichier, charge.ligne, noeud=nom, graphe=g.nom),
                cles=cles,
                indices=projet.traces[:10],
            )
            if promis:
                c.gravite = BLOQUANT  # le contrat promet des traces masquées : cette fuite ferme la porte
            constats.append(c)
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
                    f"Boucle {' ↔ '.join(sorted(boucle))} sans compteur dans l'état ni comparaison chiffrée dans "
                    "le routage.",
                    Endroit(noeud.fichier, noeud.ligne, noeud=premier, graphe=g.nom),
                    noeuds=sorted(boucle),
                )
            )
    if boucles and not projet.recursion_limit:
        constats.append(
            constat(
                "LGA405",
                f"Le graphe « {g.nom} » contient une boucle et aucune `recursion_limit` n'est configurée dans le projet.",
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
                        f"Le nœud « {nom} » n'est accessible depuis START par aucun chemin.",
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
                        f"Depuis le nœud « {nom} », aucun chemin ne mène à END.",
                        Endroit(noeud.fichier, noeud.ligne, noeud=nom, graphe=g.nom),
                    )
                )
    for c in g.conditionnelles:
        if not c.path_map:
            constats.append(
                constat(
                    "LGA404",
                    f"L'arête conditionnelle depuis « {c.source} » (`{c.fonction}`) n'a ni `path_map` ni annotation "
                    "`Literal` : ses destinations sont invisibles.",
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
        raisons = ["approbation exigée"] if effet.approbation else []
        raisons += ["clé d'idempotence attendue"] if effet.idempotent is False else []
        if raisons:
            attendus.append((effet.appel, " et ".join(raisons)))
    return attendus


def regles_couverture(projet: Projet, contrat: Contrat, source: str) -> list[Constat]:
    """LGA605 : chaque effet à risque du contrat est nommé par au moins une tâche d'évaluation."""
    couverts = {
        declare.appel
        for nommes in projet.taches.values()
        for nomme in nommes
        if (declare := contrat.effet(nomme)) is not None
    }
    suite = contrat.evaluation.suite.removeprefix("./").rstrip("/")
    racine = Path(projet.racine)
    if suite and not (racine / suite).is_dir():
        ou = f"la suite déclarée au contrat (`{suite}`) est introuvable"
    elif suite:
        ou = f"aucun `Task.md` de `{suite}/tasks/` ne le nomme"
    else:
        ou = "aucun `Task.md` sous `evals/*/tasks/` ne le nomme"
    return [
        constat(
            "LGA605",
            f"L'effet `{appel}` ({raison} au contrat) n'a pas d'évaluation : {ou} "
            f"(ligne attendue : `Effet du contrat : {appel}`).",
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
            constat("LGA601", f"Le jeu d'évaluation déclaré au contrat (`{jeu}`) est introuvable.", Endroit())
        )
    elif jeu and contrat.evaluation.en_ci and not projet.evals_en_ci:
        constats.append(
            constat(
                "LGA602",
                f"Le contrat déclare que `{jeu}` passe en CI, mais "
                + (
                    f"aucun fichier de CI ({', '.join(projet.fichiers_ci[:3])}) ne lance d'évaluation."
                    if projet.fichiers_ci
                    else "le projet n'a aucune CI."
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
                "Aucun jeu d'évaluation trouvé (dossier evals/, fichiers *eval*, "
                "LangSmith evaluate, openevals…).",
                Endroit(),
            )
        )
    elif projet.fichiers_ci and not projet.evals_en_ci:
        constats.append(
            constat(
                "LGA602",
                f"Évaluations trouvées ({', '.join(projet.evals[:3])}) mais aucun "
                f"fichier de CI ({', '.join(projet.fichiers_ci[:3])}) ne les lance.",
                Endroit(projet.fichiers_ci[0]),
            )
        )
    elif not projet.fichiers_ci:
        constats.append(
            constat(
                "LGA602",
                f"Évaluations trouvées ({', '.join(projet.evals[:3])}) mais le projet n'a aucune CI.",
                Endroit(),
            )
        )
    if not projet.traces:
        constats.append(
            constat("LGA603", "Aucune configuration LangSmith, Langfuse ou OpenTelemetry trouvée.", Endroit())
        )
    for endroit, classe in projet.modeles_en_dur:
        constats.append(
            constat(
                "LGA604",
                f"`{classe}(...)` instancié directement : le fournisseur est codé en dur.",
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
                if e.declare or not e.reconnu or e.appel in vus:
                    continue
                vus.add(e.appel)  # un constat par appel : il se règle par une seule ligne au contrat
                constats.append(
                    constat(
                        "LGA701",
                        f"Le nœud « {nom} » appelle `{e.appel}`"
                        + (f" (via `{e.via}`)" if e.via else "")
                        + f" ({e.categorie}), un effet de bord que le contrat ne déclare pas.",
                        Endroit(e.fichier, e.ligne, noeud=nom, graphe=g.nom),
                        appel=e.appel,
                        categorie=e.categorie,
                    )
                )
    for effet in contrat.effets:
        if effet.appel not in projet.appels_declares:
            constats.append(
                constat(
                    "LGA702",
                    f"Le contrat déclare l'effet `{effet.appel}`, mais aucun appel de ce nom n'existe dans le code.",
                    Endroit(config.source, cle=effet.appel),
                    appel=effet.appel,
                )
            )
    return constats


# --------------------------------------------------------------------------- non audité


def regles_non_audite(projet: Projet) -> list[Constat]:
    """LGA003 : ce que lgpact n'a pas lu ne doit jamais passer pour un vert."""
    constats = [constat("LGA003", message, endroit) for endroit, message in projet.non_modelises]
    for g in projet.graphes:
        if not g.noeuds:
            constats.append(
                constat(
                    "LGA003",
                    f"Le graphe « {g.nom} » a été trouvé mais aucun de ses nœuds n'a pu être lu : "
                    "aucune règle ne s'y applique.",
                    Endroit(g.fichier, g.ligne, graphe=g.nom),
                )
            )
        elif g.compile and not g.sous_graphe and g.checkpointer.genre == "inconnu":
            constats.append(
                constat(
                    "LGA003",
                    f"Checkpointer non identifié : le graphe « {g.nom} » est compilé avec "
                    f"`{g.checkpointer.texte}`, que lgpact n'a pas su relier à une classe de checkpointer. "
                    "La rétention (LGA302) et les données persistées (LGA301) n'y sont pas vérifiées.",
                    Endroit(g.fichier, g.checkpointer.ligne or g.compile_ligne, graphe=g.nom),
                    checkpointer=g.checkpointer.texte,
                )
            )
    if not projet.graphes and projet.imports_agents and not constats:
        fichiers = projet.imports_agents
        constats.append(
            constat(
                "LGA003",
                f"{len(fichiers)} fichier(s) importent langgraph, langchain ou deepagents "
                f"({', '.join(fichiers[:3])}{'…' if len(fichiers) > 3 else ''}) mais aucun graphe n'a été lu.",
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
                    f"Dérogation pour une règle inconnue « {d.regle} ».",
                    Endroit(d.source),
                    regle=d.regle,
                )
            )
            continue
        if not d.justification:
            resultat.append(
                constat(
                    "LGA001",
                    f"La dérogation {d.regle} @ {d.endroit or '*'} n'a pas de justification : "
                    "elle n'est pas appliquée.",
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
                    f"La dérogation {d.regle} @ {d.endroit} ne couvre aucun constat.",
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
