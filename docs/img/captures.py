"""Régénère les captures de terminal du README (SVG) à partir de la vraie sortie de lgpact.

Usage : demo/scenario_migration/generer.sh && uv run python docs/img/captures.py
"""

import contextlib
import io
from pathlib import Path

import rich.console
from rich.console import Console
from rich.terminal_theme import MONOKAI
from rich.text import Text

from lgpact.cli import main

ICI = Path(__file__).parent
DEPOT = "demo/scenario_migration/depot"
CAPTURES = {
    "diff-porte-fermee.svg": [
        "--lang",
        "fr",
        "diff",
        "--base",
        "main",
        "--head",
        "cassante",
        DEPOT,
        "--sans-reseau",
    ],
    "diff-porte-ouverte.svg": [
        "--lang",
        "fr",
        "diff",
        "--base",
        "main",
        "--head",
        "additive",
        DEPOT,
        "--sans-reseau",
    ],
}


class ConsoleCouleur(Console):
    """La console de lgpact, avec les couleurs forcées (comme dans un vrai terminal)."""

    def __init__(self, *args, **kwargs):
        kwargs.update(force_terminal=True, color_system="truecolor")
        super().__init__(*args, **kwargs)


def sortie_ansi(arguments: list[str]) -> tuple[str, int]:
    origine = rich.console.Console
    rich.console.Console = ConsoleCouleur
    tampon = io.StringIO()
    try:
        with contextlib.redirect_stdout(tampon):
            code = main(arguments)
    finally:
        rich.console.Console = origine
    return tampon.getvalue(), code


for fichier, arguments in CAPTURES.items():
    ansi, code = sortie_ansi(arguments)
    console = Console(
        record=True, width=110, file=io.StringIO(), force_terminal=True, color_system="truecolor"
    )
    console.print(Text("$ lgpact " + " ".join(arguments), style="bold"))
    console.print(Text.from_ansi(ansi.rstrip("\n")))
    console.print(Text(f"$ echo $?\n{code}", style="dim"))
    console.save_svg(str(ICI / fichier), title="lgpact diff", theme=MONOKAI)
    print(f"{fichier} (code de sortie {code})")
