"""Famille hygiène du graphe : LGA401 à LGA405."""

from conftest import codes


def agent(corps: str, etat: str = "    x: str") -> str:
    return f"""
class Etat(TypedDict):
{etat}

def a(etat):
    return {{}}

def b(etat):
    return {{}}

def c(etat):
    return {{}}

g = StateGraph(Etat)
g.add_node("a", a)
g.add_node("b", b)
{corps}
app = g.compile(checkpointer=InMemorySaver())
"""


BOUCLE_SANS_GARDE = """
def suite(etat) -> Literal["a", "__end__"]:
    return "a" if etat["x"] else END

g.add_edge(START, "a")
g.add_edge("a", "b")
g.add_conditional_edges("b", suite)
"""

BOUCLE_GARDEE = """
def suite(etat) -> Literal["a", "__end__"]:
    return "a" if etat["tentatives"] < 3 else END

g.add_edge(START, "a")
g.add_edge("a", "b")
g.add_conditional_edges("b", suite)
"""


def test_lga401_lga405_boucle_sans_garde(projet):
    _, constats = projet({"agent.py": agent(BOUCLE_SANS_GARDE)})
    assert "LGA401" in codes(constats)
    assert "LGA405" in codes(constats)


def test_lga401_negatif_comparaison_dans_le_routage(projet):
    _, constats = projet({"agent.py": agent(BOUCLE_GARDEE, etat="    x: str\n    tentatives: int")})
    assert "LGA401" not in codes(constats)


def test_lga405_negatif_recursion_limit(projet):
    _, constats = projet(
        {
            "agent.py": agent(BOUCLE_SANS_GARDE),
            "main.py": "from agent import app\napp.invoke({}, config={'recursion_limit': 12})\n",
        }
    )
    assert "LGA405" not in codes(constats)
    assert "LGA401" in codes(constats)


def test_lga402_noeud_inaccessible(projet):
    _, constats = projet(
        {
            "agent.py": agent(
                'g.add_node("c", c)\ng.add_edge(START, "a")\ng.add_edge("a", END)\n'
                'g.add_edge("b", END)\ng.add_edge("c", END)'
            )
        }
    )
    inaccessibles = {c.endroit.noeud for c in constats if c.code == "LGA402"}
    assert inaccessibles == {"b", "c"}


def test_lga402_negatif_destinations_inconnues(projet):
    # Le routage est illisible : b est peut-être atteint, on ne dit rien.
    _, constats = projet(
        {
            "agent.py": agent(
                'def route(etat):\n    return etat["suivant"]\n'
                'g.add_edge(START, "a")\ng.add_conditional_edges("a", route)\ng.add_edge("b", END)'
            )
        }
    )
    assert "LGA402" not in codes(constats)
    assert "LGA404" in codes(constats)


def test_lga403_noeud_sans_chemin_vers_end(projet):
    _, constats = projet(
        {"agent.py": agent('g.add_edge(START, "a")\ng.add_edge("a", "b")\ng.add_edge("b", "a")')}
    )
    assert {c.endroit.noeud for c in constats if c.code == "LGA403"} == {"a", "b"}


def test_lga403_negatif_noeud_final_sans_arete(projet):
    # Un nœud sans arête sortante termine l'exécution.
    _, constats = projet({"agent.py": agent('g.add_edge(START, "a")\ng.add_edge("a", "b")')})
    assert "LGA403" not in codes(constats)


def test_lga404_sans_path_map(projet):
    _, constats = projet(
        {
            "agent.py": agent(
                'def route(etat):\n    return etat["suivant"]\n'
                'g.add_edge(START, "a")\ng.add_conditional_edges("a", route)\ng.add_edge("b", END)'
            )
        }
    )
    assert "LGA404" in codes(constats)


def test_lga404_negatif_path_map_liste_ou_dict(projet):
    _, constats = projet(
        {
            "agent.py": agent(
                'def route(etat):\n    return etat["suivant"]\n'
                'g.add_edge(START, "a")\ng.add_conditional_edges("a", route, ["b", END])\n'
                'g.add_conditional_edges("b", route, {"fin": END, "encore": "a"})'
            )
        }
    )
    assert "LGA404" not in codes(constats)
