from __future__ import annotations

import os

# Les tests historiques vérifient les messages français ; les tests anglais choisissent `en` eux-mêmes.
os.environ["LGPACT_LANG"] = "fr"

import textwrap
from pathlib import Path

import pytest

from lgpact.config import Configuration, charger
from lgpact.projet import lire_projet
from lgpact.regles import Constat, auditer, finaliser

ENTETE = """\
import operator
from typing import Annotated, Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
"""


def ecrire(dossier: Path, fichiers: dict[str, str]) -> Path:
    for chemin, contenu in fichiers.items():
        cible = dossier / chemin
        cible.parent.mkdir(parents=True, exist_ok=True)
        contenu = textwrap.dedent(contenu)
        if chemin.endswith(".py") and "StateGraph" in contenu and "from langgraph.graph" not in contenu:
            contenu = ENTETE + contenu
        cible.write_text(contenu, encoding="utf-8")
    return dossier


@pytest.fixture
def projet(tmp_path):
    """projet({"agent.py": "..."}) -> (Projet, constats finalisés)"""

    def fabriquer(fichiers: dict[str, str], config: Configuration | None = None):
        ecrire(tmp_path, fichiers)
        conf = config or charger(tmp_path)
        p = lire_projet(tmp_path, conf)
        return p, finaliser(auditer(p, conf), conf)

    return fabriquer


def codes(constats: list[Constat]) -> list[str]:
    return [c.code for c in constats]
