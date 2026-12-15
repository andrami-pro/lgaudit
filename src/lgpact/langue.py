"""Langue des messages : anglais par défaut, français avec `--lang fr` ou `LGPACT_LANG=fr`.

Les codes de règle, les clés du contrat, le schéma JSON et les valeurs machine (`bloquant`,
`fermee`) ne changent pas de langue : seuls les textes destinés aux humains sont traduits.
"""

from __future__ import annotations

import os

LANGUES = ("en", "fr")
_langue = os.environ.get("LGPACT_LANG", "en") if os.environ.get("LGPACT_LANG", "en") in LANGUES else "en"


def langue() -> str:
    return _langue


def choisir(code: str) -> None:
    global _langue
    if code not in LANGUES:
        raise ValueError(f"unsupported language: {code}")
    _langue = code


def t(fr: str, en: str) -> str:
    """Le texte dans la langue active. Les deux versions sont écrites côte à côte dans le code."""
    return en if _langue == "en" else fr
