"""LGA201 et LGA202 ne bloquent pas du code correct, et continuent de bloquer ce qui ne l'est pas."""

import pytest
from conftest import ENTETE, codes

NOEUD = """
class Etat(TypedDict, total=False):
    montant: int

{avant}
def valider(etat):
    {appel}
    interrupt("ok ?")
    return {{}}

g = StateGraph(Etat)
g.add_node("valider", valider)
g.add_edge(START, "valider")
g.add_edge("valider", END)
"""
COMPILE = "app = g.compile(checkpointer=InMemorySaver())\n"
TACHE = "import requests\nfrom langgraph.func import task\n"


def agent(avant: str, appel: str, fin: str = COMPILE) -> str:
    return ENTETE + NOEUD.format(avant=avant, appel=appel) + fin


def lga201(projet, avant: str, appel: str) -> bool:
    _, constats = projet({"agent.py": agent(avant, appel)})
    return "LGA201" in codes(constats)


# --------------------------------------------------------------------------- LGA201 : @task

COBRAR = '\ndef cobrar(m):\n    return requests.post("https://x.invalid", json=m).text\n'


@pytest.mark.parametrize(
    "avant, appel",
    [
        (TACHE + "@task" + COBRAR, 'cobrar(etat["montant"]).result()'),
        (TACHE + "@task" + COBRAR, 'cobrar(etat["montant"])'),
        (TACHE + '@task(name="c")' + COBRAR, 'cobrar(etat["montant"]).result()'),
        (TACHE + "@task" + COBRAR.replace("cobrar", "send_email"), 'send_email(etat["montant"]).result()'),
        (TACHE + "@task" + COBRAR + "\ndef aide(m):\n    return cobrar(m).result()\n", "aide(1)"),
    ],
)
def test_lga201_negatif_effet_dans_une_tache(projet, avant, appel):
    _, constats = projet({"agent.py": agent(avant, appel)})
    assert "LGA201" not in codes(constats) and "LGA003" not in codes(constats)
    assert "LGA203" in codes(constats)  # l'effet reste vu : une nouvelle tentative peut le répéter


@pytest.mark.parametrize(
    "avant, appel",
    [
        (TACHE + COBRAR, 'cobrar(etat["montant"])'),  # sans @task
        ("import requests\nfrom celery import task\n@task" + COBRAR, "cobrar(1)"),  # une autre @task
        (TACHE + "@task" + COBRAR, 'requests.post("https://x.invalid"); cobrar(1)'),
        (
            TACHE + '@task\ndef t(m):\n    requests.post("https://x.invalid")\n    return interrupt(m)\n',
            "t(1)",
        ),
        (TACHE + 'def aide():\n    requests.post("https://x.invalid")\n    interrupt("?")\n', "aide()"),
    ],
)
def test_lga201_effet_rejoue_malgre_une_tache(projet, avant, appel):
    assert lga201(projet, avant, appel)


# --------------------------------------------------------------------------- LGA201 : calculs purs


@pytest.mark.parametrize(
    "avant, appel",
    [
        ('def build_payment_request(m):\n    return f"pago:{m}"\n', 'build_payment_request(etat["montant"])'),
        (
            "import json\ndef ligne(m):\n    return str(m).strip()\n"
            "def payment_body(m):\n    d = {}\n    d.update(m=ligne(m))\n    return json.dumps(d)\n",
            "payment_body(1)",
        ),
        ("", "payments = []; payments.append(1)"),
        ("@dataclass\nclass PaymentRequest:\n    montant: int\n", "PaymentRequest(1)"),
        ("from langgraph.types import Send\n", 'Send("valider", {})'),
    ],
)
def test_lga201_negatif_calcul_pur(projet, avant, appel):
    assert not lga201(projet, "from dataclasses import dataclass\n" + avant, appel)


@pytest.mark.parametrize(
    "avant, appel",
    [
        (
            "import sdk\ndef payment_request(m):\n    return sdk.creer(m)\n",
            "payment_request(1)",
        ),  # appel inconnu
        ("def payment_request(c, m):\n    return c.append(m)\n", "payment_request(1, 2)"),  # récepteur reçu
        ("def send_email(m):\n    return {'envoye': m}\n", "send_email(1)"),  # maquette d'une action
        ("def payment_request(m):\n    return 'ok'\n", "payment_request(1)"),  # maquette : valeur fixe
        (
            "@journalise\ndef payment_request(m):\n    return [m]\n",
            "payment_request(1)",
        ),  # décorateur inconnu
        ("from sdk import payment_request\n", "payment_request(1)"),  # corps hors du projet
        ("def payment_request(s3, m):\n    s3.copy(m)\n    return [m]\n", "payment_request(1, 2)"),
        ("def payment_request(p, m):\n    return [p.replace(m)]\n", "payment_request(1, 2)"),
        ("def payment_request(f, m):\n    return list(map(f, m))\n", "payment_request(1, 2)"),
        ("payments = ouvrir()\n", "payments.append(1)"),
        ("class PaymentRequest:\n    def __init__(self):\n        appeler()\n", "PaymentRequest()"),
    ],
)
def test_lga201_sans_preuve_le_nom_decide(projet, avant, appel):
    assert lga201(projet, avant, appel)


def test_lga201_contrat_prime_sur_le_calcul_pur(projet):
    avant = "def build_payment_request(m):\n    return [m]\n"
    contrat = '[contrat]\nagent = "a"\n[[contrat.effets]]\nappel = "build_payment_request"\n'
    _, constats = projet({"agent.py": agent(avant, "build_payment_request(1)"), "lgpact.toml": contrat})
    assert "LGA201" in codes(constats)


# --------------------------------------------------------------------------- LGA202

SANS = "app = g.compile()\n"


def lga202(projet, fichiers: dict[str, str]) -> tuple[bool, bool]:
    """(LGA202 signalé, LGA003 « checkpointer non identifié » signalé)"""
    _, constats = projet(fichiers)
    non_identifie = any(c.code == "LGA003" and "Checkpointer non identifié" in c.message for c in constats)
    return "LGA202" in codes(constats), non_identifie


def test_lga202_options_depliees(projet):
    corps = agent("", "pass", "").replace(
        "g = StateGraph(Etat)", "def creer(**options):\n    b = StateGraph(Etat)"
    )
    corps = corps.replace("\ng.add", "\n    b.add") + "    return b.compile(**options)\n"
    assert lga202(projet, {"agent.py": corps}) == (False, True)


def test_lga202_options_ecrites_sur_place(projet):
    fin = 'options = {"checkpointer": InMemorySaver()}\napp = g.compile(**options)\n'
    assert lga202(projet, {"agent.py": agent("", "pass", fin)}) == (False, False)
    assert lga202(projet, {"agent.py": agent("", "pass", fin.replace("InMemorySaver()", "None"))})[0]


def test_lga202_checkpointer_affecte_dans_le_meme_fichier(projet):
    fin = SANS + "app.checkpointer = InMemorySaver()\n"
    assert lga202(projet, {"agent.py": agent("", "pass", fin)}) == (False, False)


def test_lga202_checkpointer_affecte_par_un_importeur(projet):
    fichiers = {"src/agent.py": agent("", "pass", SANS)}
    nomme = "from agent import app\nfrom langgraph.checkpoint.memory import InMemorySaver\n"
    assert lga202(projet, {**fichiers, "src/service.py": nomme + "app.checkpointer = InMemorySaver()\n"}) == (
        False,
        False,
    )


def test_lga202_checkpointer_affecte_par_un_registre(projet):
    fichiers = {
        "src/agents/valide.py": agent("", "pass", SANS),
        "src/agents/__init__.py": "from agents.valide import app\n\n\ndef obtenir(nom):\n    return app\n",
        "src/service.py": "from agents import obtenir\n\n\ndef demarrer(saver):\n"
        "    for nom in ['a']:\n        agent = obtenir(nom)\n        agent.checkpointer = saver\n",
    }
    assert lga202(projet, fichiers) == (False, True)


@pytest.mark.parametrize(
    "service",
    [
        "def demarrer(saver):\n    agent = charger()\n    agent.checkpointer = saver\n",  # n'importe pas le graphe
        "from agent import app\n\n\ndef demarrer(web, saver):\n    web.state.checkpointer = saver\n",
        "from agent import app\n\n\nclass S:\n    def __init__(self, saver):\n        self.checkpointer = saver\n",
        "from agent import app\n\napp.checkpointer = None\n",
    ],
)
def test_lga202_reste_bloquant_sans_affectation_au_graphe(projet, service):
    assert lga202(projet, {"src/agent.py": agent("", "pass", SANS), "src/service.py": service})[0]


def test_lga202_affectation_dans_un_test_ne_compte_pas(projet):
    test = "from agent import app\n\napp.checkpointer = object()\n"
    assert lga202(projet, {"agent.py": agent("", "pass", SANS), "tests/test_a.py": test})[0]
