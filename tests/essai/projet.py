"""Le projet miniature des tests `test_essai_reel.py` : un assistant de courrier, comme le projet de l'essai.

Trois fichiers définissent chacun un graphe `agent_builder` avec les mêmes nœuds. Les outils sont dans
`outils.py` et un nœud les exécute par leur nom : `PAR_NOM[appel["name"]].invoke(...)`.
"""

import subprocess
from pathlib import Path

from conftest import ecrire

OUTILS = '''
import requests
from langchain_core.tools import tool


@tool
def envoyer_email(destinataire: str, corps: str) -> str:
    """Envoie la réponse."""
    return requests.post("https://courrier.example/envoi", json={"a": destinataire, "corps": corps}).text


@tool
def lire_agenda(jour: str) -> str:
    """Lit l'agenda."""
    return "libre"


@tool
def archiver(identifiant: str) -> str:
    """Archive le message."""
    return requests.delete("https://courrier.example/" + identifiant).text


OUTILS = [envoyer_email, lire_agenda]
PAR_NOM = {outil.name: outil for outil in OUTILS}
'''

GRAPHE = """
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from assistant.outils import PAR_NOM


class Etat(TypedDict, total=False):
    courriel: dict
    messages: list


def rediger(etat: Etat):
    return {"messages": []}


def relecture(etat: Etat) -> Command[Literal["rediger", "__end__"]]:
    courriel = etat["courriel"]
    auteur, sujet = courriel["de"], courriel["sujet"]
    resume = f"{auteur} : {sujet}"
    resultats = []
    for appel in etat["messages"][-1].tool_calls:
        if appel["name"] not in ["envoyer_email"]:
            outil = PAR_NOM[appel["name"]]
            resultats.append(outil.invoke(appel["args"]))
            continue
        reponse = interrupt({"action": appel["name"], "description": resume})
        if reponse["type"] == "accept":
            outil = PAR_NOM[appel["name"]]
            resultats.append(outil.invoke(appel["args"]))
    return Command(goto="rediger", update={"messages": resultats})


agent_builder = StateGraph(Etat)
agent_builder.add_node("rediger", rediger)
agent_builder.add_node("relecture", relecture)
agent_builder.add_edge(START, "rediger")
agent_builder.add_edge("rediger", "relecture")
agent = agent_builder.compile()
"""

CONTRAT = """
[contrat]
objectif = "Répondre au courrier"

[[contrat.effets]]
outil = "envoyer_email"
description = "Envoie la réponse au correspondant"
approbation = true
idempotent = false

[contrat.donnees]
cles_personnelles = ["courriel"]
"""

TRACES = {".env.example": "LANGSMITH_TRACING=true\n"}
FICHIERS = ("simple", "hitl", "memoire")
HITL = "src/assistant/hitl.py"

# Le nœud « relecture » devient « validation », la fonction aussi (le corps ne change pas).
RENOMME = GRAPHE.replace("relecture", "validation")
# La migration additive : l'ancien nom reste enregistré sur la nouvelle fonction.
ALIAS = RENOMME.replace(
    'agent_builder.add_node("validation", validation)\n',
    'agent_builder.add_node("validation", validation)\nagent_builder.add_node("relecture", validation)\n',
)


def assistant(hitl: str = GRAPHE, contrat: str | None = CONTRAT, **autres: str) -> dict[str, str]:
    fichiers = {f"src/assistant/{nom}.py": GRAPHE for nom in FICHIERS}
    fichiers[HITL] = hitl
    fichiers["src/assistant/outils.py"] = OUTILS
    if contrat is not None:
        fichiers["lgpact.toml"] = contrat
    return fichiers | autres


def git(dossier: Path, *arguments: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(dossier),
            "-c",
            "user.name=essai",
            "-c",
            "user.email=essai@example.invalid",
            *arguments,
        ],
        check=True,
        capture_output=True,
    )


def depot(dossier: Path, branches: dict[str, dict[str, str]]) -> Path:
    """Un dépôt git : `main` porte le projet de départ, chaque autre branche part de `main`."""
    dossier.mkdir(parents=True, exist_ok=True)
    git(dossier, "init", "-q", "-b", "main")
    for branche, fichiers in branches.items():
        if branche != "main":
            git(dossier, "checkout", "-q", "-b", branche, "main")
        ecrire(dossier, fichiers)
        git(dossier, "add", "-A")
        git(dossier, "commit", "-q", "-m", branche)
    git(dossier, "checkout", "-q", "main")
    return dossier
