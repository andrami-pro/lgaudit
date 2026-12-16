"""Configuration, dérogations (LGA001, LGA002), rapports et CLI."""

import json

from conftest import codes, ecrire

from lgpact.catalogue import REGLES
from lgpact.cli import main

AGENT = """
class Etat(TypedDict):
    x: str

def payer(etat):
    stripe_client.charge(1)
    interrupt("ok ?")
    return {}

g = StateGraph(Etat)
g.add_node("payer", payer)
g.add_edge(START, "payer")
g.add_edge("payer", END)
app = g.compile(checkpointer=InMemorySaver())
"""


def test_catalogue_complet():
    codes_ = [r.code for r in REGLES]
    attendus = [
        f"LGA{n}"
        for n in (
            101,
            102,
            103,
            104,
            105,
            106,
            201,
            202,
            203,
            204,
            205,
            301,
            302,
            303,
            304,
            305,
            401,
            402,
            403,
            404,
            405,
            501,
            601,
            602,
            603,
            604,
            605,
            701,
            702,
        )
    ]
    attendus += ["LGA001", "LGA002", "LGA003"]
    assert all(c in codes_ for c in attendus) and len(attendus) == 32 == len(codes_)
    assert len(set(codes_)) == len(codes_)
    for r in REGLES:
        assert r.titre and r.courte and r.longue and r.correction and r.pour_po


def test_derogation_justifiee_ouvre_la_porte(tmp_path):
    ecrire(
        tmp_path,
        {
            "agent.py": AGENT,
            "lgpact.toml": """
[[derogations]]
regle = "LGA201"
endroit = "payer"
justification = "Le prestataire de paiement déduplique par identifiant de commande."
auteur = "équipe data"
date = "2026-12-14"
""",
        },
    )
    assert (
        main(
            [
                "check",
                str(tmp_path),
                "--sans-dependances",
                "--format",
                "json",
                "--sortie",
                str(tmp_path / "r.json"),
            ]
        )
        == 0
    )
    rapport = json.loads((tmp_path / "r.json").read_text())
    derogees = [c for c in rapport["constats"] if c["derogation"]]
    assert derogees[0]["code"] == "LGA201"
    assert rapport["porte"] == "ouverte"


def test_lga001_derogation_sans_justification(tmp_path, projet):
    ecrire(
        tmp_path,
        {"pyproject.toml": '[tool.lgpact]\nderogations = [{regle = "LGA201", endroit = "payer"}]\n'},
    )
    _, constats = projet({"agent.py": AGENT})
    assert "LGA001" in codes(constats)
    assert any(c.code == "LGA201" and c.bloque for c in constats)


def test_lga002_derogation_inutile(tmp_path, projet):
    ecrire(
        tmp_path,
        {"lgpact.toml": '[[derogations]]\nregle = "LGA402"\nendroit = "nulle_part"\njustification = "x"\n'},
    )
    _, constats = projet({"agent.py": AGENT})
    assert "LGA002" in codes(constats)


def test_gravite_surchargee_et_desactivee(tmp_path, projet):
    ecrire(tmp_path, {"lgpact.toml": '[gravites]\nLGA201 = "avertissement"\nLGA603 = "desactivee"\n'})
    _, constats = projet({"agent.py": AGENT})
    assert "LGA603" not in codes(constats)
    assert not any(c.bloque for c in constats if c.code == "LGA201")


def test_gravite_inconnue_erreur_usage(tmp_path, capsys):
    ecrire(tmp_path, {"agent.py": AGENT, "lgpact.toml": '[gravites]\nLGA201 = "grave"\n'})
    assert main(["check", str(tmp_path)]) == 2


def test_rapports_markdown_json_sarif(tmp_path):
    ecrire(tmp_path, {"agent.py": AGENT})
    code = main(
        [
            "check",
            str(tmp_path),
            "--sans-dependances",
            "--format",
            "markdown",
            "--sortie",
            str(tmp_path / "r.md"),
            "--rapport",
            f"sarif={tmp_path / 'r.sarif'}",
            "--rapport",
            f"json={tmp_path / 'r.json'}",
        ]
    )
    assert code == 1
    md = (tmp_path / "r.md").read_text()
    for morceau in (
        "## Pour l'équipe technique",
        "## Pour le PO et le DPO",
        "```mermaid",
        "flowchart TD",
        "class n_payer bloquant",
        "Porte | **fermée**",
    ):
        assert morceau in md
    sarif = json.loads((tmp_path / "r.sarif").read_text())
    assert sarif["version"] == "2.1.0"
    resultats = sarif["runs"][0]["results"]
    assert all("locations" in r for r in resultats)
    assert any(r["ruleId"] == "LGA201" and r["level"] == "error" for r in resultats)
    rapport = json.loads((tmp_path / "r.json").read_text())
    assert (
        rapport["schema"] == 1
        and rapport["porte"] == "fermee"
        and rapport["graphes"][0]["noeuds"] == ["payer"]
    )


def test_rules_et_explain(capsys):
    assert main(["rules"]) == 0
    assert "LGA201" in capsys.readouterr().out
    assert main(["rules", "--format", "markdown"]) == 0
    assert "## LGA604" in capsys.readouterr().out
    assert main(["explain", "lga201"]) == 0
    assert "#9185" in capsys.readouterr().out
    assert main(["explain", "LGA999"]) == 2


def test_dossier_introuvable(tmp_path):
    assert main(["check", str(tmp_path / "absent")]) == 2


def test_docs_regles_a_jour(capsys):
    from pathlib import Path

    main(["rules", "--format", "markdown"])
    genere = capsys.readouterr().out
    fichier = Path(__file__).parent.parent / "docs" / "regles.md"
    assert fichier.read_text(encoding="utf-8").strip() == genere.strip(), "lancer `make regles`"
