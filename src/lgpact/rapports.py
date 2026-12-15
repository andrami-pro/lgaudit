"""Les rapports : terminal, Markdown en français (avec diagramme Mermaid), JSON stable, SARIF."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from lgpact import __version__
from lgpact.catalogue import AVERTISSEMENT, BLOQUANT, FAMILLES, PAR_CODE, REGLES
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

    @property
    def fermee(self) -> bool:
        return porte_fermee(self.constats)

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
        return f"audit partiel, {n} partie(s) du projet non auditée(s) (LGA003)" if n else ""


def endroit_texte(c: Constat) -> str:
    return c.endroit.texte()


# =========================================================================== terminal


def terminal(r: Resultat) -> str:
    from io import StringIO

    from rich.console import Console
    from rich.table import Table

    tampon = StringIO()
    console = Console(file=tampon, force_terminal=False, width=110, highlight=False, soft_wrap=False)
    titre = "Comparaison" if r.mode == "comparaison" else "Audit"
    console.print(
        f"[bold]lgpact {__version__}[/] · {titre} de {r.nom} · révision {r.revision}"
        + (f" (base {r.base})" if r.base else "")
    )
    console.print(
        f"{len(r.projet.graphes)} graphe(s) lu(s) dans {len(r.projet.fichiers_python)} fichier(s) Python\n"
    )
    familles: dict[str, Counter] = defaultdict(Counter)
    for c in r.constats:
        cle = "derogation" if c.derogation else c.gravite
        familles[PAR_CODE[c.code].famille][cle] += 1
    table = Table(title=None, show_edge=False, pad_edge=False)
    table.add_column("Famille")
    table.add_column("Bloquants", justify="right")
    table.add_column("Avertissements", justify="right")
    table.add_column("Dérogations", justify="right")
    for _code_famille, famille in FAMILLES.items():
        compte = familles.get(famille)
        if compte:
            table.add_row(
                famille, str(compte[BLOQUANT]), str(compte[AVERTISSEMENT]), str(compte["derogation"])
            )
    if r.constats:
        console.print(table)
        console.print()
    for c in r.constats:
        if c.derogation:
            etiquette = "[dim]DÉROGATION[/]"
        elif c.gravite == BLOQUANT:
            etiquette = "[bold red]BLOQUANT[/]"
        else:
            etiquette = "[yellow]AVERTISSEMENT[/]"
        console.print(f"{etiquette} [bold]{c.code}[/] {PAR_CODE[c.code].titre}")
        console.print(f"  {endroit_texte(c)}")
        console.print(f"  {c.message}", markup=False)
        if c.derogation:
            console.print(f"  Dérogation : {c.derogation.justification}", markup=False)
        else:
            console.print(f"  Correction : {c.correction}", markup=False)
    for limite in r.limites:
        console.print(f"[dim]Limite : {limite}[/]")
    n = r.compte()
    reserve = f" [bold yellow]Attention[/] : {r.reserve()}." if r.reserve() else ""
    if r.fermee:
        console.print(
            f"\n[bold red]Porte fermée[/] : {n['bloquants']} constat(s) bloquant(s), "
            f"{n['avertissements']} avertissement(s), {n['derogations']} dérogation(s).{reserve}",
            soft_wrap=True,
        )
    else:
        console.print(
            f"\n[bold green]Porte ouverte[/] : 0 constat bloquant, {n['avertissements']} avertissement(s), "
            f"{n['derogations']} dérogation(s).{reserve}",
            soft_wrap=True,
        )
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
    n = r.compte()
    porte = "**fermée**" if r.fermee else "**ouverte**"
    sortie = [
        f"# Rapport lgpact : {r.nom}",
        "",
        "| | |",
        "|---|---|",
        f"| Projet | `{r.nom}` |",
        f"| Révision | `{r.revision}`" + (f" comparée à `{r.base}`" if r.base else "") + " |",
        f"| Date | {r.date} |",
        f"| Type | {'comparaison de deux versions' if r.mode == 'comparaison' else 'audit'} |",
        f"| Porte | {porte} : {n['bloquants']} bloquant(s), {n['avertissements']} avertissement(s), "
        f"{n['derogations']} dérogation(s)" + (f" · {r.reserve()}" if r.reserve() else "") + " |",
        f"| Outil | lgpact {__version__}, règles déterministes, code lu sans être exécuté |",
        "",
        "## En bref",
        "",
    ]
    familles: dict[str, Counter] = defaultdict(Counter)
    for c in r.constats:
        familles[PAR_CODE[c.code].famille]["derogation" if c.derogation else c.gravite] += 1
    sortie += ["| Famille | Bloquants | Avertissements | Dérogations |", "|---|---:|---:|---:|"]
    for famille in FAMILLES.values():
        if famille in {"configuration", "contrat"} and not familles.get(famille):
            continue
        cpt = familles.get(famille, Counter())
        sortie.append(f"| {famille} | {cpt[BLOQUANT]} | {cpt[AVERTISSEMENT]} | {cpt['derogation']} |")
    sortie += [
        "",
        f"Graphes lus : {len(r.projet.graphes)} · fichiers Python : {len(r.projet.fichiers_python)}",
        "",
    ]

    # ------------------------------------------------------------ équipe technique
    sortie += ["## Pour l'équipe technique", ""]
    actifs = [c for c in r.constats if not c.derogation]
    if not actifs:
        sortie += ["Aucun constat.", ""]
    for gravite, titre in ((BLOQUANT, "Bloquants"), (AVERTISSEMENT, "Avertissements")):
        groupe = [c for c in actifs if c.gravite == gravite]
        if not groupe:
            continue
        sortie += [f"### {titre} ({len(groupe)})", ""]
        for c in groupe:
            regle = PAR_CODE[c.code]
            sortie += [
                f"#### {c.code} · {regle.titre}",
                "",
                f"- **Endroit** : `{endroit_texte(c)}`",
                f"- **Constat** : {c.message}",
                f"- **Pourquoi** : {regle.courte}",
                f"- **Correction** : {c.correction}",
                "",
            ]
    derogees = [c for c in r.constats if c.derogation]
    if derogees:
        sortie += [
            "### Dérogations appliquées",
            "",
            "| Règle | Endroit | Justification | Auteur | Date |",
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
    if r.mode == "comparaison" and a_migrer:
        commande = f"lgpact migrate --base {r.base}" + (f" --head {r.tete}" if r.tete else "")
        sortie += [
            "## Migration proposée",
            "",
            f"{' et '.join(a_migrer)} se corrigent sans rien retirer : garder l'ancien nœud ou l'ancienne clé "
            f"le temps que les fils en cours se terminent. `{commande}` écrit ce changement (fragment Python "
            "dans la syntaxe du fichier, dérogation à coller, clé à redéclarer), sans modifier le projet.",
            "",
        ]

    # ------------------------------------------------------------ PO et DPO
    sortie += ["## Pour le PO et le DPO", ""]
    sortie += [
        "Cette partie résume les risques sans jargon. Chaque point renvoie à un code de règle que "
        "l'équipe technique retrouve plus haut.",
        "",
    ]
    bloquants = [c for c in actifs if c.gravite == BLOQUANT]
    sortie += ["### Ce qui bloque la mise en production", ""]
    if bloquants:
        for code, nombre in Counter(c.code for c in bloquants).items():
            sortie.append(f"- {PAR_CODE[code].pour_po} ({code}, {nombre} endroit(s))")
    else:
        sortie.append("- Rien : aucune règle bloquante n'est enfreinte.")
    sortie.append("")
    rgpd = [c for c in actifs if c.code.startswith("LGA3")]
    sortie += ["### Données personnelles (RGPD)", ""]
    if rgpd:
        for code, nombre in Counter(c.code for c in rgpd).items():
            sortie.append(f"- {PAR_CODE[code].pour_po} ({code}, {nombre} endroit(s))")
    else:
        sortie.append("- Aucun risque relevé par les règles de lgpact sur les données personnelles.")
    sortie += [
        "- Ces règles lisent les noms de clés, la persistance et la configuration des traces ; elles ne "
        "remplacent pas une analyse d'impact (AIPD) ni la revue du registre de traitements.",
        "",
    ]
    tracabilite = [
        c for c in actifs if c.code in {"LGA201", "LGA202", "LGA204", "LGA601", "LGA602", "LGA603"}
    ]
    sortie += ["### Contrôle humain, qualité et traçabilité", ""]
    if tracabilite:
        for code, nombre in Counter(c.code for c in tracabilite).items():
            sortie.append(f"- {PAR_CODE[code].pour_po} ({code}, {nombre} endroit(s))")
    else:
        sortie.append("- Validation humaine, évaluations et traces : rien à signaler.")
    sortie.append("")
    autres = [c for c in actifs if c.gravite == AVERTISSEMENT and c not in rgpd and c not in tracabilite]
    if autres:
        sortie += ["### Points d'attention (n'empêchent pas la mise en production)", ""]
        for code, nombre in Counter(c.code for c in autres).items():
            sortie.append(f"- {PAR_CODE[code].pour_po} ({code}, {nombre} endroit(s))")
        sortie.append("")
    if derogees:
        sortie += [
            f"Exceptions décidées par l'équipe et justifiées par écrit : {len(derogees)} "
            "(détail dans « Dérogations appliquées »).",
            "",
        ]

    # ------------------------------------------------------------ graphes
    principaux = [g for g in r.projet.graphes if g.noeuds]
    if principaux:
        sortie += [
            "## Graphes",
            "",
            "Nœuds en rouge : constat bloquant ; en orange : avertissement ; "
            "hexagone : le nœud peut interrompre (validation humaine) ; flèches pointillées : routage "
            "conditionnel.",
            "",
        ]
        for g in principaux:
            cp = g.checkpointer
            sortie += [
                f"### {g.nom}",
                "",
                f"`{g.fichier}:{g.ligne}` · état : `{g.etat.nom if g.etat else '?'}` "
                f"({len(g.etat.cles) if g.etat else '?'} clés) · checkpointer : {cp.genre}"
                + (f" (`{cp.texte}`)" if cp.texte else "")
                + (" · sous-graphe" if g.sous_graphe else ""),
                "",
                "```mermaid",
                mermaid(g, r.constats),
                "```",
                "",
            ]

    # ------------------------------------------------------------ limites
    sortie += ["## Limites de cet audit", ""]
    sortie.append(
        "- Le code est lu sans être exécuté (ADR 0003) : un graphe construit de façon très dynamique "
        "peut être incomplet. Ce qui n'est pas résolu est marqué inconnu et ne produit jamais de constat "
        "bloquant."
    )
    sortie.append(
        "- Les effets de bord et les données personnelles sont repérés par leur nom dans le code"
        + (", et par le contrat de l'agent là où il se prononce." if r.contrat else ".")
    )
    for c in r.constats:
        if c.code == "LGA003" and not c.derogation:
            sortie.append(f"- Non audité ({endroit_texte(c)}) : {c.message}")
    for g in r.projet.graphes:
        if g.inconnu:
            sortie.append(f"- `{g.nom}` : une partie des nœuds ou des arêtes n'a pas pu être résolue.")
        if g.etat and g.etat.inconnu:
            sortie.append(f"- `{g.nom}` : l'état `{g.etat.nom}` n'a pas pu être lu entièrement.")
    for e in r.projet.erreurs_lecture:
        sortie.append(f"- Fichier non lu : {e}")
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
        "resume": {**r.compte(), "non_audites": r.non_audites},
        "constats": [constat_json(c) for c in r.constats],
        "graphes": [graphe_json(g) for g in r.projet.graphes],
        "limites": r.limites,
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
            "help": {"text": f"{regle.courte}\nCorrection : {regle.correction}"},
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
