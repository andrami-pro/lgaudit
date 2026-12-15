"""`lgpact migrate` : la migration additive écrite pour LGA101 et LGA102, puis appliquée et revérifiée."""

import datetime as dt
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import ecrire
from test_compatibilite import V1

from lgpact.cli import main
from lgpact.comparaison import comparer
from lgpact.config import Configuration, charger
from lgpact.migration import Migration
from lgpact.projet import lire_projet

GENERATEUR = Path(__file__).parent.parent / "demo" / "scenario_migration" / "generer.sh"
JOUR = dt.date(2026, 12, 15)


def migrer(tmp_path, avant: str, apres: str, config: Configuration | None = None) -> str:
    config = config or Configuration()
    base, tete = (
        ecrire(tmp_path / "base", {"agent.py": avant}),
        ecrire(tmp_path / "tete", {"agent.py": apres}),
    )
    return Migration(
        lire_projet(base, config), lire_projet(tete, config), base, tete, config, "main", "", JOUR
    ).markdown()


def blocs(document: str, langage: str) -> list[str]:
    return re.findall(rf"```{langage}\n(.*?)```", document, re.DOTALL)


def appliquer(document: str, dossier: Path) -> None:
    """Applique le document tel qu'il est écrit : chaque bloc Python après la ligne dite, les dérogations au bout."""
    insertions: dict[str, list[tuple[int, str]]] = {}
    for fichier, ligne, code in re.findall(
        r"`([^`\n]+\.py)`, après la ligne (\d+)\)?[^\n]*:\n\n```python\n(.*?)```", document, re.DOTALL
    ):
        insertions.setdefault(fichier, []).append((int(ligne), code))
    assert insertions, "aucun fragment Python à appliquer"
    for fichier, ajouts in insertions.items():
        lignes = (dossier / fichier).read_text(encoding="utf-8").splitlines(keepends=True)
        for ligne, code in sorted(ajouts, reverse=True):  # du bas vers le haut : les numéros restent justes
            lignes[ligne:ligne] = [code]
        (dossier / fichier).write_text("".join(lignes), encoding="utf-8")
    with (dossier / "lgpact.toml").open("a", encoding="utf-8") as f:
        for derogation in blocs(document, "toml"):
            f.write("\n" + derogation)


# --------------------------------------------------------------------------- bout en bout sur la démo


@pytest.fixture
def depot(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git absent")
    dossier = tmp_path / "depot"
    subprocess.run([str(GENERATEUR), str(dossier)], check=True, capture_output=True)
    return dossier


def test_demo_migration_appliquee_ouvre_la_porte(depot, capsys):
    assert main(["diff", "--base", "main", "--head", "cassante", str(depot), "--sans-reseau"]) == 1
    capsys.readouterr()
    assert main(["migrate", "--base", "main", "--head", "cassante", str(depot)]) == 0
    document = capsys.readouterr().out
    assert 'graphe.add_node("valider", approuver)  # ancien nom de « approuver »' in document
    assert 'graphe.add_conditional_edges("valider", apres_validation)' in document
    assert "    commentaire: str  # conservée" in document and "total=False" in document
    retrait = (dt.date.today() + dt.timedelta(days=30)).isoformat()  # contrat.duree_fil_jours = 30
    assert f"à retirer après le {retrait}" in document and "`contrat.duree_fil_jours`" in document
    # Rien n'a été modifié dans le dépôt audité.
    assert not subprocess.run(
        ["git", "-C", str(depot), "status", "--porcelain"], capture_output=True, text=True
    ).stdout
    subprocess.run(["git", "-C", str(depot), "checkout", "-q", "cassante"], check=True)
    appliquer(document, depot)
    assert main(["diff", "--base", "main", str(depot), "--sans-reseau"]) == 0
    sortie = capsys.readouterr().out
    assert "LGA101" not in sortie and "LGA102" not in sortie and "DÉROGATION LGA402" in sortie
    assert main(["migrate", "--base", "main", str(depot)]) == 0
    assert "Rien à migrer" in capsys.readouterr().out


def test_usage_et_sortie(depot, capsys, tmp_path):
    assert main(["migrate", "--base", "inconnue", str(depot)]) == 2
    assert "git" in capsys.readouterr().err
    assert main(["migrate", "--base", "main", str(tmp_path / "absent")]) == 2
    capsys.readouterr()
    fichier = tmp_path / "migration.md"
    assert (
        main(["migrate", "--base", "main", "--head", "additive", str(depot), "--sortie", str(fichier)]) == 0
    )
    assert capsys.readouterr().out == ""
    assert "Rien à migrer" in fichier.read_text(encoding="utf-8")


def test_diff_markdown_renvoie_a_migrate(depot, capsys):
    main(
        ["diff", "--base", "main", "--head", "cassante", str(depot), "--sans-reseau", "--format", "markdown"]
    )
    sortie = capsys.readouterr().out
    assert "## Migration proposée" in sortie and "`lgpact migrate --base main --head cassante`" in sortie
    main(
        ["diff", "--base", "main", "--head", "additive", str(depot), "--sans-reseau", "--format", "markdown"]
    )
    assert "Migration proposée" not in capsys.readouterr().out


# --------------------------------------------------------------------------- LGA101


def reverifier(tmp_path, document: str) -> list[str]:
    """Applique le document à la tête et renvoie les codes de compatibilité qui restent."""
    appliquer(document, tmp_path / "tete")
    config = charger(tmp_path / "tete")
    assert not config.erreurs
    constats = comparer(
        lire_projet(tmp_path / "base", Configuration()), lire_projet(tmp_path / "tete", config)
    )
    return [c.code for c in constats if c.code != "LGA105"]


def test_noeud_renomme_ajoute_sous_la_forme_add_node_fonction(tmp_path):
    apres = (
        V1.replace("def executer(etat)", "def lancer(etat)")
        .replace('g.add_node("executer", executer)', "g.add_node(lancer)")
        .replace('"approuver", "executer"', '"approuver", "lancer"')
        .replace('("executer", END)', '("lancer", END)')
    )
    document = migrer(tmp_path, V1, apres)
    python = blocs(document, "python")[0]
    assert 'g.add_node("executer", lancer)  # ancien nom de « lancer »' in python
    assert 'g.add_edge("executer", END)' in python
    assert "2027-01-14" in document and "durée par défaut" in document  # sans contrat : 30 jours
    assert 'endroit = "agent.py:executer"' in blocs(document, "toml")[0]
    assert reverifier(tmp_path, document) == []


def test_noeud_supprime_remis_tel_quel_avec_sa_fonction(tmp_path):
    apres = (
        V1.replace("def executer(etat):\n    return {}\n", "")
        .replace('g.add_node("executer", executer)\n', "")
        .replace('g.add_edge("approuver", "executer")', 'g.add_edge("approuver", END)')
        .replace('g.add_edge("executer", END)\n', "")
    )
    document = migrer(tmp_path, V1, apres)
    assert "supprimé sans remplaçant reconnaissable" in document
    ajout, fonction = blocs(document, "python")[:2]
    assert 'g.add_node("executer", executer)  # conservé pour les fils en pause' in ajout
    assert 'g.add_edge("executer", END)' in ajout
    assert fonction.startswith("def executer(etat):")
    assert "avant `compile()`" in document and 'regle = "LGA402"' in document


def test_derogation_dans_pyproject_et_duree_du_contrat(tmp_path):
    apres = V1.replace('"executer"', '"lancer"')
    ecrire(tmp_path, {"pyproject.toml": "[tool.lgpact.contrat]\nduree_fil_jours = 10\n"})
    document = migrer(tmp_path, V1, apres, charger(tmp_path))
    assert "[[tool.lgpact.derogations]]" in document and "`pyproject.toml`" in document
    assert "à retirer après le 2026-12-25 (10 jours" in document


# --------------------------------------------------------------------------- LGA102 à LGA104


def test_cle_renommee_typeddict_total_non_requise(tmp_path):
    avant = V1.replace("(TypedDict, total=False)", "(TypedDict)")
    apres = avant.replace("    notes: list[str]\n", "    remarques: list[str]\n")
    document = migrer(tmp_path, avant, apres)
    assert "    notes: NotRequired[list[str]]  # conservée" in document
    assert "from typing import NotRequired" in document
    assert 'valeur = etat.get("remarques", etat.get("notes"))' in document
    assert reverifier(tmp_path, document) == []


def test_cle_avec_reducteur_et_etat_pydantic(tmp_path):
    avant = V1.replace("class Etat(TypedDict, total=False):", "class Etat(BaseModel):")
    apres = avant.replace("    journal: Annotated[list[str], operator.add]\n", "")
    document = migrer(tmp_path, avant, apres)
    assert "    journal: Annotated[list[str] | None, operator.add] = None  # conservée" in document
    assert "`etat.journal`" in document
    assert reverifier(tmp_path, document) == []


def test_type_retreci_et_reducteur_change_sans_migration_automatique(tmp_path):
    apres = V1.replace("sql: str | None", "sql: str").replace(
        "journal: Annotated[list[str], operator.add]", "journal: list[str]"
    )
    document = migrer(tmp_path, V1, apres)
    assert "## LGA103 · clé d'état « sql »" in document and "## LGA104 · clé d'état « journal »" in document
    assert document.count("Pas de migration automatique") == 2
    assert not blocs(document, "python")


def test_graphe_disparu_sans_migration_automatique(tmp_path):
    document = migrer(tmp_path, V1, "x = 1\n")
    assert "graphe « g » disparu" in document and "git checkout main -- agent.py" in document


def test_rien_a_migrer(tmp_path):
    assert "Rien à migrer" in migrer(tmp_path, V1, V1)
