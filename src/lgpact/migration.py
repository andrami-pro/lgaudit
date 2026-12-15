"""`lgpact migrate` : écrire la migration additive qui lève LGA101 et LGA102.

`lgpact diff` dit qu'un nœud ou une clé d'état a disparu. Ici, on écrit le changement à faire : le
fragment Python dans la syntaxe du fichier, la dérogation à coller, la clé à redéclarer. Rien n'est
modifié dans le projet audité : la sortie est un document Markdown à appliquer à la main.
"""

from __future__ import annotations

import ast
import datetime as dt
from dataclasses import dataclass
from pathlib import Path

from lgpact.comparaison import apparier, comparer, membres
from lgpact.config import Configuration
from lgpact.contrat import chaine
from lgpact.modele import END, Cle, Etat, Graphe, Projet
from lgpact.regles import Constat

DUREE_PAR_DEFAUT = 30
METHODES_ARETES = ("add_edge", "add_conditional_edges")
SANS_MIGRATION = {
    "LGA103": "le nouveau type refuse des valeurs que des points de reprise contiennent peut-être déjà, et "
    "lgpact ne lit pas les points de reprise. À la main : revenir au type précédent (ou l'élargir), garder "
    "la clé facultative, ou migrer les points de reprise avant le déploiement.",
    "LGA104": "changer un réducteur change la façon dont les valeurs déjà accumulées se combinent, et aucun "
    "fragment de code ne rend les deux lectures compatibles. À la main : remettre l'ancien réducteur sur "
    "cette clé et introduire une nouvelle clé qui porte le nouveau.",
}


@dataclass
class Source:
    """Un fichier Python d'une révision, avec son arbre s'il se lit."""

    chemin: str
    texte: str
    arbre: ast.Module | None

    @classmethod
    def lire(cls, dossier: Path, relatif: str) -> Source:
        try:
            contenu = (dossier / relatif).read_text(encoding="utf-8")
            return cls(relatif, contenu, ast.parse(contenu))
        except (OSError, SyntaxError, ValueError):
            return cls(relatif, "", None)

    def segment(self, noeud: ast.AST) -> str:
        return ast.get_source_segment(self.texte, noeud) or ""

    def indentation(self, ligne: int) -> str:
        lignes = self.texte.splitlines()
        if not 0 < ligne <= len(lignes):
            return ""
        return lignes[ligne - 1][: len(lignes[ligne - 1]) - len(lignes[ligne - 1].lstrip())]

    def appels(self, methodes: tuple[str, ...], nom: str, variable: str) -> list[ast.Call]:
        """Les appels `x.add_node("nom", …)` ou `x.add_edge("nom", …)` du fichier, dans l'ordre."""
        if self.arbre is None:
            return []
        trouves = [
            n
            for n in ast.walk(self.arbre)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr in methodes
            and premier_argument(n) is not None
            and nom_argument(premier_argument(n)) == nom
        ]
        # Deux graphes d'un même fichier peuvent porter le même nom de nœud : la variable départage.
        du_graphe = [n for n in trouves if ast.unparse(n.func.value) == variable]  # type: ignore[union-attr]
        return sorted(du_graphe or trouves, key=lambda n: (n.lineno, n.col_offset))


def premier_argument(appel: ast.Call) -> ast.AST | None:
    if appel.args:
        return appel.args[0]
    for kw in appel.keywords:
        if kw.arg in {"node", "source", "start_key"}:
            return kw.value
    return None


def nom_argument(arg: ast.AST | None) -> str | None:
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    if isinstance(arg, ast.Name | ast.Attribute):
        return ast.unparse(arg).split(".")[-1]
    return None


def fragment(source: Source, appel: ast.Call, ancien: str | None = None) -> str:
    """Le texte de l'appel tel qu'il est écrit dans le fichier ; avec `ancien`, son premier argument renommé.

    Dans une chaîne `StateGraph(…).add_node(…).add_node(…)`, seul le maillon est rendu (« .add_node(…) »).
    """
    texte = source.segment(appel)
    recepteur = appel.func.value  # type: ignore[union-attr]
    if isinstance(recepteur, ast.Call):
        texte = texte[len(source.segment(recepteur)) :].lstrip()
    if ancien is None:
        return texte
    arg = premier_argument(appel)
    ecrit = source.segment(arg) if arg is not None else ""
    debut = texte.find("(") + 1
    position = texte.find(ecrit, debut) if ecrit else -1
    if position < 0:
        return texte
    if isinstance(arg, ast.Constant):
        guillemet = ecrit[0] if ecrit[0] in "'\"" else '"'
        nouveau = f"{guillemet}{ancien}{guillemet}"
    elif appel.func.attr == "add_node" and len(appel.args) == 1:  # type: ignore[union-attr]
        nouveau = f'"{ancien}", {ecrit}'  # add_node(fonction) : le nom venait de la fonction
    else:
        nouveau = f'"{ancien}"'
    return texte[:position] + nouveau + texte[position + len(ecrit) :]


def variable_du_graphe(g: Graphe) -> str:
    return g.ident.rsplit("::", 1)[-1]


def definition(source: Source, nom: str) -> ast.AST | None:
    if source.arbre is None:
        return None
    for n in ast.walk(source.arbre):
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and n.name == nom:
            return n
    return None


def bloc(langage: str, lignes: list[str]) -> list[str]:
    return [f"```{langage}", *lignes, "```", ""]


# =========================================================================== le document


@dataclass
class Migration:
    base: Projet
    tete: Projet
    dossier_base: Path
    dossier_tete: Path
    config: Configuration
    ref_base: str
    ref_tete: str  # vide : l'arbre de travail
    aujourd_hui: dt.date

    def __post_init__(self) -> None:
        contrat = self.config.contrat
        self.duree = (contrat.duree_fil_jours if contrat else None) or DUREE_PAR_DEFAUT
        self.duree_declaree = bool(contrat and contrat.duree_fil_jours)
        self.retrait = self.aujourd_hui + dt.timedelta(days=self.duree)
        self._sources: dict[tuple[bool, str], Source] = {}
        paires, _ = apparier(self.base, self.tete)
        self.paires = {nouveau.nom: (ancien, nouveau) for ancien, nouveau in paires}

    def source(self, relatif: str, base: bool = False) -> Source:
        cle = (base, relatif)
        if cle not in self._sources:
            self._sources[cle] = Source.lire(self.dossier_base if base else self.dossier_tete, relatif)
        return self._sources[cle]

    @property
    def prefixe(self) -> str:
        return "tool.lgpact." if self.config.source.endswith("pyproject.toml") else ""

    # ----------------------------------------------------------------------- document

    def markdown(self) -> str:
        constats = comparer(self.base, self.tete)
        concernes = [c for c in constats if c.code in {"LGA101", "LGA102", "LGA103", "LGA104"}]
        origine = (
            "`contrat.duree_fil_jours`"
            if self.duree_declaree
            else "durée par défaut, le contrat ne déclare pas `duree_fil_jours`"
        )
        s = [
            f"# Migration additive : {Path(self.tete.racine).name}",
            "",
            "| | |",
            "|---|---|",
            f"| Révision de référence | `{self.ref_base}` |",
            f"| Révision migrée | `{self.ref_tete or 'arbre de travail'}` |",
            f"| Date | {self.aujourd_hui.isoformat()} |",
            f"| Retrait possible après | {self.retrait.isoformat()} (aujourd'hui + {self.duree} jours : "
            f"{origine}) |",
            "",
        ]
        if not concernes:
            s += [
                "Rien à migrer : aucun nœud ni aucune clé d'état n'a disparu ou changé de façon "
                f"incompatible depuis `{self.ref_base}` (LGA101 à LGA104).",
                "",
            ]
            return "\n".join(s)
        s += [
            "Les fils commencés avant le déploiement gardent, dans leur point de reprise, les noms de nœuds "
            "et les clés d'état de l'ancienne version. Ce document écrit ce qu'il faut remettre pour "
            "qu'ils reprennent. lgpact n'a modifié aucun fichier : les fragments sont à appliquer à la main"
            + (f", sur `{self.ref_tete}`." if self.ref_tete else "."),
            "",
        ]
        disparus: dict[str, list[Constat]] = {}
        for c in concernes:
            if c.code == "LGA101" and c.details.get("revision") == "base":
                disparus.setdefault(c.endroit.graphe, []).append(c)
            elif c.code == "LGA101":
                s += self.noeud(c)
            elif c.code == "LGA102":
                s += self.cle(c)
            else:
                s += self.sans_migration(c)
        for nom, groupe in disparus.items():
            s += self.graphe_disparu(nom, groupe)
        s += [
            "## Vérifier",
            "",
            f"Une fois les fragments appliqués, `lgpact diff --base {self.ref_base}` (sur l'arbre de "
            "travail) ne doit plus montrer LGA101 ni LGA102. Les fragments sont déduits du code lu sans "
            "l'exécuter : les relire avant de les fusionner.",
            "",
        ]
        return "\n".join(s)

    # ----------------------------------------------------------------------- LGA101

    def noeud(self, c: Constat) -> list[str]:
        nom, renomme = c.endroit.noeud, c.details.get("renomme_en", "")
        ancien, nouveau = self.paires[c.endroit.graphe]
        s = [f"## LGA101 · nœud « {nom} » (graphe `{nouveau.nom}`)", "", c.message, ""]
        lignes = self.fragment_renomme(nom, renomme, nouveau) if renomme else None
        if lignes is None:
            lignes = self.fragment_supprime(nom, ancien, nouveau)
        s += lignes
        if nom in ancien.interrupt_before + ancien.interrupt_after:
            s += [
                f"`compile()` citait « {nom} » dans `interrupt_before` ou `interrupt_after` : l'y remettre, à "
                "côté du nouveau nom.",
                "",
            ]
        s += self.derogation(nom, renomme)
        if nom in ancien.interruptions:
            s += [
                f"`lgpact diff` signalera encore LGA105 (avertissement) pour les arêtes qui menaient à "
                f"« {nom} » : c'est attendu, les nouvelles exécutions n'y passent plus.",
                "",
            ]
        return s

    def fragment_renomme(self, nom: str, renomme: str, nouveau: Graphe) -> list[str] | None:
        """Garder l'ancien nom comme nœud qui pointe sur la nouvelle fonction, avec les mêmes sorties."""
        source = self.source(nouveau.fichier)
        variable = variable_du_graphe(nouveau)
        ajouts = source.appels(("add_node",), renomme, variable)
        if not ajouts:
            return None
        ajout = ajouts[0]
        aretes = source.appels(METHODES_ARETES, renomme, variable)
        chaine_ = isinstance(ajout.func.value, ast.Call)  # type: ignore[union-attr]
        marge = "" if chaine_ else source.indentation(ajout.lineno)
        commentaire = (
            f"  # ancien nom de « {renomme} », pour les fils en pause ; à retirer après le {self.retrait}"
        )
        code = [marge + fragment(source, ajout, nom) + commentaire]
        code += [marge + fragment(source, a, nom) for a in aretes]
        apres = max(n.end_lineno or n.lineno for n in [ajout, *aretes])
        ou = (
            f"dans la chaîne d'appels, après le maillon de la ligne {apres}"
            if chaine_
            else f"après la ligne {apres}"
        )
        s = [
            f"« {nom} » est devenu « {renomme} ». Garder l'ancien nom comme nœud qui exécute la même fonction "
            f"et qui a les mêmes sorties : un fil en pause sur « {nom} » reprend alors comme sur « {renomme} ».",
            "",
            f"À ajouter dans `{nouveau.fichier}`, {ou} :",
            "",
            *bloc("python", code),
        ]
        if not aretes and not (
            nouveau.noeuds[renomme].fonction and nouveau.noeuds[renomme].fonction.destinations_command
        ):
            s += [
                f"Aucune arête sortante de « {renomme} » n'est écrite en clair dans ce fichier : vérifier "
                f"que « {nom} » a bien une suite.",
                "",
            ]
        return s

    def fragment_supprime(self, nom: str, ancien: Graphe, nouveau: Graphe) -> list[str]:
        """Remettre le nœud tel qu'il était dans la révision de référence."""
        source = self.source(ancien.fichier, base=True)
        variable = variable_du_graphe(ancien)
        ajouts = source.appels(("add_node",), nom, variable)
        if not ajouts:
            return [
                f"Pas de fragment automatique : dans `{self.ref_base}`, « {nom} » n'était pas ajouté par un "
                f"`add_node` littéral de `{ancien.fichier}`. Remettre le nœud et ses arêtes sortantes à la "
                "main, tels qu'ils étaient.",
                "",
            ]
        aretes = source.appels(METHODES_ARETES, nom, variable)
        commentaire = f"  # conservé pour les fils en pause ; à retirer après le {self.retrait}"
        marge = self.source(nouveau.fichier).indentation(nouveau.compile_ligne or nouveau.ligne)
        code = [marge + fragment(source, ajouts[0]) + commentaire]
        code += [marge + fragment(source, a) for a in aretes]
        ou = (
            f"avant `compile()` (ligne {nouveau.compile_ligne})"
            if nouveau.compile_ligne
            else "là où le graphe est construit"
        )
        s = [
            f"« {nom} » a été supprimé sans remplaçant reconnaissable. Le remettre tel qu'il était dans "
            f"`{self.ref_base}`, avec ses sorties, sans le relier au reste : seuls les fils déjà en cours y passent.",
            "",
            f"À ajouter dans `{nouveau.fichier}`, {ou} :",
            "",
            *bloc("python", code),
        ]
        fonction = ancien.noeuds[nom].fonction
        if fonction and fonction.nom:
            fichier_fn = fonction.fichier or ancien.fichier
            if definition(self.source(fichier_fn), fonction.nom) is None:
                avant = definition(self.source(fichier_fn, base=True), fonction.nom)
                if avant is not None:
                    s += [
                        f"La fonction `{fonction.nom}` n'existe plus dans `{fichier_fn}` : la remettre aussi "
                        f"(telle qu'elle était dans `{self.ref_base}`).",
                        "",
                        *bloc("python", self.source(fichier_fn, base=True).segment(avant).splitlines()),
                    ]
        perdues = sorted(ancien.cibles().get(nom, set()) - set(nouveau.noeuds) - {END, nom})
        if perdues:
            s += [
                f"Attention : « {nom} » menait à {', '.join(f'« {p} »' for p in perdues)}, qui n'existe(nt) "
                "plus dans la nouvelle version. Ces arêtes sont à rediriger à la main.",
                "",
            ]
        return s

    def derogation(self, nom: str, renomme: str) -> list[str]:
        raison = f"Ancien nom du nœud « {renomme} »" if renomme else "Nœud retiré du parcours"
        fichier = self.config.source or "lgpact.toml"
        return [
            f"« {nom} » n'a plus d'arête entrante : LGA402 (nœud inaccessible) le signalera. Dérogation à "
            f"coller dans `{fichier}` :",
            "",
            *bloc(
                "toml",
                [
                    f"[[{self.prefixe}derogations]]",
                    'regle = "LGA402"',
                    f"endroit = {chaine(nom)}",
                    "justification = "
                    + chaine(
                        f"{raison}, conservé pour les fils en pause ; à retirer après le "
                        f"{self.retrait.isoformat()} ({self.duree} jours, durée d'un fil)."
                    ),
                    'auteur = ""  # à renseigner',
                    f'date = "{self.aujourd_hui.isoformat()}"',
                ],
            ),
        ]

    def graphe_disparu(self, nom: str, constats: list[Constat]) -> list[str]:
        noeuds = ", ".join(f"« {c.endroit.noeud} »" for c in constats)
        fichier = constats[0].endroit.fichier
        return [
            f"## LGA101 · graphe « {nom} » disparu",
            "",
            f"Pas de migration automatique : le graphe entier a disparu ({noeuds}), il n'y a plus de "
            "construction où remettre ses nœuds. À la main : restaurer le fichier "
            f"(`git checkout {self.ref_base} -- {fichier}`) le temps que ses fils se terminent, ou terminer "
            "ces fils avant le déploiement.",
            "",
        ]

    # ----------------------------------------------------------------------- LGA102

    def cle(self, c: Constat) -> list[str]:
        nom, renommee = c.endroit.cle, c.details.get("renommee_en", "")
        ancien, nouveau = self.paires[c.endroit.graphe]
        a, b = ancien.etat, nouveau.etat
        assert a is not None and b is not None
        ligne, notes = self.declaration(a.cles[nom], b)
        source = self.source(b.fichier)
        classe = definition(source, b.nom)
        champs = [i for i in getattr(classe, "body", []) if isinstance(i, ast.AnnAssign)]
        if champs:
            ou = f"après la ligne {champs[-1].end_lineno}"
            marge = source.indentation(champs[-1].lineno)
        else:
            ou, marge = f"classe déclarée ligne {b.ligne}", "    "
        commentaire = f"  # conservée pour les fils en cours ; à retirer après le {self.retrait}"
        s = [
            f"## LGA102 · clé d'état « {nom} » (`{b.nom}`)",
            "",
            c.message,
            "",
            f"À redéclarer dans `{b.nom}` (`{b.fichier}`, {ou}), avec son type précédent :",
            "",
            *bloc("python", [marge + ligne + commentaire]),
            *notes,
        ]
        objet = b.genre in {"pydantic", "dataclass"}
        if renommee:
            lecture = (
                f"etat.{renommee} if etat.{renommee} is not None else etat.{nom}"
                if objet
                else f'etat.get("{renommee}", etat.get("{nom}"))'
            )
            s += [
                f"Double lecture : les nœuds n'écrivent plus que « {renommee} », et lisent « {renommee} » puis, "
                f"à défaut, « {nom} ». Un fil commencé avant le déploiement ne porte que l'ancienne clé.",
                "",
                *bloc("python", [f"valeur = {lecture}"]),
            ]
        else:
            lecture = f"etat.{nom}" if objet else f'etat.get("{nom}")'
            s += [
                f"Double lecture : les fils en cours portent encore « {nom} », les nouveaux ne l'ont pas. Un "
                f"nœud qui en a besoin la lit sans la supposer présente (`{lecture}`), et plus aucun nœud "
                "ne l'écrit.",
                "",
            ]
        return s

    def declaration(self, cle: Cle, etat: Etat) -> tuple[str, list[str]]:
        """La ligne qui redéclare la clé, non requise si le type d'état le permet, et les notes à joindre."""
        notes: list[str] = []
        if etat.genre in {"pydantic", "dataclass"}:
            type_ = cle.type_texte if "None" in membres(cle.type_texte) else f"{cle.type_texte} | None"
            annotation = f"Annotated[{type_}, {cle.reducteur}]" if cle.reducteur else type_
            if etat.genre == "dataclass":
                notes += ["Dans une dataclass, la placer après les champs sans valeur par défaut.", ""]
            return f"{cle.nom}: {annotation} = None", notes
        annotation = f"Annotated[{cle.type_texte}, {cle.reducteur}]" if cle.reducteur else cle.type_texte
        if etat.genre != "typeddict":
            return f"{cle.nom}: {annotation}", [
                f"Le type d'état `{etat.nom}` n'a pas été reconnu : vérifier que la clé peut y être absente.",
                "",
            ]
        source = self.source(etat.fichier)
        classe = definition(source, etat.nom)
        facultatif = any(
            kw.arg == "total" and isinstance(kw.value, ast.Constant) and kw.value.value is False
            for kw in getattr(classe, "keywords", [])
        )
        if facultatif:
            return f"{cle.nom}: {annotation}", [
                f"`{etat.nom}` est déclaré `total=False` : la clé est déjà non requise.",
                "",
            ]
        if "NotRequired" not in source.texte:
            notes += [
                "`NotRequired` est à importer : `from typing import NotRequired` (Python 3.11 ou plus ; "
                "`typing_extensions` avant).",
                "",
            ]
        return f"{cle.nom}: NotRequired[{annotation}]", notes

    # ----------------------------------------------------------------------- LGA103, LGA104

    def sans_migration(self, c: Constat) -> list[str]:
        return [
            f"## {c.code} · clé d'état « {c.endroit.cle} »",
            "",
            c.message,
            "",
            f"Pas de migration automatique : {SANS_MIGRATION[c.code]}",
            "",
        ]
