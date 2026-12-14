"""Famille données personnelles : LGA301 à LGA304."""

from conftest import codes

from lgaudit.config import Configuration


def agent(cles: str, checkpointer: str) -> str:
    return f"""
from langgraph.checkpoint.postgres import PostgresSaver

class Etat(TypedDict):
{cles}

def n(etat):
    return {{}}

g = StateGraph(Etat)
g.add_node("n", n)
g.add_edge(START, "n")
g.add_edge("n", END)
app = g.compile(checkpointer={checkpointer})
"""


PG = 'PostgresSaver.from_conn_string("postgresql://localhost/db")'


def test_lga301_cle_personnelle_persistee(projet):
    _, constats = projet({"agent.py": agent("    salaire_brut: float\n    question: str", PG)})
    c = next(c for c in constats if c.code == "LGA301")
    assert c.endroit.cle == "salaire_brut"
    assert "LGA302" in codes(constats)


def test_lga301_liste_extensible(projet):
    conf = Configuration(cles_sensibles=["matricule"])
    _, constats = projet({"agent.py": agent("    matricule_agent: str", PG)}, conf)
    assert "LGA301" in codes(constats)


def test_lga301_lga302_negatif_purge_detectee(projet):
    _, constats = projet(
        {
            "agent.py": agent("    email: str", PG),
            "purge.py": "def purger(checkpointer, ids):\n    for i in ids:\n        checkpointer.delete_thread(i)\n",
        }
    )
    assert "LGA301" not in codes(constats)
    assert "LGA302" not in codes(constats)


def test_lga301_negatif_checkpointer_memoire(projet):
    _, constats = projet({"agent.py": agent("    date_naissance: str", "InMemorySaver()")})
    assert "LGA301" not in codes(constats) and "LGA302" not in codes(constats)


def test_lga302_plateforme_sans_ttl(projet):
    _, constats = projet(
        {
            "agent.py": agent("    question: str", "None"),
            "langgraph.json": '{"graphs": {"agent": "./agent.py:app"}}',
        }
    )
    assert "LGA302" in codes(constats)


def test_lga302_negatif_plateforme_avec_ttl(projet):
    _, constats = projet(
        {
            "agent.py": agent("    question: str", "None"),
            "langgraph.json": '{"graphs": {"agent": "./agent.py:app"}, "checkpointer": {"ttl": {"default_ttl": 43200}}}',
        }
    )
    assert "LGA302" not in codes(constats)


def test_lga303_traces_sans_masquage(projet):
    _, constats = projet(
        {
            "agent.py": agent("    question: str", "InMemorySaver()"),
            ".env.example": "LANGSMITH_TRACING=true\nLANGSMITH_API_KEY=\n",
        }
    )
    assert "LGA303" in codes(constats)


def test_lga303_negatif_masquage(projet):
    _, constats = projet(
        {
            "agent.py": agent("    question: str", "InMemorySaver()"),
            ".env.example": "LANGSMITH_TRACING=true\nLANGSMITH_HIDE_INPUTS=true\nLANGSMITH_HIDE_OUTPUTS=true\n",
        }
    )
    assert "LGA303" not in codes(constats)


def test_lga304_resultat_brut_journalise(projet):
    _, constats = projet(
        {
            "agent.py": agent("    question: str", "InMemorySaver()"),
            "audit.py": "import logging\nlog = logging.getLogger()\n\ndef tracer(rows):\n    log.info('résultat %s', rows)\n",
        }
    )
    c = next(c for c in constats if c.code == "LGA304")
    assert c.endroit.fichier == "audit.py"


def test_lga304_negatif_empreinte(projet):
    _, constats = projet(
        {
            "agent.py": agent("    question: str", "InMemorySaver()"),
            "audit.py": "import hashlib, logging\nlog = logging.getLogger()\n\n"
            "def tracer(rows):\n    log.info('résultat %s (%d lignes)', hashlib.sha256(repr(rows).encode()).hexdigest(), len(rows))\n",
        }
    )
    assert "LGA304" not in codes(constats)
