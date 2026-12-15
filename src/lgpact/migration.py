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
    _portees: dict[int, str] | None = None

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

    def portees(self) -> dict[int, str]:
        """La portée où chaque appel du fichier est écrit (« <module> », « construire », « Classe.methode »)."""
        if self._portees is None:
            self._portees = {}
            if self.arbre is not None:
                self._visiter(self.arbre, "<module>")
        return self._portees

    def _visiter(self, noeud: ast.AST, portee: str) -> None:
        assert self._portees is not None
        for enfant in ast.iter_child_nodes(noeud):
            if isinstance(enfant, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                self._visiter(enfant, enfant.name if portee == "<module>" else f"{portee}.{enfant.name}")
                continue
            if isinstance(enfant, ast.Call):
                self._portees[id(enfant)] = portee
            self._visiter(enfant, portee)

    def nomment(self, methodes: tuple[str, ...], nom: str) -> list[ast.Call]:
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
        return sorted(trouves, key=lambda n: (n.lineno, n.col_offset))

    def ident_vise(self, appel: ast.Call, g: Graphe) -> str:
        """L'identité (`fichier::portée::variable`) du graphe sur lequel cet appel est écrit.

        Dans une chaîne `StateGraph(…).add_node(…)`, la variable n'apparaît pas : c'est la ligne du
        `StateGraph(…)` qui dit si la chaîne est celle de `g`.
        """
        racine = recepteur_racine(appel)
        portee = self.portees().get(id(appel), "<module>")
        if isinstance(racine, ast.Call):
            return (
                g.ident if racine.lineno == g.ligne else f"{self.chemin}::{portee}::<chaîne:{racine.lineno}>"
            )
        return f"{self.chemin}::{portee}::{ast.unparse(racine)}"

    def appels(self, methodes: tuple[str, ...], nom: str, g: Graphe) -> list[ast.Call]:
        """Les appels qui nomment `nom` sur le graphe `g` : même fichier, même portée, même variable.

        Plusieurs graphes d'un fichier peuvent porter le même nom de nœud, sous la même variable dans
        deux fonctions : la portée départage. À défaut, tous les appels du fichier qui nomment `nom`.
        """
        trouves = self.nomment(methodes, nom)
        du_graphe = [n for n in trouves if self.ident_vise(n, g) == g.ident]
        return du_graphe or trouves


def recepteur_racine(appel: ast.Call) -> ast.AST:
    """`g.add_node(a).add_edge(b, c)` → `g` ; `StateGraph(E).add_node(a)` → l'appel `StateGraph(E)`."""
    expr = appel.func.value  # type: ignore[union-attr]
    while isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
        expr = expr.func.value
    return expr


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
        # Par identité (fichier, portée, variable) : plusieurs fichiers peuvent définir un graphe du même nom.
        paires, _ = apparier(self.base, self.tete)
        self.paires = {nouveau.ident: (ancien, nouveau) for ancien, nouveau in paires}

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
                disparus.setdefault(c.details["graphe_base"], []).append(c)
            elif c.code == "LGA101":
                s += self.noeud(c)
            elif c.code == "LGA102":
                s += self.cle(c)
            else:
                s += self.sans_migration(c)
        for groupe in disparus.values():
            s += self.graphe_disparu(groupe[0].endroit.graphe, groupe)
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
        ancien, nouveau = self.paires[c.details["graphe_ident"]]
        s = [f"## LGA101 · nœud « {nom} » (graphe `{nouveau.nom}`, `{nouveau.fichier}`)", "", c.message, ""]
        doublon = self.deja_enregistre(nom, nouveau)
        if doublon:
            # Ajouter le fragment enregistrerait le nœud deux fois : LangGraph refuse à la construction.
            s += doublon
        elif renomme:
            # La déduction du renommage est celle de `lgpact diff` (`renomme_en`) : le document ne la refait pas.
            s += self.fragment_renomme(nom, renomme, nouveau) or self.renomme_sans_fragment(
                nom, renomme, nouveau
            )
        else:
            s += self.fragment_supprime(nom, ancien, nouveau)
        if nom in ancien.interrupt_before + ancien.interrupt_after:
            s += [
                f"`compile()` citait « {nom} » dans `interrupt_before` ou `interrupt_after` : l'y remettre, à "
                "côté du nouveau nom.",
                "",
            ]
        if not doublon:
            modele = nouveau.noeuds[renomme] if renomme else ancien.noeuds[nom]
            s += self.derogation(nom, renomme, modele.fichier, nouveau)
        if nom in ancien.interruptions:
            s += [
                f"`lgpact diff` signalera encore LGA105 (avertissement) pour les arêtes qui menaient à "
                f"« {nom} » : c'est attendu, les nouvelles exécutions n'y passent plus.",
                "",
            ]
        return s

    def deja_enregistre(self, nom: str, nouveau: Graphe) -> list[str]:
        """Le fichier de la révision migrée enregistre déjà ce nom de nœud : pas de fragment à proposer.

        `lgpact diff` dit que le nœud a disparu du graphe, mais un `add_node("nom", …)` sur la même
        variable existe dans le fichier (dans une fonction auxiliaire, par exemple) et lgpact ne l'a
        pas rattaché au graphe. Un `add_node` écrit pour un autre graphe du fichier ne compte pas.
        """
        source = self.source(nouveau.fichier)
        autres = {g.ident for g in self.tete.graphes if g.ident != nouveau.ident}
        variable = variable_du_graphe(nouveau)
        deja = [
            n
            for n in source.nomment(("add_node",), nom)
            if (vise := source.ident_vise(n, nouveau)) not in autres and vise.rsplit("::", 1)[-1] == variable
        ]
        if not deja:
            return []
        return [
            f"Pas de fragment proposé : `{nouveau.fichier}` enregistre déjà un nœud « {nom} » "
            f"(`{fragment(source, deja[0])}`, ligne {deja[0].lineno}) que lgpact n'a pas su rattacher au graphe "
            f"`{nouveau.nom}`. L'ajouter une seconde fois lèverait une erreur à la construction du graphe. "
            "À vérifier à la main : si cet appel s'exécute bien sur ce graphe, le nœud existe toujours et "
            "LGA101 se lève par une dérogation justifiée ; sinon, l'y rattacher.",
            "",
        ]

    def renomme_sans_fragment(self, nom: str, renomme: str, nouveau: Graphe) -> list[str]:
        """Le renommage est reconnu, mais l'`add_node` du nouveau nom n'est pas écrit en clair."""
        fonction = nouveau.noeuds[renomme].fonction
        cible = fonction.nom if fonction and fonction.nom else "…"
        return [
            f"« {nom} » est devenu « {renomme} », mais l'appel `add_node` qui enregistre « {renomme} » n'est pas "
            f"écrit en clair dans `{nouveau.fichier}` : pas de fragment automatique. À la main : enregistrer "
            f'aussi l\'ancien nom sur la même fonction, `{variable_du_graphe(nouveau)}.add_node("{nom}", '
            f"{cible})`, avec les mêmes arêtes sortantes que « {renomme} ».",
            "",
        ]

    def fragment_renomme(self, nom: str, renomme: str, nouveau: Graphe) -> list[str] | None:
        """Garder l'ancien nom comme nœud qui pointe sur la nouvelle fonction, avec les mêmes sorties."""
        source = self.source(nouveau.fichier)
        ajouts = source.appels(("add_node",), renomme, nouveau)
        if not ajouts:
            return None
        ajout = ajouts[0]
        aretes = source.appels(METHODES_ARETES, renomme, nouveau)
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
        ajouts = source.appels(("add_node",), nom, ancien)
        if not ajouts:
            return [
                f"Pas de fragment automatique : dans `{self.ref_base}`, « {nom} » n'était pas ajouté par un "
                f"`add_node` littéral de `{ancien.fichier}`. Remettre le nœud et ses arêtes sortantes à la "
                "main, tels qu'ils étaient.",
                "",
            ]
        aretes = source.appels(METHODES_ARETES, nom, ancien)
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

    def endroit_derogation(self, nom: str, fichier: str, nouveau: Graphe) -> str:
        """L'endroit le plus étroit que le format des dérogations admet : `fichier.py:nœud`.

        Le nom seul couvrirait les nœuds homonymes des autres fichiers. Quand un autre graphe du même
        fichier a un nœud de ce nom, le graphe s'ajoute : `fichier.py:graphe:nœud`.
        """
        homonyme = any(
            g.ident != nouveau.ident and nom in g.noeuds and g.noeuds[nom].fichier == fichier
            for g in self.tete.graphes
        )
        return f"{fichier}:{nouveau.nom}:{nom}" if homonyme else f"{fichier}:{nom}"

    def derogation(self, nom: str, renomme: str, fichier_noeud: str, nouveau: Graphe) -> list[str]:
        raison = f"Ancien nom du nœud « {renomme} »" if renomme else "Nœud retiré du parcours"
        fichier = self.config.source or "lgpact.toml"
        return [
            f"« {nom} » n'a plus d'arête entrante : LGA402 (nœud inaccessible) le signalera. Dérogation à "
            f"coller dans `{fichier}` (l'endroit nomme le fichier : un nœud « {nom} » d'un autre fichier "
            "n'est pas couvert) :",
            "",
            *bloc(
                "toml",
                [
                    f"[[{self.prefixe}derogations]]",
                    'regle = "LGA402"',
                    f"endroit = {chaine(self.endroit_derogation(nom, fichier_noeud, nouveau))}",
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
            f"## LGA101 · graphe « {nom} » disparu (`{fichier}`)",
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
        ancien, nouveau = self.paires[c.details["graphe_ident"]]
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
