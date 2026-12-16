"""Les règles sur les agents préfabriqués (`lgpact.agents`) : LGA202, LGA204, LGA205, LGA701 et LGA003."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from lgpact import heuristiques as h
from lgpact.catalogue import BLOQUANT
from lgpact.config import Configuration, Contrat
from lgpact.langue import t
from lgpact.modele import AgentPrefabrique, EffetDeBord, Endroit, Outil, Projet, SousAgent
from lgpact.regles import Constat, approbation_exigee, attend_approbation, constat

RESSEMBLANCE = 0.8


def regles_agents(projet: Projet, config: Configuration) -> list[Constat]:
    constats: list[Constat] = []
    noms_connus = set(projet.outils)
    for agent in projet.agents:
        for porteur in [agent, *agent.sous_agents]:
            noms_connus |= set(porteur.outils) | porteur.outils_internes
    for agent in projet.agents:
        constats += _sans_checkpointer(agent, projet)
        for porteur in [agent, *agent.sous_agents]:
            fantomes = _approbations_fantomes(agent, porteur, noms_connus)
            constats += [c for c, _ in fantomes]
            vises = {outil for _, outil in fantomes if outil}
            constats += _sans_approbation(agent, porteur, config.contrat, vises)
        if config.contrat:
            constats += _non_declares(agent, config.contrat)
    return constats + agents_lus_en_partie(projet)


def validations_de_l_outil(projet: Projet, nom: str) -> list[tuple[str, bool | None]]:
    """Les agents qui ont cet outil, et s'ils en demandent la validation (None : indécidable)."""
    verdicts: list[tuple[str, bool | None]] = []
    for agent in projet.agents:
        for porteur in [agent, *agent.sous_agents]:
            if nom not in porteur.outils:
                continue
            if porteur.approbations.get(nom) or agent.pauses_statiques:
                verdicts.append((porteur.nom, True))
            else:
                verdicts.append((porteur.nom, False if porteur.approbations_lues else None))
    return verdicts


def agents_lus_en_partie(projet: Projet) -> list[Constat]:
    return [c for a in projet.agents if not a.dans_add_node for c in _lu_en_partie(a)]


def _designer(agent: AgentPrefabrique, porteur: SousAgent) -> str:
    if porteur is agent:
        return t(f"L'agent `{agent.nom}`", f"Agent `{agent.nom}`")
    return t(
        f"Le sous-agent `{porteur.nom}` de `{agent.nom}`",
        f"Subagent `{porteur.nom}` of `{agent.nom}`",
    )


def _personne_ne_garde(projet: Projet) -> bool:
    """Aucun graphe ni agent du projet n'a de checkpointer, et tous ont été lus."""
    fonctionnelle = any("API fonctionnelle" in m or "Functional API" in m for _, m in projet.non_modelises)
    compiles = [g for g in projet.graphes if g.compile]
    return not fonctionnelle and all(x.checkpointer.genre == "absent" for x in [*compiles, *projet.agents])


def _sans_checkpointer(agent: AgentPrefabrique, projet: Projet) -> list[Constat]:
    """LGA202 : l'agent se met en pause, et rien ne garde son état."""
    if not agent.pauses or agent.checkpointer.genre != "absent" or agent.usage == "indecis":
        return []
    if agent.usage == "delegue" and not _personne_ne_garde(projet):
        return []
    suite_fr, suite_en = "", ""
    if agent.usage == "delegue":
        suite_fr = " Un autre agent l'exécute, mais aucun checkpointer n'est passé dans tout le projet."
        suite_en = " Another agent runs it, but no checkpointer is passed anywhere in the project."
    motifs = ", ".join(agent.pauses)
    return [
        constat(
            "LGA202",
            t(
                f"L'agent `{agent.nom}` se met en pause ({motifs}) mais `{agent.fabrique}()` ne reçoit aucun "
                f"checkpointer : la réponse de l'humain ne pourra pas le relancer.{suite_fr}",
                f"Agent `{agent.nom}` pauses ({motifs}) but `{agent.fabrique}()` gets no checkpointer: the "
                f"human's answer will not be able to resume it.{suite_en}",
            ),
            Endroit(agent.fichier, agent.ligne, cle=agent.nom),
            agent=agent.nom,
        )
    ]


def _normalise(nom: str) -> str:
    return re.sub(r"[\W_]", "", nom).lower()


def _ressemble(ecrit: str, outil: Outil) -> bool:
    """`sendEmail` pour `send_email`, ou le nom Python d'un outil qui s'appelle autrement."""
    if ecrit == outil.variable:
        return True
    a, b = _normalise(ecrit), _normalise(outil.nom)
    return a == b or SequenceMatcher(None, a, b).ratio() >= RESSEMBLANCE


def _approbations_fantomes(
    agent: AgentPrefabrique, porteur: SousAgent, noms_connus: set[str]
) -> list[tuple[Constat, str]]:
    """LGA205 : `interrupt_on` nomme un outil que l'agent n'a pas. Rend (constat, outil visé ou "")."""
    if not porteur.outils_complets or (porteur is agent and not agent.sous_agents_lus):
        return []
    siens = set(porteur.outils) | porteur.outils_internes
    if porteur is agent:
        # `interrupt_on` d'un deep agent vaut aussi pour ses sous-agents.
        for sous in agent.sous_agents:
            if not sous.outils_complets:
                return []
            siens |= set(sous.outils)
    trouves: list[tuple[Constat, str]] = []
    for ecrit, demande in porteur.approbations.items():
        if not demande or ecrit in siens:
            continue
        if porteur is not agent and agent.approbations.get(ecrit) == demande:
            continue  # hérité du parent : dit une fois, sur lui
        decouverts = [o for n, o in porteur.outils.items() if not porteur.approbations.get(n)]
        vise = next((o for o in decouverts if _ressemble(ecrit, o)), None)
        if vise is None and ecrit in noms_connus:
            continue  # l'outil d'un autre agent : un dictionnaire commun à plusieurs agents
        qui = _designer(agent, porteur)
        if vise is not None:
            message = t(
                f"{qui} demande une validation humaine pour `{ecrit}`, mais son outil s'appelle "
                f"`{vise.nom}` : la pause n'a jamais lieu et `{vise.nom}` s'exécute sans validation.",
                f"{qui} asks for human approval on `{ecrit}`, but its tool is named `{vise.nom}`: the pause "
                f"never happens and `{vise.nom}` runs without approval.",
            )
        else:
            message = t(
                f"{qui} demande une validation humaine pour `{ecrit}`, un outil qu'il n'a pas : cette "
                "validation ne se déclenche jamais.",
                f"{qui} asks for human approval on `{ecrit}`, a tool it does not have: this approval never "
                "fires.",
            )
        c = constat(
            "LGA205",
            message,
            Endroit(porteur.fichier, porteur.ligne, cle=ecrit),
            agent=porteur.nom,
            outil=vise.nom if vise else "",
        )
        if vise is not None:
            c.gravite = BLOQUANT  # la validation que l'équipe a écrite est sautée sans erreur ni message
        trouves.append((c, vise.nom if vise else ""))
    return trouves


def _effets(outil: Outil) -> list[EffetDeBord]:
    return outil.fonction.effets_tous if outil.fonction else []


def _sans_approbation(
    agent: AgentPrefabrique, porteur: SousAgent, contrat: Contrat | None, deja_dits: set[str]
) -> list[Constat]:
    """LGA204 : un outil à effet sensible que l'agent exécute sans validation humaine."""
    if not porteur.approbations_lues or agent.pauses_statiques:
        return []
    constats: list[Constat] = []
    for nom, outil in porteur.outils.items():
        if porteur.approbations.get(nom) or nom in deja_dits:
            continue
        if outil.fonction and outil.fonction.interruptions:
            continue  # l'outil demande lui-même la validation (sa mise en ordre relève de LGA201)
        declare = contrat.outil(nom) if contrat else None
        if declare and declare.approbation is False:
            continue
        sensibles = [e for e in _effets(outil) if attend_approbation(e, contrat)]
        exiges = [e for e in sensibles if approbation_exigee(e, contrat)]
        par_l_outil = bool(declare and declare.approbation)
        if not sensibles and not par_l_outil:
            continue
        premier = (exiges or sensibles or [None])[0]
        exige = bool(exiges) or par_l_outil
        au_contrat = nom if par_l_outil else premier.declare if premier else ""
        quoi_fr = f" (`{premier.appel}`, {premier.categorie})" if premier else ""
        quoi_en = f" (`{premier.appel}`, {h.libelle_categorie(premier.categorie)})" if premier else ""
        qui = _designer(agent, porteur)
        delegue = agent.usage != "seul"
        c = constat(
            "LGA204",
            t(
                f"{qui} exécute l'outil `{nom}`{quoi_fr} sans validation humaine : `interrupt_on` ne le "
                "couvre pas"
                + (f", alors que le contrat déclare `{au_contrat}` soumis à approbation" if exige else "")
                + (
                    ". Un autre agent l'exécute peut-être : vérifier si lui demande cette validation."
                    if delegue
                    else "."
                ),
                f"{qui} runs the tool `{nom}`{quoi_en} without human approval: `interrupt_on` does not "
                "cover it"
                + (f", but the contract requires approval for `{au_contrat}`" if exige else "")
                + (
                    ". Another agent may run it: check whether that one asks for this approval."
                    if delegue
                    else "."
                ),
            ),
            Endroit(
                premier.fichier if premier else outil.fichier,
                premier.ligne if premier else outil.ligne,
                cle=nom,
            ),
            agent=porteur.nom,
            outil=nom,
            appel=premier.appel if premier else nom,
            categorie=premier.categorie if premier else "outil",
        )
        if exige and not delegue:
            c.gravite = BLOQUANT
        constats.append(c)
    return constats


def _non_declares(agent: AgentPrefabrique, contrat: Contrat) -> list[Constat]:
    """LGA701 : un effet du corps d'un outil que le contrat ne déclare ni par `outil` ni par `appel`."""
    constats: list[Constat] = []
    for porteur in [agent, *agent.sous_agents]:
        for nom, outil in porteur.outils.items():
            if contrat.outil(nom) is not None:
                continue
            for e in {e.appel: e for e in _effets(outil) if e.reconnu and not e.declare}.values():
                constats.append(
                    constat(
                        "LGA701",
                        t(
                            f"L'outil `{nom}` appelle `{e.appel}` ({e.categorie}), un effet de bord que le "
                            "contrat ne déclare pas.",
                            f"Tool `{nom}` calls `{e.appel}` ({h.libelle_categorie(e.categorie)}), a side "
                            "effect the contract does not declare.",
                        ),
                        Endroit(e.fichier, e.ligne, cle=nom),
                        appel=e.appel,
                        categorie=e.categorie,
                        outil=nom,
                    )
                )
    return constats


def _lu_en_partie(agent: AgentPrefabrique) -> list[Constat]:
    """LGA003 : ce que lgpact n'a pas pu vérifier sur cet agent."""
    raisons = list(dict.fromkeys(agent.non_lu))
    genre = agent.checkpointer.genre
    if genre == "inconnu" and agent.usage != "delegue":  # délégué : il hérite de celui de l'appelant
        raisons.append(
            t(
                f"son checkpointer (`{agent.checkpointer.texte}`) n'a pas pu être identifié",
                f"its checkpointer (`{agent.checkpointer.texte}`) could not be identified",
            )
        )
    elif genre in {"persistant", "plateforme"}:
        raisons.append(
            t(
                "les données que son checkpointer garde (LGA301) et leur rétention (LGA302) ne sont pas "
                "vérifiées",
                "the data its checkpointer keeps (LGA301) and its retention (LGA302) are not checked",
            )
        )
    elif genre == "absent" and agent.pauses and agent.usage == "indecis":
        raisons.append(
            t(
                "il se met en pause sans checkpointer, et lgpact n'a pas pu dire si un autre agent l'exécute "
                "et lui en fournit un (LGA202)",
                "it pauses without a checkpointer, and lgpact could not tell whether another agent runs it "
                "and provides one (LGA202)",
            )
        )
    if not raisons:
        return []
    return [
        constat(
            "LGA003",
            t(
                f"Agent lu en partie : `{agent.nom}` (`{agent.fabrique}`) : {' ; '.join(raisons)}.",
                f"Agent read in part: `{agent.nom}` (`{agent.fabrique}`): {'; '.join(raisons)}.",
            ),
            Endroit(agent.fichier, agent.ligne, cle=agent.nom),
            agent=agent.nom,
        )
    ]
