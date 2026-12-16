"""Écrit un checkpointer LangGraph avec un fil par situation, et ce que LangGraph en dit.

    uv run --with "langgraph==1.3.3" --with langgraph-checkpoint-sqlite \
        python tests/fixtures/fils/generer.py

`fils.sqlite` est la base ; `fils.json` donne, par fil, les nœuds que `get_state().next` annonce.
Les deux sont archivés : les tests relisent de vraies données sans installer LangGraph.
"""

import json
import operator
import sqlite3
import sys
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

REPRISE = Command(resume="oui")


class Etat(TypedDict, total=False):
    demande: str
    journal: Annotated[list, operator.add]


def noter(etat):
    return {"journal": ["fait"]}


def demander(etat):
    return {"demande": str(interrupt({"question": "CONTENU-PRIVE"}))}


def echouer(etat):
    raise RuntimeError("panne")


def graphe(aretes, cp, envoi=None, **fonctions):
    options = fonctions.pop("options", {})
    g = StateGraph(Etat)
    for nom, fonction in fonctions.items():
        g.add_node(nom, fonction)
    for source, cible in aretes:
        g.add_edge(source, cible)
    if envoi:
        source, cible = envoi
        g.add_conditional_edges(
            source, lambda e: [Send(cible, {"demande": "CONTENU-PRIVE"}) for _ in range(2)], [cible]
        )
    return g.compile(checkpointer=cp, **options)


def simple(cp, noeud="valider", fonction=demander, **options):
    return graphe(
        [(START, "preparer"), ("preparer", noeud), (noeud, "envoyer"), ("envoyer", END)],
        cp,
        options=options,
        **{"preparer": noter, noeud: fonction, "envoyer": noter},
    )


def jonction(cp, **f):
    f = {"lire": noter, "chercher": noter, "reunir": demander} | f
    return graphe(
        [(START, "lire"), (START, "chercher"), (["lire", "chercher"], "reunir"), ("reunir", END)], cp, **f
    )


def envois(cp):
    return graphe([(START, "trier"), ("traiter", END)], cp, ("trier", "traiter"), trier=noter, traiter=demander)


def parent(cp):
    enfant = graphe([(START, "confirmer"), ("confirmer", END)], None, confirmer=demander)
    return graphe([(START, "commander"), ("commander", END)], cp, commander=enfant)


def remplir(cp) -> dict[str, list[str]]:
    """{fil: nœuds que LangGraph annonce}."""
    attendus = {}

    def jouer(fil, g, *suite, relire=None):
        fil = f"client-{fil}"
        config = {"configurable": {"thread_id": fil}}
        for i, (graphe_, entree) in enumerate([(g, {"demande": "CONTENU-PRIVE"}), *suite]):
            try:
                graphe_.invoke(entree, config)
            except RuntimeError as erreur:
                assert i == 0 and str(erreur) == "panne"
        attendus[fil] = sorted(set((relire or g).get_state(config).next))

    s = simple(cp)
    jouer("en-pause", s)
    jouer("termine", s, (s, REPRISE))
    jouer("rouvert", s, (s, REPRISE), (s, {"demande": "CONTENU-PRIVE"}))
    jouer("arret-avant", simple(cp, fonction=noter, interrupt_before=["envoyer"]))
    jouer("arret-apres", simple(cp, fonction=noter, interrupt_after=["preparer"]))
    jouer("en-panne", simple(cp, fonction=echouer))
    jouer("repris-apres-renommage", s, (simple(cp, noeud="approuver"), REPRISE), relire=s)
    jouer("jonction", jonction(cp))
    jouer("voisin-fini", jonction(cp, lire=demander))
    jouer("envois", envois(cp))
    jouer("sous-graphe", parent(cp))
    jouer("sous-graphe-termine", parent(cp), (parent(cp), REPRISE))
    return attendus


if __name__ == "__main__":
    from langgraph.checkpoint.sqlite import SqliteSaver

    dossier = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    base = dossier / "fils.sqlite"
    base.unlink(missing_ok=True)
    with SqliteSaver.from_conn_string(str(base)) as saver:
        attendus = remplir(saver)
    with sqlite3.connect(base) as connexion:
        connexion.execute("PRAGMA journal_mode=DELETE")  # un seul fichier à archiver
    (dossier / "fils.json").write_text(json.dumps(attendus, indent=2) + "\n")
