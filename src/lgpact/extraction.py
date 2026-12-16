"""Extraction statique du modèle du graphe à partir de l'AST Python (ADR 0003 : rien n'est exécuté).

Pour chaque portée (module ou corps de fonction), on suit les variables qui reçoivent un
`StateGraph(...)` et les appels de méthodes faits dessus : add_node, add_edge,
add_conditional_edges, add_sequence, set_entry_point, set_finish_point, compile.
"""

from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from lgpact import heuristiques as h
from lgpact.config import Contrat
from lgpact.langue import t as tr
from lgpact.modele import (
    END,
    INCONNU,
    START,
    AgentPrefabrique,
    Arete,
    AreteConditionnelle,
    ChargeInterruption,
    Checkpointer,
    Cle,
    EffetDeBord,
    Etat,
    Fonction,
    Graphe,
    Noeud,
)
from lgpact.provenance import ETAT_ENTIER, provenance_etat, variables_derivees

FONCTIONS = ast.FunctionDef | ast.AsyncFunctionDef
METHODES_GRAPHE = {
    "add_node",
    "add_edge",
    "add_conditional_edges",
    "add_sequence",
    "set_entry_point",
    "set_finish_point",
    "set_conditional_entry_point",
    "compile",
}
ETATS_STANDARD = {
    "MessagesState": {"messages": ("list[AnyMessage]", "add_messages")},
    "AgentState": {"messages": ("Sequence[BaseMessage]", "add_messages")},
}


# =========================================================================== index des modules


@dataclass
class Module:
    chemin: str  # relatif à la racine du projet
    nom: str  # nom pointé, ex. app.agent
    arbre: ast.Module
    source: str
    fonctions: dict[str, ast.AST] = field(default_factory=dict)
    classes: dict[str, ast.ClassDef] = field(default_factory=dict)
    constantes: dict[str, object] = field(default_factory=dict)
    imports: dict[str, tuple[str, str]] = field(default_factory=dict)  # alias -> (module, nom)
    modules_importes: dict[str, str] = field(default_factory=dict)  # alias -> module

    def segment(self, noeud: ast.AST) -> str:
        return ast.get_source_segment(self.source, noeud) or ""


# Jamais un module du projet, même quand un fichier du projet porte le même dernier nom.
PAQUETS_EXTERNES = re.compile(r"(langgraph|langchain|langsmith|pydantic|typing)\w*(\.|$)")
VARIABLE_DE_BOUCLE = object()  # une variable de boucle dont les valeurs n'ont pas pu être lues


def est_test(relatif: str) -> bool:
    parties = relatif.split("/")
    nom = parties[-1]
    return (
        any(p in {"tests", "test", "testing"} for p in parties[:-1])
        or nom.startswith("test_")
        or nom.endswith("_test.py")
        or nom == "conftest.py"
    )


def nom_module(chemin: str) -> str:
    parties = chemin[:-3].split("/")
    if parties and parties[0] == "src":
        parties = parties[1:]
    if parties and parties[-1] == "__init__":
        parties = parties[:-1]
    return ".".join(parties)


def indexer(chemin: str, source: str) -> Module:
    arbre = ast.parse(source, filename=chemin)
    module = Module(chemin=chemin, nom=nom_module(chemin), arbre=arbre, source=source)
    paquet = module.nom.rsplit(".", 1)[0] if "." in module.nom else ""
    if chemin.endswith("__init__.py"):
        paquet = module.nom
    for instr in arbre.body:
        if isinstance(instr, FONCTIONS):
            module.fonctions[instr.name] = instr
        elif isinstance(instr, ast.ClassDef):
            module.classes[instr.name] = instr
        elif (
            isinstance(instr, ast.Assign)
            and len(instr.targets) == 1
            and isinstance(instr.targets[0], ast.Name)
        ):
            valeur = constante(instr.value, module.constantes)
            if valeur is not None:
                module.constantes[instr.targets[0].id] = valeur
        elif (
            isinstance(instr, ast.AnnAssign)
            and isinstance(instr.target, ast.Name)
            and instr.value is not None
        ):
            valeur = constante(instr.value, module.constantes)
            if valeur is not None:
                module.constantes[instr.target.id] = valeur
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.ImportFrom):
            base = noeud.module or ""
            if noeud.level:
                racine = paquet.split(".")
                racine = racine[: len(racine) - (noeud.level - 1)] if noeud.level > 1 else racine
                base = ".".join([*(p for p in racine if p), *([base] if base else [])])
            for alias in noeud.names:
                module.imports[alias.asname or alias.name] = (base, alias.name)
        elif isinstance(noeud, ast.Import):
            for alias in noeud.names:
                module.modules_importes[alias.asname or alias.name.split(".")[0]] = alias.name
    return module


def constante(noeud: ast.AST, connues: dict[str, object] | None = None) -> object | None:
    """Valeur d'une expression constante : chaîne, nombre, tuple/liste de chaînes, START/END."""
    connues = connues or {}
    if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str | int | float | bool):
        return noeud.value
    if isinstance(noeud, ast.Name):
        if noeud.id == "START":
            return START
        if noeud.id == "END":
            return END
        return connues.get(noeud.id)
    if isinstance(noeud, ast.Attribute) and noeud.attr in {"START", "END"}:
        return START if noeud.attr == "START" else END
    if isinstance(noeud, ast.Tuple | ast.List):
        valeurs = [constante(e, connues) for e in noeud.elts]
        if all(isinstance(v, str) for v in valeurs):
            return tuple(valeurs)
    return None


def texte(noeud: ast.AST) -> str:
    try:
        return ast.unparse(noeud)
    except Exception:  # pragma: no cover - ast.unparse ne devrait pas échouer
        return INCONNU


class Index:
    """Tous les modules du projet audité, pour résoudre les noms d'un fichier à l'autre."""

    def __init__(self, modules: list[Module], contrat: Contrat | None = None):
        self.modules = modules
        self.contrat = contrat  # les effets déclarés par l'équipe, s'il y en a
        self.par_nom = {m.nom: m for m in modules}
        self._appels: dict[str, list[tuple[Portee, ast.Call]]] = {}
        self.taches_lues: set[tuple[str, int]] = set()  # `@task` appelées par un nœud lu
        self._modules_de: dict[str, Module | None] = {}
        self._outils: list | None = None  # les outils du projet, lus une fois (lgpact.outils)

    def appels(self, module: Module) -> list[tuple[Portee, ast.Call]]:
        """Tous les appels d'un module, chacun avec la portée où il est écrit."""
        if module.chemin not in self._appels:
            self._appels[module.chemin] = [
                (portee, appel)
                for portee in portees(module)
                for instr in portee.corps
                if not isinstance(instr, FONCTIONS | ast.ClassDef)
                for appel in appels_dans(instr)
            ]
        return self._appels[module.chemin]

    def module_de(self, nom_pointe: str) -> Module | None:
        if nom_pointe in self.par_nom:
            return self.par_nom[nom_pointe]
        if nom_pointe not in self._modules_de:
            candidats = [
                m
                for m in self.modules
                if m.nom.endswith("." + nom_pointe) or nom_pointe.endswith("." + m.nom)
            ]
            self._modules_de[nom_pointe] = candidats[0] if len(candidats) == 1 else None
        return self._modules_de[nom_pointe]

    def importe(
        self, module: Module, nom: str, vus: frozenset[tuple[str, str]] = frozenset()
    ) -> tuple[Module, str] | None:
        """Suit un `from x import nom` vers le module du projet qui définit `nom`."""
        if nom not in module.imports or (module.chemin, nom) in vus:  # réexportation circulaire
            return None
        source, original = module.imports[nom]
        cible = self.module_de(source)
        if cible is None:
            sous = self.module_de(f"{source}.{original}") if source else None
            return (sous, "") if sous else None
        if original in cible.imports and original not in cible.fonctions and original not in cible.classes:
            return self.importe(cible, original, vus | {(module.chemin, nom)})
        return cible, original

    def atteints(self, module: Module) -> set[str]:
        """Les fichiers du projet que ce module importe, directement ou non, lui compris."""
        vus, file = {module.chemin}, [module]
        while file:
            courant = file.pop()
            noms = set(courant.modules_importes.values())
            for source, original in courant.imports.values():
                noms |= {source, f"{source}.{original}" if source else original}
            for nom in noms - {""}:
                suivant = None if PAQUETS_EXTERNES.match(nom) else self.module_de(nom)
                if suivant is not None and suivant.chemin not in vus:
                    vus.add(suivant.chemin)
                    file.append(suivant)
        return vus

    def fonction(self, module: Module, nom: str) -> tuple[Module, ast.AST] | None:
        if nom in module.fonctions:
            return module, module.fonctions[nom]
        suite = self.importe(module, nom)
        if suite and suite[1] in suite[0].fonctions:
            return suite[0], suite[0].fonctions[suite[1]]
        return None

    def classe(self, module: Module, nom: str) -> tuple[Module, ast.ClassDef] | None:
        if nom in module.classes:
            return module, module.classes[nom]
        suite = self.importe(module, nom)
        if suite and suite[1] in suite[0].classes:
            return suite[0], suite[0].classes[suite[1]]
        return None


# =========================================================================== portées


@dataclass
class Portee:
    """Un corps de module, de fonction ou de classe, avec ses portées englobantes."""

    module: Module
    nom: str
    corps: list[ast.stmt]
    parent: Portee | None = None
    classe: ast.ClassDef | None = None
    parametres: set[str] = field(default_factory=set)
    definition: ast.AST | None = None  # la fonction dont c'est le corps
    _fonctions: dict[str, ast.AST] | None = None
    _affectations: dict[str, list[ast.AST]] | None = None

    def fonctions_locales(self) -> dict[str, ast.AST]:
        if self._fonctions is None:
            self._fonctions = {
                i.name: i for i in parcourir_instructions(self.corps) if isinstance(i, FONCTIONS)
            }
        return self._fonctions

    def affectations(self) -> dict[str, list[ast.AST]]:
        if self._affectations is None:
            resultat: dict[str, list[ast.AST]] = {}
            for instr in parcourir_instructions(self.corps):
                if isinstance(instr, ast.Assign):
                    for cible in instr.targets:
                        resultat.setdefault(texte(cible), []).append(instr.value)
                elif isinstance(instr, ast.AnnAssign) and instr.value is not None:
                    resultat.setdefault(texte(instr.target), []).append(instr.value)
                elif isinstance(instr, ast.With | ast.AsyncWith):
                    for item in instr.items:
                        if item.optional_vars is not None:
                            resultat.setdefault(texte(item.optional_vars), []).append(item.context_expr)
            self._affectations = resultat
        return self._affectations

    def chercher_fonction(self, nom: str) -> tuple[Module, ast.AST, Portee | None] | None:
        portee: Portee | None = self
        while portee is not None:
            if nom in portee.fonctions_locales():
                return portee.module, portee.fonctions_locales()[nom], portee
            portee = portee.parent
        trouve = INDEX_COURANT.fonction(self.module, nom) if INDEX_COURANT else None
        return (trouve[0], trouve[1], None) if trouve else None

    def chercher_valeur(self, nom: str) -> ast.AST | None:
        portee: Portee | None = self
        while portee is not None:
            valeurs = portee.affectations().get(nom)
            if valeurs:
                return valeurs[-1]
            if nom in portee.parametres:
                return None
            portee = portee.parent
        return None

    def constantes(self) -> dict[str, object]:
        connues = dict(self.module.constantes)
        chaine = []
        portee: Portee | None = self
        while portee is not None:
            chaine.append(portee)
            portee = portee.parent
        for p in reversed(chaine):
            for nom, valeurs in p.affectations().items():
                v = constante(valeurs[-1], connues)
                if v is not None:
                    connues[nom] = v
        return connues


INDEX_COURANT: Index | None = None


def parcourir_instructions(corps: list[ast.stmt]) -> Iterator[ast.stmt]:
    """Les instructions d'un corps, blocs composés compris, sans entrer dans les fonctions et classes."""
    for instr in corps:
        yield instr
        if isinstance(instr, FONCTIONS | ast.ClassDef):
            continue
        for champ in ("body", "orelse", "finalbody"):
            yield from parcourir_instructions(getattr(instr, champ, []) or [])
        for gestionnaire in getattr(instr, "handlers", []) or []:
            yield from parcourir_instructions(gestionnaire.body)
        for cas in getattr(instr, "cases", []) or []:
            yield from parcourir_instructions(cas.body)


def portees(module: Module) -> Iterator[Portee]:
    racine = Portee(module=module, nom="<module>", corps=module.arbre.body)
    yield from _portees(racine)


def _portees(portee: Portee) -> Iterator[Portee]:
    yield portee
    for instr in parcourir_instructions(portee.corps):
        if isinstance(instr, FONCTIONS):
            parametres = {a.arg for a in [*instr.args.posonlyargs, *instr.args.args, *instr.args.kwonlyargs]}
            if instr.args.vararg:
                parametres.add(instr.args.vararg.arg)
            if instr.args.kwarg:
                parametres.add(instr.args.kwarg.arg)
            nom = instr.name if portee.nom == "<module>" else f"{portee.nom}.{instr.name}"
            yield from _portees(
                Portee(
                    portee.module,
                    nom,
                    instr.body,
                    parent=portee,
                    classe=portee.classe,
                    parametres=parametres,
                    definition=instr,
                )
            )
        elif isinstance(instr, ast.ClassDef):
            nom = instr.name if portee.nom == "<module>" else f"{portee.nom}.{instr.name}"
            yield from _portees(Portee(portee.module, nom, instr.body, parent=portee, classe=instr))


# =========================================================================== appels sur le constructeur


def derouler(expr: ast.AST) -> tuple[ast.AST, list[ast.Call]]:
    """`a.add_node(x).add_edge(y)` → (a, [add_node(x), add_edge(y)])."""
    appels: list[ast.Call] = []
    while isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
        appels.append(expr)
        expr = expr.func.value
    return expr, list(reversed(appels))


def est_stategraph(expr: ast.AST) -> bool:
    return isinstance(expr, ast.Call) and texte(expr.func).split(".")[-1] == "StateGraph"


def appels_dans(noeud: ast.AST) -> list[ast.Call]:
    """Appels contenus dans une expression ou une instruction, sans entrer dans les fonctions imbriquées."""
    trouves: list[ast.Call] = []
    pile = [noeud]
    while pile:
        courant = pile.pop()
        if isinstance(courant, ast.Call):
            trouves.append(courant)
        for enfant in ast.iter_child_nodes(courant):
            if isinstance(enfant, FONCTIONS | ast.Lambda | ast.ClassDef):
                continue
            pile.append(enfant)
    trouves.sort(key=lambda c: (c.lineno, c.col_offset))
    return trouves


@dataclass
class Constructeur:
    graphe: Graphe
    cle: str  # texte de la variable, ex. « graphe » ou « self.builder »
    portee: Portee


def extraire_graphes(module: Module, index: Index) -> list[Graphe]:
    global INDEX_COURANT
    INDEX_COURANT = index
    graphes: list[Graphe] = []
    for portee in portees(module):
        if portee.classe is not None and portee.nom.split(".")[-1] == portee.classe.name:
            continue  # corps de classe : pas de graphe construit ici
        graphes.extend(_extraire_portee(portee, index))
    return graphes


def _extraire_portee(portee: Portee, index: Index) -> list[Graphe]:
    module = portee.module
    constructeurs: dict[str, Constructeur] = {}
    compiles: dict[str, Constructeur] = {}
    trouves: list[Graphe] = []

    def nouveau(cle: str, appel: ast.Call) -> Constructeur:
        nom_portee = portee.nom
        ident = f"{module.chemin}::{nom_portee}::{cle}"
        nom = cle if nom_portee == "<module>" else f"{nom_portee.split('.')[-1]}.{cle}"
        graphe = Graphe(ident=ident, nom=nom, fichier=module.chemin, ligne=appel.lineno)
        graphe.etat = lire_etat_du_constructeur(appel, portee, index)
        c = Constructeur(graphe, cle, portee)
        constructeurs[cle] = c
        trouves.append(graphe)
        return c

    def traiter_expression(expr: ast.AST, env: dict[str, object], cible: str | None = None) -> None:
        racine, appels = derouler(expr)
        constructeur: Constructeur | None = None
        if est_stategraph(racine):
            constructeur = nouveau(cible or f"<anonyme:{racine.lineno}>", racine)
        elif isinstance(racine, ast.Name | ast.Attribute) and texte(racine) in constructeurs:
            constructeur = constructeurs[texte(racine)]
        if constructeur is None:
            return
        for appel in appels:
            methode = appel.func.attr  # type: ignore[union-attr]
            if methode in METHODES_GRAPHE:
                appliquer(constructeur, methode, appel, env)
                if methode == "compile" and cible:
                    compiles[cible] = constructeur
                    constructeur.graphe.compile_nom = cible
        if est_stategraph(racine) and cible and not appels:
            constructeurs[cible] = constructeur

    def appliquer(c: Constructeur, methode: str, appel: ast.Call, env: dict[str, object]) -> None:
        connues = {**portee.constantes(), **env}
        g = c.graphe
        if methode == "add_node":
            ajouter_noeud(g, appel, connues, portee, index, compiles)
        elif methode == "add_edge":
            ajouter_arete(g, appel, connues)
        elif methode == "add_conditional_edges":
            ajouter_conditionnelle(g, appel, connues, portee, index)
        elif methode == "set_conditional_entry_point":
            faux = ast.Call(func=appel.func, args=[ast.Constant(START), *appel.args], keywords=appel.keywords)
            ast.copy_location(faux, appel)
            ajouter_conditionnelle(g, faux, connues, portee, index)
        elif methode == "add_sequence":
            ajouter_sequence(g, appel, connues, portee, index, compiles)
        elif methode == "set_entry_point":
            cible = constante(appel.args[0], connues) if appel.args else None
            g.aretes.append(Arete(START, cible if isinstance(cible, str) else INCONNU, appel.lineno))
        elif methode == "set_finish_point":
            source = constante(appel.args[0], connues) if appel.args else None
            g.aretes.append(Arete(source if isinstance(source, str) else INCONNU, END, appel.lineno))
        elif methode == "compile":
            compiler(g, appel, connues, portee)

    def executer_corps(corps: list[ast.stmt], env: dict[str, object]) -> None:
        for instr in corps:
            if isinstance(instr, FONCTIONS | ast.ClassDef):
                continue
            if isinstance(instr, ast.Assign):
                cible = texte(instr.targets[0]) if len(instr.targets) == 1 else None
                traiter_expression(instr.value, env, cible)
                if (
                    cible
                    and isinstance(instr.value, ast.Name | ast.Attribute)
                    and texte(instr.value) in constructeurs
                ):
                    constructeurs[cible] = constructeurs[texte(instr.value)]
            elif isinstance(instr, ast.AnnAssign) and instr.value is not None:
                traiter_expression(instr.value, env, texte(instr.target))
            elif isinstance(instr, ast.Expr | ast.Return):
                if instr.value is not None:
                    traiter_expression(instr.value, env, None)
            elif isinstance(instr, ast.For | ast.AsyncFor):
                valeurs = constante(instr.iter, {**portee.constantes(), **env})
                if isinstance(valeurs, tuple) and isinstance(instr.target, ast.Name):
                    for v in valeurs:
                        executer_corps(instr.body, {**env, instr.target.id: v})
                else:
                    variables = {n.id for n in ast.walk(instr.target) if isinstance(n, ast.Name)}
                    executer_corps(instr.body, {**env, **dict.fromkeys(variables, VARIABLE_DE_BOUCLE)})
                executer_corps(instr.orelse, env)
            else:
                for champ in ("body", "orelse", "finalbody"):
                    executer_corps(getattr(instr, champ, []) or [], env)
                for gestionnaire in getattr(instr, "handlers", []) or []:
                    executer_corps(gestionnaire.body, env)
                for cas in getattr(instr, "cases", []) or []:
                    executer_corps(cas.body, env)

    executer_corps(portee.corps, {})
    for g in trouves:
        g.compile = g.compile or any(c.graphe is g for c in compiles.values())
    return trouves


# =========================================================================== nœuds et arêtes


def nom_de_fonction(expr: ast.AST) -> str | None:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return expr.attr
    return None


def ajouter_noeud(
    g: Graphe, appel: ast.Call, connues: dict, portee: Portee, index: Index, compiles: dict
) -> None:
    args = list(appel.args)
    action: ast.AST | None = None
    for kw in appel.keywords:
        if kw.arg == "node":
            args.insert(0, kw.value)
        elif kw.arg == "action":
            action = kw.value
    nom: object = None
    suppose = False
    if args:
        premier = constante(args[0], connues)
        if isinstance(premier, str):
            nom = premier
            action = action if action is not None else (args[1] if len(args) > 1 else None)
        else:
            nom = nom_de_fonction(args[0])
            suppose = premier is VARIABLE_DE_BOUCLE
            if action is None and len(args) == 1:
                action = args[0]
            else:  # le premier argument est le nom du nœud, et sa valeur n'est pas connue
                action = action if action is not None else args[1]
                g.inconnu = True
            g.inconnu = g.inconnu or suppose
    if not isinstance(nom, str):
        g.inconnu = True
        return
    noeud = Noeud(nom=nom, fichier=portee.module.chemin, ligne=appel.lineno, nom_suppose=suppose)
    for kw in appel.keywords:
        if kw.arg == "destinations":
            dest = destinations_declarees(kw.value, connues)
            if dest is not None:
                noeud.fonction = Fonction(nom=nom, fichier=portee.module.chemin, ligne=appel.lineno)
                noeud.fonction.destinations_command = dest
    if action is not None:
        renseigner_action(noeud, action, portee, index, compiles)
    if noeud.fonction is None:
        noeud.fonction = Fonction(nom=nom, fichier=portee.module.chemin, ligne=appel.lineno)
    for kw in appel.keywords:
        if kw.arg == "destinations":
            dest = destinations_declarees(kw.value, connues)
            if dest is not None:
                noeud.fonction.destinations_command = sorted(
                    set(noeud.fonction.destinations_command) | set(dest)
                )
                noeud.fonction.command_inconnu = False
    g.noeuds[nom] = noeud


def destinations_declarees(expr: ast.AST, connues: dict) -> list[str] | None:
    if isinstance(expr, ast.Dict):
        valeurs = [constante(v, connues) for v in expr.values]
        return (
            [v for v in valeurs if isinstance(v, str)] if all(isinstance(v, str) for v in valeurs) else None
        )
    valeur = constante(expr, connues)
    if isinstance(valeur, tuple):
        return list(valeur)
    return None


def renseigner_action(noeud: Noeud, action: ast.AST, portee: Portee, index: Index, compiles: dict) -> None:
    # Enveloppes courantes : RunnableLambda(f), partial(f, ...), ToolNode(...), create_react_agent(...)
    if isinstance(action, ast.Call):
        nom_appel = texte(action.func).split(".")[-1]
        if nom_appel in {"ToolNode", "ValidationNode"}:
            from lgpact import outils

            noeud.outils = True
            liste = action.args[0] if action.args else None
            liste = next((kw.value for kw in action.keywords if kw.arg == "tools"), liste)
            noms, complet = outils.resoudre(liste, portee, index)
            noeud.outils_noms = sorted(noms) if complet else None
            return
        if nom_appel in {"create_react_agent", "create_agent", "create_supervisor", "create_swarm"}:
            noeud.sous_graphe = True
            return
        if nom_appel == "compile":
            noeud.sous_graphe = True
            return
        if nom_appel in {"RunnableLambda", "partial", "RunnableCallable"} and action.args:
            renseigner_action(noeud, action.args[0], portee, index, compiles)
            return
        return
    if isinstance(action, ast.Lambda):
        noeud.fonction = analyser_fonction(action, portee.module, portee, index, nom=noeud.nom)
        return
    cle = texte(action)
    if cle in compiles:
        noeud.sous_graphe = True
        compiles[cle].graphe.sous_graphe = True
        return
    valeur = portee.chercher_valeur(cle) if isinstance(action, ast.Name | ast.Attribute) else None
    if valeur is not None and isinstance(valeur, ast.Call) and texte(valeur.func).endswith("compile"):
        noeud.sous_graphe = True
        return
    trouve = None
    if isinstance(action, ast.Name):
        trouve = portee.chercher_fonction(action.id)
    elif isinstance(action, ast.Attribute):
        if isinstance(action.value, ast.Name) and action.value.id in {"self", "cls"} and portee.classe:
            for instr in portee.classe.body:
                if isinstance(instr, FONCTIONS) and instr.name == action.attr:
                    trouve = (portee.module, instr, None)
        elif isinstance(action.value, ast.Name) and action.value.id in portee.module.modules_importes:
            cible = index.module_de(portee.module.modules_importes[action.value.id])
            if cible and action.attr in cible.fonctions:
                trouve = (cible, cible.fonctions[action.attr], None)
        elif isinstance(action.value, ast.Name) and action.value.id in portee.module.imports:
            source, original = portee.module.imports[action.value.id]
            cible = index.module_de(f"{source}.{original}" if source else original)
            if cible and action.attr in cible.fonctions:
                trouve = (cible, cible.fonctions[action.attr], None)
    if trouve:
        module, definition, portee_def = trouve
        portee_fn = portee_def or Portee(module, "<module>", module.arbre.body)
        noeud.fonction = analyser_fonction(definition, module, portee_fn, index, nom=noeud.nom)
        noeud.fichier, noeud.ligne = module.chemin, getattr(definition, "lineno", noeud.ligne)
        noeud.fonction.fichier = module.chemin


def ajouter_arete(g: Graphe, appel: ast.Call, connues: dict) -> None:
    args = list(appel.args)
    kws = {kw.arg: kw.value for kw in appel.keywords}
    source = args[0] if args else kws.get("start_key")
    cible = args[1] if len(args) > 1 else kws.get("end_key")
    if source is None or cible is None:
        g.inconnu = True
        return
    valeur_source = constante(source, connues)
    valeur_cible = constante(cible, connues)
    sources = list(valeur_source) if isinstance(valeur_source, tuple) else [valeur_source]
    for s in sources:
        if not isinstance(s, str) or not isinstance(valeur_cible, str):
            g.inconnu = True
            continue
        g.aretes.append(Arete(s, valeur_cible, appel.lineno))


def ajouter_conditionnelle(g: Graphe, appel: ast.Call, connues: dict, portee: Portee, index: Index) -> None:
    args = list(appel.args)
    kws = {kw.arg: kw.value for kw in appel.keywords}
    source_expr = args[0] if args else kws.get("source")
    chemin = args[1] if len(args) > 1 else kws.get("path")
    path_map = args[2] if len(args) > 2 else kws.get("path_map")
    source = constante(source_expr, connues) if source_expr is not None else None
    if not isinstance(source, str):
        g.inconnu = True
        return
    fonction = texte(chemin) if chemin is not None else INCONNU
    cond = AreteConditionnelle(source=source, ligne=appel.lineno, fonction=fonction, path_map=False)
    definition = None
    if isinstance(chemin, ast.Name):
        trouve = portee.chercher_fonction(chemin.id)
        definition = trouve[1] if trouve else None
    elif isinstance(chemin, ast.Lambda):
        definition = chemin
    if path_map is not None and not (isinstance(path_map, ast.Constant) and path_map.value is None):
        cond.path_map = True
        dest = destinations_declarees(path_map, connues)
        if dest is None:
            cond.inconnu = True
        else:
            cond.destinations = dest
    elif fonction.split(".")[-1] == "tools_condition":
        cond.path_map = True
        cond.destinations = ["tools", END]
    elif definition is not None:
        litteral = literal_de_retour(definition, connues)
        if litteral is not None:
            cond.path_map = True
            cond.destinations = litteral
        else:
            retours = retours_constants(definition, connues)
            if retours is None:
                cond.inconnu = True
            else:
                cond.destinations = retours
    else:
        cond.inconnu = True
    if definition is not None:
        cond.garde = contient_comparaison(definition)
    g.conditionnelles.append(cond)


def literal_de_retour(definition: ast.AST, connues: dict) -> list[str] | None:
    annotation = getattr(definition, "returns", None)
    if annotation is None:
        return None
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value, mode="eval").body
        except SyntaxError:
            return None
    valeurs: list[str] = []
    for n in ast.walk(annotation):
        if isinstance(n, ast.Subscript) and texte(n.value).split(".")[-1] == "Literal":
            elts = n.slice.elts if isinstance(n.slice, ast.Tuple) else [n.slice]
            for e in elts:
                v = constante(e, connues)
                if isinstance(v, str):
                    valeurs.append(v)
    return valeurs or None


def retours_constants(definition: ast.AST, connues: dict) -> list[str] | None:
    """Destinations d'une fonction de routage qui ne renvoie que des constantes (ou Send(...))."""
    if isinstance(definition, ast.Lambda):
        corps_retours = [definition.body]
    else:
        corps_retours = [
            n.value for n in ast.walk(definition) if isinstance(n, ast.Return) and n.value is not None
        ]
    valeurs: list[str] = []
    for expr in corps_retours:
        exprs = [expr.body, expr.orelse] if isinstance(expr, ast.IfExp) else [expr]
        for e in exprs:
            v = constante(e, connues)
            if isinstance(v, str):
                valeurs.append(v)
            elif isinstance(v, tuple):
                valeurs.extend(v)
            elif isinstance(e, ast.Call) and texte(e.func).split(".")[-1] == "Send" and e.args:
                cible = constante(e.args[0], connues)
                if not isinstance(cible, str):
                    return None
                valeurs.append(cible)
            elif (
                isinstance(e, ast.ListComp)
                and isinstance(e.elt, ast.Call)
                and texte(e.elt.func).endswith("Send")
            ):
                cible = constante(e.elt.args[0], connues) if e.elt.args else None
                if not isinstance(cible, str):
                    return None
                valeurs.append(cible)
            else:
                return None
    return sorted(set(valeurs)) if valeurs else None


def contient_comparaison(definition: ast.AST) -> bool:
    for n in ast.walk(definition):
        if isinstance(n, ast.Compare) and any(
            isinstance(op, ast.Lt | ast.LtE | ast.Gt | ast.GtE) for op in n.ops
        ):
            return True
    return False


def ajouter_sequence(
    g: Graphe, appel: ast.Call, connues: dict, portee: Portee, index: Index, compiles: dict
) -> None:
    if not appel.args or not isinstance(appel.args[0], ast.List | ast.Tuple):
        g.inconnu = True
        return
    precedent: str | None = None
    for element in appel.args[0].elts:
        if isinstance(element, ast.Tuple) and len(element.elts) == 2:
            faux = ast.Call(func=appel.func, args=list(element.elts), keywords=[])
        else:
            faux = ast.Call(func=appel.func, args=[element], keywords=[])
        ast.copy_location(faux, appel)
        avant = set(g.noeuds)
        ajouter_noeud(g, faux, connues, portee, index, compiles)
        nouveaux = [n for n in g.noeuds if n not in avant]
        if not nouveaux:
            precedent = None
            continue
        if precedent:
            g.aretes.append(Arete(precedent, nouveaux[0], appel.lineno))
        precedent = nouveaux[0]


# =========================================================================== compile et checkpointer

PROFONDEUR_CHECKPOINTER = 6  # nombre de noms, d'appels et de paramètres suivis avant d'abandonner
PERSISTANTS = (
    "postgres",
    "sqlite",
    "redis",
    "mongo",
    "couchbase",
    "dynamo",
    "firestore",
    "mysql",
    "aerospike",
    "spanner",
    "cosmos",
    "oracle",
    "elastic",
)


PRIORITE_GENRES = ("persistant", "inconnu", "memoire", "herite", "absent")


def combiner_checkpointers(resultats: list[Checkpointer]) -> Checkpointer | None:
    """Plusieurs valeurs possibles : la plus durable l'emporte, puis celle qu'on n'a pas su lire."""
    for genre in PRIORITE_GENRES:
        for r in resultats:
            if r.genre == genre:
                return r
    return None


def portee_de_fonction(module: Module, definition: ast.AST, parent: Portee | None = None) -> Portee:
    arguments = definition.args  # type: ignore[attr-defined]
    parametres = {a.arg for a in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]}
    return Portee(
        module,
        definition.name,  # type: ignore[attr-defined]
        definition.body,  # type: ignore[attr-defined]
        parent or Portee(module, "<module>", module.arbre.body),
        parametres=parametres,
        definition=definition,
    )


def valeurs_rendues(definition: ast.AST) -> list[ast.AST]:
    """Les valeurs des `return` et des `yield` d'une fonction, sans entrer dans les fonctions imbriquées."""
    valeurs: list[ast.AST] = []
    pile: list[ast.AST] = list(definition.body)  # type: ignore[attr-defined]
    while pile:
        n = pile.pop()
        if isinstance(n, FONCTIONS | ast.Lambda | ast.ClassDef):
            continue
        if isinstance(n, ast.Return | ast.Yield) and n.value is not None:
            valeurs.append(n.value)
        pile.extend(ast.iter_child_nodes(n))
    return valeurs


def module_de_l_alias(module: Module, alias: str) -> Module | None:
    if INDEX_COURANT is None:
        return None
    if alias in module.modules_importes:
        return INDEX_COURANT.module_de(module.modules_importes[alias])
    if alias in module.imports:
        source, original = module.imports[alias]
        return INDEX_COURANT.module_de(f"{source}.{original}" if source else original)
    return None


def fonction_appelee(appel: ast.Call, portee: Portee) -> tuple[Module, ast.AST, Portee | None] | None:
    """La fonction du projet que cet appel exécute, si elle se résout par son nom."""
    f = appel.func
    trouve = None
    if isinstance(f, ast.Name):
        trouve = portee.chercher_fonction(f.id)
    elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
        if f.value.id in {"self", "cls"} and portee.classe is not None:
            for instr in portee.classe.body:
                if isinstance(instr, FONCTIONS) and instr.name == f.attr:
                    trouve = (portee.module, instr, None)
        else:
            cible = module_de_l_alias(portee.module, f.value.id)
            if cible and f.attr in cible.fonctions:
                trouve = (cible, cible.fonctions[f.attr], None)
    return trouve if trouve and isinstance(trouve[1], FONCTIONS) else None


def classer_parametre(nom: str, portee: Portee, profondeur: int) -> Checkpointer | None:
    """Un checkpointer reçu en paramètre : on le cherche là où la fonction est appelée, hors tests."""
    p: Portee | None = portee
    while p is not None and nom not in p.parametres:
        p = p.parent
    if p is None or p.definition is None or INDEX_COURANT is None:
        return None
    definition = p.definition
    arguments = definition.args  # type: ignore[attr-defined]
    positionnels = [*arguments.posonlyargs, *arguments.args]
    noms = [a.arg for a in positionnels]
    decalage = 1 if p.classe is not None and noms[:1] in (["self"], ["cls"]) else 0
    position = noms.index(nom) - decalage if nom in noms else None
    defaut: ast.AST | None = None
    annotation: ast.AST | None = None
    if nom in noms:
        rang = noms.index(nom) - (len(noms) - len(arguments.defaults))
        defaut = arguments.defaults[rang] if rang >= 0 else None
        annotation = positionnels[noms.index(nom)].annotation
    for a, d in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True):
        if a.arg == nom:
            defaut, annotation = d, a.annotation
    resultats: list[Checkpointer] = []
    for module in INDEX_COURANT.modules:
        if est_test(module.chemin):
            continue
        for site, appel in INDEX_COURANT.appels(module):
            vise = fonction_appelee(appel, site)
            if vise is None or vise[1] is not definition:
                continue
            ou = f"{module.chemin}:{appel.lineno}"
            valeur = next((kw.value for kw in appel.keywords if kw.arg == nom), None)
            if valeur is None and position is not None and position < len(appel.args):
                valeur = appel.args[position]
            etoile = any(kw.arg is None for kw in appel.keywords) or any(
                isinstance(a, ast.Starred) for a in appel.args
            )
            if etoile and (valeur is None or isinstance(valeur, ast.Starred)):
                resultats.append(
                    Checkpointer("inconnu", tr(f"arguments dépliés, {ou}", f"unpacked arguments, {ou}"))
                )
            elif valeur is not None:
                r = classer_checkpointer(valeur, site, profondeur + 1)
                resultats.append(
                    Checkpointer(r.genre, tr(f"{r.texte}, passé par {ou}", f"{r.texte}, passed at {ou}"))
                )
            elif defaut is not None:
                r = classer_checkpointer(defaut, p.parent or p, profondeur + 1)
                resultats.append(
                    Checkpointer(
                        r.genre, tr(f"valeur par défaut {r.texte}, {ou}", f"default value {r.texte}, {ou}")
                    )
                )
    trouve = combiner_checkpointers(resultats)
    if trouve is not None:
        return trouve
    # Aucun appel lu dans le projet : reste l'annotation du paramètre. La valeur par défaut ne dit rien
    # de ce que passe un appelant qu'on ne voit pas.
    note = texte(annotation).lower() if annotation is not None else ""
    if "memorysaver" in note or "inmemory" in note:
        return Checkpointer(
            "memoire", tr(f"paramètre annoté {texte(annotation)}", f"parameter annotated {texte(annotation)}")
        )
    if any(mot in note for mot in PERSISTANTS):
        return Checkpointer(
            "persistant",
            tr(f"paramètre annoté {texte(annotation)}", f"parameter annotated {texte(annotation)}"),
        )
    return None


def classer_checkpointer(expr: ast.AST | None, portee: Portee, profondeur: int = 0) -> Checkpointer:
    if expr is None:
        return Checkpointer("absent")
    if isinstance(expr, ast.Await):
        expr = expr.value
    t = texte(expr)
    ligne = getattr(expr, "lineno", 0)
    if isinstance(expr, ast.Constant):
        if expr.value is None or expr.value is False:
            return Checkpointer("absent", t, ligne)
        if expr.value is True:
            return Checkpointer("herite", t, ligne)
    if isinstance(expr, ast.BoolOp):
        genres = {classer_checkpointer(v, portee, profondeur + 1).genre for v in expr.values}
        if genres == {"persistant"} or ("persistant" in genres and "inconnu" not in genres):
            return Checkpointer("persistant", t, ligne)
        if genres == {"memoire"}:
            return Checkpointer("memoire", t, ligne)
        return Checkpointer("inconnu", t, ligne)
    if isinstance(expr, ast.Call):
        bas = t.lower()
        if "memorysaver" in bas or "inmemory" in bas or ":memory:" in bas:
            return Checkpointer("memoire", t, ligne)
        if any(p in bas for p in PERSISTANTS):
            return Checkpointer("persistant", t, ligne)
        # Une fonction du projet qui construit le checkpointer : on lit ce qu'elle rend.
        appelee = fonction_appelee(expr, portee) if profondeur < PROFONDEUR_CHECKPOINTER else None
        if appelee:
            module, definition, parent = appelee
            interne = portee_de_fonction(module, definition, parent)
            rendu = combiner_checkpointers(
                [classer_checkpointer(v, interne, profondeur + 1) for v in valeurs_rendues(definition)]
            )
            if rendu is not None:
                return Checkpointer(rendu.genre, f"{t} → {rendu.texte} ({module.chemin})", ligne)
        return Checkpointer("inconnu", t, ligne)
    if isinstance(expr, ast.Name | ast.Attribute) and profondeur < PROFONDEUR_CHECKPOINTER:
        valeur = portee.chercher_valeur(t)
        if valeur is not None:
            resultat = classer_checkpointer(valeur, portee, profondeur + 1)
            return Checkpointer(resultat.genre, t + " = " + resultat.texte, ligne)
        if isinstance(expr, ast.Name):
            recu = classer_parametre(t, portee, profondeur)
            if recu is not None:
                return Checkpointer(
                    recu.genre, tr(f"paramètre {t} : {recu.texte}", f"parameter {t}: {recu.texte}"), ligne
                )
    return Checkpointer("inconnu", t, ligne)


def cle_depliee(expr: ast.AST, cle: str, portee: Portee) -> ast.AST | None:
    """La valeur de `cle` dans `**options`, quand `options` est un dictionnaire écrit sur place."""
    if isinstance(expr, ast.Name):
        expr = portee.chercher_valeur(expr.id) or expr
    if isinstance(expr, ast.Dict):
        for k, v in zip(expr.keys, expr.values, strict=True):
            if isinstance(k, ast.Constant) and k.value == cle:
                return v
    return None


CHAMPS_SANS_GRAPHE = {"state", "config", "settings", "context", "ctx"}  # `app.state.checkpointer = …`


def checkpointers_affectes(graphes: list[Graphe | AgentPrefabrique], index: Index) -> None:
    """`agent.checkpointer = saver` après `compile()` : le graphe a un checkpointer, posé ailleurs.

    Quand l'affectation nomme le graphe, sa valeur est classée. Sinon (`agent` sort d'un registre), elle
    vaut pour les graphes que ce module importe, directement ou non, et le checkpointer est « inconnu » :
    LGA003 le dit, LGA202 ne ferme pas la porte sur une absence qui n'est pas établie.
    """
    concernes = [g for g in graphes if g.compile and g.checkpointer.genre == "absent"]
    if not concernes:
        return
    noms = {(g.fichier, g.compile_nom) for g in graphes if g.compile_nom}
    for module in index.modules:
        if est_test(module.chemin) or ".checkpointer" not in module.source:
            continue
        for portee in portees(module):
            for cible, valeurs in portee.affectations().items():
                recepteur, _, champ = cible.rpartition(".")
                valeur = valeurs[-1]
                if champ != "checkpointer" or recepteur in {"", "self", "cls"}:
                    continue
                if recepteur.split(".")[-1] in CHAMPS_SANS_GRAPHE or (
                    isinstance(valeur, ast.Constant) and not valeur.value
                ):
                    continue
                vise = (module.chemin, recepteur)
                if recepteur in module.imports:
                    origine = index.importe(module, recepteur)
                    vise = (origine[0].chemin, origine[1]) if origine else vise
                atteints = index.atteints(module) if vise not in noms else set()
                ou = f"{module.chemin}:{valeur.lineno}"  # type: ignore[attr-defined]
                for g in concernes:
                    if vise == (g.fichier, g.compile_nom):
                        lu = classer_checkpointer(valeur, portee)
                    elif g.fichier in atteints and g.checkpointer.genre == "absent":
                        lu = Checkpointer("inconnu", texte(valeur))
                    else:
                        continue
                    g.checkpointer = Checkpointer(
                        lu.genre,
                        tr(
                            f"{lu.texte}, affecté après compile(), {ou}",
                            f"{lu.texte}, set after compile(), {ou}",
                        ),
                        g.compile_ligne,
                    )


def compiler(g: Graphe, appel: ast.Call, connues: dict, portee: Portee) -> None:
    g.compile = True
    g.compile_ligne = appel.lineno
    kws = {kw.arg: kw.value for kw in appel.keywords}
    expr = kws.get("checkpointer", appel.args[0] if appel.args else None)
    deplie = next((kw.value for kw in appel.keywords if kw.arg is None), None)
    if expr is None and deplie is not None:
        expr = cle_depliee(deplie, "checkpointer", portee)
    if (expr is None and deplie is not None) or isinstance(expr, ast.Starred):
        # `compile(**options)` : le checkpointer y est peut-être ; LGA003 dit qu'on ne le sait pas.
        contenu = texte(deplie if deplie is not None else expr)
        g.checkpointer = Checkpointer("inconnu", f"**{contenu}" if deplie is not None else contenu)
    else:
        g.checkpointer = classer_checkpointer(expr, portee)
    if not g.checkpointer.ligne:
        g.checkpointer.ligne = appel.lineno
    for nom, liste in (("interrupt_before", g.interrupt_before), ("interrupt_after", g.interrupt_after)):
        if nom in kws:
            valeur = constante(kws[nom], connues)
            if valeur == "*":
                liste.append("*")
            elif isinstance(valeur, tuple):
                liste.extend(valeur)
            else:
                liste.append(INCONNU)


# =========================================================================== état


def lire_etat_du_constructeur(appel: ast.Call, portee: Portee, index: Index) -> Etat | None:
    expr = appel.args[0] if appel.args else None
    for kw in appel.keywords:
        if kw.arg == "state_schema":
            expr = kw.value
    if expr is None:
        return None
    nom = texte(expr)
    module = portee.module
    if nom.split(".")[-1] in ETATS_STANDARD and nom not in module.classes:
        return etat_standard(nom.split(".")[-1], module.chemin, appel.lineno)
    # Classe locale à une fonction
    portee_c: Portee | None = portee
    while portee_c is not None:
        for instr in parcourir_instructions(portee_c.corps):
            if isinstance(instr, ast.ClassDef) and instr.name == nom:
                return lire_etat(instr, module, index)
        portee_c = portee_c.parent
    trouve = index.classe(module, nom)
    if trouve:
        return lire_etat(trouve[1], trouve[0], index)
    return Etat(nom=nom, fichier=module.chemin, ligne=appel.lineno, genre="inconnu", inconnu=True)


def etat_standard(nom: str, fichier: str, ligne: int) -> Etat:
    etat = Etat(nom=nom, fichier=fichier, ligne=ligne, genre="typeddict")
    for cle, (type_texte, reducteur) in ETATS_STANDARD[nom].items():
        etat.cles[cle] = Cle(cle, type_texte, reducteur, obligatoire=True, ligne=ligne)
    return etat


def lire_etat(classe: ast.ClassDef, module: Module, index: Index, profondeur: int = 0) -> Etat:
    etat = Etat(nom=classe.name, fichier=module.chemin, ligne=classe.lineno, genre="inconnu")
    total = True
    for kw in classe.keywords:
        if kw.arg == "total" and isinstance(kw.value, ast.Constant):
            total = bool(kw.value.value)
    decorateurs = {texte(d).split("(")[0].split(".")[-1] for d in classe.decorator_list}
    if "dataclass" in decorateurs:
        etat.genre = "dataclass"
    for base in classe.bases:
        nom_base = texte(base).split("[")[0]
        court = nom_base.split(".")[-1]
        if court == "TypedDict":
            etat.genre = "typeddict"
        elif court in {"BaseModel", "RootModel"}:
            etat.genre = "pydantic"
        elif court in ETATS_STANDARD:
            etat.genre = "typeddict"
            etat.cles.update(etat_standard(court, module.chemin, classe.lineno).cles)
        elif court in {"Generic", "Protocol", "object"}:
            continue
        else:
            trouve = index.classe(module, court) if profondeur < 5 else None
            if trouve:
                parent = lire_etat(trouve[1], trouve[0], index, profondeur + 1)
                etat.cles.update(parent.cles)
                etat.inconnu = etat.inconnu or parent.inconnu
                if etat.genre == "inconnu":
                    etat.genre = parent.genre
            else:
                etat.inconnu = True
    for instr in classe.body:
        if not isinstance(instr, ast.AnnAssign) or not isinstance(instr.target, ast.Name):
            continue
        cle = lire_cle(instr, etat.genre, total)
        etat.cles[cle.nom] = cle
    return etat


def lire_cle(instr: ast.AnnAssign, genre: str, total: bool) -> Cle:
    annotation = instr.annotation
    reducteur = ""
    requis: bool | None = None
    # Required[...] / NotRequired[...] / Annotated[...] peuvent s'imbriquer dans n'importe quel ordre
    for _ in range(4):
        if isinstance(annotation, ast.Subscript):
            enveloppe = texte(annotation.value).split(".")[-1]
            if enveloppe in {"Required", "NotRequired"}:
                requis = enveloppe == "Required"
                annotation = annotation.slice
                continue
            if enveloppe == "Annotated" and isinstance(annotation.slice, ast.Tuple):
                elts = annotation.slice.elts
                annotation = elts[0]
                for meta in elts[1:]:
                    if not (isinstance(meta, ast.Constant) and isinstance(meta.value, str)):
                        reducteur = texte(meta)
                        break
                continue
        break
    type_texte = texte(annotation)
    if genre in {"pydantic", "dataclass"}:
        obligatoire = instr.value is None
        if isinstance(instr.value, ast.Call) and texte(instr.value.func).split(".")[-1] in {"Field", "field"}:
            obligatoire = not any(
                kw.arg in {"default", "default_factory"} for kw in instr.value.keywords
            ) and not (
                instr.value.args
                and not (
                    isinstance(instr.value.args[0], ast.Constant) and instr.value.args[0].value is Ellipsis
                )
            )
    else:
        obligatoire = total if requis is None else requis
    return Cle(instr.target.id, type_texte, reducteur, obligatoire, instr.lineno)  # type: ignore[union-attr]


# =========================================================================== fonctions de nœud


def est_interrupt(appel: ast.Call, module: Module) -> bool:
    if isinstance(appel.func, ast.Name):
        nom = appel.func.id
        source = module.imports.get(nom)
        return bool(source and source[1] == "interrupt" and source[0].startswith("langgraph"))
    if isinstance(appel.func, ast.Attribute) and appel.func.attr == "interrupt":
        return texte(appel.func.value).split(".")[0] in {"langgraph", "types"} or "langgraph" in texte(
            appel.func
        )
    return False


def valeurs_locales(nom: str, portee: Portee) -> list[ast.AST] | None:
    """Toutes les valeurs affectées à un nom dans la portée la plus proche ; None pour un paramètre."""
    p: Portee | None = portee
    while p is not None:
        valeurs = p.affectations().get(nom)
        if valeurs:
            return valeurs
        if nom in p.parametres:
            return None
        p = p.parent
    return None


def est_nul(expr: ast.AST, portee: Portee, profondeur: int = 0) -> bool:
    """`None`, une chaîne vide, ou un nom qui ne reçoit jamais autre chose."""
    if isinstance(expr, ast.Constant):
        return expr.value is None or (isinstance(expr.value, str) and not expr.value.strip())
    if isinstance(expr, ast.JoinedStr):
        return not expr.values
    if isinstance(expr, ast.Name) and profondeur < 3:
        valeurs = valeurs_locales(expr.id, portee)
        return bool(valeurs) and all(est_nul(v, portee, profondeur + 1) for v in valeurs)
    return False


def _est_get(n: ast.Call) -> bool:
    return isinstance(n.func, ast.Attribute) and n.func.attr == "get" and bool(n.args)


def _etat_cle(etiquette: str, expr: ast.AST, portee: Portee, profondeur: int = 0) -> str:
    """« passee », « nulle » ou "" : ce que cet argument dit d'une clé d'idempotence."""
    if etiquette and h.CLE_IDEMPOTENCE.search(etiquette):
        return "nulle" if est_nul(expr, portee) else "passee"
    etats: set[str] = set()
    for n in ast.walk(expr):
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values, strict=True):
                if (
                    isinstance(k, ast.Constant)
                    and isinstance(k.value, str)
                    and h.CLE_IDEMPOTENCE.search(k.value)
                ):
                    etats.add("nulle" if est_nul(v, portee) else "passee")
        elif isinstance(n, ast.keyword) and n.arg and h.CLE_IDEMPOTENCE.search(n.arg):
            etats.add("nulle" if est_nul(n.value, portee) else "passee")
        elif isinstance(n, ast.Name):
            if h.CLE_IDEMPOTENCE.search(n.id):
                etats.add("nulle" if est_nul(n, portee) else "passee")
            elif profondeur < 3:
                # Une variable dérivée : `travail = calculer_cle_idempotence(...)`, puis `job_id=travail`.
                for valeur in valeurs_locales(n.id, portee) or []:
                    etats.add(_etat_cle("", valeur, portee, profondeur + 1))
        elif isinstance(n, ast.Attribute) and h.CLE_IDEMPOTENCE.search(n.attr):
            etats.add("passee")
        elif isinstance(n, ast.Subscript | ast.Call):
            # `etat["cle_idempotence"]`, `etat.get("request_id")` : lue dans l'état, valeur inconnue.
            lue = n.slice if isinstance(n, ast.Subscript) else n.args[0] if _est_get(n) else None
            if (
                isinstance(lue, ast.Constant)
                and isinstance(lue.value, str)
                and h.CLE_IDEMPOTENCE.search(lue.value)
            ):
                etats.add("passee")
    return "passee" if "passee" in etats else "nulle" if "nulle" in etats else ""


def cle_idempotence(appel: ast.Call, portee: Portee) -> tuple[str, str]:
    """La clé d'idempotence réellement passée à l'appel d'un effet : (état, texte de l'argument).

    Un nom qui ressemble à une clé ne compte que s'il arrive dans les arguments de l'appel (ou d'un
    maillon de la chaîne d'appels), directement ou par une variable qui en dérive, et s'il ne vaut
    pas `None` ou une chaîne vide.
    """
    arguments: list[tuple[str, ast.AST]] = []
    courant: ast.AST = appel
    while isinstance(courant, ast.Call):
        methode = courant.func.attr if isinstance(courant.func, ast.Attribute) else ""
        methode = methode if courant is not appel and h.CLE_IDEMPOTENCE.search(methode) else ""
        arguments += [(methode, a) for a in courant.args]
        arguments += [(kw.arg or methode, kw.value) for kw in courant.keywords]
        courant = courant.func.value if isinstance(courant.func, ast.Attribute) else courant.func
    nulle = ""
    for etiquette, expr in arguments:
        etat = _etat_cle(etiquette, expr, portee)
        ecrit = (f"{etiquette}=" if etiquette else "") + texte(expr)
        if etat == "passee":
            return "passee", ecrit
        if etat == "nulle" and not nulle:
            nulle = ecrit
    return ("nulle", nulle) if nulle else ("", "")


def controle_idempotence(definition: ast.AST) -> bool:
    """Un contrôle qui rend le nœud rejouable sans clé : upsert, `ON CONFLICT`, test « déjà fait ».

    Lu dans les requêtes, les noms d'appels et les conditions ; un commentaire ou une docstring
    qui parle d'idempotence ne compte pas.
    """
    corps = getattr(definition, "body", None)
    doc = (
        corps[0].value
        if isinstance(corps, list)
        and corps
        and isinstance(corps[0], ast.Expr)
        and isinstance(corps[0].value, ast.Constant)
        else None
    )
    for n in ast.walk(definition):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n is not doc:
            ecrits, motif = [n.value], h.CONTROLE_IDEMPOTENCE
        elif isinstance(n, ast.Call):
            ecrits, motif = [texte(n.func)], h.CONTROLE_IDEMPOTENCE
        elif isinstance(n, ast.If | ast.While | ast.IfExp | ast.Assert):
            ecrits, motif = [texte(n.test)], h.DEJA_FAIT
        elif isinstance(n, ast.comprehension):
            ecrits, motif = [texte(c) for c in n.ifs], h.DEJA_FAIT
        else:
            continue
        if any(motif.search(e) for e in ecrits):
            return True
    return False


def charge_interruption(
    appel: ast.Call, portee: Portee, etat: str, provenance: dict[str, set[str]] | None = None
) -> ChargeInterruption:
    """Ce que la valeur passée à `interrupt()` cite : clés d'état, noms, attributs.

    Ce qui passe par une empreinte ou un masque (`hash`, `len`, `masquer`…) n'est pas compté.
    `provenance` dit de quelles clés d'état dérivent les variables locales de la fonction : une
    variable citée qui dérive de `state["email"]` porte cette donnée, quel que soit son nom.
    """
    charge = ChargeInterruption(ligne=appel.lineno)
    valeur = (
        appel.args[0] if appel.args else next((kw.value for kw in appel.keywords if kw.arg == "value"), None)
    )
    if valeur is None:
        return charge
    if etat and provenance:
        charge.derivees = variables_derivees(valeur, etat, provenance)
        if any(ETAT_ENTIER in cles for cles in charge.derivees.values()):
            charge.etat_entier = True

    def sure(n: ast.AST) -> bool:
        return isinstance(n, ast.Call) and bool(
            set(h.mots(texte(n.func).split(".")[-1])) & h.ENVELOPPES_SURES
        )

    def lire(expr: ast.AST, profondeur: int) -> None:
        pile = [expr]
        while pile:
            n = pile.pop()
            if isinstance(n, ast.Lambda) or sure(n):
                continue
            if isinstance(n, ast.Call):
                arguments = list(n.args)
                if (
                    isinstance(n.func, ast.Attribute)
                    and n.func.attr == "get"
                    and arguments
                    and isinstance(arguments[0], ast.Constant)
                    and isinstance(arguments[0].value, str)
                ):
                    charge.noms.append(arguments.pop(0).value)
                    if not isinstance(n.func.value, ast.Name):
                        pile.append(n.func.value)
                elif isinstance(n.func, ast.Attribute):
                    pile.append(n.func.value)  # `etat["nom"].strip()` : le récepteur compte
                pile.extend(arguments)
                pile.extend(kw.value for kw in n.keywords)
            elif isinstance(n, ast.Subscript):
                if isinstance(n.slice, ast.Constant) and isinstance(n.slice.value, str):
                    charge.noms.append(n.slice.value)
                    if not isinstance(n.value, ast.Name):
                        pile.append(n.value)
                else:
                    pile += [n.value, n.slice]
            elif isinstance(n, ast.Attribute):
                charge.noms.append(n.attr)
                if not isinstance(n.value, ast.Name):
                    pile.append(n.value)
            elif isinstance(n, ast.Name):
                if n.id == etat:
                    charge.etat_entier = True
                    continue
                charge.noms.append(n.id)
                if profondeur < 2:
                    for affectee in valeurs_locales(n.id, portee) or []:
                        lire(affectee, profondeur + 1)
            elif isinstance(n, ast.Dict):
                for k, v in zip(n.keys, n.values, strict=True):
                    nommee = isinstance(k, ast.Constant) and isinstance(k.value, str)
                    if nommee and not isinstance(v, ast.Constant) and not sure(v):
                        charge.noms.append(k.value)  # type: ignore[union-attr]
                    pile.append(v)
            else:
                pile.extend(ast.iter_child_nodes(n))

    lire(valeur, 0)
    charge.noms = list(dict.fromkeys(charge.noms))
    return charge


def analyser_fonction(
    definition: ast.AST, module: Module, portee: Portee, index: Index, nom: str, profondeur: int = 0
) -> Fonction:
    from lgpact import origine, purete

    fn = Fonction(
        nom=getattr(definition, "name", nom), fichier=module.chemin, ligne=getattr(definition, "lineno", 0)
    )
    corps = definition.body if isinstance(definition, FONCTIONS) else [ast.Expr(definition.body)]  # type: ignore[attr-defined]
    portee_interne = portee
    if isinstance(definition, FONCTIONS):
        params = {
            a.arg for a in [*definition.args.posonlyargs, *definition.args.args, *definition.args.kwonlyargs]
        }
        portee_interne = Portee(
            module,
            f"{portee.nom}.{definition.name}",
            definition.body,
            portee,
            portee.classe,
            params,
            definition=definition,
        )
    connues = portee_interne.constantes()

    # Destinations déclarées par l'annotation -> Command[Literal[...]]
    litteral = literal_de_retour(definition, connues)
    if litteral:
        fn.destinations_command = litteral

    # L'état est le premier paramètre du nœud ; dans une fonction appelée par le nœud, on ne sait pas.
    arguments = getattr(definition, "args", None)
    positionnels = [a.arg for a in [*arguments.posonlyargs, *arguments.args]] if arguments else []
    positionnels = positionnels[1:] if positionnels[:1] in (["self"], ["cls"]) else positionnels
    param_etat = positionnels[0] if positionnels and profondeur == 0 else ""

    provenance = provenance_etat(definition, param_etat)
    controles = [controle_idempotence(definition)]
    positions_interrupt: list[ast.AST] = []
    effets: list[tuple[EffetDeBord, ast.AST]] = []
    rejoues: set[int] = set()
    for instr in corps:
        for appel in appels_dans(instr):
            t = texte(appel.func)
            if est_interrupt(appel, module):
                fn.interruptions.append(appel.lineno)
                positions_interrupt.append(appel)
                fn.charges.append(charge_interruption(appel, portee_interne, param_etat, provenance))
                continue
            if t.split(".")[-1] == "Command":
                lire_command(fn, appel, connues, litteral is not None)
                continue
            categorie = (
                h.classer_appel(t)
                or origine.classer_par_origine(appel, portee_interne)
                or origine.outil_importe(appel, portee_interne, index)
            )
            # Un appel déclaré au contrat est un effet de bord, quel que soit son nom.
            declare = index.contrat.effet(t) if index.contrat else None
            if declare and categorie in {None, "journal"}:
                categorie = "contrat"
            if categorie and not declare and purete.appel_pur(appel, portee_interne):
                continue  # `build_payment_request(…)` : le nom évoque un effet, le corps prouve le contraire
            outil = origine.outil_nomme(appel, portee_interne, index) if profondeur < 2 else None
            corps_outil = None
            if outil and isinstance(outil.definition, FONCTIONS) and outil.definition is not definition:
                # `creer_ticket.invoke(args)` : c'est le corps de l'outil qui dit s'il a un effet.
                portee_outil = Portee(outil.module, "<module>", outil.module.arbre.body)
                corps_outil = analyser_fonction(
                    outil.definition, outil.module, portee_outil, index, outil.nom, profondeur + 1
                )
                if corps_outil.interruptions:
                    fn.interruptions.append(appel.lineno)
                    positions_interrupt.append(appel)
            if outil and not categorie:
                au_contrat = index.contrat and any(e.outil == outil.nom for e in index.contrat.outils)
                effets_lus = corps_outil and any(e.sensible for e in corps_outil.effets_tous)
                if au_contrat or effets_lus or h.classer_appel(outil.variable) not in {None, "journal"}:
                    categorie = "outil"
            cible = fonction_appelee(appel, portee_interne)
            tache = cible is not None and purete.est_tache(cible[0], cible[1])
            if tache and (profondeur >= 2 or cible[1] is definition):
                tache = False  # pas relue ici : sans preuve, l'effet compte comme rejoué
            if tache:
                index.taches_lues.add((cible[0].chemin, cible[1].lineno))
                # Une tâche qui interrompt elle-même n'est pas terminée : la reprise la réexécute.
                tache = not analyser_fonction(
                    cible[1],
                    cible[0],
                    cible[2] or Portee(cible[0], "<module>", cible[0].arbre.body),
                    index,
                    cible[1].name,
                    profondeur + 1,
                ).interruptions
            if categorie:
                cle, cle_texte = cle_idempotence(appel, portee_interne)
                effets.append(
                    (
                        EffetDeBord(
                            categorie,
                            t,
                            appel.lineno,
                            appel.col_offset,
                            module.chemin,
                            declare=declare.appel if declare else "",
                            cle=cle,
                            cle_texte=cle_texte,
                            tache=tache,
                            cle_stable=origine.cle_stable(appel, portee_interne),
                        ),
                        appel,
                    )
                )
                # `send_email(...)` est reconnu à son nom, mais c'est une fonction du projet : un effet
                # que le contrat déclare dans son corps (`service.send().execute`) reste à rattacher.
                if not (index.contrat and isinstance(appel.func, ast.Name)):
                    continue
            # Une fonction du projet appelée par le nœud : on regarde dedans (deux niveaux)
            if profondeur < 2 and isinstance(appel.func, ast.Name):
                trouve = portee_interne.chercher_fonction(appel.func.id)
                if trouve and isinstance(trouve[1], FONCTIONS) and trouve[1] is not definition:
                    m2, d2, p2 = trouve
                    p2 = p2 or Portee(m2, "<module>", m2.arbre.body)
                    sous = analyser_fonction(d2, m2, p2, index, appel.func.id, profondeur + 1)
                    if categorie:
                        # L'appel compte déjà pour lui-même : seuls les effets déclarés s'y ajoutent.
                        sous.effets_tous = [e for e in sous.effets_tous if e.declare]
                        sous.interruptions, sous.charges, sous.idempotence = [], [], False
                    controles.append(sous.idempotence)
                    for e in sous.effets_tous:
                        effets.append(
                            (
                                EffetDeBord(
                                    e.categorie,
                                    e.appel,
                                    appel.lineno,
                                    appel.col_offset,
                                    module.chemin,
                                    via=appel.func.id,
                                    declare=e.declare,
                                    cle=e.cle,
                                    cle_texte=e.cle_texte,
                                    tache=e.tache or tache,
                                    cle_stable=e.cle_stable,
                                ),
                                appel,
                            )
                        )
                        if e in sous.effets:  # l'effet et l'interruption sont tous deux dans cette fonction
                            rejoues.add(id(effets[-1][0]))
                    if sous.interruptions:
                        fn.interruptions.append(appel.lineno)
                        positions_interrupt.append(appel)
                        fn.charges += [
                            ChargeInterruption(appel.lineno, c.noms, c.etat_entier) for c in sous.charges
                        ]
    fn.effets_tous = [e for e, _ in effets]
    fn.empreinte = hashlib.sha256("".join(ast.dump(i) for i in corps).encode()).hexdigest()[:16]
    fn.idempotence = any(controles)
    parents = carte_parents(definition) if isinstance(definition, FONCTIONS) and effets else {}
    if positions_interrupt and parents:
        for effet, appel in effets:
            if id(effet) in rejoues or (
                not effet.tache
                and not effet.cle_stable
                and any(precede(appel, i, parents) for i in positions_interrupt)
            ):
                fn.effets.append(effet)
    if profondeur == 0 and parents:
        from lgpact import outils

        # `tool.invoke(args)` : quels outils du projet cet appel peut exécuter, et après quelle interruption.
        for effet, appel in effets:
            if effet.categorie == "outil" and not effet.via and isinstance(appel, ast.Call):
                effet.execution = outils.execution(appel, portee_interne, index, positions_interrupt, parents)
    return fn


def lire_command(fn: Fonction, appel: ast.Call, connues: dict, declare: bool) -> None:
    for kw in appel.keywords:
        if kw.arg != "goto":
            continue
        valeur = constante(kw.value, connues)
        if isinstance(valeur, str):
            fn.destinations_command.append(valeur)
        elif isinstance(valeur, tuple):
            fn.destinations_command.extend(valeur)
        elif isinstance(kw.value, ast.Call) and texte(kw.value.func).endswith("Send") and kw.value.args:
            cible = constante(kw.value.args[0], connues)
            if isinstance(cible, str):
                fn.destinations_command.append(cible)
            elif not declare:
                fn.command_inconnu = True
        elif not declare:
            fn.command_inconnu = True


def carte_parents(racine: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for n in ast.walk(racine):
        for enfant in ast.iter_child_nodes(n):
            parents[enfant] = n
    return parents


def chaine_instructions(noeud: ast.AST, parents: dict[ast.AST, ast.AST]) -> list[tuple[list[ast.stmt], int]]:
    """Pour chaque niveau de bloc qui contient `noeud`, (le bloc, l'indice de l'instruction qui le contient)."""
    chaine = []
    courant = noeud
    while courant in parents:
        parent = parents[courant]
        for champ in ("body", "orelse", "finalbody", "handlers"):
            bloc = getattr(parent, champ, None)
            if isinstance(bloc, list) and courant in bloc:
                chaine.append((bloc, bloc.index(courant)))
        courant = parent
    return chaine


def termine(instr: ast.stmt) -> bool:
    # `continue` repart au tour suivant de la boucle : il ne protège pas d'une interruption plus loin.
    return isinstance(instr, ast.Return | ast.Raise | ast.Break)


BOUCLES = ast.For | ast.AsyncFor | ast.While


def boucles_englobantes(noeud: ast.AST, parents: dict[ast.AST, ast.AST]) -> list[ast.AST]:
    trouvees = []
    courant = noeud
    while courant in parents:
        courant = parents[courant]
        if isinstance(courant, BOUCLES):
            trouvees.append(courant)
    return trouvees


def contient(parent: ast.AST, noeud: ast.AST) -> bool:
    return any(n is noeud for n in ast.walk(parent))


def precede(effet: ast.AST, interruption: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    """Vrai si l'effet peut s'exécuter avant l'interruption, dans le même passage du nœud.

    Avant dans le texte et sans `return`/`raise` entre les deux ; ou dans une même boucle, où
    l'effet d'un tour précède l'interruption du tour suivant.
    """
    meme_boucle = any(contient(b, effet) for b in boucles_englobantes(interruption, parents))
    avant = (effet.lineno, effet.col_offset) < (interruption.lineno, interruption.col_offset)  # type: ignore[attr-defined]
    if not avant and not meme_boucle:
        return False
    chaine_i = chaine_instructions(interruption, parents)
    blocs_i = {id(b) for b, _ in chaine_i}
    for bloc, indice in chaine_instructions(effet, parents):
        if id(bloc) in blocs_i and avant:
            return True  # bloc commun atteint sans rencontrer de sortie
        if any(termine(instr) for instr in bloc[indice + 1 :]):
            return False
        if (
            meme_boucle
            and isinstance(parents.get(bloc[0]), BOUCLES)
            and contient(parents[bloc[0]], interruption)
        ):
            return True  # fin du tour de boucle atteinte : le tour suivant peut interrompre
    return True
