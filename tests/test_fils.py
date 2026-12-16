"""`lgpact diff --threads` : les fils réellement en cours, comptés dans le checkpointer (LGA106)."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ecrire

from lgpact import fils as module
from lgpact.cli import main
from lgpact.fils import ErreurFils, Etendu, depaqueter, lire_fils

DOSSIER = Path(__file__).parent / "fixtures" / "fils"
BASE = DOSSIER / "fils.sqlite"
VERITE = json.loads((DOSSIER / "fils.json").read_text())

AGENT = """
class Etat(TypedDict, total=False):
    demande: str
    journal: Annotated[list, operator.add]

def preparer(etat):
    return {}

def valider(etat):
    return {"demande": interrupt("ok ?")}

def envoyer(etat):
    return {}

g = StateGraph(Etat)
g.add_node("preparer", preparer)
g.add_node("valider", valider)
g.add_node("envoyer", envoyer)
g.add_edge(START, "preparer")
g.add_edge("preparer", "valider")
g.add_edge("valider", "envoyer")
g.add_edge("envoyer", END)
app = g.compile(checkpointer=InMemorySaver())
"""
RENOMME = AGENT.replace('"valider"', '"approuver"')
ADDITIF = RENOMME.replace(
    "app = g", 'g.add_node("valider", valider)\ng.add_edge("valider", "envoyer")\napp = g'
)


def noeuds_par_fil(releve) -> dict[str, set[str]]:
    sortie: dict[str, set[str]] = {}
    for a in releve.attentes:
        sortie.setdefault(a.fil, set()).add(a.noeud)
    return sortie


def verifier_verite(releve, verite) -> None:
    """Chaque fil attend les nœuds que LangGraph annonce ; un sous-graphe y ajoute le sien."""
    lus = noeuds_par_fil(releve)
    for fil, attendus in verite.items():
        interieur = {"confirmer"} if fil == "client-sous-graphe" else set()
        assert lus.get(fil, set()) == set(attendus) | interieur, fil
    assert releve.fils == len(verite) and releve.illisibles == 0


def depot(tmp_path, avant: str, apres: str, config: str = "") -> Path:
    racine = ecrire(tmp_path / "depot", {"agent.py": avant, **({"lgpact.toml": config} if config else {})})
    for commande in (
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "base"],
    ):
        subprocess.run(["git", "-C", str(racine), *commande], check=True)
    ecrire(racine, {"agent.py": apres})
    return racine


def lancer(racine, capsys, *options, source=BASE):
    code = main(["diff", "--base", "HEAD", str(racine), "--sans-reseau", "--threads", str(source), *options])
    return code, capsys.readouterr()


def comparer_json(racine, capsys, **k):
    code, sortie = lancer(racine, capsys, "--format", "json", **k)
    return code, json.loads(sortie.out)


def constats(rapport, code="LGA106"):
    return [c for c in rapport["constats"] if c["code"] == code]


# ------------------------------------------------------------------ lecture


def test_lit_ce_que_langgraph_annonce():
    releve = lire_fils(str(BASE))
    verifier_verite(releve, VERITE)
    humains = {a.fil for a in releve.attentes if a.humain}
    assert "client-en-pause" in humains
    assert not humains & {"client-en-panne", "client-arret-avant"}


def test_base_jamais_modifiee(tmp_path):
    copie = tmp_path / "fils.sqlite"
    copie.write_bytes(BASE.read_bytes())
    lire_fils(str(copie))
    assert copie.read_bytes() == BASE.read_bytes()


def test_langgraph_0_2_est_illisible_pas_silencieux(tmp_path):
    """Ses canaux portent le nom du nœud qui vient de finir : on ne devine pas le suivant."""
    point = {
        "v": 2,
        "channel_values": {"preparer": "preparer"},
        "channel_versions": {"preparer": "3", "start:preparer": "3"},
        "versions_seen": {"preparer": {"start:preparer": "2"}},
    }
    releve = lire_fils(str(base_json(tmp_path, {"a": point})))
    assert (releve.fils, releve.illisibles, releve.attentes) == (1, 1, [])


def test_etat_chiffre_est_illisible(tmp_path):
    chemin = base_json(tmp_path, {"a": {}})
    with sqlite3.connect(chemin) as c:
        c.execute("UPDATE checkpoints SET type = 'msgpack+aes', checkpoint = x'00ff'")
    assert lire_fils(str(chemin)).illisibles == 1


def base_json(tmp_path, points: dict[str, dict]) -> Path:
    chemin = tmp_path / "c.sqlite"
    with sqlite3.connect(chemin) as c:
        c.execute(
            "CREATE TABLE checkpoints (thread_id, checkpoint_ns, checkpoint_id, type, checkpoint, metadata)"
        )
        c.execute("CREATE TABLE writes (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel)")
        for fil, point in points.items():
            c.execute(
                "INSERT INTO checkpoints VALUES (?, '', '1', 'json', ?, '{}')", (fil, json.dumps(point))
            )
    return chemin


@pytest.mark.parametrize(
    ("octets", "attendu"),
    [
        (b"\x83\xa1a\x01\xa1b\xc0\xa1c\xc3", {"a": 1, "b": None, "c": True}),
        (b"\x93\xff\xcd\x01\x00\xcb\x3f\xf8\x00\x00\x00\x00\x00\x00", [-1, 256, 1.5]),
        (b"\xd9\x02ab", "ab"),
        (b"\xc4\x02ab", b"ab"),
        (b"\xd4\x01a", Etendu(b"a")),
        (b"\xc7\x03\x01abc", Etendu(b"abc")),
        (b"\xdc\x00\x01\x05", [5]),
        (b"\xde\x00\x01\x05\x06", {5: 6}),
    ],
)
def test_msgpack(octets, attendu):
    assert depaqueter(octets) == attendu


@pytest.mark.parametrize("octets", [b"\xa5ab", b"\xc1", b"\x01\x01", b"\x91" * 500, b"\xd9"])
def test_msgpack_invalide(octets):
    with pytest.raises(ValueError):
        module.decoder("msgpack", octets)


# ------------------------------------------------------------------ porte


def test_noeud_retire_compte_les_fils(tmp_path, capsys):
    code, rapport = comparer_json(depot(tmp_path, AGENT, RENOMME), capsys)
    (c,) = constats(rapport)
    # en-pause, rouvert, arret-apres, en-panne, repris-apres-renommage
    assert code == 1 and c["bloque"] and c["endroit"]["noeud"] == "valider"
    assert (c["details"]["fils"], c["details"]["humains"]) == (5, 3)


def test_migration_additive_garde_la_porte_ouverte(tmp_path, capsys):
    code, rapport = comparer_json(depot(tmp_path, AGENT, ADDITIF), capsys)
    assert code == 0 and not constats(rapport)
    assert {x["sort"] for x in rapport["fils"]["lignes"] if x["noeud"] == "valider"} == {"present"}


def test_derogation_lga101_ne_couvre_pas_des_fils_reels(tmp_path, capsys):
    config = '[[derogations]]\nregle = "LGA101"\nendroit = "valider"\njustification = "plus aucun fil"\n'
    code, rapport = comparer_json(depot(tmp_path, AGENT, RENOMME, config), capsys)
    assert [c["bloque"] for c in constats(rapport, "LGA101")] == [False]
    assert code == 1 and [c["bloque"] for c in constats(rapport)] == [True]


def test_fils_deja_perdus_avertissent(tmp_path, capsys):
    """Le nœud manque aussi dans la base : ce changement n'y est pour rien, mais les fils sont là."""
    code, rapport = comparer_json(depot(tmp_path, RENOMME, RENOMME + "\n# rien\n"), capsys)
    (c,) = constats(rapport)
    assert code == 0 and not c["bloque"] and c["details"]["sort"] == "deja_perdu"
    assert "de nouveau" in c["correction"]


def test_graphe_disparu(tmp_path, capsys):
    code, rapport = comparer_json(depot(tmp_path, AGENT, "x = 1\n"), capsys)
    assert code == 1 and {c["endroit"]["noeud"] for c in constats(rapport)} == {"valider", "envoyer"}


def test_noeuds_d_un_autre_agent_sont_dits(tmp_path, capsys):
    _, rapport = comparer_json(depot(tmp_path, AGENT, AGENT), capsys)
    (c,) = [c for c in constats(rapport, "LGA003") if c["details"].get("valeur") == "fils"]
    # jonction, voisin-fini, envois, sous-graphe : le sous-graphe et son parent ne font qu'un fil
    assert "4 fil(s)" in c["message"] and "« reunir »" in c["message"] and not c["bloque"]


def test_sans_option_rien_ne_change(tmp_path, capsys):
    racine = depot(tmp_path, AGENT, RENOMME)
    main(["diff", "--base", "HEAD", str(racine), "--sans-reseau", "--format", "json"])
    rapport = json.loads(capsys.readouterr().out)
    assert rapport["fils"] is None and not constats(rapport)


@pytest.mark.parametrize("format_", ["terminal", "markdown", "json", "sarif"])
@pytest.mark.parametrize("langue", ["fr", "en"])
def test_ni_contenu_ni_identifiant_dans_les_rapports(tmp_path, capsys, format_, langue):
    _, sortie = lancer(depot(tmp_path, AGENT, RENOMME), capsys, "--format", format_, "--lang", langue)
    assert "LGA106" in sortie.out and "CONTENU-PRIVE" not in sortie.out
    assert "client-" not in sortie.out


# ------------------------------------------------------------------ erreurs


@pytest.mark.parametrize(
    "source",
    [
        "postgresql://u:SECRET@127.0.0.1:1/x",
        "postgresq://u:SECRET@h/x",
        "mysql://u:SECRET@h/x",
        "u:SECRET@h",
        "postgresql://u:SECRET@[mauvais/x",
    ],
)
def test_l_adresse_n_est_jamais_affichee(tmp_path, capsys, source):
    pytest.importorskip("psycopg")
    code, sortie = lancer(depot(tmp_path, AGENT, AGENT), capsys, source=source)
    assert code == 2 and "SECRET" not in sortie.err + sortie.out


def test_variable_d_environnement(monkeypatch):
    monkeypatch.setenv("BASE_DES_FILS", str(BASE))
    assert lire_fils("env:BASE_DES_FILS").fils == len(VERITE)
    monkeypatch.delenv("BASE_DES_FILS")
    with pytest.raises(ErreurFils, match="BASE_DES_FILS"):
        lire_fils("env:BASE_DES_FILS")


def test_base_sans_checkpointer(tmp_path):
    vide = tmp_path / "vide.sqlite"
    sqlite3.connect(vide).close()
    with pytest.raises(ErreurFils, match="checkpoints"):
        lire_fils(str(vide))
    texte = tmp_path / "texte.sqlite"
    texte.write_text("ceci n'est pas une base" * 100)
    with pytest.raises(ErreurFils):
        lire_fils(str(texte))


# ------------------------------------------------------------------ contre un vrai LangGraph (CI)


def remplir_avec_langgraph(saver):
    sys.path.insert(0, str(DOSSIER))
    try:
        from generer import remplir
    finally:
        sys.path.remove(str(DOSSIER))
    return remplir(saver)


def test_sqlite_ecrit_par_langgraph(tmp_path):
    sqlite = pytest.importorskip("langgraph.checkpoint.sqlite")
    with sqlite.SqliteSaver.from_conn_string(str(tmp_path / "x.sqlite")) as saver:
        verite = remplir_avec_langgraph(saver)
        verifier_verite(lire_fils(str(tmp_path / "x.sqlite")), verite)  # l'agent garde la base ouverte


@pytest.mark.skipif(not os.environ.get("LGPACT_TEST_POSTGRES"), reason="demande une base Postgres jetable")
def test_postgres_ecrit_par_langgraph():
    from langgraph.checkpoint.postgres import PostgresSaver

    adresse = os.environ["LGPACT_TEST_POSTGRES"]
    with PostgresSaver.from_conn_string(adresse) as saver:
        saver.setup()
        verite = remplir_avec_langgraph(saver)
    verifier_verite(lire_fils(adresse), verite)
