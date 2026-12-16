"""Les rapports : terminal, Markdown (avec diagramme Mermaid), JSON stable, SARIF.

Les textes pour les humains suivent la langue active ; les clés JSON et les valeurs machine, jamais.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field

from lgpact import __version__
from lgpact.catalogue import AVERTISSEMENT, BLOQUANT, PAR_CODE, REGLES
from lgpact.catalogue import familles as familles_actives
from lgpact.fils import BilanFils, phrase_bilan, sort_texte
from lgpact.langue import t
from lgpact.modele import END, START, Graphe, Projet
from lgpact.regles import Constat, porte_fermee

SCHEMA_JSON = 1


@dataclass
class Resultat:
    """Tout ce qu'il faut pour écrire un rapport."""

    projet: Projet
    constats: list[Constat]
    nom: str
    revision: str
    date: str
    mode: str = "audit"  # audit | comparaison
    base: str = ""
    tete: str = ""  # révision comparée passée par --head ; vide : l'arbre de travail
    limites: list[str] = field(default_factory=list)
    fichier_defaut: str = ""
    contrat: bool = False  # la configuration porte un contrat
    # Ce qui ferme la porte d'une comparaison : « nouveaux » (les bloquants que le changement
    # introduit) ou « tous ». Un audit (`check`) ferme toujours pour tous.
    porte: str = "tous"
    fils: BilanFils | None = None  # `lgpact diff --threads` : les fils en cours, comptés par nœud

    @property
    def sur_nouveaux(self) -> bool:
        return self.mode == "comparaison" and self.porte == "nouveaux"

    @property
    def fermee(self) -> bool:
        if self.sur_nouveaux:
            return porte_fermee(self.nouveaux)
        return porte_fermee(self.constats)

    @property
    def nouveaux(self) -> list[Constat]:
        """Les constats que la porte d'une comparaison regarde : tout sauf l'hérité de la base."""
        return [c for c in self.constats if c.origine != "herite"]

    @property
    def herites(self) -> list[Constat]:
        return [c for c in self.constats if c.origine == "herite"]

    def compte_de(self, constats: list[Constat]) -> dict[str, int]:
        return {
            "bloquants": sum(1 for c in constats if c.bloque),
            "avertissements": sum(1 for c in constats if c.gravite == AVERTISSEMENT and not c.derogation),
            "derogations": sum(1 for c in constats if c.derogation),
        }

    def herites_par_regle(self) -> list[tuple[str, dict[str, int]]]:
        """Les constats hérités, résumés par règle : [(code, {bloquants, avertissements, derogations})]."""
        par_code: dict[str, list[Constat]] = {}
        for c in self.herites:
            par_code.setdefault(c.code, []).append(c)
        return [(code, self.compte_de(groupe)) for code, groupe in sorted(par_code.items())]

    def bilan(self) -> str:
        """La phrase qui suit « Porte ouverte : » ou « Porte fermée : »."""
        n = self.compte()
        if self.mode != "comparaison":
            if self.fermee:
                bloquants = t(
                    f"{n['bloquants']} constat(s) bloquant(s)", f"{n['bloquants']} blocking finding(s)"
                )
            else:
                bloquants = t("0 constat bloquant", "0 blocking findings")
            return t(
                f"{bloquants}, {n['avertissements']} avertissement(s), {n['derogations']} dérogation(s).",
                f"{bloquants}, {n['avertissements']} warning(s), {n['derogations']} waiver(s).",
            )
        neufs, vieux = self.compte_de(self.nouveaux), self.compte_de(self.herites)
        dette = t(
            f"{vieux['bloquants']} bloquant(s), {vieux['avertissements']} avertissement(s), "
            f"{vieux['derogations']} dérogation(s)",
            f"{vieux['bloquants']} blocking, {vieux['avertissements']} warning(s), "
            f"{vieux['derogations']} waiver(s)",
        )
        nouveaux = t(
            f"{neufs['bloquants']} constat(s) bloquant(s) nouveau(x), {neufs['avertissements']} "
            f"avertissement(s) nouveau(x), {neufs['derogations']} dérogation(s) nouvelle(s)",
            f"{neufs['bloquants']} new blocking finding(s), {neufs['avertissements']} new warning(s), "
            f"{neufs['derogations']} new waiver(s)",
        )
        if self.sur_nouveaux:
            return t(
                f"{nouveaux} ; hérités de {self.base} (ne ferment pas cette porte) : {dette}.",
                f"{nouveaux}; inherited from {self.base} (they do not close this gate): {dette}.",
            )
        return t(
            f"{nouveaux} ; hérités de {self.base} (comptés, --gate all) : {dette}.",
            f"{nouveaux}; inherited from {self.base} (counted, --gate all): {dette}.",
        )

    def compte(self) -> dict[str, int]:
        return {
            "bloquants": sum(1 for c in self.constats if c.bloque),
            "avertissements": sum(
                1 for c in self.constats if c.gravite == AVERTISSEMENT and not c.derogation
            ),
            "derogations": sum(1 for c in self.constats if c.derogation),
        }

    @property
    def non_audites(self) -> int:
        """Parties du projet que lgpact n'a pas lues (LGA003), hors dérogations."""
        return sum(1 for c in self.constats if c.code == "LGA003" and not c.derogation)

    def reserve(self) -> str:
        """À dire à côté de l'état de la porte : une porte ouverte sur un audit partiel n'est pas un vert."""
        n = self.non_audites
        if not n:
            return ""
        return t(
            f"audit partiel, {n} partie(s) du projet non auditée(s) (LGA003)",
            f"partial audit, {n} part(s) of the project not audited (LGA003)",
        )


def endroit_texte(c: Constat) -> str:
    return c.endroit.texte()


# Le genre de checkpointer est une valeur machine (JSON) ; le Markdown l'affiche dans la langue active.
CHECKPOINTERS_EN = {
    "absent": "none",
    "memoire": "in memory",
    "persistant": "persistent",
    "plateforme": "platform",
    "herite": "inherited",
    "inconnu": "unknown",
}


def genre_checkpointer(genre: str) -> str:
    return t(genre, CHECKPOINTERS_EN.get(genre, genre))


COLONNES_FILS = (
    (("Nœud attendu", "Waiting on node"), "left"),
    (("Graphe", "Graph"), "left"),
    (("Fils", "Threads"), "right"),
    (("Réponse humaine attendue", "Awaiting a human"), "right"),
    (("Dans cette version", "In this version"), "left"),
)


def lignes_fils(b: BilanFils) -> list[list[str]]:
    return [[x.noeud, x.graphe or "–", str(x.fils), str(x.humains), sort_texte(x.sort)] for x in b.lignes]


# =========================================================================== terminal


def terminal(r: Resultat) -> str:
    from io import StringIO

    from rich.console import Console
    from rich.markup import escape
    from rich.table import Table

    tampon = StringIO()
    console = Console(file=tampon, force_terminal=False, width=110, highlight=False, soft_wrap=False)
    if r.mode == "comparaison":
        titre = t(f"Comparaison de {r.nom}", f"Comparison of {r.nom}")
    else:
        titre = t(f"Audit de {r.nom}", f"Audit of {r.nom}")
    console.print(
        f"[bold]lgpact {__version__}[/] · {titre} · {t('révision', 'revision')} {r.revision}"
        + (f" (base {r.base})" if r.base else "")
    )
    graphes, fichiers = len(r.projet.graphes), len(r.projet.fichiers_python)
    console.print(
        t(
            f"{graphes} graphe(s) lu(s) dans {fichiers} fichier(s) Python\n",
            f"{graphes} graph(s) read in {fichiers} Python file(s)\n",
        )
    )
    comparaison = r.mode == "comparaison"
    familles: dict[str, Counter] = defaultdict(Counter)
    for c in r.constats:
        cle = "derogation" if c.derogation else c.gravite
        familles[PAR_CODE[c.code].famille][cle] += 1
    table = Table(title=None, show_edge=False, pad_edge=False)
    table.add_column(t("Famille", "Family"))
    table.add_column(t("Bloquants", "Blocking"), justify="right")
    table.add_column(t("Avertissements", "Warnings"), justify="right")
    table.add_column(t("Dérogations", "Waivers"), justify="right")
    for _code_famille, famille in familles_actives().items():
        compte = familles.get(famille)
        if compte:
            table.add_row(
                famille, str(compte[BLOQUANT]), str(compte[AVERTISSEMENT]), str(compte["derogation"])
            )
    if r.fils is not None:
        console.print(f"{phrase_bilan(r.fils)}\n")
        if r.fils.lignes:
            fils = Table(title=None, show_edge=False, pad_edge=False)
            for titre, justification in COLONNES_FILS:
                fils.add_column(t(*titre), justify=justification)
            for ligne in lignes_fils(r.fils):
                fils.add_row(*map(escape, ligne))
            console.print(fils)
            console.print()
    if r.constats:
        if comparaison:
            console.print(
                t(
                    "Tous les constats de la révision comparée, nouveaux et hérités :",
                    "All findings in the head revision, new and inherited:",
                )
            )
        console.print(table)
        console.print()
    for c in r.nouveaux if comparaison else r.constats:
        if c.derogation:
            etiquette = t("[dim]DÉROGATION[/]", "[dim]WAIVED[/]")
        elif c.gravite == BLOQUANT:
            etiquette = t("[bold red]BLOQUANT[/]", "[bold red]BLOCKING[/]")
        else:
            etiquette = t("[yellow]AVERTISSEMENT[/]", "[yellow]WARNING[/]")
        console.print(f"{etiquette} [bold]{c.code}[/] {PAR_CODE[c.code].titre}")
        console.print(f"  {endroit_texte(c)}")
        console.print(f"  {c.message}", markup=False)
        if c.derogation:
            console.print(t("  Dérogation : ", "  Waiver: ") + c.derogation.justification, markup=False)
        else:
            console.print(t("  Correction : ", "  Fix: ") + c.correction, markup=False)
    if comparaison and r.herites:
        console.print(
            t(
                f"\n[bold]Hérités de {r.base}[/] : {len(r.herites)} constat(s) déjà présent(s) dans la "
                "révision de référence, résumés par règle (détail : `lgpact check`)",
                f"\n[bold]Inherited from {r.base}[/]: {len(r.herites)} finding(s) already in the base "
                "revision, summarized by rule (details: `lgpact check`)",
            ),
            soft_wrap=True,
        )
        noms = (
            ("bloquants", t("bloquant(s)", "blocking")),
            ("avertissements", t("avertissement(s)", "warning(s)")),
            ("derogations", t("dérogation(s)", "waiver(s)")),
        )
        for code, n in r.herites_par_regle():
            parties = ", ".join(f"{n[cle]} {nom}" for cle, nom in noms if n[cle])
            console.print(
                t(
                    f"  HÉRITÉ {code} {PAR_CODE[code].titre} : {parties}",
                    f"  INHERITED {code} {PAR_CODE[code].titre}: {parties}",
                ),
                markup=False,
            )
    for limite in r.limites:
        console.print(t("[dim]Limite : ", "[dim]Limitation: ") + f"{escape(limite)}[/]")
    reserve = (
        t(" [bold yellow]Attention[/] : ", " [bold yellow]Caution[/]: ") + f"{r.reserve()}."
        if r.reserve()
        else ""
    )
    if r.fermee:
        etat = t("[bold red]Porte fermée[/] : ", "[bold red]Gate closed[/]: ")
    else:
        etat = t("[bold green]Porte ouverte[/] : ", "[bold green]Gate open[/]: ")
    console.print(f"\n{etat}{escape(r.bilan())}{reserve}", soft_wrap=True)
    return tampon.getvalue()


# =========================================================================== Mermaid


def ident_mermaid(nom: str) -> str:
    return "n_" + re.sub(r"\W", "_", nom)


def mermaid(g: Graphe, constats: list[Constat]) -> str:
    touches: dict[str, str] = {}
    for c in constats:
        e = c.endroit
        if c.derogation or e.graphe != g.nom or (e.noeud and e.noeud not in g.noeuds):
            continue
        # Plusieurs graphes peuvent porter le même nom dans des fichiers différents.
        if e.fichier != g.fichier and not (e.noeud and g.noeuds[e.noeud].fichier == e.fichier):
            continue
        noeuds = c.details.get("noeuds") or ([c.endroit.noeud] if c.endroit.noeud else [])
        for n in noeuds:
            if touches.get(n) != BLOQUANT:
                touches[n] = c.gravite
    lignes = ["flowchart TD", f'    {ident_mermaid(START)}(["START"])', f'    {ident_mermaid(END)}(["END"])']
    for nom, noeud in g.noeuds.items():
        etiquette = nom.replace('"', "'")
        if noeud.interrompt or nom in g.interrupt_before + g.interrupt_after:
            lignes.append(f'    {ident_mermaid(nom)}{{{{"{etiquette}"}}}}')
        elif noeud.sous_graphe:
            lignes.append(f'    {ident_mermaid(nom)}[["{etiquette}"]]')
        else:
            lignes.append(f'    {ident_mermaid(nom)}["{etiquette}"]')
    vues: set[tuple[str, str, bool]] = set()
    for a in g.aretes:
        cle = (a.source, a.cible, False)
        if cle not in vues and "?" not in (a.source, a.cible):
            vues.add(cle)
            lignes.append(f"    {ident_mermaid(a.source)} --> {ident_mermaid(a.cible)}")
    for c in g.conditionnelles:
        for d in c.destinations:
            cle = (c.source, d, True)
            if cle not in vues:
                vues.add(cle)
                lignes.append(f"    {ident_mermaid(c.source)} -.-> {ident_mermaid(d)}")
        if c.inconnu:
            lignes.append(
                f'    {ident_mermaid(c.source)} -.->|"?"| {ident_mermaid("inconnu_" + c.source)}(("?"))'
            )
    for nom, noeud in g.noeuds.items():
        if noeud.fonction:
            for d in noeud.fonction.destinations_command:
                cle = (nom, d, True)
                if cle not in vues:
                    vues.add(cle)
                    lignes.append(f'    {ident_mermaid(nom)} -.->|"Command"| {ident_mermaid(d)}')
    lignes.append("    classDef bloquant fill:#fde2e1,stroke:#b42318,stroke-width:3px,color:#000")
    lignes.append("    classDef avertissement fill:#fff4d6,stroke:#b54708,stroke-width:2px,color:#000")
    for nom, gravite in sorted(touches.items()):
        if nom in g.noeuds:
            lignes.append(f"    class {ident_mermaid(nom)} {gravite}")
    return "\n".join(lignes)


# =========================================================================== Markdown


def markdown(r: Resultat) -> str:
    porte = t("**fermée**", "**closed**") if r.fermee else t("**ouverte**", "**open**")
    comparaison = r.mode == "comparaison"
    genre = t("comparaison de deux versions", "comparison of two revisions") if comparaison else "audit"
    sortie = [
        t(f"# Rapport lgpact : {r.nom}", f"# lgpact report: {r.nom}"),
        "",
        "| | |",
        "|---|---|",
        t(f"| Projet | `{r.nom}` |", f"| Project | `{r.nom}` |"),
        t(f"| Révision | `{r.revision}`", f"| Revision | `{r.revision}`")
        + (t(f" comparée à `{r.base}`", f" compared with `{r.base}`") if r.base else "")
        + " |",
        f"| Date | {r.date} |",
        f"| Type | {genre} |",
        t("| Porte | ", "| Gate | ")
        + t(f"{porte} : ", f"{porte}: ")
        + r.bilan().rstrip(".")
        + (f" · {r.reserve()}" if r.reserve() else "")
        + " |",
        t(
            f"| Outil | lgpact {__version__}, règles déterministes, code lu sans être exécuté |",
            f"| Tool | lgpact {__version__}, deterministic rules, code read without being run |",
        ),
        "",
        t("## En bref", "## Summary"),
        "",
    ]
    familles: dict[str, Counter] = defaultdict(Counter)
    for c in r.constats:
        familles[PAR_CODE[c.code].famille]["derogation" if c.derogation else c.gravite] += 1
    if comparaison:
        sortie += [
            t(
                "Tous les constats de la révision comparée, nouveaux et hérités :",
                "All findings in the head revision, new and inherited:",
            ),
            "",
        ]
    sortie += [
        t(
            "| Famille | Bloquants | Avertissements | Dérogations |",
            "| Family | Blocking | Warnings | Waivers |",
        ),
        "|---|---:|---:|---:|",
    ]
    for chiffre, famille in familles_actives().items():
        # Configuration (LGA0xx) et contrat (LGA7xx) n'apparaissent que s'ils ont des constats.
        if chiffre in {"0", "7"} and not familles.get(famille):
            continue
        cpt = familles.get(famille, Counter())
        sortie.append(f"| {famille} | {cpt[BLOQUANT]} | {cpt[AVERTISSEMENT]} | {cpt['derogation']} |")
    graphes, fichiers = len(r.projet.graphes), len(r.projet.fichiers_python)
    sortie += [
        "",
        t(
            f"Graphes lus : {graphes} · fichiers Python : {fichiers}",
            f"Graphs read: {graphes} · Python files: {fichiers}",
        ),
        "",
    ]

    if r.fils is not None:
        sortie += [t("## Fils en cours", "## Running threads"), "", f"{phrase_bilan(r.fils)}.", ""]
        if r.fils.lignes:
            sortie += [
                "| " + " | ".join(t(*titre) for titre, _ in COLONNES_FILS) + " |",
                "|---|---|---:|---:|---|",
                *(f"| `{noeud}` | " + " | ".join(reste) + " |" for noeud, *reste in lignes_fils(r.fils)),
                "",
            ]

    # ------------------------------------------------------------ équipe technique
    sortie += [t("## Pour l'équipe technique", "## For the engineering team"), ""]
    actifs = [c for c in r.constats if not c.derogation]
    # Dans une comparaison, le détail va aux constats que le changement introduit ; l'hérité est résumé.
    detailles = [c for c in actifs if c.origine != "herite"] if comparaison else actifs
    if comparaison:
        sortie += [
            t(
                f"Chaque constat est comparé à la révision de référence `{r.base}` : **nouveau** s'il "
                "n'y existait pas (ou n'y bloquait pas), **hérité** s'il y était déjà, au même endroit "
                "(règle, fichier, nœud, clé ou appel ; le numéro de ligne ne compte pas). ",
                f"Each finding is compared with the base revision `{r.base}`: **new** if it was not "
                "there (or did not block there), **inherited** if it was already there, at the same place "
                "(rule, file, node, key or call; the line number does not count). ",
            )
            + (
                t(
                    "La porte ne se ferme que pour un constat bloquant nouveau.",
                    "Only a new blocking finding closes the gate.",
                )
                if r.sur_nouveaux
                else t(
                    "Avec `--gate all`, tout constat bloquant ferme la porte, hérité ou non.",
                    "With `--gate all`, any blocking finding closes the gate, inherited or not.",
                )
            ),
            "",
        ]
    if not detailles:
        if comparaison:
            sortie += [t("Aucun constat nouveau.", "No new findings."), ""]
        else:
            sortie += [t("Aucun constat.", "No findings."), ""]
    groupes = (
        (BLOQUANT, t("Bloquants", "Blocking"), t("Bloquants nouveaux", "New blocking")),
        (AVERTISSEMENT, t("Avertissements", "Warnings"), t("Avertissements nouveaux", "New warnings")),
    )
    for gravite, titre, titre_nouveaux in groupes:
        groupe = [c for c in detailles if c.gravite == gravite]
        if not groupe:
            continue
        sortie += [f"### {titre_nouveaux if comparaison else titre} ({len(groupe)})", ""]
        for c in groupe:
            regle = PAR_CODE[c.code]
            sortie += [
                f"#### {c.code} · {regle.titre}",
                "",
                t(f"- **Endroit** : `{endroit_texte(c)}`", f"- **Location**: `{endroit_texte(c)}`"),
                t(f"- **Constat** : {c.message}", f"- **Finding**: {c.message}"),
                t(f"- **Pourquoi** : {regle.courte}", f"- **Why**: {regle.courte}"),
                t(f"- **Correction** : {c.correction}", f"- **Fix**: {c.correction}"),
                "",
            ]
    if comparaison and r.herites:
        sortie += [
            t(
                f"### Hérités de `{r.base}` ({len(r.herites)})",
                f"### Inherited from `{r.base}` ({len(r.herites)})",
            ),
            "",
            t(
                "Déjà présents dans la révision de référence, résumés par règle. `lgpact check` en donne le détail.",
                "Already in the base revision, summarized by rule. `lgpact check` gives the details.",
            ),
            "",
            t(
                "| Règle | Titre | Bloquants | Avertissements | Dérogations |",
                "| Rule | Title | Blocking | Warnings | Waivers |",
            ),
            "|---|---|---:|---:|---:|",
        ]
        for code, n in r.herites_par_regle():
            sortie.append(
                f"| {code} | {PAR_CODE[code].titre} | {n['bloquants']} | {n['avertissements']} | "
                f"{n['derogations']} |"
            )
        sortie.append("")
    derogees = [c for c in r.constats if c.derogation]
    if derogees:
        sortie += [
            t("### Dérogations appliquées", "### Waivers applied"),
            "",
            t(
                "| Règle | Endroit | Justification | Auteur | Date |",
                "| Rule | Location | Justification | Author | Date |",
            ),
            "|---|---|---|---|---|",
        ]
        for c in derogees:
            d = c.derogation
            assert d is not None
            sortie.append(
                f"| {c.code} | `{endroit_texte(c)}` | {d.justification} | {d.auteur or '?'} | "
                f"{d.date or '?'} |"
            )
        sortie.append("")

    # ------------------------------------------------------------ migration
    a_migrer = sorted({c.code for c in actifs if c.code in {"LGA101", "LGA102"}})
    if comparaison and a_migrer:
        commande = f"lgpact migrate --base {r.base}" + (f" --head {r.tete}" if r.tete else "")
        sortie += [
            t("## Migration proposée", "## Proposed migration"),
            "",
            t(
                f"{' et '.join(a_migrer)} se corrigent sans rien retirer : garder l'ancien nœud ou l'ancienne "
                f"clé le temps que les fils en cours se terminent. `{commande}` écrit ce changement (fragment "
                "Python dans la syntaxe du fichier, dérogation à coller, clé à redéclarer), sans modifier le "
                "projet.",
                f"{' and '.join(a_migrer)} can be fixed without removing anything: keep the old node or the old "
                f"state key until running threads finish. `{commande}` writes this change (a Python snippet in "
                "the file's own style, a waiver to paste, a key to declare again) without touching the "
                "project.",
            ),
            "",
        ]

    # ------------------------------------------------------------ PO et DPO
    sortie += [t("## Pour le PO et le DPO", "## For the product owner and the DPO"), ""]
    sortie += [
        t(
            "Cette partie résume les risques sans jargon. Chaque point renvoie à un code de règle que "
            "l'équipe technique retrouve plus haut.",
            "This section sums up the risks in plain words. Each point gives a rule code the engineering "
            "team can find above.",
        ),
        "",
    ]

    def point(code: str, nombre: int) -> str:
        return t(
            f"- {PAR_CODE[code].pour_po} ({code}, {nombre} endroit(s))",
            f"- {PAR_CODE[code].pour_po} ({code}, {nombre} place(s))",
        )

    bloquants = [c for c in actifs if c.gravite == BLOQUANT]
    if r.sur_nouveaux:
        dette = [c for c in bloquants if c.origine == "herite"]
        bloquants = [c for c in bloquants if c.origine != "herite"]
        sortie += [
            t("### Ce que ce changement introduit et qui bloque", "### What this change adds that blocks"),
            "",
        ]
    else:
        dette = []
        sortie += [t("### Ce qui bloque la mise en production", "### What blocks the release"), ""]
    if bloquants:
        for code, nombre in Counter(c.code for c in bloquants).items():
            sortie.append(point(code, nombre))
    else:
        sortie.append(
            t("- Rien : aucune règle bloquante n'est enfreinte.", "- Nothing: no blocking rule is broken.")
        )
    sortie.append("")
    if dette:
        sortie += [
            t("### Ce qui bloquait déjà avant ce changement", "### What already blocked before this change"),
            "",
            t(
                "Ces points existaient dans la version de référence. Ils ne ferment pas la porte de ce "
                "changement, mais ils bloquent toujours la mise en production (`lgpact check`).",
                "These points were already in the base version. They do not close the gate for this "
                "change, but they still block the release (`lgpact check`).",
            ),
            "",
        ]
        for code, nombre in Counter(c.code for c in dette).items():
            sortie.append(point(code, nombre))
        sortie.append("")
    rgpd = [c for c in actifs if c.code.startswith("LGA3")]
    sortie += [t("### Données personnelles (RGPD)", "### Personal data (GDPR)"), ""]
    if rgpd:
        for code, nombre in Counter(c.code for c in rgpd).items():
            sortie.append(point(code, nombre))
    else:
        sortie.append(
            t(
                "- Aucun risque relevé par les règles de lgpact sur les données personnelles.",
                "- lgpact's rules found no risk to personal data.",
            )
        )
    sortie += [
        t(
            "- Ces règles lisent les noms de clés, la persistance et la configuration des traces ; elles ne "
            "remplacent pas une analyse d'impact (AIPD) ni la revue du registre de traitements.",
            "- These rules read key names, persistence and tracing settings. They do not replace a data "
            "protection impact assessment (DPIA) or a review of the record of processing activities.",
        ),
        "",
    ]
    tracabilite = [
        c for c in actifs if c.code in {"LGA201", "LGA202", "LGA204", "LGA601", "LGA602", "LGA603"}
    ]
    sortie += [
        t("### Contrôle humain, qualité et traçabilité", "### Human oversight, quality and traceability"),
        "",
    ]
    if tracabilite:
        for code, nombre in Counter(c.code for c in tracabilite).items():
            sortie.append(point(code, nombre))
    else:
        sortie.append(
            t(
                "- Validation humaine, évaluations et traces : rien à signaler.",
                "- Human approval, evals and traces: nothing to report.",
            )
        )
    sortie.append("")
    autres = [c for c in actifs if c.gravite == AVERTISSEMENT and c not in rgpd and c not in tracabilite]
    if autres:
        sortie += [
            t(
                "### Points d'attention (n'empêchent pas la mise en production)",
                "### Points to watch (they do not block the release)",
            ),
            "",
        ]
        for code, nombre in Counter(c.code for c in autres).items():
            sortie.append(point(code, nombre))
        sortie.append("")
    if derogees:
        sortie += [
            t(
                f"Exceptions décidées par l'équipe et justifiées par écrit : {len(derogees)} "
                "(détail dans « Dérogations appliquées »).",
                f"Exceptions the team decided and justified in writing: {len(derogees)} "
                "(details under “Waivers applied”).",
            ),
            "",
        ]

    # ------------------------------------------------------------ graphes
    principaux = [g for g in r.projet.graphes if g.noeuds]
    if principaux:
        sortie += [
            t("## Graphes", "## Graphs"),
            "",
            t(
                "Nœuds en rouge : constat bloquant ; en orange : avertissement ; "
                "hexagone : le nœud peut interrompre (validation humaine) ; flèches pointillées : routage "
                "conditionnel.",
                "Red nodes: blocking finding. Orange: warning. Hexagon: the node can interrupt "
                "(human approval). Dotted arrows: conditional routing.",
            ),
            "",
        ]
        for g in principaux:
            cp = g.checkpointer
            etat, cles = (g.etat.nom, len(g.etat.cles)) if g.etat else ("?", "?")
            sortie += [
                f"### {g.nom}",
                "",
                t(
                    f"`{g.fichier}:{g.ligne}` · état : `{etat}` ({cles} clés) · checkpointer : {cp.genre}",
                    f"`{g.fichier}:{g.ligne}` · state: `{etat}` ({cles} keys) · checkpointer: {genre_checkpointer(cp.genre)}",
                )
                + (f" (`{cp.texte}`)" if cp.texte else "")
                + (t(" · sous-graphe", " · subgraph") if g.sous_graphe else ""),
                "",
                "```mermaid",
                mermaid(g, r.constats),
                "```",
                "",
            ]

    # ------------------------------------------------------------ limites
    sortie += [t("## Limites de cet audit", "## Limits of this audit"), ""]
    sortie.append(
        t(
            "- Le code est lu sans être exécuté (ADR 0003) : un graphe construit de façon très dynamique "
            "peut être incomplet. Aucun défaut n'est deviné à partir de ce qui n'est pas résolu ; ce qui "
            "n'a pas été lu est listé ci-dessous (LGA003).",
            "- The code is read without being run (ADR 0003): a graph built in a very dynamic way may be "
            "incomplete. No defect is guessed from what cannot be resolved; what was not read is listed "
            "below (LGA003).",
        )
    )
    sortie.append(
        t(
            "- Les effets de bord et les données personnelles sont repérés par leur nom dans le code",
            "- Side effects and personal data are spotted by their names in the code",
        )
        + (
            t(
                ", et par le contrat de l'agent là où il se prononce.",
                ", and by the agent's contract where it says so.",
            )
            if r.contrat
            else "."
        )
    )
    for c in r.constats:
        if c.code == "LGA003" and not c.derogation:
            sortie.append(
                t(
                    f"- Non audité ({endroit_texte(c)}) : {c.message}",
                    f"- Not audited ({endroit_texte(c)}): {c.message}",
                )
            )
    for g in r.projet.graphes:
        if g.etat and g.etat.inconnu:
            sortie.append(
                t(
                    f"- `{g.nom}` : l'état `{g.etat.nom}` n'a pas pu être lu entièrement.",
                    f"- `{g.nom}`: the state `{g.etat.nom}` could not be read in full.",
                )
            )
    for limite in r.limites:
        sortie.append(f"- {limite}")
    sortie.append("")
    return "\n".join(sortie)


# =========================================================================== JSON


def constat_json(c: Constat) -> dict:
    e = c.endroit
    return {
        "code": c.code,
        "titre": PAR_CODE[c.code].titre,
        "famille": PAR_CODE[c.code].famille,
        "gravite": c.gravite,
        "bloque": c.bloque,
        "origine": c.origine or None,  # `lgpact diff` : « nouveau » ou « herite » ; null dans un audit
        "message": c.message,
        "endroit": {
            "fichier": e.fichier,
            "ligne": e.ligne,
            "noeud": e.noeud,
            "cle": e.cle,
            "graphe": e.graphe,
        },
        "correction": c.correction,
        "explication": PAR_CODE[c.code].courte,
        "derogation": None
        if c.derogation is None
        else {
            "justification": c.derogation.justification,
            "auteur": c.derogation.auteur,
            "date": c.derogation.date,
            "endroit": c.derogation.endroit,
        },
        "details": c.details,
    }


def graphe_json(g: Graphe) -> dict:
    return {
        "nom": g.nom,
        "ident": g.ident,
        "fichier": g.fichier,
        "ligne": g.ligne,
        "etat": None
        if g.etat is None
        else {
            "nom": g.etat.nom,
            "genre": g.etat.genre,
            "inconnu": g.etat.inconnu,
            "cles": {
                k: {"type": v.type_texte, "reducteur": v.reducteur, "obligatoire": v.obligatoire}
                for k, v in g.etat.cles.items()
            },
        },
        "noeuds": sorted(g.noeuds),
        "interruptions": sorted(g.interruptions),
        "aretes": [[a.source, a.cible] for a in g.aretes],
        "conditionnelles": [
            {"source": c.source, "destinations": c.destinations, "path_map": c.path_map, "inconnu": c.inconnu}
            for c in g.conditionnelles
        ],
        "checkpointer": g.checkpointer.genre,
        "sous_graphe": g.sous_graphe,
        "inconnu": g.inconnu,
    }


def json_(r: Resultat) -> str:
    donnees = {
        "outil": "lgpact",
        "version": __version__,
        "schema": SCHEMA_JSON,
        "mode": r.mode,
        "projet": r.nom,
        "revision": r.revision,
        "base": r.base or None,
        "date": r.date,
        "porte": "fermee" if r.fermee else "ouverte",
        # Ce qui ferme la porte : « nouveaux » (défaut de `lgpact diff`) ou « tous » (`check`, `--gate all`).
        "porte_sur": "nouveaux" if r.sur_nouveaux else "tous",
        "resume": {
            **r.compte(),
            "non_audites": r.non_audites,
            **(
                {"nouveaux": r.compte_de(r.nouveaux), "herites": r.compte_de(r.herites)}
                if r.mode == "comparaison"
                else {}
            ),
        },
        "constats": [constat_json(c) for c in r.constats],
        "graphes": [graphe_json(g) for g in r.projet.graphes],
        "limites": r.limites,
        # `lgpact diff --threads` ; null sans cette option. Des comptes, jamais un identifiant de fil.
        "fils": asdict(r.fils) if r.fils is not None else None,
    }
    return json.dumps(donnees, ensure_ascii=False, indent=2)


# =========================================================================== SARIF


def sarif(r: Resultat) -> str:
    utilises = sorted({c.code for c in r.constats})
    regles = [
        {
            "id": regle.code,
            "name": regle.titre,
            "shortDescription": {"text": regle.titre},
            "fullDescription": {"text": regle.longue},
            "help": {"text": f"{regle.courte}\n" + t("Correction : ", "Fix: ") + regle.correction},
            "defaultConfiguration": {"level": "error" if regle.gravite == BLOQUANT else "warning"},
            "properties": {"tags": [regle.famille]},
        }
        for regle in REGLES
        if regle.code in utilises
    ]
    resultats = []
    for c in r.constats:
        fichier = c.endroit.fichier or r.fichier_defaut
        resultat = {
            "ruleId": c.code,
            "level": "error" if c.gravite == BLOQUANT else "warning",
            "message": {"text": c.message},
        }
        if fichier:
            resultat["locations"] = [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": fichier},
                        "region": {"startLine": max(c.endroit.ligne, 1)},
                    }
                }
            ]
        if c.origine:
            resultat["baselineState"] = "unchanged" if c.origine == "herite" else "new"
        if c.derogation:
            resultat["suppressions"] = [{"kind": "external", "justification": c.derogation.justification}]
        resultats.append(resultat)
    donnees = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "lgpact",
                        "version": __version__,
                        "informationUri": "https://github.com/andrami-pro/lgpact",
                        "rules": regles,
                    }
                },
                "results": resultats,
            }
        ],
    }
    return json.dumps(donnees, ensure_ascii=False, indent=2)


FORMATS = {"terminal": terminal, "markdown": markdown, "json": json_, "sarif": sarif}
