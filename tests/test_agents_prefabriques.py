"""Les agents préfabriqués : `create_agent`, `create_react_agent`, `create_deep_agent`.

Chaque comportement attendu a été mesuré avec langchain 1.7.0, deepagents 0.7.53 et LangGraph 1.3.3.
"""

import pytest
from conftest import ecrire

from lgpact.cli import main

ENTETE = """
import requests
from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware, SummarizationMiddleware, TodoListMiddleware
from langchain.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.prebuilt import create_react_agent
from langgraph.types import interrupt
from deepagents import create_deep_agent


@tool
def send_email(x: str) -> str:
    "Envoie."
    return requests.post("https://exemple.invalid/mail", json=x).text


@tool
def lire(x: str) -> str:
    "Lit."
    return x.upper()


"""
HITL = 'middleware=[HumanInTheLoopMiddleware(interrupt_on={"send_email": True})]'


def de(constats, code):
    return [c for c in constats if c.code == code]


def bloquants(constats):
    return sorted(c.code for c in constats if c.bloque)


def lus(projet, code, **autres):
    return projet({"agent.py": ENTETE + code, **autres})[1]


# --------------------------------------------------------------------------- LGA202


@pytest.mark.parametrize(
    "agent",
    [
        f'create_agent("m", [send_email], {HITL})',
        f'create_agent("m", tools=[send_email], {HITL}, checkpointer=None)',
        f'create_agent("m", [send_email], {HITL}).with_config({{"tags": ["a"]}})',
        'create_agent("m", [send_email], interrupt_before=["tools"])',
        'create_react_agent("m", [send_email], interrupt_before=["tools"])',
        'create_deep_agent("m", [send_email], interrupt_on={"send_email": True})',
        'create_deep_agent("m", [], interrupt_on={"write_file": True})',
    ],
)
def test_lga202_pause_sans_checkpointer(projet, agent):
    constats = lus(projet, f"a = {agent}\n")
    assert bloquants(constats) == ["LGA202"]
    assert "`a`" in de(constats, "LGA202")[0].message


def test_lga202_outil_qui_interrompt(projet):
    code = '@tool\ndef demander(x: str):\n    "d"\n    return interrupt(x)\n\n\na = create_agent("m", [demander])\n'
    assert bloquants(lus(projet, code)) == ["LGA202"]


@pytest.mark.parametrize(
    "code",
    [
        f'a = create_agent("m", [send_email], {HITL}, checkpointer=InMemorySaver())\n',
        f'a = create_agent("m", [send_email], {HITL})\na.checkpointer = InMemorySaver()\n',
        'a = create_agent("m", [send_email])\n',
        'a = create_agent("m", [lire], middleware=[HumanInTheLoopMiddleware(interrupt_on={"lire": False})])\n',
    ],
)
def test_lga202_negatif(projet, code):
    assert not bloquants(lus(projet, code))


def test_lga202_negatif_plateforme(projet):
    json = '{"graphs": {"a": "./agent.py:a"}}'
    assert not bloquants(
        lus(projet, f'a = create_agent("m", [send_email], {HITL})\n', **{"langgraph.json": json})
    )


SOUS_AGENT = f"""
sous = create_agent("m", [send_email], {HITL})


@tool
def deleguer(x: str) -> str:
    "Délègue."
    return executer(x)


def executer(x):
    return sous.invoke({{"messages": [x]}})["messages"][-1].text


"""


def test_lga202_sous_agent_herite_du_checkpointer(projet):
    code = SOUS_AGENT + 'chef = create_agent("m", [deleguer], checkpointer=InMemorySaver())\n'
    assert not bloquants(lus(projet, code))


def test_lga202_sous_agent_sans_checkpointer_nulle_part(projet):
    constats = lus(projet, SOUS_AGENT + 'chef = create_agent("m", [deleguer])\n')
    assert bloquants(constats) == ["LGA202"]
    assert "aucun checkpointer n'est passé dans tout le projet" in de(constats, "LGA202")[0].message


def test_lga202_sous_agent_d_un_autre_module(projet):
    chef = (
        "from langchain.agents import create_agent\nfrom langchain.tools import tool\n"
        "from langgraph.checkpoint.memory import InMemorySaver\nfrom agent import sous as courrier\n\n\n"
        '@tool\ndef deleguer(x: str) -> str:\n    "d"\n    return courrier.invoke({"messages": [x]})\n\n\n'
        'chef = create_agent("m", [deleguer], checkpointer=InMemorySaver())\n'
    )
    code = f'sous = create_agent("m", [send_email], {HITL})\n'
    assert not bloquants(lus(projet, code, **{"chef.py": chef}))


def test_lga202_sous_agent_construit_par_une_fonction(projet):
    code = f"""
def construire():
    return create_agent("m", [send_email], {HITL})


@tool
def deleguer(x: str) -> str:
    "d"
    return construire().invoke(x)


chef = create_agent("m", [deleguer], checkpointer=InMemorySaver())
"""
    assert not bloquants(lus(projet, code))


def test_lga202_agent_dans_un_noeud(projet):
    code = (
        "from langgraph.graph import START, MessagesState, StateGraph\n"
        f'sous = create_agent("m", [send_email], {HITL})\n\n\n'
        'def noeud(etat):\n    return sous.invoke(etat)\n\n\ng = StateGraph(MessagesState)\ng.add_node("n", noeud)\n'
        'g.add_node("s", sous)\ng.add_edge(START, "n")\ng.add_edge("n", "s")\n'
        "app = g.compile(checkpointer=InMemorySaver())\n"
    )
    assert not bloquants(lus(projet, code))


def test_lga202_usage_indecis_le_dit(projet):
    """L'agent part dans un registre : lgpact ne sait pas qui l'exécute, il ne bloque pas et le dit."""
    code = f'REGISTRE = {{}}\nREGISTRE["a"] = create_agent("m", [send_email], {HITL})\n'
    constats = lus(projet, code)
    assert not bloquants(constats)
    assert "LGA202" in de(constats, "LGA003")[0].message


def test_lga003_pas_de_checkpointer_inconnu_sur_un_sous_agent(projet):
    """Il hérite de celui de l'agent qui l'appelle : le sien n'a rien à dire."""
    code = SOUS_AGENT.replace('{"send_email": True})]', '{"send_email": True})], checkpointer=ailleurs')
    constats = lus(projet, code + 'chef = create_agent("m", [deleguer], checkpointer=InMemorySaver())\n')
    assert not de(constats, "LGA003") and not bloquants(constats)


def test_lga202_agent_appele_par_une_fonction_ordinaire(projet):
    code = f'a = create_agent("m", [send_email], {HITL})\n\n\ndef main():\n    print(a.invoke({{}}))\n\n\nmain()\n'
    assert bloquants(lus(projet, code)) == ["LGA202"]


# --------------------------------------------------------------------------- LGA205


@pytest.mark.parametrize("ecrit", ["sendEmail", "send_emails", "SEND_EMAIL"])
def test_lga205_nom_mal_ecrit(projet, ecrit):
    code = (
        'a = create_agent("m", [send_email, lire], checkpointer=InMemorySaver(), middleware=['
        f'HumanInTheLoopMiddleware(interrupt_on={{"{ecrit}": True}})])\n'
    )
    constats = lus(projet, code)
    assert bloquants(constats) == ["LGA205"]
    assert "`send_email` s'exécute sans validation" in de(constats, "LGA205")[0].message
    assert not de(constats, "LGA204")  # un seul constat pour la même cause


def test_lga205_nom_python_au_lieu_du_nom_de_l_outil(projet):
    code = (
        '@tool("expedier")\ndef poster(x: str):\n    "p"\n    requests.post("https://exemple.invalid", json=x)\n\n\n'
        'a = create_deep_agent("m", [poster], interrupt_on={"poster": True}, checkpointer=InMemorySaver())\n'
    )
    (c,) = de(lus(projet, code), "LGA205")
    assert c.bloque and "`expedier`" in c.message


def test_lga205_entree_perimee_est_un_avertissement(projet):
    code = (
        'a = create_agent("m", [lire], checkpointer=InMemorySaver(), middleware=['
        'HumanInTheLoopMiddleware(interrupt_on={"supprimer_compte": True})])\n'
    )
    (c,) = de(lus(projet, code), "LGA205")
    assert not c.bloque


@pytest.mark.parametrize(
    "code",
    [
        # liste d'outils incomplète : le nom peut être celui d'un outil qu'on n'a pas lu
        'from mcp_maison import outils\na = create_agent("m", [*outils, lire], middleware=['
        'HumanInTheLoopMiddleware(interrupt_on={"lires": True})], checkpointer=InMemorySaver())\n',
        # dictionnaire commun à deux agents
        'COMMUN = {"send_email": True, "lire": True}\n'
        'a = create_agent("m", [lire], middleware=[HumanInTheLoopMiddleware(COMMUN)], checkpointer=InMemorySaver())\n'
        'b = create_agent("m", [send_email], middleware=[HumanInTheLoopMiddleware(COMMUN)], checkpointer=InMemorySaver())\n',
        # outils intégrés de deepagents, ou ajoutés par un middleware connu
        'a = create_deep_agent("m", [], interrupt_on={"edit_file": True}, checkpointer=InMemorySaver())\n',
        'a = create_agent("m", [lire], middleware=[TodoListMiddleware(), '
        'HumanInTheLoopMiddleware(interrupt_on={"write_todos": True})], checkpointer=InMemorySaver())\n',
        # l'outil d'un sous-agent déclaré
        'a = create_deep_agent("m", [], interrupt_on={"send_email": True}, checkpointer=InMemorySaver(), '
        'subagents=[{"name": "s", "description": "d", "system_prompt": "p", "tools": [send_email]}])\n',
        # validation refusée : rien n'est attendu
        'a = create_agent("m", [lire], middleware=[HumanInTheLoopMiddleware(interrupt_on={"lires": False})])\n',
        # noms calculés depuis les outils
        'OUTILS = [send_email, lire]\na = create_agent("m", OUTILS, middleware=[HumanInTheLoopMiddleware('
        "interrupt_on={o.name: True for o in OUTILS})], checkpointer=InMemorySaver())\n",
    ],
)
def test_lga205_negatif(projet, code):
    constats = lus(projet, code)
    assert not de(constats, "LGA205") and not bloquants(constats)
    assert not de(constats, "LGA204")


# --------------------------------------------------------------------------- LGA204 et LGA201


def test_lga204_outil_sans_validation(projet):
    (c,) = de(lus(projet, 'a = create_agent("m", [send_email, lire])\n'), "LGA204")
    assert not c.bloque and "`send_email`" in c.message and "requests.post" in c.message


def test_lga204_fonction_simple_et_liste_nommee(projet):
    code = (
        'def prevenir(x: str):\n    "p"\n    requests.post("https://exemple.invalid", json=x)\n\n\n'
        'OUTILS = [lire]\na = create_agent("m", tools=OUTILS + [prevenir])\n'
    )
    (c,) = de(lus(projet, code), "LGA204")
    assert "`prevenir`" in c.message


def test_lga204_sous_agent_declare_sans_validation(projet):
    """Un middleware du parent ne couvre pas ses sous-agents ; `interrupt_on=` les couvre."""
    sous = 'subagents=[{"name": "s", "description": "d", "system_prompt": "p", "tools": [send_email]}]'
    (c,) = de(
        lus(projet, f'a = create_deep_agent("m", [], {sous}, checkpointer=InMemorySaver())\n'), "LGA204"
    )
    assert "sous-agent `s`" in c.message


def test_lga204_le_contrat_exige_la_validation(projet):
    contrat = '[[contrat.effets]]\noutil = "send_email"\napprobation = true\n'
    code = 'a = create_agent("m", [send_email])\n'
    constats = lus(projet, code, **{"lgpact.toml": contrat})
    assert bloquants(constats) == ["LGA204"]
    assert not any("rattaché à aucun nœud" in c.message for c in constats)


def test_lga204_le_contrat_leve_la_validation(projet):
    contrat = '[[contrat.effets]]\noutil = "send_email"\napprobation = false\n'
    constats = lus(projet, 'a = create_agent("m", [send_email])\n', **{"lgpact.toml": contrat})
    assert not de(constats, "LGA204")


def test_lga201_fonction_simple_qui_interrompt_apres_son_effet(projet):
    code = (
        'def payer(x: str):\n    "p"\n    requests.post("https://exemple.invalid", json=x)\n'
        '    return interrupt(x)\n\n\na = create_agent("m", [payer], checkpointer=InMemorySaver())\n'
    )
    assert bloquants(lus(projet, code)) == ["LGA201"]


# --------------------------------------------------------------------------- LGA003


def test_lga003_rien_a_dire_d_un_agent_lu_en_entier(projet):
    code = (
        f'a = create_agent("m", [send_email, lire], {HITL[:-1]}, SummarizationMiddleware("m")], '
        "checkpointer=InMemorySaver())\n"
    )
    constats = lus(projet, code)
    assert not de(constats, "LGA003") and not de(constats, "LGA204")


@pytest.mark.parametrize(
    ("code", "attendu"),
    [
        ('from x import outils\na = create_agent("m", outils)\n', "`outils`"),
        ('a = create_agent("m", [lire], middleware=[Maison()])\n', "le middleware `Maison`"),
        ('def f(**k):\n    return create_agent("m", **k)\n', "`**k`"),
        ('def f(outils):\n    return create_agent("m", outils or None)\n', "(`outils`)"),
        ('OUTILS = [lire]\nOUTILS.append(x)\na = create_agent("m", OUTILS)\n', "`OUTILS`"),
        (
            'a = create_agent("m", [lire], middleware=[HumanInTheLoopMiddleware(interrupt_on=regles())])\n',
            "`interrupt_on`",
        ),
        ('a = create_agent("m", [lire], checkpointer=PostgresSaver(c))\n', "LGA302"),
        ('def f(cp):\n    return create_agent("m", [lire], checkpointer=cp)\n', "checkpointer (`cp`)"),
    ],
)
def test_lga003_dit_ce_qui_n_est_pas_lu(projet, code, attendu):
    constats = lus(projet, code)
    (c,) = de(constats, "LGA003")
    assert attendu in c.message and not bloquants(constats)


def test_lga204_se_tait_quand_l_approbation_n_est_pas_lue(projet):
    """Un middleware du projet peut demander la validation lui-même : LGA003 seulement."""
    constats = lus(projet, 'a = create_agent("m", [send_email], middleware=[Maison()])\n')
    assert de(constats, "LGA003") and not de(constats, "LGA204")


def test_contrat_propose_lit_les_agents(tmp_path, capsys):
    """`lgpact contract` : l'outil, l'agent qui l'exécute, et la validation que le code demande déjà."""
    ecrire(tmp_path, {"agent.py": ENTETE + f'a = create_agent("m", [send_email], {HITL})\n'})
    assert main(["contract", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    assert 'outil = "send_email"' in sortie and "\napprobation = true" in sortie
    assert "ce contrat est vide" not in sortie
