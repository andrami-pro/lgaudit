"""Option --import : le graphe compilé complète la lecture statique (exécute le code, sur demande)."""

import sys

from lgaudit.config import Configuration
from lgaudit.importation import completer
from lgaudit.projet import lire_projet

# Un faux StateGraph suffit : il expose get_graph() comme le vrai, sans dépendre de langgraph.
AGENT = """
class _Arete:
    def __init__(self, source, target, conditional):
        self.source, self.target, self.conditional = source, target, conditional


class _Dessin:
    def __init__(self, noeuds, aretes):
        self.nodes, self.edges = noeuds, aretes


class StateGraph:
    def __init__(self, etat):
        self.noeuds, self.aretes = [], []

    def add_node(self, nom, fonction):
        self.noeuds.append(nom)

    def add_edge(self, a, b):
        self.aretes.append(_Arete(a, b, False))

    def add_conditional_edges(self, source, chemin):
        self.aretes += [_Arete(source, "b", True), _Arete(source, "__end__", True)]

    def compile(self):
        return self

    def get_graph(self):
        return _Dessin({n: None for n in ["__start__", *self.noeuds, "__end__"]}, self.aretes)


def route(etat):
    return etat["suivant"]


g = StateGraph(dict)
g.add_node("a", route)
g.add_node("b", route)
g.add_edge("__start__", "a")
g.add_conditional_edges("a", route)
g.add_edge("b", "__end__")
app = g.compile()
"""


def test_import_complete_les_destinations(tmp_path):
    (tmp_path / "agent.py").write_text(AGENT)
    projet = lire_projet(tmp_path, Configuration())
    (graphe,) = projet.graphes
    assert graphe.conditionnelles[0].inconnu
    limites = completer(projet, tmp_path, sys.executable)
    assert not graphe.conditionnelles[0].inconnu
    assert set(graphe.conditionnelles[0].destinations) == {"b", "__end__"}
    assert any("complété" in limite for limite in limites)


def test_import_en_echec_est_signale(tmp_path):
    (tmp_path / "agent.py").write_text(AGENT + "\nraise RuntimeError('pas de secrets ici')\n")
    projet = lire_projet(tmp_path, Configuration())
    limites = completer(projet, tmp_path, sys.executable)
    assert any("non importé" in limite for limite in limites)
