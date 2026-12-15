"""`lgpact contract` et `lgpact migrate` en anglais : textes traduits, clés TOML et code inchangés."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import ecrire
from test_commande_migrate import blocs, migrer
from test_compatibilite import V1

from lgpact.cli import main
from lgpact.langue import choisir

DEMO = Path(__file__).parent.parent / "demo" / "scenario_migration"
FRANCAIS = re.compile(r"[éèêàùçôîœ«»]| :")


@pytest.fixture(autouse=True)
def anglais():
    choisir("en")
    yield
    choisir("fr")


def sans_francais(texte: str) -> None:
    restes = [ligne for ligne in texte.splitlines() if FRANCAIS.search(ligne)]
    assert not restes, "\n".join(restes)


def lancer(capsys, *args: str) -> str:
    assert main(["--lang", "en", *args]) == 0
    sortie = capsys.readouterr().out
    choisir("en")  # main() a fixé la langue ; le fixture la remet en fin de test
    return sortie


@pytest.fixture
def depot(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git absent")
    dossier = tmp_path / "depot"
    subprocess.run([str(DEMO / "generer.sh"), str(dossier)], check=True, capture_output=True)
    return dossier


@pytest.fixture
def sans_contrat(tmp_path):
    """Le projet de la démo, sans son lgpact.toml : `lgpact contract` propose un contrat."""
    dossier = tmp_path / "frais"
    shutil.copytree(DEMO / "commun", dossier)
    (dossier / "lgpact.toml").unlink()
    shutil.copy(DEMO / "v1" / "agent.py", dossier / "src" / "frais" / "agent.py")
    return dossier


# --------------------------------------------------------------------------- migrate


def test_migrate_demo_en_anglais(depot, capsys):
    document = lancer(capsys, "migrate", "--base", "main", "--head", "cassante", str(depot))
    sans_francais(document)
    assert document.startswith("# Additive migration: depot")
    assert "| Base revision | `main` |" in document and "| Migrated revision | `cassante` |" in document
    assert "## LGA101 · node “valider”" in document and "## LGA102 · state key “commentaire”" in document
    assert (
        'graphe.add_node("valider", approuver)  # old name of “approuver”, kept for paused threads'
        in document
    )
    # Les clés TOML de la dérogation restent celles que lgpact lit ; la justification est traduite.
    toml = blocs(document, "toml")[0]
    assert '[[derogations]]\nregle = "LGA402"\nendroit = "src/frais/agent.py:valider"' in toml
    assert 'justification = "Old name of node “approuver”, kept for paused threads; remove after ' in toml
    assert 'auteur = ""  # fill in' in toml
    assert "## Check" in document


def test_migrate_noeud_supprime_et_fonction(tmp_path):
    apres = (
        V1.replace("def executer(etat):\n    return {}\n", "")
        .replace('g.add_node("executer", executer)\n', "")
        .replace('g.add_edge("approuver", "executer")', 'g.add_edge("approuver", END)')
        .replace('g.add_edge("executer", END)\n', "")
    )
    document = migrer(tmp_path, V1, apres)
    sans_francais(document)
    assert "“executer” was removed with no recognisable replacement" in document
    assert 'g.add_node("executer", executer)  # kept for paused threads; remove after' in document
    assert "Function `executer` no longer exists in `agent.py`" in document
    assert "Node taken out of the flow, kept for paused threads" in document


def test_migrate_cle_renommee_et_sans_migration(tmp_path):
    avant = V1.replace("(TypedDict, total=False)", "(TypedDict)")
    apres = avant.replace("    notes: list[str]\n", "    remarques: list[str]\n")
    document = migrer(tmp_path, avant, apres)
    sans_francais(document)
    assert "    notes: NotRequired[list[str]]  # kept for threads in flight" in document
    assert "Import `NotRequired`" in document and "Dual read" in document

    apres = V1.replace("sql: str | None", "sql: str").replace(
        "journal: Annotated[list[str], operator.add]", "journal: list[str]"
    )
    document = migrer(tmp_path / "b", V1, apres)
    sans_francais(document)
    assert "## LGA103 · state key “sql”" in document and "## LGA104 · state key “journal”" in document
    assert document.count("No automatic migration") == 2


def test_migrate_rien_et_graphe_disparu(tmp_path):
    rien = migrer(tmp_path, V1, V1)
    sans_francais(rien)
    assert "Nothing to migrate" in rien and "| Migrated revision | `working tree` |" in rien
    disparu = migrer(tmp_path / "b", V1, "x = 1\n")
    sans_francais(disparu)
    assert "graph “g” removed" in disparu and "git checkout main -- agent.py" in disparu


# --------------------------------------------------------------------------- contract


def test_contract_demo_compare_au_code(depot, capsys):
    sortie = lancer(capsys, "contract", str(depot))
    sans_francais(sortie)
    assert sortie.startswith("Contract of “frais” (lgpact.toml) compared with the code")
    assert "No drift: 2 declared effect(s)" in sortie


def test_contract_propose_en_anglais(sans_contrat, capsys):
    sortie = lancer(capsys, "contract", str(sans_contrat))
    sans_francais(sortie)
    assert "# Each line says where it comes from: “seen in the code” or “team to confirm”." in sortie
    # Les clés et les tables du contrat ne se traduisent pas.
    assert "\n[contrat]\nagent = " in sortie and "[contrat.donnees]" in sortie
    assert 'appel = "virement.payer"  # seen in the code (payment)' in sortie
    assert 'description = "Seen in node “rembourser”, src/frais/agent.py:' in sortie
    assert "approbation = true  # seen in the code: an interrupt precedes it on every path" in sortie
    assert "en_ci = true  # seen in the code (.github/workflows/ci.yml)" in sortie


def test_contract_ecarts_en_anglais(sans_contrat, capsys):
    ecrire(
        sans_contrat,
        {
            "lgpact.toml": """\
            [contrat]
            agent = "expenses"

            [[contrat.effets]]
            appel = "messagerie.envoyer"
            description = "Tells the requester"

            [[contrat.effets]]
            appel = "stripe.charge"
            description = "Charges the card"

            [contrat.donnees]
            cles_personnelles = ["iban"]
            """
        },
    )
    sortie = lancer(capsys, "contract", str(sans_contrat))
    sans_francais(sortie)
    assert "New effects, in the code but missing from the contract (1, LGA701):" in sortie
    assert 'appel = "virement.payer"  # seen in the code (payment)' in sortie
    assert "Missing effects, declared but not found in the code (1, LGA702):" in sortie
    assert "Personal-data keys declared but absent from every state read (1): iban" in sortie


def test_contract_write_refuse_si_contrat_present(depot, capsys):
    assert main(["--lang", "en", "contract", "--write", str(depot)]) == 2
    erreur = capsys.readouterr().err
    choisir("en")
    assert "already holds a contract: nothing was written" in erreur
