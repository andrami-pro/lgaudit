"""Les règles : du code déterministe qui lit le modèle du graphe et produit des constats (ADR 0001)."""

from __future__ import annotations

import fnmatch
from collections import deque
from dataclasses import dataclass, field

from lgaudit import heuristiques as h
from lgaudit.catalogue import AVERTISSEMENT, BLOQUANT, PAR_CODE
from lgaudit.config import Configuration, Derogation
from lgaudit.modele import END, INCONNU, START, Endroit, Graphe, Projet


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
        constats += regles_rejeu(g)
        constats += regles_donnees_graphe(g, projet, config)
        constats += regles_hygiene(g, projet)
    constats += regles_donnees_projet(projet)
    constats += regles_presence(projet)
    return constats


# --------------------------------------------------------------------------- rejeu


def regles_rejeu(g: Graphe) -> list[Constat]:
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
        # Une lecture rejouée coûte mais ne corrompt rien : LGA203 vise ce qui écrit, envoie ou paie.
        sensibles = [e for e in fn.effets_tous if e.sensible and e.categorie != "requete"]
        if sensibles and not fn.idempotence:
            premier = sensibles[0]
            constats.append(
                constat(
                    "LGA203",
                    f"Le nœud « {nom} » a un effet de bord (`{premier.appel}`, {premier.categorie}) sans clé "
                    "d'idempotence visible.",
                    Endroit(premier.fichier, premier.ligne, noeud=nom, graphe=g.nom),
                    appel=premier.appel,
                    categorie=premier.categorie,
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
    approbations = set(g.interruptions)
    if "*" in g.interrupt_before:
        approbations = set(g.noeuds)
    sorties = g.cibles(connues_seulement=True)
    for nom, noeud in g.noeuds.items():
        fn = noeud.fonction
        if fn is None:
            continue
        sensibles = [e for e in fn.effets_tous if e.sensible]
        if not sensibles:
            continue
        if nom in approbations:
            continue  # le nœud porte lui-même la validation humaine (sa mise en ordre relève de LGA201)
        if accessible_sans(sorties, START, nom, approbations - {nom}):
            premier = sensibles[0]
            constats.append(
                constat(
                    "LGA204",
                    f"Le nœud « {nom} » déclenche `{premier.appel}` ({premier.categorie}) sans nœud d'approbation "
                    "humaine sur tous les chemins qui y mènent.",
                    Endroit(premier.fichier, premier.ligne, noeud=nom, graphe=g.nom),
                    appel=premier.appel,
                    categorie=premier.categorie,
                )
            )
    return constats


def accessible_sans(sorties: dict[str, set[str]], depart: str, cible: str, interdits: set[str]) -> bool:
    vus = {depart}
    file = deque([depart])
    while file:
        courant = file.popleft()
        for suivant in sorties.get(courant, ()):
            if suivant == cible:
                return True
            if suivant in vus or suivant in interdits:
                continue
            vus.add(suivant)
            file.append(suivant)
    return False


# --------------------------------------------------------------------------- données personnelles


def regles_donnees_graphe(g: Graphe, projet: Projet, config: Configuration) -> list[Constat]:
    constats: list[Constat] = []
    if g.sous_graphe or not g.compile:
        return constats
    genre = g.checkpointer.genre
    if genre not in {"persistant", "plateforme"} or projet.purge:
        return constats
    if genre == "persistant":  # le cas plateforme est signalé une fois, sur langgraph.json
        constats.append(
            constat(
                "LGA302",
                f"Le graphe « {g.nom} » utilise un checkpointer persistant ({g.checkpointer.texte}) et aucune "
                "politique de rétention ou de purge n'a été trouvée dans le projet.",
                Endroit(g.fichier, g.checkpointer.ligne or g.compile_ligne, graphe=g.nom),
            )
        )
    if g.etat is not None:
        for cle in g.etat.cles.values():
            if h.est_donnee_personnelle(cle.nom, config.cles_sensibles):
                constats.append(
                    constat(
                        "LGA301",
                        f"La clé d'état « {cle.nom} » ({g.etat.nom}) ressemble à une donnée personnelle et elle est "
                        "copiée dans chaque point de reprise, sans purge détectée.",
                        Endroit(g.etat.fichier, cle.ligne, cle=cle.nom, graphe=g.nom),
                    )
                )
    return constats


def regles_donnees_projet(projet: Projet) -> list[Constat]:
    constats: list[Constat] = []
    deployes = sorted(
        g.nom for g in projet.graphes if g.checkpointer.genre == "plateforme" and not g.sous_graphe
    )
    if deployes and not projet.purge:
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
        fichier, _, reste = projet.traces[0].partition(":")
        ligne = int(reste.split(" ")[0]) if reste.split(" ")[0].isdigit() else 0
        constats.append(
            constat(
                "LGA303",
                f"Des traces sont activées ou prévues ({', '.join(t.split(' ')[-1].strip('()') for t in projet.traces[:3])}) "
                "sans masquage des entrées et sorties.",
                Endroit(fichier, ligne),
                indices=projet.traces[:10],
            )
        )
    for endroit in projet.journaux_bruts:
        constats.append(
            constat(
                "LGA304",
                f"Un journal ou une trace écrit « {endroit.cle} » tel quel, sans empreinte.",
                Endroit(endroit.fichier, endroit.ligne),
                valeur=endroit.cle,
            )
        )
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


def regles_presence(projet: Projet) -> list[Constat]:
    constats: list[Constat] = []
    if not projet.graphes:
        return constats
    if not projet.evals:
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
