"""Une porte ouverte sur du code que lgpact n'a pas lu serait un faux vert : fichiers, graphes, pannes."""

import json
import subprocess

import pytest
from conftest import ENTETE, ecrire

from lgpact import cli
from lgpact.cli import main
from lgpact.extraction import Index, indexer

GRAPHE = """
class Etat(TypedDict, total=False):
    note: str

def preparer(etat):
    return {}

def valider(etat):
    interrupt("ok ?")
    return {}

g = StateGraph(Etat)
g.add_node("preparer", preparer)
g.add_node("valider", valider)
g.add_edge(START, "preparer")
g.add_edge("preparer", "valider")
g.add_edge("valider", END)
app = g.compile(checkpointer=InMemorySaver())
"""
BOUCLE = (
    GRAPHE[: GRAPHE.index("g = StateGraph")]
    + """
NOEUDS = {"preparer": preparer, "approuver": valider}
ORDRE = list(NOEUDS)
g = StateGraph(Etat)
for n in ORDRE:
    g.add_node(n, NOEUDS[n])
g.add_edge(START, ORDRE[0])
for a, b in zip(ORDRE, ORDRE[1:]):
    g.add_edge(a, b)
g.add_edge(ORDRE[-1], END)
app = g.compile(checkpointer=InMemorySaver())
"""
)
CASSE = "\ndef casse(:\n"


def lancer(capsys, *args) -> tuple[int, list[dict]]:
    code = main([*args, "--sans-dependances", "--format", "json"])
    return code, json.loads(capsys.readouterr().out)["constats"]


def lga003(constats):
    return [c for c in constats if c["code"] == "LGA003"]


@pytest.fixture
def depot(tmp_path):
    """depot(v1, v2, …) : un dépôt git, un commit par version du projet."""

    def fabriquer(*versions: dict[str, str]) -> str:
        subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
        for version in versions:
            ecrire(tmp_path, version)
            subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
            subprocess.run(
                ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "v"],
                cwd=tmp_path,
                check=True,
            )
        return str(tmp_path)

    return fabriquer


# --------------------------------------------------------------------------- fichiers illisibles


def test_fichier_d_agent_illisible_ferme_la_porte(tmp_path, capsys):
    ecrire(tmp_path, {"agent.py": GRAPHE + CASSE})
    code, constats = lancer(capsys, "check", str(tmp_path))
    (c,) = lga003(constats)
    assert code == 1 and c["bloque"] and c["endroit"]["fichier"] == "agent.py"
    assert "ne peut pas l'analyser (ligne" in c["message"] and "version de Python" in c["correction"]


def test_module_importe_par_un_graphe_illisible_ferme_la_porte(tmp_path, capsys):
    source = "from outils.envoi import envoyer\n" + ENTETE + GRAPHE
    ecrire(tmp_path, {"src/agent.py": source, "src/outils/envoi.py": CASSE})
    code, constats = lancer(capsys, "check", str(tmp_path))
    assert code == 1 and [c["endroit"]["fichier"] for c in lga003(constats)] == ["src/outils/envoi.py"]


def test_fichiers_sans_lien_illisibles_un_seul_avertissement(tmp_path, capsys):
    ecrire(tmp_path, {"agent.py": GRAPHE, "modeles/a.py": CASSE, "modeles/b.py": CASSE})
    code, constats = lancer(capsys, "check", str(tmp_path))
    (c,) = lga003(constats)
    assert code == 0 and not c["bloque"] and "2 fichier(s)" in c["message"]


def test_beaucoup_de_fichiers_illisibles_un_seul_constat(tmp_path, capsys):
    ecrire(tmp_path, {f"a{i}.py": "import langgraph\n" + CASSE for i in range(6)})
    code, constats = lancer(capsys, "check", str(tmp_path))
    (c,) = lga003(constats)
    assert code == 1 and c["bloque"] and "6 fichiers de l'agent non lus" in c["message"]


def test_fichier_de_test_illisible_ignore(tmp_path, capsys):
    ecrire(tmp_path, {"agent.py": GRAPHE, "tests/test_a.py": "import langgraph\n" + CASSE})
    code, constats = lancer(capsys, "check", str(tmp_path))
    assert code == 0 and not lga003(constats)


def test_fichier_trop_gros_ferme_la_porte(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("lgpact.projet.TAILLE_MAX_PYTHON", 10)
    ecrire(tmp_path, {"agent.py": GRAPHE})
    code, constats = lancer(capsys, "check", str(tmp_path))
    assert code == 1 and "dépasse" in lga003(constats)[0]["message"]


def test_diff_illisible_dans_la_tete_sans_fausse_disparition(depot, capsys):
    chemin = depot({"agent.py": GRAPHE}, {"agent.py": GRAPHE + CASSE})
    code, constats = lancer(capsys, "diff", "--base", "HEAD~1", "--head", "HEAD", chemin)
    assert code == 1 and [c["origine"] for c in lga003(constats)] == ["nouveau"]
    assert "LGA101" not in [c["code"] for c in constats]


def test_diff_illisible_herite_seulement_s_il_n_a_pas_change(depot, capsys):
    casse = {"agent.py": GRAPHE + CASSE}
    chemin = depot(casse, {"autre.py": "x = 1\n"}, {"agent.py": GRAPHE + CASSE + "# retouche\n"})
    code, constats = lancer(capsys, "diff", "--base", "HEAD~2", "--head", "HEAD~1", chemin)
    assert code == 0 and [c["origine"] for c in lga003(constats)] == ["herite"]
    code, constats = lancer(capsys, "diff", "--base", "HEAD~1", "--head", "HEAD", chemin)
    assert code == 1 and [c["origine"] for c in lga003(constats)] == ["nouveau"]


def test_diff_base_illisible_avertit(depot, capsys):
    chemin = depot({"agent.py": GRAPHE + CASSE}, {"agent.py": GRAPHE})
    code, constats = lancer(capsys, "diff", "--base", "HEAD~1", "--head", "HEAD", chemin)
    (c,) = lga003(constats)
    assert code == 0 and "révision de base" in c["message"]


# --------------------------------------------------------------------------- graphes lus en partie


def test_diff_graphe_devenu_dynamique_ferme_la_porte(depot, capsys):
    chemin = depot({"agent.py": GRAPHE}, {"agent.py": BOUCLE})
    code, constats = lancer(capsys, "diff", "--base", "HEAD~1", "--head", "HEAD", chemin)
    (c,) = [c for c in lga003(constats) if c["bloque"]]
    assert code == 1 and "« preparer », « valider »" in c["message"]
    assert "en pause sur : valider" in c["message"]
    assert main(["migrate", "--base", "HEAD~1", "--head", "HEAD", chemin]) == 0
    document = capsys.readouterr().out
    assert "Non vérifié (LGA003)" in document and "Rien à migrer" not in document


def test_diff_graphe_dynamique_des_deux_cotes_reste_herite(depot, capsys):
    chemin = depot({"agent.py": BOUCLE}, {"agent.py": BOUCLE + "\n# retouche\n"})
    code, constats = lancer(capsys, "diff", "--base", "HEAD~1", "--head", "HEAD", chemin)
    assert code == 0 and {c["origine"] for c in lga003(constats)} == {"herite"}


def test_diff_graphe_redevenu_lisible_ne_bloque_pas(depot, capsys):
    chemin = depot({"agent.py": BOUCLE}, {"agent.py": GRAPHE})
    code, constats = lancer(capsys, "diff", "--base", "HEAD~1", "--head", "HEAD", chemin)
    assert code == 0 and "LGA101" not in [c["code"] for c in constats]
    assert "révision de base" in lga003(constats)[0]["message"]


def test_derogation_sur_un_graphe_devenu_dynamique(depot, capsys):
    derogation = '[[derogations]]\nregle = "LGA003"\nendroit = "agent.py"\njustification = "noms relus"\n'
    chemin = depot({"agent.py": GRAPHE}, {"agent.py": BOUCLE, "lgpact.toml": derogation})
    code, _ = lancer(capsys, "diff", "--base", "HEAD~1", "--head", "HEAD", chemin)
    assert code == 0


def test_check_graphe_partiel_avertit(tmp_path, capsys):
    ecrire(tmp_path, {"agent.py": BOUCLE})
    code, constats = lancer(capsys, "check", str(tmp_path))
    (c,) = lga003(constats)
    assert code == 0 and "lu en partie" in c["message"]


# --------------------------------------------------------------------------- LGA102 : retirée ou renommée


def test_cle_renommee_ferme_la_porte_cle_retiree_avertit(depot, capsys):
    renommee = GRAPHE.replace("note: str", "commentaire: str")
    chemin = depot({"agent.py": GRAPHE}, {"agent.py": renommee})
    code, constats = lancer(capsys, "diff", "--base", "HEAD~1", "--head", "HEAD", chemin)
    (c,) = [c for c in constats if c["code"] == "LGA102"]
    assert code == 1 and c["bloque"] and "commentaire" in c["message"]


def test_cles_retirees_ambigues_avertissent(depot, capsys):
    avant = GRAPHE.replace("note: str", "note: str\n    motif: str")
    chemin = depot({"agent.py": avant}, {"agent.py": GRAPHE.replace("note: str", "autre: str")})
    code, constats = lancer(capsys, "diff", "--base", "HEAD~1", "--head", "HEAD", chemin)
    assert code == 0 and [c["bloque"] for c in constats if c["code"] == "LGA102"] == [False, False]


# --------------------------------------------------------------------------- pannes


def test_reexportation_circulaire_ne_boucle_pas():
    a = indexer("paquet/a.py", "from paquet.b import outil\n")
    b = indexer("paquet/b.py", "from paquet.a import outil\n")
    index = Index([a, b])
    assert index.importe(a, "outil") is None and index.fonction(a, "outil") is None


def test_panne_interne_code_3_sans_verdict(tmp_path, capsys, monkeypatch):
    def panne(args):
        raise RecursionError("trop profond")

    monkeypatch.setattr(cli, "commande_check", panne)
    assert main(["check", str(tmp_path)]) == 3
    capture = capsys.readouterr()
    assert "aucun verdict" in capture.err and "RecursionError" in capture.err and not capture.out
