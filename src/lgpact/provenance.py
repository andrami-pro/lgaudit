"""Provenance dans la fonction d'un nœud : quelles variables locales dérivent de quelles clés d'état.

`email = state["email_input"]`, puis `auteur, sujet = parse(email)`, puis `texte = f"{sujet}…"` :
`texte` dérive de `email_input`. L'analyse est insensible à l'ordre des instructions (un point fixe sur
toutes les affectations de la fonction) : une variable dérive d'une clé dès qu'une de ses affectations
en dépend. Ce qui passe par une empreinte ou un masque (`hash`, `len`, `masquer`…) ne propage rien.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator

from lgpact import heuristiques as h

FONCTIONS = ast.FunctionDef | ast.AsyncFunctionDef
ETAT_ENTIER = "*"
METHODES_ETAT = {"get", "items", "keys", "values", "copy", "pop", "setdefault", "update"}
MUTATIONS = {"append", "extend", "insert", "add", "update", "setdefault", "appendleft"}


def est_sure(n: ast.AST) -> bool:
    """Un appel qui rend une empreinte ou un masque : son argument ne ressort pas tel quel."""
    if not isinstance(n, ast.Call):
        return False
    try:
        nom = ast.unparse(n.func).split(".")[-1]
    except Exception:  # pragma: no cover
        return False
    return bool(set(h.mots(nom)) & h.ENVELOPPES_SURES)


def _chaine(n: ast.AST | None) -> str | None:
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None


def lectures_etat(expr: ast.AST, etat: str, provenance: dict[str, set[str]]) -> set[str]:
    """Les clés d'état dont dépend une expression : lues directement, ou par une variable qui en dérive.

    `ETAT_ENTIER` quand l'état est pris en entier (`dict(state)`, `state[cle_variable]`).
    """
    cles: set[str] = set()
    pile = [expr]
    while pile:
        n = pile.pop()
        if isinstance(n, FONCTIONS | ast.Lambda | ast.ClassDef) or est_sure(n):
            continue
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == etat:
            cle = _chaine(n.slice)
            cles.add(cle if cle is not None else ETAT_ENTIER)
            continue
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name)
            and n.func.value.id == etat
        ):
            cle = _chaine(n.args[0]) if n.args and n.func.attr in {"get", "pop", "setdefault"} else None
            cles.add(cle if cle is not None else ETAT_ENTIER)
            pile.extend(n.args[1:] if cle is not None else n.args)
            pile.extend(kw.value for kw in n.keywords)
            continue
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == etat:
            cles.add(ETAT_ENTIER if n.attr in METHODES_ETAT else n.attr)
            continue
        if isinstance(n, ast.Name):
            if n.id == etat:
                cles.add(ETAT_ENTIER)
            else:
                cles |= provenance.get(n.id, set())
            continue
        pile.extend(ast.iter_child_nodes(n))
    return cles


def noms_cibles(cible: ast.AST) -> list[str]:
    """Les variables qu'une cible d'affectation modifie (`a, (b, *c) = …`, `d["x"] = …`, `o.x = …`)."""
    if isinstance(cible, ast.Name):
        return [cible.id]
    if isinstance(cible, ast.Tuple | ast.List):
        return [nom for e in cible.elts for nom in noms_cibles(e)]
    if isinstance(cible, ast.Starred):
        return noms_cibles(cible.value)
    if isinstance(cible, ast.Subscript | ast.Attribute):
        racine = cible.value
        while isinstance(racine, ast.Subscript | ast.Attribute):
            racine = racine.value
        return [racine.id] if isinstance(racine, ast.Name) else []
    return []


def _instructions(corps: list[ast.stmt]) -> Iterator[ast.stmt]:
    for instr in corps:
        yield instr
        if isinstance(instr, FONCTIONS | ast.ClassDef):
            continue
        for champ in ("body", "orelse", "finalbody"):
            yield from _instructions(getattr(instr, champ, []) or [])
        for gestionnaire in getattr(instr, "handlers", []) or []:
            yield from _instructions(gestionnaire.body)
        for cas in getattr(instr, "cases", []) or []:
            yield from _instructions(cas.body)


def affectations(definition: ast.AST) -> list[tuple[list[str], ast.AST]]:
    """(variables modifiées, expression dont elles reçoivent la valeur) pour chaque instruction du corps."""
    paires: list[tuple[list[str], ast.AST]] = []
    corps = definition.body if isinstance(definition, FONCTIONS) else []
    for instr in _instructions(corps):
        if isinstance(instr, ast.Assign):
            for cible in instr.targets:
                paires.append((noms_cibles(cible), instr.value))
        elif isinstance(instr, ast.AnnAssign | ast.AugAssign) and instr.value is not None:
            paires.append((noms_cibles(instr.target), instr.value))
        elif isinstance(instr, ast.For | ast.AsyncFor):
            paires.append((noms_cibles(instr.target), instr.iter))
        elif isinstance(instr, ast.With | ast.AsyncWith):
            for item in instr.items:
                if item.optional_vars is not None:
                    paires.append((noms_cibles(item.optional_vars), item.context_expr))
        elif (
            isinstance(instr, ast.Expr)
            and isinstance(instr.value, ast.Call)
            and isinstance(instr.value.func, ast.Attribute)
            and instr.value.func.attr in MUTATIONS
        ):
            # `messages.append({... state["email"] ...})` : la liste porte désormais la donnée.
            appel = instr.value
            for argument in [*appel.args, *(kw.value for kw in appel.keywords)]:
                paires.append((noms_cibles(appel.func.value), argument))  # type: ignore[union-attr]
        # `(x := state["email"])` dans n'importe quelle expression de l'instruction
        for n in ast.walk(instr) if not isinstance(instr, FONCTIONS | ast.ClassDef) else []:
            if isinstance(n, ast.NamedExpr):
                paires.append((noms_cibles(n.target), n.value))
    return paires


def provenance_etat(definition: ast.AST, etat: str) -> dict[str, set[str]]:
    """Pour chaque variable locale de la fonction, les clés d'état dont elle dérive (point fixe)."""
    if not etat:
        return {}
    paires = affectations(definition)
    provenance: dict[str, set[str]] = {}
    for _ in range(len(paires) + 1):
        change = False
        for cibles, valeur in paires:
            cles = lectures_etat(valeur, etat, provenance)
            if not cles:
                continue
            for nom in cibles:
                if nom == etat:
                    continue
                avant = provenance.setdefault(nom, set())
                if not cles <= avant:
                    avant |= cles
                    change = True
        if not change:
            break
    return provenance


def variables_derivees(expr: ast.AST, etat: str, provenance: dict[str, set[str]]) -> dict[str, list[str]]:
    """Les variables locales citées dans une expression, avec les clés d'état dont elles dérivent."""
    trouvees: dict[str, list[str]] = {}
    pile = [expr]
    while pile:
        n = pile.pop()
        if isinstance(n, FONCTIONS | ast.Lambda | ast.ClassDef) or est_sure(n):
            continue
        if isinstance(n, ast.Name) and n.id != etat and provenance.get(n.id):
            trouvees.setdefault(n.id, sorted(provenance[n.id]))
        pile.extend(ast.iter_child_nodes(n))
    return dict(sorted(trouvees.items()))


def parametre_etat(definition: ast.AST) -> str:
    """Le premier paramètre positionnel d'une fonction de nœud (après `self`) : l'état."""
    arguments = getattr(definition, "args", None)
    if arguments is None:
        return ""
    noms = [a.arg for a in [*arguments.posonlyargs, *arguments.args]]
    noms = noms[1:] if noms[:1] in (["self"], ["cls"]) else noms
    return noms[0] if noms else ""
