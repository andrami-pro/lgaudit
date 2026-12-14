"""Le scénario de démonstration reproductible : la version cassante ferme la porte, l'additive la laisse ouverte."""

import shutil
import subprocess
from pathlib import Path

import pytest

from lgaudit.cli import main

GENERATEUR = Path(__file__).parent.parent / "demo" / "scenario_migration" / "generer.sh"


@pytest.fixture(scope="module")
def depot(tmp_path_factory):
    if shutil.which("git") is None:
        pytest.skip("git absent")
    dossier = tmp_path_factory.mktemp("scenario") / "depot"
    subprocess.run([str(GENERATEUR), str(dossier)], check=True, capture_output=True)
    return dossier


def test_version_en_production_porte_ouverte(depot):
    assert (
        main(
            [
                "check",
                str(depot),
                "--sans-reseau",
                "--format",
                "json",
                "--sortie",
                str(depot.parent / "a.json"),
            ]
        )
        == 0
    )


def test_version_cassante_ferme_la_porte(depot, capsys):
    assert main(["diff", "--base", "main", "--head", "cassante", str(depot), "--sans-reseau"]) == 1
    sortie = capsys.readouterr().out
    assert "LGA101" in sortie and "renommé en « approuver »" in sortie
    assert "LGA102" in sortie and "commentaire" in sortie


def test_version_additive_laisse_la_porte_ouverte(depot, capsys):
    assert main(["diff", "--base", "main", "--head", "additive", str(depot), "--sans-reseau"]) == 0
    sortie = capsys.readouterr().out
    assert "DÉROGATION LGA402" in sortie
