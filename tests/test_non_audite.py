"""LGA003 : ce que lgpact n'a pas lu ne passe jamais pour un vert."""

import json

from conftest import codes, ecrire

from lgpact.cli import main

FONCTIONNEL = """
import requests
from langgraph.func import entrypoint, task
from langgraph.types import interrupt


@task
def notifier(x):
    requests.post("https://exemple.invalid/mail", json=x)


@entrypoint()
def flux(x: dict):
    notifier(x)
    return interrupt("ok ?")
"""

PREFABRIQUE = """
from langchain.agents import create_agent
from langgraph.prebuilt import create_react_agent
from deepagents import create_deep_agent

a = create_agent("mistralai:mistral-small-latest", tools=ailleurs)
b = create_react_agent("mistralai:mistral-small-latest", ailleurs)
c = create_deep_agent(tools=ailleurs)
"""

GRAPHE = """
class Etat(TypedDict):
    x: str

def n(etat):
    return {}

g = StateGraph(Etat)
g.add_node("n", n)
g.add_edge(START, "n")
g.add_edge("n", END)
app = g.compile()
"""


def de(constats, code):
    return [c for c in constats if c.code == code]


def test_lga003_api_fonctionnelle(projet):
    p, constats = projet({"flux.py": FONCTIONNEL})
    (c,) = de(constats, "LGA003")
    assert not p.graphes and c.endroit.fichier == "flux.py" and not c.bloque
    assert "`@task` notifier" in c.message and "`@entrypoint` flux" in c.message


def test_lga003_agents_prefabriques(projet):
    _, constats = projet({"agent.py": PREFABRIQUE})
    assert [c.endroit.ligne for c in de(constats, "LGA003")] == [6, 7, 8]
    assert "create_deep_agent" in de(constats, "LGA003")[2].message


def test_lga003_imports_sans_graphe_lu(projet):
    _, constats = projet(
        {
            "chaine.py": "from langchain_core.prompts import ChatPromptTemplate\n\nprompt = ChatPromptTemplate\n"
        }
    )
    (c,) = de(constats, "LGA003")
    assert "aucun graphe n'a été lu" in c.message and c.endroit.fichier == "chaine.py"


def test_lga003_graphe_sans_noeud(projet):
    p, constats = projet(
        {"agent.py": "class Etat(TypedDict):\n    x: str\n\ng = StateGraph(Etat)\napp = g.compile()\n"}
    )
    (c,) = de(constats, "LGA003")
    assert len(p.graphes) == 1 and c.endroit.graphe == "g"


def test_lga003_negatif_graphe_lu(projet):
    _, constats = projet({"agent.py": GRAPHE})
    assert "LGA003" not in codes(constats)


def test_lga003_negatif_projet_sans_langgraph(projet):
    _, constats = projet(
        {"outil.py": "import json\n\n\ndef task(f):\n    return f\n\n\n@task\ndef g():\n    pass\n"}
    )
    assert not constats


def test_lga003_negatif_agent_prefabrique_pose_comme_noeud(projet):
    agent = "from langgraph.prebuilt import create_react_agent\n" + GRAPHE.replace(
        'g.add_node("n", n)', 'g.add_node("n", create_react_agent(modele, []))'
    )
    _, constats = projet({"agent.py": agent})
    assert "LGA003" not in codes(constats)


def test_lga003_negatif_imports_dans_les_tests_seulement(projet):
    _, constats = projet({"tests/test_x.py": "from langgraph.func import entrypoint\n"})
    assert not constats


def test_lga003_reste_signale_a_cote_d_un_graphe_lu(projet):
    _, constats = projet({"agent.py": GRAPHE, "flux.py": FONCTIONNEL})
    assert len(de(constats, "LGA003")) == 1


def test_lga003_visible_dans_tous_les_formats(tmp_path, capsys):
    ecrire(tmp_path, {"flux.py": FONCTIONNEL})
    code = main(
        [
            "check",
            str(tmp_path),
            "--sans-dependances",
            "--rapport",
            f"markdown={tmp_path / 'r.md'}",
            "--rapport",
            f"json={tmp_path / 'r.json'}",
            "--rapport",
            f"sarif={tmp_path / 'r.sarif'}",
        ]
    )
    assert code == 0
    derniere = capsys.readouterr().out.strip().splitlines()[-1]
    assert derniere.startswith("Porte ouverte") and "audit partiel" in derniere and "LGA003" in derniere
    md = (tmp_path / "r.md").read_text()
    assert "**ouverte**" in md and "audit partiel, 1 partie(s) du projet non auditée(s)" in md
    assert "- Non audité (flux.py:" in md
    rapport = json.loads((tmp_path / "r.json").read_text())
    assert rapport["resume"]["non_audites"] == 1 and rapport["constats"][0]["code"] == "LGA003"
    sarif = json.loads((tmp_path / "r.sarif").read_text())
    assert [r["ruleId"] for r in sarif["runs"][0]["results"]] == ["LGA003"]


def test_porte_ouverte_sans_reserve_quand_tout_est_lu(tmp_path, capsys):
    ecrire(tmp_path, {"agent.py": GRAPHE})
    assert main(["check", str(tmp_path), "--sans-dependances"]) == 0
    derniere = capsys.readouterr().out.strip().splitlines()[-1]
    assert derniere.startswith("Porte ouverte") and "audit partiel" not in derniere


def test_lga003_bloquant_par_configuration(tmp_path, capsys):
    ecrire(tmp_path, {"flux.py": FONCTIONNEL, "lgpact.toml": '[gravites]\nLGA003 = "bloquant"\n'})
    assert main(["check", str(tmp_path), "--sans-dependances"]) == 1
    derniere = capsys.readouterr().out.strip().splitlines()[-1]
    assert derniere.startswith("Porte fermée") and "audit partiel" in derniere
