"""Extraction statique du modèle du graphe à partir de l'AST Python (ADR 0003 : rien n'est exécuté).

Pour chaque portée (module ou corps de fonction), on suit les variables qui reçoivent un
`StateGraph(...)` et les appels de méthodes faits dessus : add_node, add_edge,
add_conditional_edges, add_sequence, set_entry_point, set_finish_point, compile.
"""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterator
from dataclasses import dataclass, field

from lgaudit import heuristiques as h
from lgaudit.modele import (
    END,
    INCONNU,
    START,
    Arete,
    AreteConditionnelle,
    Checkpointer,
    Cle,
    EffetDeBord,
    Etat,
    Fonction,
    Graphe,
    Noeud,
)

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

    def __init__(self, modules: list[Module]):
        self.modules = modules
        self.par_nom = {m.nom: m for m in modules}

    def module_de(self, nom_pointe: str) -> Module | None:
        if nom_pointe in self.par_nom:
            return self.par_nom[nom_pointe]
        candidats = [
            m for m in self.modules if m.nom.endswith("." + nom_pointe) or nom_pointe.endswith("." + m.nom)
        ]
        return candidats[0] if len(candidats) == 1 else None

    def importe(self, module: Module, nom: str) -> tuple[Module, str] | None:
        """Suit un `from x import nom` vers le module du projet qui définit `nom`."""
        if nom not in module.imports:
            return None
        source, original = module.imports[nom]
        cible = self.module_de(source)
        if cible is None:
            sous = self.module_de(f"{source}.{original}") if source else None
            return (sous, "") if sous else None
        if original in cible.imports and original not in cible.fonctions and original not in cible.classes:
            return self.importe(cible, original)
        return cible, original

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
                    portee.module, nom, instr.body, parent=portee, classe=portee.classe, parametres=parametres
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
                    executer_corps(instr.body, env)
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
    if args:
        premier = constante(args[0], connues)
        if isinstance(premier, str):
            nom = premier
            action = action if action is not None else (args[1] if len(args) > 1 else None)
        else:
            action = args[0]
            nom = nom_de_fonction(args[0])
    if not isinstance(nom, str):
        g.inconnu = True
        return
    noeud = Noeud(nom=nom, fichier=portee.module.chemin, ligne=appel.lineno)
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
            noeud.outils = True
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


def classer_checkpointer(expr: ast.AST | None, portee: Portee, profondeur: int = 0) -> Checkpointer:
    if expr is None:
        return Checkpointer("absent")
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
        return Checkpointer("inconnu", t, ligne)
    if isinstance(expr, ast.Name | ast.Attribute) and profondeur < 4:
        valeur = portee.chercher_valeur(t)
        if valeur is not None:
            resultat = classer_checkpointer(valeur, portee, profondeur + 1)
            return Checkpointer(resultat.genre, t + " = " + resultat.texte, ligne)
    return Checkpointer("inconnu", t, ligne)


def compiler(g: Graphe, appel: ast.Call, connues: dict, portee: Portee) -> None:
    g.compile = True
    g.compile_ligne = appel.lineno
    kws = {kw.arg: kw.value for kw in appel.keywords}
    expr = kws.get("checkpointer", appel.args[0] if appel.args else None)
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


def analyser_fonction(
    definition: ast.AST, module: Module, portee: Portee, index: Index, nom: str, profondeur: int = 0
) -> Fonction:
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
            module, f"{portee.nom}.{definition.name}", definition.body, portee, portee.classe, params
        )
    connues = portee_interne.constantes()

    # Destinations déclarées par l'annotation -> Command[Literal[...]]
    litteral = literal_de_retour(definition, connues)
    if litteral:
        fn.destinations_command = litteral

    sources = [module.segment(definition)]
    positions_interrupt: list[ast.AST] = []
    effets: list[tuple[EffetDeBord, ast.AST]] = []
    for instr in corps:
        for appel in appels_dans(instr):
            t = texte(appel.func)
            if est_interrupt(appel, module):
                fn.interruptions.append(appel.lineno)
                positions_interrupt.append(appel)
                continue
            if t.split(".")[-1] == "Command":
                lire_command(fn, appel, connues, litteral is not None)
                continue
            categorie = h.classer_appel(t)
            if categorie:
                effets.append(
                    (EffetDeBord(categorie, t, appel.lineno, appel.col_offset, module.chemin), appel)
                )
                continue
            # Une fonction du projet appelée par le nœud : on regarde dedans (deux niveaux)
            if profondeur < 2 and isinstance(appel.func, ast.Name):
                trouve = portee_interne.chercher_fonction(appel.func.id)
                if trouve and isinstance(trouve[1], FONCTIONS) and trouve[1] is not definition:
                    m2, d2, p2 = trouve
                    p2 = p2 or Portee(m2, "<module>", m2.arbre.body)
                    sous = analyser_fonction(d2, m2, p2, index, appel.func.id, profondeur + 1)
                    sources.append(m2.segment(d2))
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
                                ),
                                appel,
                            )
                        )
                    if sous.interruptions:
                        fn.interruptions.append(appel.lineno)
                        positions_interrupt.append(appel)
    fn.effets_tous = [e for e, _ in effets]
    fn.empreinte = hashlib.sha256("".join(ast.dump(i) for i in corps).encode()).hexdigest()[:16]
    fn.idempotence = any(h.IDEMPOTENCE.search(s or "") for s in sources)
    if positions_interrupt and isinstance(definition, FONCTIONS):
        parents = carte_parents(definition)
        for effet, appel in effets:
            if any(precede(appel, i, parents) for i in positions_interrupt):
                fn.effets.append(effet)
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
