"""Génère l'animation de terminal du README (SVG animé, CSS seul) à partir de la vraie sortie de lgpact.

Scénario : `diff` ferme la porte sur un nœud renommé, `migrate` écrit le fragment qui garde les
fils en pause, la branche corrigée rouvre la porte. Les sorties sont réelles ; des lignes sont omises
(marquées « … ») et la ligne de la porte est coupée après sa première partie, pour tenir dans l'image.

Usage : demo/scenario_migration/generer.sh && uv run python docs/img/animer.py
Écrit docs/img/gate.svg (anglais) et docs/img/gate.fr.svg (français).
"""

from __future__ import annotations

import contextlib
import html
import io
import re
from pathlib import Path

import rich.console
from rich.console import Console
from rich.terminal_theme import MONOKAI
from rich.text import Text

from lgpact.cli import main

ICI = Path(__file__).parent
DEPOT = "demo/scenario_migration/depot"
LARGEUR = 104
TAILLE, INTERLIGNE, CHASSE = 15, 21, 9.0
MARGE_X, MARGE_HAUT, MARGE_BAS = 22, 52, 22
DUREE_MIN = 22.0

LANGUES = {
    "en": {
        "notes": [
            "# a PR renames the node `valider` while threads are paused on it",
            "# lgpact writes the additive migration for paused threads",
            "# same change, made additively",
        ],
        "diff": [
            "lgpact 0.",
            "graph(s) read",
            "BLOCKING",
            "WARNING LGA102",
            "src/frais/agent.py:",
            "Gate closed",
        ],
        "migrate": ["Add to `src", 'add_node("valider"', 'add_conditional_edges("valider"'],
        "ouverte": ["Gate open"],
        "coupe": "; inherited",
        "bloque": "← CI blocks the merge",
        "titre": "lgpact · CI gate for LangGraph",
        "aria": "Animated terminal: lgpact diff closes the CI gate on a renamed node (LGA101, exit 1), "
        "lgpact migrate writes the additive fix, the additive branch reopens the gate (exit 0).",
    },
    "fr": {
        "notes": [
            "# une PR renomme le nœud `valider` alors que des fils y sont en pause",
            "# lgpact écrit la migration additive pour les fils en pause",
            "# le même changement, fait de façon additive",
        ],
        "diff": [
            "lgpact 0.",
            "graphe(s) lu(s)",
            "BLOQUANT",
            "AVERTISSEMENT LGA102",
            "src/frais/agent.py:",
            "Porte fermée",
        ],
        "migrate": ["À ajouter dans", 'add_node("valider"', 'add_conditional_edges("valider"'],
        "ouverte": ["Porte ouverte"],
        "coupe": " ; hérités",
        "bloque": "← la CI bloque la fusion",
        "titre": "lgpact · porte de CI pour LangGraph",
        "aria": "Terminal animé : lgpact diff ferme la porte de CI sur un nœud renommé (LGA101, code 1), "
        "lgpact migrate écrit la correction additive, la branche additive rouvre la porte (code 0).",
    },
}


class ConsoleCouleur(Console):
    def __init__(self, *args, **kwargs):
        kwargs.update(force_terminal=True, color_system="truecolor", width=LARGEUR)
        super().__init__(*args, **kwargs)


def sortie(arguments: list[str]) -> tuple[str, int]:
    origine = rich.console.Console
    rich.console.Console = ConsoleCouleur
    tampon = io.StringIO()
    try:
        with contextlib.redirect_stdout(tampon):
            code = main(arguments)
    finally:
        rich.console.Console = origine
    return tampon.getvalue(), code


def garder(ansi: str, motifs: list[str], coupe: str) -> list[str]:
    """Garde les lignes dont le texte brut contient un des motifs ; « … » marque une coupure."""
    gardees, sautees = [], False
    for ligne in ansi.splitlines():
        brut = re.sub(r"\x1b\[[0-9;]*m", "", ligne)
        if any(m in brut for m in motifs):
            if sautees and gardees:
                gardees.append("\x1b[2m  …\x1b[0m")
            if coupe in ligne:
                ligne = ligne.split(coupe)[0] + " …\x1b[0m"
            gardees.append(ligne)
            sautees = False
        elif brut.strip():
            sautees = True
    return gardees


def scenes(lang: str):
    textes = LANGUES[lang]
    base = ["--lang", lang]
    d1, c1 = sortie([*base, "diff", "--base", "main", "--head", "cassante", DEPOT, "--no-network"])
    m, _ = sortie([*base, "migrate", "--base", "main", "--head", "cassante", DEPOT])
    d2, c2 = sortie([*base, "diff", "--base", "main", "--head", "additive", DEPOT, "--no-network"])
    assert c1 == 1 and c2 == 0, (c1, c2)
    statut = ["\x1b[2m$ echo $?\x1b[0m"]
    yield textes["notes"][0], None
    yield (
        "$ lgpact diff --base main --head cassante",
        [
            *garder(d1, textes["diff"], textes["coupe"]),
            *statut,
            f"\x1b[1;31m1\x1b[0m   \x1b[2m{textes['bloque']}\x1b[0m",
        ],
    )
    yield textes["notes"][1], None
    yield "$ lgpact migrate --base main --head cassante", garder(m, textes["migrate"], textes["coupe"])
    yield textes["notes"][2], None
    yield (
        "$ lgpact diff --base main --head additive",
        [
            *garder(d2, textes["ouverte"], textes["coupe"]),
            *statut,
            "\x1b[1;32m0\x1b[0m",
        ],
    )


def couleur(c, defaut: str) -> str:
    if c is None:
        return defaut
    r, g, b = c.get_truecolor(MONOKAI)
    return f"#{r:02x}{g:02x}{b:02x}"


def segments(rendu) -> list[tuple[str, str, bool]]:
    return [
        (s.text, couleur(s.style.color if s.style else None, "#d9d9d9"), bool(s.style and s.style.bold))
        for s in rendu
        if s.text
    ]


def lignes_svg(lang: str) -> list[tuple[str, list[tuple[str, str, bool]]]]:
    console = Console(width=LARGEUR, file=io.StringIO(), force_terminal=True, color_system="truecolor")
    lignes: list[tuple[str, list[tuple[str, str, bool]]]] = []
    for commande, sortie_lignes in scenes(lang):
        if sortie_lignes is None:
            lignes.append(("note", [(commande, "#75715e", False)]))
            continue
        lignes.append(("cmd", [("$ ", "#a6e22e", True), (commande[2:], "#f8f8f2", True)]))
        for ansi in sortie_lignes:
            for rendu in console.render_lines(Text.from_ansi(ansi), pad=False):
                lignes.append(("out", segments(rendu)))
        lignes.append(("vide", []))
    return lignes[:-1]


def longueur(segs) -> int:
    return len("".join(s[0] for s in segs))


def apparitions(lignes) -> list[float]:
    """Instant d'apparition de chaque ligne : les commandes se tapent, les sorties tombent vite."""
    t, instants = 0.6, []
    for genre, segs in lignes:
        if genre in {"note", "cmd"}:
            t += 0.5 if genre == "note" else 0.4
        instants.append(t)
        if genre == "cmd":
            t += 0.03 * longueur(segs) + 0.5
        elif genre == "note":
            t += 0.5
        else:
            t += 0.07
    return instants


def generer(lang: str, cible: Path) -> tuple[int, float]:
    textes = LANGUES[lang]
    lignes = lignes_svg(lang)
    instants = apparitions(lignes)
    fin = instants[-1] + 4.0
    duree = max(DUREE_MIN, fin + 1.0)
    largeur = int(MARGE_X * 2 + LARGEUR * CHASSE)
    hauteur = int(MARGE_HAUT + len(lignes) * INTERLIGNE + MARGE_BAS)
    f = 100 * fin / duree
    g = min(f + 1, 100)
    css, corps = [], []
    for i, ((genre, segs), debut) in enumerate(zip(lignes, instants, strict=True)):
        p = 100 * debut / duree
        q = 100 * (debut + (0.03 * longueur(segs) if genre == "cmd" else 0.05)) / duree
        y = MARGE_HAUT + (i + 1) * INTERLIGNE - 5
        if genre == "cmd":  # frappe : un masque qui s'élargit
            css.append(
                f"@keyframes k{i}{{0%,{p:.2f}%{{width:0}}{q:.2f}%,{f:.2f}%{{width:{largeur}px}}"
                f"{g:.2f}%,100%{{width:0}}}}#m{i}{{animation:k{i} {duree:.1f}s steps(60,end) infinite}}"
            )
            corps.append(
                f'<clipPath id="c{i}"><rect id="m{i}" x="0" y="{y - INTERLIGNE + 5}" '
                f'height="{INTERLIGNE}" width="0"/></clipPath>'
            )
            attrs = f'clip-path="url(#c{i})"'
        else:
            css.append(
                f"@keyframes k{i}{{0%,{p:.2f}%{{opacity:0}}{q:.2f}%,{f:.2f}%{{opacity:1}}"
                f"{g:.2f}%,100%{{opacity:0}}}}.l{i}{{animation:k{i} {duree:.1f}s linear infinite;opacity:0}}"
            )
            attrs = f'class="l{i}"'
        tspans = "".join(
            f'<tspan fill="{c}"' + (' font-weight="700"' if gras else "") + f">{html.escape(texte)}</tspan>"
            for texte, c, gras in segs
        )
        corps.append(f'<text x="{MARGE_X}" y="{y}" xml:space="preserve" {attrs}>{tspans}</text>')
    reduit = (
        "@media (prefers-reduced-motion: reduce){[class^=l]{animation:none!important;opacity:1!important}"
        f"[id^=m]{{animation:none!important;width:{largeur}px!important}}}}"
    )
    police = "'JetBrains Mono','Fira Code',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {largeur} {hauteur}" width="{largeur}" '
        f'height="{hauteur}" role="img" aria-label="{html.escape(textes["aria"])}">\n'
        f"<style>\ntext{{font-family:{police};font-size:{TAILLE}px}}\n{''.join(css)}\n{reduit}\n</style>\n"
        f'<rect width="{largeur}" height="{hauteur}" rx="12" fill="#1b1c18"/>\n'
        f'<rect width="{largeur}" height="34" rx="12" fill="#2a2b25"/>'
        f'<rect y="22" width="{largeur}" height="12" fill="#2a2b25"/>\n'
        '<circle cx="22" cy="17" r="6" fill="#ff5f57"/><circle cx="42" cy="17" r="6" fill="#febc2e"/>'
        '<circle cx="62" cy="17" r="6" fill="#28c840"/>\n'
        f'<text x="{largeur / 2}" y="22" text-anchor="middle" fill="#8f908a" style="font-size:13px">'
        f"{html.escape(textes['titre'])}</text>\n" + "".join(corps) + "\n</svg>\n"
    )
    cible.write_text(svg, encoding="utf-8")
    return len(lignes), duree


if __name__ == "__main__":
    for lang, nom in (("en", "gate.svg"), ("fr", "gate.fr.svg")):
        n, d = generer(lang, ICI / nom)
        print(f"{nom} : {n} lignes, boucle de {d:.1f} s")
