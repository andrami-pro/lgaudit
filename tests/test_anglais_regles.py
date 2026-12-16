"""Les messages des constats en anglais : chaque famille de règles, sans un mot de français.

Les scénarios sont ceux des tests français (`test_contrat_durci.py`, `essai/projet.py`) : seule la
langue change. Le repère `Effet du contrat : …` que LGA605 cite reste en français, un programme le lit.
"""

from __future__ import annotations

import itertools
import re

import pytest
from conftest import ecrire
from essai.projet import GRAPHE as GRAPHE_OUTILS
from essai.projet import HITL, assistant
from test_agents_prefabriques import ENTETE as AGENTS
from test_agents_prefabriques import HITL as VALIDATION
from test_contrat_durci import CONTRAT, GRAPHE, SANS_PURGE, SAUTE, TRACES, agent, avec_appel

from lgpact.config import charger
from lgpact.langue import choisir
from lgpact.projet import lire_projet
from lgpact.regles import auditer, finaliser

FRANCAIS = re.compile(r"[éèêëàâîïôûùçœÉÈÀÇ«»]| [:;]")
REPERE = "Effet du contrat : "


@pytest.fixture(autouse=True)
def anglais():
    choisir("en")
    yield
    choisir("fr")


@pytest.fixture
def auditer_(tmp_path):
    """auditer_({"agent.py": "..."}) -> (Projet, constats) ; chaque appel dans un dossier neuf."""
    rang = itertools.count()

    def fabriquer(fichiers: dict[str, str]):
        dossier = ecrire(tmp_path / f"essai{next(rang)}", fichiers)
        config = charger(dossier)
        p = lire_projet(dossier, config)
        return p, finaliser(auditer(p, config), config)

    return fabriquer


def de(constats, code):
    return [c for c in constats if c.code == code]


def sans_francais(constats) -> None:
    for c in constats:
        for texte in (c.message.replace(REPERE, ""), c.endroit.texte()):
            assert not FRANCAIS.search(texte), f"{c.code} : {texte}"


# --------------------------------------------------------------------------- rejeu


ETAT = "class Etat(TypedDict):\n    montant: int\n"


def test_lga201_et_lga202_en_anglais(auditer_):
    graphe = (
        ETAT
        + """
def payer_et_valider(etat):
    stripe_client.charge(etat["montant"])
    decision = interrupt("ok?")
    return {}

g = StateGraph(Etat)
g.add_node("payer", payer_et_valider)
g.add_edge(START, "payer")
g.add_edge("payer", END)
app = g.compile()
"""
    )
    _, constats = auditer_({"agent.py": graphe})
    (c,) = de(constats, "LGA201")
    assert c.message.startswith("Node “payer” calls `stripe_client.charge` (payment) before `interrupt()`")
    assert c.message.endswith(": on resume, the node restarts from the top and these calls run again.")
    (c,) = de(constats, "LGA202")
    assert c.message == "Graph “g” interrupts (payer) but `compile()` gets no checkpointer."
    assert c.endroit.texte() == f"agent.py:{c.endroit.ligne} · graph g"
    sans_francais(constats)


def test_lga203_et_lga204_en_anglais(auditer_):
    _, constats = auditer_(agent(SAUTE))
    (c,) = de(constats, "LGA204")
    assert c.message.startswith("Node “executer” triggers `client.query`")
    assert "but the contract requires approval for `client.query`" in c.message
    assert "(path without an interrupt: START → generer → executer)." in c.message
    _, constats2 = auditer_(
        agent(avec_appel('    travail = client.query(etat["sql"], idempotency_key=None)\n'))
    )
    (c,) = de(constats2, "LGA203")
    assert "whose idempotency key is null (`idempotency_key=None` is `None` or an empty string)" in c.message
    assert c.message.endswith(", but the contract declares `client.query` non-idempotent.")
    assert c.details["cle"] == "nulle"  # valeur machine : ne change pas de langue
    sans_francais(constats + constats2)


# --------------------------------------------------------------------------- données


def test_lga301_lga302_lga305_en_anglais(auditer_):
    _, constats = auditer_(agent(persistance=SANS_PURGE, **TRACES))
    assert {c.endroit.cle for c in de(constats, "LGA301")} == {"question", "sql", "lignes"}
    c = next(c for c in de(constats, "LGA301") if c.endroit.cle == "sql")
    assert c.message.startswith("State key “sql” (Etat) is declared personal data by the contract")
    (c,) = de(constats, "LGA302")
    assert (
        "uses a persistent checkpointer (" in c.message and ", passed at src/agent/principal.py" in c.message
    )
    assert "the contract declares a retention of 30 day(s), but no observable purge was found" in c.message
    (c,) = de(constats, "LGA305")
    assert c.message.startswith("Node “approuver” passes “question”, “sql” to `interrupt()`")
    assert c.message.endswith(", but the contract declares masked traces.")
    sans_francais(constats)


def test_lga302_sans_contrat_et_fonction_de_purge_jamais_appelee(auditer_):
    sans_mot = SANS_PURGE.replace("RETENTION_JOURS = 30\n", "")
    _, constats = auditer_(agent(persistance=sans_mot, contrat=None))
    (c,) = de(constats, "LGA302")
    assert c.message.endswith("and no retention or purge policy was found in the project.")
    jamais = SANS_PURGE.replace(
        "def ouvrir_checkpointer", "def purger(c):\n    c.delete_thread(1)\n\ndef ouvrir_checkpointer"
    )
    _, constats2 = auditer_(agent(persistance=jamais))
    (c,) = de(constats2, "LGA302")
    assert "(a purge function exists, `purger`, src/agent/persistance.py:" in c.message
    sans_francais(constats + constats2)


def test_lga302_retention_plus_courte_que_le_fil(auditer_):
    court = CONTRAT.replace("retention_jours = 30", "retention_jours = 3")
    _, constats = auditer_(agent(contrat=court))
    c = next(c for c in de(constats, "LGA302") if "thread duration" in c.message)
    assert c.message == (
        "The contract declares a retention of 3 day(s), shorter than the thread duration (7 days): "
        "a paused thread would be purged before it resumes."
    )
    sans_francais(constats)


def test_lga303_et_lga304_en_anglais(auditer_):
    journal = GRAPHE.replace(
        "def generer(etat):\n", 'def generer(etat):\n    logging.info("q %s", etat["question"])\n'
    )
    _, constats = auditer_(agent(journal, **{".env.example": "LANGSMITH_TRACING=true\n"}))
    (c,) = de(constats, "LGA303")
    assert c.message.startswith("Tracing is enabled or planned (LANGSMITH_TRACING")
    assert c.message.endswith("without masking inputs and outputs, but the contract declares masked traces.")
    (c,) = de(constats, "LGA304")
    assert (
        c.message
        == "A log or trace writes “question” as is, unhashed: the contract declares this key personal data."
    )
    sans_francais(constats)


def test_lga003_checkpointer_non_identifie_en_anglais(auditer_):
    fichiers = agent(persistance=SANS_PURGE)
    fichiers["src/agent/principal.py"] = "def main():\n    return None\n"
    _, constats = auditer_(fichiers)
    (c,) = de(constats, "LGA003")
    assert c.message.startswith(
        "Unidentified checkpointer: graph “construire.g” is compiled with `checkpointer`"
    )
    assert c.message.endswith("Retention (LGA302) and persisted data (LGA301) are not checked on it.")
    sans_francais(constats)


# --------------------------------------------------------------------------- outils


def contrat_outil(nom: str = "envoyer_email", champs: str = "approbation = true\nidempotent = false") -> str:
    return f'[contrat]\nobjectif = "x"\n\n[[contrat.effets]]\noutil = "{nom}"\n{champs}\n'


def test_outils_lga204_lga203_lga003_lga702_en_anglais(auditer_):
    tous = []
    _, constats = auditer_(assistant())
    (c,) = [c for c in de(constats, "LGA203") if c.endroit.fichier == "src/assistant/outils.py"]
    assert c.message.startswith("Tool `envoyer_email` has a side effect (`requests.post`, send)")
    assert (
        "but the contract declares the tool `envoyer_email` non-idempotent (tool run by “relecture”)"
        in c.message
    )
    tous += constats

    ouvert = GRAPHE_OUTILS.replace(
        'if appel["name"] not in ["envoyer_email"]:', 'if appel["name"] == "envoyer_email":'
    )
    _, constats = auditer_(assistant(ouvert))
    (c,) = [c for c in de(constats, "LGA204") if c.endroit.fichier == HITL]
    assert c.message.startswith("Node “relecture” runs the tool `envoyer_email` without human approval")
    assert "but the contract requires approval for the tool `envoyer_email`:" in c.message
    tous += constats

    illisible = GRAPHE_OUTILS.replace('if appel["name"] not in ["envoyer_email"]:', "if sans_risque(appel):")
    _, constats = auditer_(assistant(illisible))
    (c,) = [c for c in de(constats, "LGA003") if c.endroit.fichier == HITL]
    assert c.message.startswith("Tool not verified: ") and c.message.endswith("LGA204 could not decide.")
    tous += constats

    _, constats = auditer_(assistant(contrat=contrat_outil("archiver")))
    (c,) = de(constats, "LGA003")
    assert c.message.startswith("Declared side effect not verified: the tool `archiver` exists in the code")
    tous += constats

    appel = '[contrat]\nobjectif = "x"\n\n[[contrat.effets]]\nappel = "requests.delete"\napprobation = true\n'
    _, constats = auditer_(assistant(contrat=appel))
    (c,) = de(constats, "LGA003")
    assert c.message.startswith("Declared side effect not verified: `requests.delete` exists in the code")
    assert "It sits in the body of the tool `archiver`, which no node runs in a readable way." in c.message
    tous += constats

    _, constats = auditer_(assistant(contrat=contrat_outil("inexistant")))
    (c,) = de(constats, "LGA702")
    assert c.message == (
        "The contract declares the tool `inexistant`, but no tool by that name is defined or referenced in the code."
    )
    tous += constats
    sans_francais(tous)


# --------------------------------------------------------------------------- hygiène, présence, non audité

HYGIENE = """
class Etat(TypedDict):
    x: str

def a(etat):
    return {}

def b(etat):
    return {}

def orphelin(etat):
    return {}

g = StateGraph(Etat)
g.add_node("a", a)
g.add_node("b", b)
g.add_node("orphelin", orphelin)
g.add_edge(START, "a")
g.add_edge("a", "b")
g.add_edge("b", "a")
g.add_edge("orphelin", END)
app = g.compile()
"""

CONDITIONNELLE = """
class Etat(TypedDict):
    x: str

def a(etat):
    return {}

def route(etat):
    return "a"

g = StateGraph(Etat)
g.add_node("a", a)
g.add_edge(START, "a")
g.add_conditional_edges("a", route)
app = g.compile()
"""


def test_hygiene_et_presence_en_anglais(auditer_):
    modele = "from langchain_openai import ChatOpenAI\n\nllm = ChatOpenAI(model='x')\n"
    _, constats = auditer_({"agent.py": HYGIENE, "llm.py": modele})
    assert de(constats, "LGA401")[0].message == (
        "Loop a ↔ b with no counter in the state and no numeric comparison in the routing."
    )
    assert (
        de(constats, "LGA405")[0].message
        == "Graph “g” contains a loop and no `recursion_limit` is set in the project."
    )
    assert de(constats, "LGA402")[0].message == "Node “orphelin” cannot be reached from START by any path."
    assert {c.message for c in de(constats, "LGA403")} == {
        "No path leads from node “a” to END.",
        "No path leads from node “b” to END.",
    }
    assert de(constats, "LGA601")[0].message.startswith("No eval set found (evals/ folder")
    assert de(constats, "LGA603")[0].message == "No LangSmith, Langfuse or OpenTelemetry configuration found."
    assert (
        de(constats, "LGA604")[0].message
        == "`ChatOpenAI(...)` instantiated directly: the provider is hardcoded."
    )
    _, constats2 = auditer_({"agent.py": CONDITIONNELLE, "evals/test_eval.py": "def test(): pass\n"})
    (c,) = de(constats2, "LGA404")
    assert c.message.startswith("The conditional edge from “a” (`route`) has neither a `path_map` nor")
    (c,) = de(constats2, "LGA602")
    assert c.message.endswith("but the project has no CI.")
    sans_francais(constats + constats2)


def test_lga605_et_lga601_du_contrat_en_anglais(auditer_):
    fichiers = agent(contrat=CONTRAT + '\n[contrat.evaluation]\njeu = "evals/absent"\n')
    del fichiers["evals/contrat/tasks/approuve-une-fois/Task.md"]
    _, constats = auditer_(fichiers)
    (c,) = de(constats, "LGA605")
    assert c.message == (
        "The side effect `client.query` (approval required and idempotency key expected by the contract) has no "
        "evaluation: no `Task.md` under `evals/*/tasks/` names it (expected line: `Contract effect: client.query`)."
    )
    (c,) = de(constats, "LGA601")
    assert c.message == "The eval set declared in the contract (`evals/absent`) cannot be found."
    sans_francais(constats)


def test_non_audite_en_anglais(auditer_):
    prefabrique = (
        "from langgraph.prebuilt import create_react_agent\n\nb = create_react_agent('m', ailleurs)\n"
    )
    fonctionnel = (
        "from langgraph.func import entrypoint, task\n\n@task\ndef t(x):\n    return x\n\n"
        "@entrypoint()\ndef flux(x):\n    return t(x)\n"
    )
    _, constats = auditer_({"a.py": prefabrique, "b.py": fonctionnel})
    messages = sorted(c.message for c in de(constats, "LGA003"))
    assert messages == [
        "Agent read in part: `b` (`create_react_agent`): some tools could not be tied to a function of the "
        "project (`ailleurs`).",
        "LangGraph Functional API (`@task` t, `@entrypoint` flux): side effects, interrupts and the "
        "checkpointer of these functions are not read.",
    ]
    sans_francais(constats)


def test_agents_prefabriques_en_anglais(auditer_):
    code = (
        'a = create_agent("m", [send_email], middleware=[HumanInTheLoopMiddleware(interrupt_on={"sendEmail": True}),'
        " Maison()])\n"
        'b = create_agent("m", [send_email], middleware=[HumanInTheLoopMiddleware(interrupt_on={"sendEmail": True})])\n'
        f'c = create_agent("m", [send_email], {VALIDATION})\nd = create_agent("m", [send_email])\n'
    )
    _, constats = auditer_({"agent.py": AGENTS + code})
    messages = {c.code: c.message for c in constats}
    assert messages["LGA202"].startswith("Agent `c` pauses (`interrupt_on` (send_email))")
    assert "its tool is named `send_email`" in messages["LGA205"]
    assert messages["LGA204"].startswith("Agent `d` runs the tool `send_email`")
    assert "the `Maison` middleware may ask for approval" in messages["LGA003"]
    sans_francais(constats)


# --------------------------------------------------------------------------- dérogations et configuration


def test_derogations_en_anglais(auditer_):
    toml = (
        '[[derogations]]\nregle = "LGA999"\njustification = "x"\n\n'
        '[[derogations]]\nregle = "LGA402"\nendroit = "*"\n\n'
        '[[derogations]]\nregle = "LGA402"\nendroit = "ailleurs.py"\njustification = "x"\n'
    )
    _, constats = auditer_({"agent.py": HYGIENE, "lgpact.toml": toml})
    assert sorted(c.message for c in de(constats, "LGA001")) == [
        "Waiver LGA402 @ * has no justification: it is not applied.",
        "Waiver for an unknown rule “LGA999”.",
    ]
    assert de(constats, "LGA002")[0].message == "Waiver LGA402 @ ailleurs.py covers no finding."
    sans_francais(constats)


@pytest.mark.parametrize(
    ("toml", "erreur"),
    [
        ('[gravites]\nLGA201 = "fatal"\n', "lgpact.toml: unknown severity “fatal” for LGA201"),
        ("[contrat]\nagent = 3\n", "lgpact.toml: [contrat].agent must be a string"),
        ("[contrat]\nduree_fil_jours = 0\n", "[contrat].duree_fil_jours must be greater than zero"),
        ("[contrat]\ninconnue = 1\n", "unknown key “inconnue” in [contrat]"),
        (
            '[contrat]\n[[contrat.effets]]\ndescription = "x"\n',
            "[[contrat.effets]] #1 has neither an `appel` nor an `outil` field",
        ),
        (
            '[contrat]\n[[contrat.effets]]\nappel = "a"\noutil = "b"\n',
            "sets both `appel` and `outil`: declare an effect with one or the other",
        ),
        (
            '[contrat]\n[[contrat.effets]]\noutil = "b"\n[[contrat.effets]]\noutil = "b"\n',
            "[[contrat.effets]] #2: tool “b” is declared twice",
        ),
        (
            "[contrat.donnees]\ncles_personnelles = [1]\n",
            "[contrat.donnees].cles_personnelles must be a list of key names",
        ),
    ],
)
def test_erreurs_de_configuration_en_anglais(tmp_path, toml, erreur):
    ecrire(tmp_path, {"lgpact.toml": toml})
    erreurs = charger(tmp_path).erreurs
    assert any(erreur in e for e in erreurs), erreurs
    assert not any(FRANCAIS.search(e) for e in erreurs), erreurs


def test_toml_invalide_en_anglais(tmp_path):
    ecrire(tmp_path, {"lgpact.toml": "[contrat\n"})
    with pytest.raises(ValueError, match=r"lgpact.toml: invalid TOML"):
        charger(tmp_path)
    with pytest.raises(FileNotFoundError, match="configuration file not found: "):
        charger(tmp_path, tmp_path / "absent.toml")
