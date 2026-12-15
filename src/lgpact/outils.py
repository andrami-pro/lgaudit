"""Les outils du projet et les appels qui les exécutent.

Un agent appelle rarement un outil par son nom : il le prend dans un dictionnaire
(`tools_by_name[tool_call["name"]]`) et l'exécute (`tool.invoke(args)`). Ce module lit :

- les outils définis dans le projet (fonctions et classes `@tool`, `StructuredTool`, `Tool`) ;
- la liste d'outils d'où un appel tire le sien (liste littérale, `bind_tools`, `ToolNode`, dictionnaire
  `tools_by_name`, fonction du projet qui reçoit des noms d'outils) ;
- les filtres par nom du nœud (`if tool_call["name"] in hitl_tools`), pour dire quels outils arrivent
  à quel appel, et si un `interrupt()` précède cet appel dans le même passage.

Ce qui ne se lit pas est rendu comme non lu (`connus = False`, interruption « indecis ») : la règle
qui s'en sert émet LGA003 plutôt que de se taire.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from lgpact.extraction import (
    FONCTIONS,
    Index,
    Module,
    Portee,
    chaine_instructions,
    constante,
    termine,
    texte,
    valeurs_locales,
)
from lgpact.langue import t
from lgpact.modele import ExecutionOutil

PAQUETS_OUTILS = ("langchain", "langgraph")
CLASSES_OUTILS = {"StructuredTool", "Tool"}
PROFONDEUR = 6


@dataclass
class DefinitionOutil:
    nom: str
    module: Module
    ligne: int
    variable: str
    definition: ast.AST | None  # la fonction exécutée, si elle est dans le projet
    schema: bool = False  # une classe `@tool` : un schéma d'arguments, sans corps à exécuter


def _est_decorateur_outil(decorateur: ast.AST, module: Module) -> bool:
    cible = decorateur.func if isinstance(decorateur, ast.Call) else decorateur
    nom = texte(cible)
    if nom.split(".")[-1] != "tool":
        return False
    racine = nom.split(".")[0]
    source = module.imports.get(racine, ("", ""))[0] or module.modules_importes.get(racine, "")
    return source.startswith(PAQUETS_OUTILS)


def _nom_decore(decorateur: ast.AST, defaut: str) -> str:
    if isinstance(decorateur, ast.Call):
        premier = decorateur.args[0] if decorateur.args else None
        if isinstance(premier, ast.Constant) and isinstance(premier.value, str):
            return premier.value
        for kw in decorateur.keywords:
            if kw.arg == "name" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                return kw.value.value
    return defaut


def definitions(index: Index) -> list[DefinitionOutil]:
    """Tous les outils définis dans le projet, hors fichiers de tests."""
    if index._outils is not None:
        return index._outils
    from lgpact.extraction import est_test

    trouves: list[DefinitionOutil] = []
    for module in index.modules:
        if est_test(module.chemin):
            continue
        for n in ast.walk(module.arbre):
            if isinstance(n, FONCTIONS | ast.ClassDef):
                for decorateur in n.decorator_list:
                    if _est_decorateur_outil(decorateur, module):
                        nom = _nom_decore(decorateur, n.name)
                        corps = n if isinstance(n, FONCTIONS) else None
                        trouves.append(
                            DefinitionOutil(nom, module, n.lineno, n.name, corps, schema=corps is None)
                        )
            elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.value, ast.Call):
                construit = _outil_construit(n.value, module, index)
                if construit is not None and isinstance(n.targets[0], ast.Name):
                    nom, definition = construit
                    variable = n.targets[0].id
                    trouves.append(DefinitionOutil(nom or variable, module, n.lineno, variable, definition))
    index._outils = trouves
    return trouves


def _outil_construit(appel: ast.Call, module: Module, index: Index) -> tuple[str, ast.AST | None] | None:
    """`StructuredTool.from_function(func=f, name="n")`, `Tool(name="n", func=f)` : (nom, fonction)."""
    morceaux = texte(appel.func).split(".")
    fabrique = morceaux[-1] == "from_function" and len(morceaux) > 1 and morceaux[-2] in CLASSES_OUTILS
    if morceaux[-1] not in CLASSES_OUTILS and not fabrique:
        return None
    arguments = {kw.arg: kw.value for kw in appel.keywords if kw.arg}
    fonction = arguments.get("func") or arguments.get("coroutine")
    if fonction is None and appel.args and fabrique:
        fonction = appel.args[0]
    nom = constante(arguments["name"]) if "name" in arguments else None
    definition = None
    if isinstance(fonction, ast.Name):
        trouve = index.fonction(module, fonction.id)
        definition = trouve[1] if trouve else None
        nom = nom or fonction.id
    return (nom if isinstance(nom, str) else ""), definition


def par_nom(index: Index) -> dict[str, DefinitionOutil]:
    return {d.nom: d for d in definitions(index)}


def _par_variable(index: Index, module: Module, nom: str) -> DefinitionOutil | None:
    """L'outil que désigne un nom Python dans ce module (défini ici ou importé)."""
    for d in definitions(index):
        if d.module is module and d.variable == nom:
            return d
    suite = index.importe(module, nom)
    if suite and suite[0] is not None:
        for d in definitions(index):
            if d.module is suite[0] and d.variable == suite[1]:
                return d
    return None


# =========================================================================== la liste d'où vient l'outil


def resoudre(
    expr: ast.AST | None, portee: Portee, index: Index, profondeur: int = 0
) -> tuple[set[str], bool]:
    """Les outils qu'une expression désigne : (noms, complet).

    `complet` est faux dès qu'un élément n'a pas pu être rattaché à un outil du projet : la liste
    rendue est alors un minimum.
    """
    if expr is None or profondeur > PROFONDEUR:
        return set(), False
    connus = par_nom(index)
    if isinstance(expr, ast.Constant):
        if isinstance(expr.value, str) and expr.value in connus:
            return {expr.value}, True
        return set(), False
    if isinstance(expr, ast.Starred):
        return resoudre(expr.value, portee, index, profondeur + 1)
    if isinstance(expr, ast.List | ast.Tuple | ast.Set):
        return _union([resoudre(e, portee, index, profondeur + 1) for e in expr.elts], tous=True)
    if isinstance(expr, ast.Dict):
        return _union([resoudre(v, portee, index, profondeur + 1) for v in expr.values], tous=True)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add | ast.BitOr):
        cotes = [resoudre(expr.left, portee, index, profondeur + 1)]
        cotes.append(resoudre(expr.right, portee, index, profondeur + 1))
        return _union(cotes, tous=True)
    if isinstance(expr, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp):
        sources = [resoudre(g.iter, portee, index, profondeur + 1) for g in expr.generators]
        return _union(sources, tous=True)
    if isinstance(expr, ast.Name):
        outil = _par_variable(index, portee.module, expr.id)
        if outil is not None:
            return {outil.nom}, True
        valeurs = valeurs_locales(expr.id, portee)
        if valeurs:
            # Plusieurs affectations (`tools = …` puis `tools = tools + […]`) : la réunion.
            return _union([resoudre(v, portee, index, profondeur + 1) for v in valeurs], tous=True)
        # `from projet.outils import PAR_NOM` : la liste est écrite dans un autre module du projet.
        suite = index.importe(portee.module, expr.id)
        if suite and suite[0] is not None and suite[0] is not portee.module:
            return resoudre(
                ast.Name(id=suite[1], ctx=ast.Load()),
                Portee(suite[0], "", suite[0].arbre.body),
                index,
                profondeur + 1,
            )
        return set(), False
    if isinstance(expr, ast.Call):
        if isinstance(expr.func, ast.Attribute) and expr.func.attr in {"values", "copy", "items"}:
            return resoudre(expr.func.value, portee, index, profondeur + 1)
        # `get_tools(["write_email", …])`, `get_tools_by_name(tools)`, `dict(...)`, `list(tools)` : les
        # outils sont ceux que les arguments désignent.
        arguments = [*expr.args, *(kw.value for kw in expr.keywords)]
        lus = [resoudre(a, portee, index, profondeur + 1) for a in arguments]
        lus = [(noms, complet) for noms, complet in lus if noms]
        if lus:
            return _union(lus, tous=True)
    return set(), False


def _union(parties: list[tuple[set[str], bool]], tous: bool) -> tuple[set[str], bool]:
    noms: set[str] = set()
    for partie, _ in parties:
        noms |= partie
    complet = bool(parties) and (all(c for _, c in parties) if tous else any(c for _, c in parties))
    return noms, complet


# =========================================================================== filtres par nom


@dataclass
class Contrainte:
    inclus: set[str] | None = None  # None : aucun filtre positif lu
    exclus: frozenset[str] = frozenset()
    indecis: bool = False  # un filtre porte sur le nom de l'outil mais n'a pas pu être lu

    def et(self, autre: Contrainte) -> Contrainte:
        if self.inclus is None:
            inclus = autre.inclus
        elif autre.inclus is None:
            inclus = self.inclus
        else:
            inclus = self.inclus & autre.inclus
        return Contrainte(inclus, self.exclus | autre.exclus, self.indecis or autre.indecis)


LIBRE = Contrainte()
ILLISIBLE = Contrainte(indecis=True)


def _ensemble(expr: ast.AST, portee: Portee) -> set[str] | None:
    """Une liste de noms écrite en clair, ou une variable qui en reçoit une."""
    if isinstance(expr, ast.List | ast.Tuple | ast.Set):
        valeurs = [e.value if isinstance(e, ast.Constant) else None for e in expr.elts]
        return set(valeurs) if all(isinstance(v, str) for v in valeurs) else None  # type: ignore[arg-type]
    if isinstance(expr, ast.Dict):
        cles = [k.value if isinstance(k, ast.Constant) else None for k in expr.keys]
        return set(cles) if all(isinstance(v, str) for v in cles) else None  # type: ignore[arg-type]
    if isinstance(expr, ast.Name):
        valeurs = valeurs_locales(expr.id, portee)
        if valeurs:
            lus = [_ensemble(v, portee) if not isinstance(v, ast.Name) else None for v in valeurs]
            if all(e is not None for e in lus):
                return set().union(*lus)  # type: ignore[arg-type]
    return None


def _cite(expr: ast.AST, noms: set[str]) -> bool:
    """Le test parle du nom de l'outil : il l'écrit, ou passe l'appel d'outil entier à une fonction.

    `if sans_risque(tool_call):` peut filtrer par nom sans que le nom soit écrit : le test est alors
    illisible, pas absent.
    """
    if any(texte(n) in noms for n in ast.walk(expr) if isinstance(n, ast.expr)):
        return True
    porteurs = {
        n.id for nom in noms for n in ast.walk(ast.parse(nom, mode="eval")) if isinstance(n, ast.Name)
    }
    return any(
        isinstance(a, ast.Name) and a.id in porteurs
        for n in ast.walk(expr)
        if isinstance(n, ast.Call)
        for a in [*n.args, *(kw.value for kw in n.keywords)]
    )


def contrainte(test: ast.AST, noms: set[str], portee: Portee, vrai: bool) -> Contrainte:
    """Ce qu'un test dit du nom de l'outil, selon qu'il est vrai ou faux à cet endroit."""
    if not _cite(test, noms):
        return LIBRE
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return contrainte(test.operand, noms, portee, not vrai)
    if isinstance(test, ast.BoolOp):
        parties = [contrainte(v, noms, portee, vrai) for v in test.values]
        conjonction = isinstance(test.op, ast.And) == vrai  # « a et b » vrai, ou « a ou b » faux
        if conjonction:
            resultat = LIBRE
            for p in parties:
                resultat = resultat.et(p)
            return resultat
        # Une alternative : chaque branche doit nommer des outils, sinon rien n'est appris.
        if any(p.indecis for p in parties):
            return ILLISIBLE
        if all(p.inclus is not None for p in parties):
            return Contrainte(set().union(*(p.inclus for p in parties)))  # type: ignore[arg-type]
        if all(p.inclus is None for p in parties):
            communs = frozenset.intersection(*(p.exclus for p in parties))
            return Contrainte(None, communs)
        return LIBRE
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        gauche, droite, op = test.left, test.comparators[0], test.ops[0]
        if isinstance(op, ast.In | ast.NotIn) and texte(gauche) in noms:
            valeurs = _ensemble(droite, portee)
            if valeurs is None:
                return ILLISIBLE
            dedans = isinstance(op, ast.In) == vrai
            return Contrainte(valeurs) if dedans else Contrainte(None, frozenset(valeurs))
        if isinstance(op, ast.Eq | ast.NotEq):
            if texte(droite) in noms:
                gauche, droite = droite, gauche
            if texte(gauche) in noms and isinstance(droite, ast.Constant) and isinstance(droite.value, str):
                egal = isinstance(op, ast.Eq) == vrai
                return Contrainte({droite.value}) if egal else Contrainte(None, frozenset({droite.value}))
    return ILLISIBLE


def _sort_toujours(bloc: list[ast.stmt]) -> bool:
    """Le bloc se termine par une sortie (`return`, `raise`, `break`, `continue`)."""
    return bool(bloc) and isinstance(bloc[-1], ast.Return | ast.Raise | ast.Break | ast.Continue)


def _noms_lies(cible: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(cible) if isinstance(n, ast.Name)}


def contrainte_du_chemin(
    appel: ast.AST, noms: set[str], portee: Portee, parents: dict[ast.AST, ast.AST]
) -> Contrainte:
    """Les filtres par nom que tout chemin vers cet appel a traversés dans le même passage."""
    variables = {
        n.id for nom in noms for n in ast.walk(ast.parse(nom, mode="eval")) if isinstance(n, ast.Name)
    }
    resultat = LIBRE
    courant = appel
    while courant in parents:
        parent = parents[courant]
        if isinstance(parent, FONCTIONS | ast.Lambda):
            break
        if isinstance(parent, ast.If | ast.While) and courant is not parent.test:
            dans_corps = courant in parent.body
            if dans_corps or courant in parent.orelse:
                resultat = resultat.et(contrainte(parent.test, noms, portee, dans_corps))
        for champ in ("body", "orelse", "finalbody"):
            bloc = getattr(parent, champ, None)
            if not isinstance(bloc, list) or courant not in bloc:
                continue
            for precedente in bloc[: bloc.index(courant)]:
                if not isinstance(precedente, ast.If):
                    continue
                # `if nom not in approuves: …; continue` : après, le nom est dans `approuves`.
                if _sort_toujours(precedente.body):
                    resultat = resultat.et(contrainte(precedente.test, noms, portee, False))
                elif _sort_toujours(precedente.orelse):
                    resultat = resultat.et(contrainte(precedente.test, noms, portee, True))
        # La boucle qui lie le nom (`for tool_call in …`) : au-dessus, les tests parlent d'un autre appel.
        if isinstance(parent, ast.For | ast.AsyncFor) and _noms_lies(parent.target) & variables:
            break
        courant = parent
    return resultat


# =========================================================================== interruption avant l'appel


def interruption_avant(appel: ast.AST, interruptions: list[ast.AST], parents: dict[ast.AST, ast.AST]) -> str:
    """Un `interrupt()` précède-t-il cet appel sur tous les chemins du même passage ?

    « oui » : une interruption est écrite avant lui, dans un bloc qui le contient (tout chemin qui
    l'atteint l'a traversée). « non » : aucune interruption ne peut le précéder. « indecis » : une
    interruption le précède sur certains chemins seulement (elle est dans une branche).
    """
    chaine_appel = chaine_instructions(appel, parents)
    indices = {id(bloc): indice for bloc, indice in chaine_appel}
    reponse = "non"
    for interruption in interruptions:
        avant = (interruption.lineno, interruption.col_offset) < (appel.lineno, appel.col_offset)  # type: ignore[attr-defined]
        if not avant:
            continue
        chaine_i = chaine_instructions(interruption, parents)
        if not chaine_i:
            continue
        bloc, indice = chaine_i[0]
        if id(bloc) in indices and indices[id(bloc)] > indice:
            return "oui"
        # Dans une branche : elle précède l'appel si aucune sortie ne la sépare du bloc commun.
        atteint = False
        for bloc, indice in chaine_i:
            if id(bloc) in indices:
                atteint = indices[id(bloc)] > indice
                break
            if any(termine(instr) or isinstance(instr, ast.Continue) for instr in bloc[indice + 1 :]):
                break
        if atteint:
            reponse = "indecis"
    return reponse


# =========================================================================== l'appel qui exécute


def _source_de_l_outil(recepteur: ast.AST, portee: Portee) -> list[tuple[ast.AST, ast.AST]]:
    """`tools_by_name[nom]` ou `tools_by_name.get(nom)` : (dictionnaire, expression du nom)."""
    if isinstance(recepteur, ast.Subscript):
        return [(recepteur.value, recepteur.slice)]
    if (
        isinstance(recepteur, ast.Call)
        and isinstance(recepteur.func, ast.Attribute)
        and recepteur.func.attr == "get"
        and recepteur.args
    ):
        return [(recepteur.func.value, recepteur.args[0])]
    if isinstance(recepteur, ast.Name):
        valeurs = valeurs_locales(recepteur.id, portee) or []
        return [s for v in valeurs if not isinstance(v, ast.Name) for s in _source_de_l_outil(v, portee)]
    return []


def execution(
    appel: ast.Call,
    portee: Portee,
    index: Index,
    interruptions: list[ast.AST],
    parents: dict[ast.AST, ast.AST],
) -> ExecutionOutil | None:
    """Ce qu'un `x.invoke(args)` peut exécuter, quand `x` est un outil pris dans une liste du projet."""
    if not isinstance(appel.func, ast.Attribute):
        return None
    recepteur = appel.func.value
    site = ExecutionOutil(ligne=appel.lineno, interruption=interruption_avant(appel, interruptions, parents))
    if isinstance(recepteur, ast.Name):
        direct = _par_variable(index, portee.module, recepteur.id)
        if direct is not None:  # `send_email_tool.invoke(args)` : l'outil est nommé
            site.noms, site.connus = [direct.nom], True
            return site
    sources = _source_de_l_outil(recepteur, portee)
    noms_expr = {f"{texte(recepteur)}.name"}
    univers: set[str] = set()
    complet = bool(sources)
    for dictionnaire, nom in sources:
        noms_expr.add(texte(nom))
        lus, entier = resoudre(dictionnaire, portee, index)
        univers |= lus
        complet = complet and entier
    if isinstance(recepteur, ast.Name) and not sources:
        # `for tool in tools: tool.invoke(…)` : l'outil vient d'une boucle sur la liste.
        parent = parents.get(appel)
        while parent is not None and not isinstance(parent, FONCTIONS):
            if isinstance(parent, ast.For | ast.AsyncFor) and recepteur.id in _noms_lies(parent.target):
                univers, complet = resoudre(parent.iter, portee, index)
                break
            parent = parents.get(parent)
    filtre = contrainte_du_chemin(appel, noms_expr, portee, parents)
    site.exclus = sorted(filtre.exclus)
    site.filtre_illisible = filtre.indecis
    if filtre.inclus is not None:
        # Le filtre nomme les outils : la liste est connue même si le dictionnaire ne l'est pas.
        retenus = filtre.inclus & univers if complet else filtre.inclus
        site.noms = sorted(retenus - filtre.exclus)
        site.connus = not filtre.indecis
    else:
        site.noms = sorted(univers - filtre.exclus)
        site.connus = complet and not filtre.indecis
    if not site.connus:
        site.raison = (
            t(
                "un filtre sur le nom de l'outil n'a pas pu être lu",
                "a filter on the tool name could not be read",
            )
            if filtre.indecis
            else t(
                f"la liste d'outils d'où vient `{texte(recepteur)}` n'a pas pu être lue en entier",
                f"the tool list that `{texte(recepteur)}` comes from could not be read in full",
            )
        )
    return site
