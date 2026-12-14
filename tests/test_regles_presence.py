"""Famille présence : LGA601 à LGA604."""

from conftest import codes

AGENT = """
class Etat(TypedDict):
    x: str

def n(etat):
    return {}

g = StateGraph(Etat)
g.add_node("n", n)
g.add_edge(START, "n")
g.add_edge("n", END)
app = g.compile(checkpointer=InMemorySaver())
"""

CI = ".github/workflows/ci.yml"


def test_lga601_aucune_eval(projet):
    _, constats = projet({"agent.py": AGENT})
    assert "LGA601" in codes(constats)


def test_lga601_negatif_dossier_evals(projet):
    _, constats = projet({"agent.py": AGENT, "evals/golden.yaml": "- q: a\n"})
    assert "LGA601" not in codes(constats)


def test_lga601_negatif_sans_graphe(projet):
    _, constats = projet({"util.py": "x = 1\n"})
    assert constats == []


def test_lga602_evals_absentes_de_la_ci(projet):
    _, constats = projet(
        {
            "agent.py": AGENT,
            "evals/golden.yaml": "- q: a\n",
            CI: "jobs:\n  t:\n    steps:\n      - run: pytest\n",
        }
    )
    assert "LGA602" in codes(constats)


def test_lga602_negatif_ci_par_make(projet):
    _, constats = projet(
        {
            "agent.py": AGENT,
            "evals/golden.yaml": "- q: a\n",
            CI: "jobs:\n  t:\n    steps:\n      - run: make gate\n",
            "Makefile": "gate: test\n\tpython -m evals.run\n\ntest:\n\tpytest\n",
        }
    )
    assert "LGA602" not in codes(constats)


def test_lga603_aucune_telemetrie(projet):
    _, constats = projet({"agent.py": AGENT})
    assert "LGA603" in codes(constats)


def test_lga603_negatif_langfuse(projet):
    _, constats = projet({"agent.py": AGENT, "obs.py": "from langfuse.langchain import CallbackHandler\n"})
    assert "LGA603" not in codes(constats)


def test_lga604_modele_en_dur(projet):
    _, constats = projet(
        {"agent.py": AGENT, "llm.py": "from langchain_openai import ChatOpenAI\nm = ChatOpenAI(model='x')\n"}
    )
    c = next(c for c in constats if c.code == "LGA604")
    assert c.endroit.fichier == "llm.py" and c.details["classe"] == "ChatOpenAI"


def test_lga604_negatif_init_chat_model(projet):
    _, constats = projet(
        {
            "agent.py": AGENT,
            "llm.py": "import os\nfrom langchain.chat_models import init_chat_model\nm = init_chat_model(os.environ['MODELE'])\n"
            "from langchain_core.outputs import ChatResult\nr = ChatResult(generations=[])\n",
        }
    )
    assert "LGA604" not in codes(constats)
