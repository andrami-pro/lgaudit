"""Famille compatibilité (comparaison de deux versions) : LGA101 à LGA105."""

import subprocess
import textwrap

from conftest import codes, ecrire

from lgpact.cli import main
from lgpact.comparaison import comparer, membres, retrecit
from lgpact.config import Configuration
from lgpact.projet import lire_projet

V1 = """
class Etat(TypedDict, total=False):
    question: str
    notes: list[str]
    sql: str | None
    journal: Annotated[list[str], operator.add]

def generer(etat):
    return {}

def approuver(etat):
    interrupt("ok ?")
    return {}

def executer(etat):
    return {}

g = StateGraph(Etat)
g.add_node("generer", generer)
g.add_node("approuver", approuver)
g.add_node("executer", executer)
g.add_edge(START, "generer")
g.add_edge("generer", "approuver")
g.add_edge("approuver", "executer")
g.add_edge("executer", END)
app = g.compile(checkpointer=InMemorySaver())
"""


def comparer_sources(tmp_path, avant: str, apres: str):
    base = lire_projet(ecrire(tmp_path / "base", {"agent.py": avant}), Configuration())
    tete = lire_projet(ecrire(tmp_path / "tete", {"agent.py": apres}), Configuration())
    return comparer(base, tete)


def test_aucune_difference(tmp_path):
    assert comparer_sources(tmp_path, V1, V1) == []


def test_lga101_noeud_renomme(tmp_path):
    apres = (
        V1.replace('g.add_node("executer", executer)', 'g.add_node("lancer", executer)')
        .replace('"approuver", "executer"', '"approuver", "lancer"')
        .replace('("executer", END)', '("lancer", END)')
    )
    constats = comparer_sources(tmp_path, V1, apres)
    c = next(c for c in constats if c.code == "LGA101")
    assert c.endroit.noeud == "executer" and "lancer" in c.message


def test_lga101_negatif_noeud_ajoute(tmp_path):
    apres = V1.replace(
        'g.add_edge("executer", END)',
        'g.add_node("resumer", generer)\ng.add_edge("executer", "resumer")\ng.add_edge("resumer", END)',
    )
    assert "LGA101" not in codes(comparer_sources(tmp_path, V1, apres))


def test_lga102_cle_supprimee(tmp_path):
    constats = comparer_sources(tmp_path, V1, V1.replace("    notes: list[str]\n", ""))
    assert [c.endroit.cle for c in constats if c.code == "LGA102"] == ["notes"]


def test_lga102_negatif_cle_ajoutee(tmp_path):
    constats = comparer_sources(
        tmp_path, V1, V1.replace("    notes: list[str]\n", "    notes: list[str]\n    commentaire: str\n")
    )
    assert constats == []


def test_lga103_type_retreci(tmp_path):
    constats = comparer_sources(tmp_path, V1, V1.replace("sql: str | None", "sql: str"))
    assert "LGA103" in codes(constats)


def test_lga103_cle_devenue_obligatoire(tmp_path):
    avant = V1.replace("    question: str\n", "    question: NotRequired[str]\n").replace("total=False", "")
    apres = avant.replace("NotRequired[str]", "str")
    constats = comparer_sources(tmp_path, avant, apres)
    assert any(c.code == "LGA103" and c.endroit.cle == "question" for c in constats)


def test_lga103_negatif_type_elargi(tmp_path):
    constats = comparer_sources(tmp_path, V1, V1.replace("sql: str | None", "sql: str | None | dict"))
    assert "LGA103" not in codes(constats)


def test_lga103_nouvelle_cle_pydantic_obligatoire(tmp_path):
    avant = "from pydantic import BaseModel\n" + V1.replace(
        "class Etat(TypedDict, total=False):", "class Etat(BaseModel):"
    )
    apres = avant.replace("    question: str\n", "    question: str\n    service: str\n")
    assert "LGA103" in codes(comparer_sources(tmp_path, avant, apres))
    apres_ok = avant.replace("    question: str\n", '    question: str\n    service: str = ""\n')
    assert "LGA103" not in codes(comparer_sources(tmp_path, avant, apres_ok))


def test_lga104_reducteur_retire(tmp_path):
    constats = comparer_sources(
        tmp_path, V1, V1.replace("journal: Annotated[list[str], operator.add]", "journal: list[str]")
    )
    c = next(c for c in constats if c.code == "LGA104")
    assert c.endroit.cle == "journal"


def test_lga104_negatif_reducteur_identique(tmp_path):
    apres = V1.replace("def executer(etat):", "def executer(etat):\n    # commentaire")
    assert "LGA104" not in codes(comparer_sources(tmp_path, V1, apres))


def test_lga105_arete_retiree_vers_interruption(tmp_path):
    apres = V1.replace('g.add_edge("generer", "approuver")', 'g.add_edge("generer", "executer")')
    constats = comparer_sources(tmp_path, V1, apres)
    assert "LGA105" in codes(constats)
    assert "LGA101" not in codes(constats)


def test_lga105_negatif_arete_retiree_ailleurs(tmp_path):
    apres = V1.replace(
        'g.add_edge("approuver", "executer")\ng.add_edge("executer", END)',
        'g.add_edge("approuver", END)\ng.add_edge("executer", END)',
    )
    assert "LGA105" not in codes(comparer_sources(tmp_path, V1, apres))


def test_types_membres():
    assert membres("Optional[str]") == {"str", "None"}
    assert membres("Union[int, str]") == {"int", "str"}
    assert retrecit("str | None", "str")
    assert not retrecit("str", "str | None")
    assert not retrecit("str", "Any")


def test_diff_git_ferme_puis_ouvre(tmp_path, capsys):
    depot = tmp_path / "depot"
    depot.mkdir()

    def commit(source: str, message: str) -> None:
        ecrire(depot, {"agent.py": source})
        subprocess.run(["git", "add", "-A"], cwd=depot, check=True)
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message],
            cwd=depot,
            check=True,
        )

    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=depot, check=True)
    commit(V1, "v1")
    # Supprimer une clé est compatible pour LangGraph : LGA102 avertit sans fermer la porte.
    commit(V1.replace("    notes: list[str]\n", ""), "v2 cle retiree")
    assert main(["diff", "--base", "HEAD~1", "--head", "HEAD", str(depot), "--sans-dependances"]) == 0
    sortie = capsys.readouterr().out
    assert "AVERTISSEMENT LGA102" in sortie and "Porte ouverte" in sortie
    # Renommer le nœud où les fils sont en pause, en revanche, ferme la porte.
    commit(V1.replace('"approuver"', '"valider"'), "v2 cassante")
    assert main(["diff", "--base", "HEAD~2", "--head", "HEAD", str(depot), "--sans-dependances"]) == 1
    sortie = capsys.readouterr().out
    assert "LGA101" in sortie and "Porte fermée" in sortie
    # Arbre de travail non touché, et une version additive laisse la porte ouverte.
    assert (depot / "agent.py").read_text().count('"approuver"') == 0
    commit(V1 + textwrap.dedent(""), "v3 retour")
    assert main(["diff", "--base", "HEAD~3", str(depot), "--sans-dependances", "--format", "json"]) == 0


def test_diff_ref_inconnue(tmp_path, capsys):
    depot = tmp_path / "d"
    depot.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=depot, check=True)
    assert main(["diff", "--base", "nexistepas", str(depot)]) == 2
