"""Le modèle du graphe extrait du code, sans l'exécuter."""

from lgpact.modele import END, START


def test_noeuds_aretes_et_conditionnelles(projet):
    p, _ = projet(
        {
            "agent.py": """
        class Etat(TypedDict, total=False):
            question: str
            tentatives: int
            journal: Annotated[list[str], operator.add]

        def router(etat: Etat) -> dict:
            return {}

        def repondre(etat: Etat) -> dict:
            return {}

        def choisir(etat: Etat) -> Literal["repondre", "__end__"]:
            return "repondre"

        graphe = StateGraph(Etat)
        graphe.add_node("router", router)
        graphe.add_node(repondre)
        graphe.add_edge(START, "router")
        graphe.add_conditional_edges("router", choisir)
        graphe.add_edge("repondre", END)
        app = graphe.compile(checkpointer=InMemorySaver())
    """
        }
    )
    (g,) = p.graphes
    assert set(g.noeuds) == {"router", "repondre"}
    assert (START, "router") in {(a.source, a.cible) for a in g.aretes}
    (c,) = g.conditionnelles
    assert c.path_map and set(c.destinations) == {"repondre", END}
    assert g.checkpointer.genre == "memoire"
    assert g.etat.cles["journal"].reducteur == "operator.add"
    assert g.etat.cles["question"].obligatoire is False


def test_boucle_sur_constantes_et_fonctions_imbriquees(projet):
    p, _ = projet(
        {
            "agent.py": """
        class Etat(TypedDict):
            x: str

        def construire(checkpointer=None):
            def a(etat):
                return {}
            def b(etat):
                return {}
            def fin(etat):
                return {}
            g = StateGraph(Etat)
            g.add_node("a", a)
            g.add_node("b", b)
            g.add_node("fin", fin)
            g.add_edge(START, "a")
            g.add_edge(START, "b")
            for n in ("a", "b"):
                g.add_edge(n, "fin")
            g.add_edge("fin", END)
            return g.compile(checkpointer=checkpointer)
    """
        }
    )
    (g,) = p.graphes
    assert {("a", "fin"), ("b", "fin")} <= {(a.source, a.cible) for a in g.aretes}
    assert g.checkpointer.genre == "inconnu"
    assert g.nom == "construire.g"


def test_chainage_add_sequence_et_messages_state(projet):
    p, _ = projet(
        {
            "agent.py": """
        from langgraph.graph import MessagesState

        def un(etat):
            return {}

        def deux(etat):
            return {}

        app = (
            StateGraph(MessagesState)
            .add_sequence([un, ("second", deux)])
            .add_edge(START, "un")
            .compile()
        )
    """
        }
    )
    (g,) = p.graphes
    assert set(g.noeuds) == {"un", "second"}
    assert ("un", "second") in {(a.source, a.cible) for a in g.aretes}
    assert g.etat.cles["messages"].reducteur == "add_messages"
    assert g.checkpointer.genre == "absent"


def test_etat_importe_depuis_un_autre_module(projet):
    p, _ = projet(
        {
            "pkg/__init__.py": "",
            "pkg/etat.py": """
            from typing import TypedDict
            from pydantic import BaseModel

            class Etat(BaseModel):
                question: str
                reponse: str = ""
        """,
            "pkg/agent.py": """
            from pkg.etat import Etat

            def n(etat):
                return {}

            g = StateGraph(Etat)
            g.add_node("n", n)
            g.add_edge(START, "n")
        """,
        }
    )
    (g,) = p.graphes
    assert g.etat.genre == "pydantic"
    assert g.etat.cles["question"].obligatoire is True
    assert g.etat.cles["reponse"].obligatoire is False


def test_command_goto_et_interrupt(projet):
    p, _ = projet(
        {
            "agent.py": """
        class Etat(TypedDict):
            x: str

        def valider(etat) -> Command[Literal["executer", "__end__"]]:
            ok = interrupt({"question": "ok ?"})
            return Command(goto="executer" if ok else END)

        def executer(etat):
            return {}

        g = StateGraph(Etat)
        g.add_node("valider", valider)
        g.add_node("executer", executer)
        g.add_edge(START, "valider")
        g.add_edge("executer", END)
    """
        }
    )
    (g,) = p.graphes
    assert g.noeuds["valider"].interrompt
    assert set(g.noeuds["valider"].fonction.destinations_command) == {"executer", END}


def test_fichiers_de_test_ignores(projet):
    p, _ = projet(
        {
            "tests/test_graphe.py": """
        def n(etat):
            return {}
        g = StateGraph(dict)
        g.add_node("n", n)
    """
        }
    )
    assert p.graphes == []


def test_fichier_illisible_note_sans_planter(projet):
    p, _ = projet({"casse.py": "def (:\n"})
    assert [f.chemin for f in p.illisibles] == ["casse.py"] and not p.illisibles[0].critique
