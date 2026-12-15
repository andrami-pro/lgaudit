"""Les rapports et la CLI en anglais : étiquettes, porte, Markdown, SARIF, aide et noms d'options anglais."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from lgpact.cli import analyseur, main
from lgpact.langue import choisir

GENERATEUR = Path(__file__).parent.parent / "demo" / "scenario_migration" / "generer.sh"
FRANCAIS = re.compile(r"[éèêàùç«»]| :|\b(Porte|Rapport|Pour|Hérités?|Graphes|Limites|Famille|Correction)\b")


@pytest.fixture(autouse=True)
def anglais():
    choisir("en")
    yield
    choisir("fr")


@pytest.fixture(scope="module")
def depot(tmp_path_factory):
    if shutil.which("git") is None:
        pytest.skip("git absent")
    dossier = tmp_path_factory.mktemp("scenario") / "depot"
    subprocess.run([str(GENERATEUR), str(dossier)], check=True, capture_output=True)
    return dossier


def sans_francais(lignes: list[str]) -> None:
    fautives = [ligne for ligne in lignes if FRANCAIS.search(ligne)]
    assert not fautives, fautives


def test_diff_terminal_en_anglais(depot, capsys):
    code = main(["--lang", "en", "diff", "--base", "main", "--head", "cassante", str(depot), "--no-network"])
    assert code == 1
    sortie = capsys.readouterr().out
    assert "BLOCKING LGA101" in sortie and "WARNING LGA102" in sortie
    assert "Fix: " in sortie and "Correction" not in sortie
    assert "INHERITED LGA605" in sortie
    porte = [ligne for ligne in sortie.splitlines() if ligne.startswith("Gate ")]
    assert porte and porte[0].startswith("Gate closed: 1 new blocking finding(s), 1 new warning(s)")
    etiquettes = [
        ligne
        for ligne in sortie.splitlines()
        if ligne.split(" ")[0] in {"BLOCKING", "WARNING", "WAIVED", "INHERITED"}
        or ligne.startswith("  INHERITED")
    ]
    assert etiquettes
    sans_francais(etiquettes + porte)
    sans_francais([ligne for ligne in sortie.splitlines()[:3]])
    assert "Node “valider” was removed or renamed (renamed to “approuver”?)" in sortie


def test_diff_additif_porte_ouverte_et_derogation(depot, capsys):
    code = main(["--lang", "en", "diff", "--base", "main", "--head", "additive", str(depot), "--no-network"])
    assert code == 0
    sortie = capsys.readouterr().out
    assert "WAIVED LGA402" in sortie and "  Waiver: " in sortie
    assert "\nGate open: " in sortie


def test_markdown_sans_titres_francais(depot, tmp_path):
    md = tmp_path / "r.md"
    code = main(
        [
            "--lang",
            "en",
            "diff",
            "--base",
            "main",
            "--head",
            "cassante",
            str(depot),
            "--no-network",
            "--format",
            "markdown",
            "--output",
            str(md),
        ]
    )
    assert code == 1
    texte = md.read_text(encoding="utf-8")
    titres = [ligne for ligne in texte.splitlines() if ligne.startswith("#")]
    assert "# lgpact report: depot" in titres
    assert "## For the product owner and the DPO" in titres
    assert "## Proposed migration" in titres
    sans_francais(titres)
    cadre = [ligne for ligne in texte.splitlines() if ligne.startswith(("| ", "- **"))]
    sans_francais(cadre)
    assert "| Gate | **closed**: " in texte
    assert "checkpointer: persistent" in texte


def test_alias_anglais_et_francais(depot, tmp_path):
    sarif, js = tmp_path / "r.sarif", tmp_path / "r.json"
    code = main(
        [
            "--lang",
            "en",
            "check",
            str(depot),
            "--no-deps",
            "--exclude",
            "evals/*",
            "--format",
            "json",
            "--output",
            str(js),
            "--report",
            f"sarif={sarif}",
        ]
    )
    assert code == 0
    assert json.loads(js.read_text())["porte"] == "ouverte"  # valeur machine, jamais traduite
    regles = json.loads(sarif.read_text())["runs"][0]["tool"]["driver"]["rules"]
    assert all("\nFix: " in r["help"]["text"] for r in regles)
    # Les noms français restent acceptés (la GitHub Action les passe).
    francais = tmp_path / "f.json"
    code = main(
        [
            "check",
            str(depot),
            "--sans-dependances",
            "--exclure",
            "x",
            "--format",
            "json",
            "--sortie",
            str(francais),
        ]
    )
    assert code == 0 and francais.is_file()
    args = analyseur().parse_args(
        ["check", "--no-network", "--sans-dependances", "--rapport", "a=b", "--report", "c=d"]
    )
    assert args.sans_reseau and args.sans_dependances and args.rapport == ["a=b", "c=d"]


def test_aide_anglaise_noms_anglais_en_premier():
    aide = analyseur()._subparsers._group_actions[0].choices["diff"].format_help()
    for anglais, francais in (
        ("--output", "--sortie"),
        ("--report", "--rapport"),
        ("--exclude", "--exclure"),
        ("--no-network", "--sans-reseau"),
        ("--no-deps", "--sans-dependances"),
    ):
        assert aide.index(anglais) < aide.index(francais)
    assert "défaut" not in aide and "FICHIER" not in aide


def test_erreurs_et_regles_en_anglais(capsys):
    assert main(["--lang", "en", "check", "/dossier/absent"]) == 2
    assert capsys.readouterr().err.strip() == "lgpact: folder not found: /dossier/absent"
    assert main(["--lang", "en", "explain", "LGA999"]) == 2
    assert "unknown rule" in capsys.readouterr().err
    assert main(["--lang", "en", "explain", "LGA101"]) == 0
    sortie = capsys.readouterr().out
    assert "default severity: blocking" in sortie and "Fix: " in sortie
    assert main(["--lang", "en", "rules", "--format", "markdown"]) == 0
    titres = [ligne for ligne in capsys.readouterr().out.splitlines() if ligne.startswith("#")]
    assert titres[0] == "# lgpact rules"
    sans_francais(titres)
