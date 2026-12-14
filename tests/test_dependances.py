"""Famille dépendances : LGA501 (pip-audit simulé, jamais de faux vert)."""

import json
import sys

from lgaudit import dependances
from lgaudit.catalogue import AVERTISSEMENT, BLOQUANT
from lgaudit.config import Configuration
from lgaudit.projet import lire_projet

LOCK = """
version = 1

[[package]]
name = "langgraph"
version = "0.2.0"

[[package]]
name = "requests"
version = "2.0.0"
"""


def fausse_commande(rapport: dict) -> list[str]:
    return [sys.executable, "-c", f"print({json.dumps(json.dumps(rapport))})"]


def lire(tmp_path, fichiers):
    for nom, contenu in fichiers.items():
        (tmp_path / nom).write_text(contenu)
    return lire_projet(tmp_path, Configuration())


def test_versions_lues_dans_le_lockfile(tmp_path):
    p = lire(tmp_path, {"uv.lock": LOCK})
    versions, source, _ = dependances.versions_epinglees(tmp_path, p.fichiers_dependances)
    assert versions == {"langgraph": "0.2.0"} and source == "uv.lock"


def test_lga501_avis_critique_bloque(tmp_path, monkeypatch):
    p = lire(tmp_path, {"requirements.txt": "langgraph==0.2.0\nrequests==2.0\n"})
    rapport = {
        "dependencies": [
            {
                "name": "langgraph",
                "version": "0.2.0",
                "vulns": [{"id": "GHSA-xxxx", "fix_versions": ["0.2.5"], "aliases": ["CVE-2026-1"]}],
            }
        ]
    }
    monkeypatch.setattr(dependances, "commande_pip_audit", lambda: fausse_commande(rapport))
    monkeypatch.setattr(dependances, "gravite_osv", lambda ident: "CRITICAL")
    (c,) = dependances.verifier(p)
    assert c.gravite == BLOQUANT and "0.2.5" in c.message


def test_lga501_avis_moyen_avertit(tmp_path, monkeypatch):
    p = lire(tmp_path, {"uv.lock": LOCK})
    rapport = {
        "dependencies": [
            {
                "name": "langgraph",
                "version": "0.2.0",
                "vulns": [{"id": "GHSA-yyyy", "fix_versions": [], "aliases": []}],
            }
        ]
    }
    monkeypatch.setattr(dependances, "commande_pip_audit", lambda: fausse_commande(rapport))
    monkeypatch.setattr(dependances, "gravite_osv", lambda ident: "MODERATE")
    (c,) = dependances.verifier(p)
    assert c.gravite == AVERTISSEMENT


def test_lga501_negatif_aucune_vulnerabilite(tmp_path, monkeypatch):
    p = lire(tmp_path, {"uv.lock": LOCK})
    rapport = {"dependencies": [{"name": "langgraph", "version": "0.2.0", "vulns": []}]}
    monkeypatch.setattr(dependances, "commande_pip_audit", lambda: fausse_commande(rapport))
    assert dependances.verifier(p) == []


def test_lga501_non_verifie_sans_pip_audit(tmp_path, monkeypatch):
    p = lire(tmp_path, {"uv.lock": LOCK})
    monkeypatch.setattr(dependances, "commande_pip_audit", lambda: None)
    (c,) = dependances.verifier(p)
    assert c.message.startswith("Non vérifié") and c.details["verifie"] is False


def test_lga501_non_verifie_sans_reseau(tmp_path):
    p = lire(tmp_path, {"uv.lock": LOCK})
    (c,) = dependances.verifier(p, sans_reseau=True)
    assert c.message.startswith("Non vérifié")


def test_lga501_negatif_projet_sans_langchain(tmp_path):
    p = lire(tmp_path, {"requirements.txt": "requests==2.0\n"})
    assert dependances.verifier(p) == []


def test_pyproject_mots_cles_ignores(tmp_path):
    p = lire(
        tmp_path,
        {"pyproject.toml": '[project]\nname = "x"\nkeywords = ["langgraph"]\ndependencies = ["rich"]\n'},
    )
    assert dependances.verifier(p) == []


def test_pyproject_non_epingle_non_verifie(tmp_path):
    p = lire(tmp_path, {"pyproject.toml": '[project]\nname = "x"\ndependencies = ["langgraph>=1.0"]\n'})
    (c,) = dependances.verifier(p)
    assert c.message.startswith("Non vérifié") and "épinglées" in c.message
