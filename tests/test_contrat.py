"""Le contrat de l'agent : lecture, effets déclarés, données déclarées, LGA701 et LGA702."""

import json

from conftest import codes, ecrire

from lgpact.cli import main
from lgpact.config import charger

PG = 'PostgresSaver.from_conn_string("postgresql://localhost/db")'

# `entrepot.lancer` et `archive.pousser` : des noms que l'heuristique ne reconnaît pas.
AGENT = f"""
from langgraph.checkpoint.postgres import PostgresSaver

class Etat(TypedDict):
    question: str
    lignes: list
    email: str

def generer(etat):
    return {{}}

def valider(etat):
    entrepot.lancer(etat["question"])
    interrupt("ok ?")
    return {{}}

def archiver(etat):
    archive.pousser(etat["lignes"])
    return {{}}

g = StateGraph(Etat)
g.add_node("generer", generer)
g.add_node("valider", valider)
g.add_node("archiver", archiver)
g.add_edge(START, "generer")
g.add_edge("generer", "valider")
g.add_edge("generer", "archiver")
g.add_edge("valider", END)
g.add_edge("archiver", END)
app = g.compile(checkpointer={PG})
"""

CONTRAT = """
[contrat]
agent = "notes-de-frais"
objectif = "Répondre aux questions sur les notes de frais."
duree_fil_jours = 30

[[contrat.effets]]
appel = "entrepot.lancer"
description = "Requête facturée au volume lu"
sensible = true

[[contrat.effets]]
appel = "archive.pousser"
approbation = true
idempotent = false

[contrat.donnees]
cles_personnelles = ["question", "lignes"]
retention_jours = 30
traces_masquees = true

[contrat.evaluation]
jeu = "evals/cas.jsonl"
en_ci = true

[contrat.versions]
langgraph = "1.3"
"""


def de(constats, code):
    return [c for c in constats if c.code == code]


# --------------------------------------------------------------------------- lecture


def test_contrat_lu_dans_lgpact_toml(tmp_path):
    ecrire(tmp_path, {"lgpact.toml": CONTRAT})
    config = charger(tmp_path)
    contrat = config.contrat
    assert not config.erreurs
    assert contrat.agent == "notes-de-frais" and contrat.duree_fil_jours == 30
    assert [e.appel for e in contrat.effets] == ["entrepot.lancer", "archive.pousser"]
    lancer, pousser = contrat.effets
    assert (lancer.approbation, lancer.idempotent, lancer.sensible) == (None, None, True)
    assert (pousser.approbation, pousser.idempotent) == (True, False)
    assert contrat.donnees.cles_personnelles == ["question", "lignes"]
    assert contrat.donnees.retention_jours == 30 and contrat.donnees.traces_masquees
    assert contrat.evaluation.jeu == "evals/cas.jsonl" and contrat.evaluation.en_ci
    assert contrat.versions == {"langgraph": "1.3"}


def test_contrat_lu_dans_pyproject(tmp_path):
    ecrire(tmp_path, {"pyproject.toml": CONTRAT.replace("contrat", "tool.lgpact.contrat")})
    contrat = charger(tmp_path).contrat
    assert contrat.agent == "notes-de-frais" and len(contrat.effets) == 2


def test_sans_table_contrat_pas_de_contrat(tmp_path):
    ecrire(tmp_path, {"lgpact.toml": 'exclure = ["x/**"]\n'})
    assert charger(tmp_path).contrat is None


def test_effet_declare_correspond_a_la_fin_du_nom_pointe(tmp_path):
    ecrire(tmp_path, {"lgpact.toml": CONTRAT})
    contrat = charger(tmp_path).contrat
    assert contrat.effet("self.entrepot.lancer").appel == "entrepot.lancer"
    assert contrat.effet("entrepot.lancer").appel == "entrepot.lancer"
    assert contrat.effet("autre_entrepot.lancer") is None
    assert contrat.effet("entrepot.lancer_plus_tard") is None


def test_contrat_mal_forme_erreurs_de_configuration(tmp_path, capsys):
    ecrire(
        tmp_path,
        {
            "agent.py": AGENT,
            "lgpact.toml": """
[contrat]
duree_fil_jours = "trente"
budget = 3

[[contrat.effets]]
description = "sans appel"

[[contrat.effets]]
appel = "client.query"
aprobation = true
idempotent = "non"

[contrat.donnees]
cles_personnelles = "question"
retention_jours = 0
""",
        },
    )
    erreurs = " ; ".join(charger(tmp_path).erreurs)
    for morceau in (
        "[contrat].duree_fil_jours doit être un nombre entier de jours",
        "clé inconnue « budget » dans [contrat]",
        "[[contrat.effets]] n° 1 n'a pas de champ `appel`",
        "clé inconnue « aprobation » dans [[contrat.effets]] n° 2",
        "[[contrat.effets]] n° 2.idempotent doit être true ou false",
        "[contrat.donnees].cles_personnelles doit être une liste de noms de clés",
        "[contrat.donnees].retention_jours doit être supérieur à zéro",
    ):
        assert morceau in erreurs
    assert main(["check", str(tmp_path), "--sans-dependances"]) == 2
    assert "lgpact.toml" in capsys.readouterr().err


# --------------------------------------------------------------------------- effets déclarés


def test_sans_contrat_les_noms_inconnus_ne_sont_pas_des_effets(projet):
    _, constats = projet({"agent.py": AGENT})
    assert not {"LGA201", "LGA203", "LGA204", "LGA701", "LGA702"} & set(codes(constats))


def test_lga201_effet_declare_avant_interrupt(projet):
    _, constats = projet({"agent.py": AGENT, "lgpact.toml": CONTRAT})
    (c,) = de(constats, "LGA201")
    assert c.endroit.noeud == "valider" and c.details["appels"] == ["entrepot.lancer"] and c.bloque


def test_lga203_idempotent_false_attend_une_cle(projet):
    _, constats = projet({"agent.py": AGENT, "lgpact.toml": CONTRAT})
    (c,) = de(constats, "LGA203")  # `entrepot.lancer` ne dit rien de l'idempotence : pas de constat
    assert c.endroit.noeud == "archiver" and "non idempotent" in c.message


def test_lga203_negatif_cle_visible_ou_idempotent_true(projet):
    avec_cle = AGENT.replace(
        'archive.pousser(etat["lignes"])', 'archive.pousser(etat["lignes"], idempotency_key=etat["question"])'
    )
    _, constats = projet({"agent.py": avec_cle, "lgpact.toml": CONTRAT})
    assert not de(constats, "LGA203")
    _, constats = projet(
        {"agent.py": AGENT, "lgpact.toml": CONTRAT.replace("idempotent = false", "idempotent = true")}
    )
    assert not de(constats, "LGA203")


def test_lga203_idempotent_true_leve_le_constat_de_l_heuristique(projet):
    agent = AGENT.replace("archive.pousser(", "requests.post(")
    _, constats = projet({"agent.py": agent})
    assert de(constats, "LGA203")
    contrat = '[[contrat.effets]]\nappel = "requests.post"\nidempotent = true\n'
    _, constats = projet({"agent.py": agent, "lgpact.toml": contrat})
    assert not de(constats, "LGA203")


def test_lga204_approbation_true_sans_interruption_en_amont(projet):
    _, constats = projet({"agent.py": AGENT, "lgpact.toml": CONTRAT})
    (c,) = de(constats, "LGA204")
    assert c.endroit.noeud == "archiver" and c.details["appel"] == "archive.pousser"


def test_lga204_negatif_interruption_en_amont_ou_approbation_false(projet):
    en_aval = AGENT.replace('g.add_edge("generer", "archiver")', "").replace(
        'g.add_edge("valider", END)', 'g.add_edge("valider", "archiver")'
    )
    _, constats = projet({"agent.py": en_aval, "lgpact.toml": CONTRAT})
    assert not de(constats, "LGA204")
    _, constats = projet(
        {"agent.py": AGENT, "lgpact.toml": CONTRAT.replace("approbation = true", "approbation = false")}
    )
    assert not de(constats, "LGA204")


def test_effet_declare_dans_une_fonction_appelee_par_le_noeud(projet):
    agent = AGENT.replace(
        'def valider(etat):\n    entrepot.lancer(etat["question"])',
        'def lancer(q):\n    return entrepot.lancer(q)\n\ndef valider(etat):\n    lancer(etat["question"])',
    )
    _, constats = projet({"agent.py": agent, "lgpact.toml": CONTRAT})
    (c,) = de(constats, "LGA201")
    assert "via `lancer`" in c.message


# --------------------------------------------------------------------------- LGA701, LGA702


def test_lga701_effet_reconnu_mais_absent_du_contrat(projet):
    agent = AGENT.replace("return {}\n\ndef valider", "requests.post(URL)\n    return {}\n\ndef valider", 1)
    _, constats = projet({"agent.py": agent, "lgpact.toml": CONTRAT})
    (c,) = de(constats, "LGA701")
    assert c.details["appel"] == "requests.post" and c.endroit.noeud == "generer" and not c.bloque


def test_lga701_negatif_sans_contrat_ou_effet_declare(projet):
    agent = AGENT.replace("return {}\n\ndef valider", "requests.post(URL)\n    return {}\n\ndef valider", 1)
    _, constats = projet({"agent.py": agent})
    assert not de(constats, "LGA701")
    _, constats = projet(
        {"agent.py": agent, "lgpact.toml": CONTRAT + '\n[[contrat.effets]]\nappel = "requests.post"\n'}
    )
    assert not de(constats, "LGA701")


def test_lga702_effet_declare_introuvable(projet):
    _, constats = projet(
        {"agent.py": AGENT, "lgpact.toml": CONTRAT + '\n[[contrat.effets]]\nappel = "client.query"\n'}
    )
    (c,) = de(constats, "LGA702")
    assert c.details["appel"] == "client.query" and c.endroit.fichier == "lgpact.toml" and not c.bloque


def test_lga702_negatif_appel_present_hors_des_noeuds(projet):
    # L'appel vit dans un outil que lgpact ne lit pas comme un nœud : il existe, le contrat n'est pas périmé.
    _, constats = projet(
        {
            "agent.py": AGENT,
            "outils.py": "def lancer_sql(sql):\n    return client.query(sql)\n",
            "lgpact.toml": CONTRAT + '\n[[contrat.effets]]\nappel = "client.query"\n',
        }
    )
    assert not de(constats, "LGA702")


# --------------------------------------------------------------------------- données déclarées


def test_lga301_cles_declarees_et_elles_seules(projet):
    _, constats = projet({"agent.py": AGENT})
    assert [c.endroit.cle for c in de(constats, "LGA301")] == ["email"]  # sans contrat : par le nom
    _, constats = projet({"agent.py": AGENT, "lgpact.toml": CONTRAT})
    assert sorted(c.endroit.cle for c in de(constats, "LGA301")) == ["lignes", "question"]
    assert all("déclarée" in c.message for c in de(constats, "LGA301"))


def test_lga301_negatif_liste_declaree_vide(projet):
    vide = CONTRAT.replace('cles_personnelles = ["question", "lignes"]', "cles_personnelles = []")
    _, constats = projet({"agent.py": AGENT, "lgpact.toml": vide})
    assert not de(constats, "LGA301")


JOURNAUX = """
import logging

logger = logging.getLogger(__name__)

def tracer(etat, rows):
    logger.info("question %s", etat["question"])
    logger.info("lignes %s", rows)
"""


def test_lga304_cles_declarees_et_elles_seules(projet):
    _, constats = projet({"agent.py": AGENT, "journaux.py": JOURNAUX})
    assert [c.details["valeur"] for c in de(constats, "LGA304")] == ["rows"]  # sans contrat : par le nom
    _, constats = projet({"agent.py": AGENT, "journaux.py": JOURNAUX, "lgpact.toml": CONTRAT})
    assert [c.details["valeur"] for c in de(constats, "LGA304")] == ["question"]


TRACES = {".env.example": "LANGSMITH_TRACING=true\n"}


def test_lga303_bloquant_si_traces_masquees_declarees(projet):
    _, constats = projet({"agent.py": AGENT, **TRACES})
    assert not de(constats, "LGA303")[0].bloque
    _, constats = projet({"agent.py": AGENT, **TRACES, "lgpact.toml": CONTRAT})
    (c,) = de(constats, "LGA303")
    assert c.bloque and "contrat" in c.message


def test_lga303_negatif_masquage_configure_ou_gravite_surchargee(projet):
    masque = {".env.example": "LANGSMITH_TRACING=true\nLANGSMITH_HIDE_INPUTS=true\n"}
    _, constats = projet({"agent.py": AGENT, **masque, "lgpact.toml": CONTRAT})
    assert not de(constats, "LGA303")
    surcharge = '[gravites]\nLGA303 = "avertissement"\n' + CONTRAT
    _, constats = projet({"agent.py": AGENT, **TRACES, "lgpact.toml": surcharge})
    assert not de(constats, "LGA303")[0].bloque


def test_le_contrat_ne_vaut_pas_preuve_de_purge(projet):
    # `retention_jours` au contrat est une intention : LGA302 cherche toujours la purge dans le projet.
    _, constats = projet({"agent.py": AGENT, "lgpact.toml": CONTRAT})
    assert de(constats, "LGA302")
    en_pyproject = CONTRAT.replace("contrat", "tool.lgpact.contrat")
    p, _ = projet({"pyproject.toml": en_pyproject + "\n[tool.autre]\nx = 1\n"})
    assert not p.purge


def plateforme(minutes: int) -> dict[str, str]:
    return {
        "langgraph.json": json.dumps(
            {
                "graphs": {"agent": "./agent.py:app"},
                "checkpointer": {"ttl": {"strategy": "delete", "default_ttl": minutes}},
            }
        )
    }


def test_lga302_retention_plus_courte_que_la_duree_d_un_fil(projet):
    _, constats = projet({"agent.py": AGENT, **plateforme(7 * 1440), "lgpact.toml": CONTRAT})
    (c,) = de(constats, "LGA302")
    assert c.endroit.fichier == "langgraph.json" and c.bloque
    assert c.details == {"retention_jours": 7.0, "duree_fil_jours": 30}


def test_lga302_negatif_retention_suffisante_ou_sans_contrat(projet):
    _, constats = projet({"agent.py": AGENT, **plateforme(7 * 1440)})
    assert not de(constats, "LGA302")
    _, constats = projet({"agent.py": AGENT, **plateforme(30 * 1440), "lgpact.toml": CONTRAT})
    assert not de(constats, "LGA302")


def test_lga302_retention_declaree_plus_courte_que_la_duree_d_un_fil(projet):
    court = CONTRAT.replace("retention_jours = 30", "retention_jours = 7")
    # Une purge observable : avec `retention_jours`, une fonction que rien n'appelle ne compterait pas.
    purge = {
        "purge.py": "def purger(checkpointer, i):\n    checkpointer.delete_thread(i)\n\npurger(cp, 'a')\n"
    }
    _, constats = projet({"agent.py": AGENT, **purge, "lgpact.toml": court})
    (c,) = de(constats, "LGA302")
    assert c.endroit.fichier == "lgpact.toml" and "7 jour(s)" in c.message
    _, constats = projet({"agent.py": AGENT, **purge, "lgpact.toml": CONTRAT})
    assert not de(constats, "LGA302")


# --------------------------------------------------------------------------- évaluation déclarée


def test_lga601_jeu_declare_introuvable(projet):
    _, constats = projet({"agent.py": AGENT, "lgpact.toml": CONTRAT})
    (c,) = de(constats, "LGA601")
    assert "evals/cas.jsonl" in c.message


def test_lga602_jeu_declare_en_ci(projet):
    jeu = {"evals/cas.jsonl": "{}\n"}
    _, constats = projet({"agent.py": AGENT, **jeu, "lgpact.toml": CONTRAT})
    assert not de(constats, "LGA601") and "aucune CI" in de(constats, "LGA602")[0].message
    ci = {".github/workflows/ci.yml": "steps:\n  - run: python lancer.py evals/cas.jsonl\n"}
    _, constats = projet({"agent.py": AGENT, **jeu, **ci, "lgpact.toml": CONTRAT})
    assert not de(constats, "LGA601") and not de(constats, "LGA602")
