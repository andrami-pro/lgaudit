"""Ce qui n'est pas un effet de bord malgré son nom : calculs purs et tâches LangGraph.

Les heuristiques reconnaissent un effet à son nom (`build_payment_request` contient « payment »). Ce
module ne retire un appel de la liste que sur preuve : tout ce que la fonction exécute a été lu, et
rien n'y sort du processus. Au moindre appel inconnu, l'heuristique garde le dernier mot.
"""

from __future__ import annotations

import ast

from lgpact import extraction as x
from lgpact import heuristiques as h

PROFONDEUR_MAX = 3
NATIFS = set(
    [
        "abs",
        "all",
        "any",
        "ascii",
        "bin",
        "bool",
        "bytearray",
        "bytes",
        "chr",
        "complex",
        "dict",
        "divmod",
        "enumerate",
        "float",
        "format",
        "frozenset",
        "getattr",
        "hasattr",
        "hash",
        "hex",
        "int",
        "isinstance",
        "issubclass",
        "iter",
        "len",
        "list",
        "max",
        "min",
        "next",
        "oct",
        "ord",
        "pow",
        "range",
        "repr",
        "reversed",
        "round",
        "set",
        "slice",
        "sorted",
        "str",
        "sum",
        "tuple",
        "type",
        "zip",
        "ValueError",
        "TypeError",
        "KeyError",
        "RuntimeError",
    ]
)
# Bibliothèques sans effet hors du processus ; None : tout le module.
MODULES_PURS: dict[str, set[str] | None] = {
    "json": {"dumps", "loads"},
    "time": {"time", "monotonic", "perf_counter"},
    "os": {"getenv"},
    "langgraph.types": {"Send", "Command", "Overwrite"},
    "langgraph.constants": {"Send"},
    "langchain_core.documents": {"Document"},
    "pydantic": {"Field"},
    **dict.fromkeys(
        [
            "re",
            "math",
            "cmath",
            "decimal",
            "fractions",
            "statistics",
            "datetime",
            "zoneinfo",
            "calendar",
            "textwrap",
            "string",
            "unicodedata",
            "html",
            "base64",
            "binascii",
            "hashlib",
            "hmac",
            "uuid",
            "random",
            "secrets",
            "copy",
            "itertools",
            "collections",
            "enum",
            "dataclasses",
            "typing",
            "urllib.parse",
            "langchain_core.messages",
            "langchain.messages",
        ]
    ),
}
# Méthodes qui rendent une valeur sans rien modifier, quel que soit le récepteur.
METHODES_DE_VALEUR = set(
    [
        "format",
        "join",
        "split",
        "rsplit",
        "splitlines",
        "strip",
        "lstrip",
        "rstrip",
        "lower",
        "upper",
        "title",
        "capitalize",
        "casefold",
        "startswith",
        "endswith",
        "removeprefix",
        "removesuffix",
        "zfill",
        "ljust",
        "rjust",
        "center",
        "encode",
        "decode",
        "isdigit",
        "isalpha",
        "isalnum",
        "isoformat",
        "strftime",
        "total_seconds",
        "hexdigest",
        "digest",
        "items",
        "keys",
        "values",
        "union",
        "intersection",
        "difference",
        "group",
        "groups",
        "groupdict",
        "model_dump",
        "model_dump_json",
        "quantize",
    ]
)
# Méthodes qui modifient leur récepteur : sans effet dehors si c'est un conteneur créé sur place.
METHODES_DE_CONTENEUR = set(
    [
        "append",
        "appendleft",
        "extend",
        "insert",
        "add",
        "update",
        "get",
        "setdefault",
        "pop",
        "popleft",
        "popitem",
        "remove",
        "discard",
        "clear",
        "sort",
        "reverse",
        "index",
        "count",
        "copy",
    ]
)
CONTENEURS = {"dict", "list", "set", "defaultdict", "deque", "Counter", "OrderedDict"}
BASES_DE_DONNEES = {"BaseModel", "TypedDict", "NamedTuple"}
DECORATEURS_NEUTRES = {"staticmethod", "classmethod", "lru_cache", "cache"}
# `charger_carte`, `send_email` : un verbe d'action garde son sens même si le corps est une maquette.
VERBES_D_ACTION = (h.PAIEMENT | h.ENVOI | h.REQUETE_MOTS | h.ECRITURE) - {
    "payment",
    "payments",
    "paiement",
    "remboursement",
    "virement",
    "query",
    "requete",
    "envoi",
}


def est_tache(module: x.Module, definition: ast.AST) -> bool:
    """`@task` de LangGraph : son résultat est enregistré, la reprise du nœud ne la réexécute pas."""
    for decorateur in getattr(definition, "decorator_list", []):
        nom = x.texte(decorateur.func if isinstance(decorateur, ast.Call) else decorateur)
        racine, _, reste = nom.partition(".")
        source, original = module.imports.get(racine, (module.modules_importes.get(racine, ""), ""))
        if source.split(".")[0] == "langgraph" and (reste or original).split(".")[-1] == "task":
            return True
    return False


def appel_pur(appel: ast.Call, portee: x.Portee, profondeur: int = 0) -> bool:
    """Vrai s'il est prouvé que cet appel ne laisse aucune trace hors du processus."""
    index, module, f = x.INDEX_COURANT, portee.module, appel.func
    if index is None or (index.contrat and index.contrat.effet(x.texte(f))):
        return False
    cible = x.fonction_appelee(appel, portee)
    if cible is not None:
        verbe = h.mots(cible[1].name)[:1]
        return not (set(verbe) & VERBES_D_ACTION) and fonction_pure(*cible, profondeur)
    if isinstance(f, ast.Name):
        if est_locale(f.id, portee):
            return False
        classe = index.classe(module, f.id)
        if classe is not None:
            return classe_de_donnees(classe[1])
        if f.id in module.imports:
            source, original = module.imports[f.id]
            return importe_pur(f"{source}.{original}")
        return f.id in NATIFS and f.id not in module.modules_importes
    if not isinstance(f, ast.Attribute):
        return False
    racine, _, reste = x.texte(f).partition(".")
    if not est_locale(racine, portee):
        if racine in module.modules_importes:
            source = module.modules_importes[racine]
            source = racine if source.split(".")[0] == racine else source  # `import urllib.parse`
            return importe_pur(f"{source}.{reste}")
        if racine in module.imports and importe_pur(".".join([*module.imports[racine], reste])):
            return True
    if f.attr == "replace":
        return len(appel.args) >= 2  # `str.replace(a, b)` ; `Path.replace(cible)` déplace un fichier
    return f.attr in METHODES_DE_VALEUR or (
        f.attr in METHODES_DE_CONTENEUR and est_conteneur_local(f.value, portee)
    )


def est_locale(nom: str, portee: x.Portee) -> bool:
    """Le nom désigne une variable ou un paramètre de la fonction, pas un import ni un natif."""
    p: x.Portee | None = portee
    while p is not None:
        if nom in p.parametres or nom in p.affectations():
            return True
        p = p.parent
    return False


def importe_pur(nom_pointe: str) -> bool:
    for source, noms in MODULES_PURS.items():
        if nom_pointe.startswith(source + "."):
            return noms is None or nom_pointe[len(source) + 1 :] in noms
    return False


def est_conteneur_local(expr: ast.AST, portee: x.Portee) -> bool:
    """Un dict, une liste ou un ensemble que la fonction a construit elle-même."""
    if isinstance(expr, ast.Dict | ast.List | ast.Set | ast.DictComp | ast.ListComp | ast.SetComp):
        return True
    if isinstance(expr, ast.Call):
        return x.texte(expr.func).split(".")[-1] in CONTENEURS
    if isinstance(expr, ast.Name) and portee.definition is not None and expr.id not in portee.parametres:
        valeurs = portee.affectations().get(expr.id)
        return bool(valeurs) and all(
            not isinstance(v, ast.Name) and est_conteneur_local(v, portee) for v in valeurs
        )
    return False


def classe_de_donnees(classe: ast.ClassDef) -> bool:
    """Une classe du projet qui ne fait que porter des champs : la construire n'exécute rien d'autre."""
    if any(isinstance(i, x.FONCTIONS) for i in classe.body):
        return False
    bases = {x.texte(b).split(".")[-1] for b in classe.bases}
    decorateurs = {x.texte(d).split("(")[0].split(".")[-1] for d in classe.decorator_list}
    return decorateurs <= {"dataclass"} and (
        (bool(bases) and bases <= BASES_DE_DONNEES) or (not bases and decorateurs == {"dataclass"})
    )


def fonction_pure(
    module: x.Module, definition: ast.AST, parent: x.Portee | None, profondeur: int = 0
) -> bool:
    """Une fonction du projet dont tout le corps est lu, sans effet, et qui calcule une valeur."""
    if profondeur >= PROFONDEUR_MAX or not isinstance(definition, ast.FunctionDef):
        return False
    decorateurs = {x.texte(d).split("(")[0].split(".")[-1] for d in definition.decorator_list}
    if not decorateurs <= DECORATEURS_NEUTRES:
        return False
    # Une maquette (`pass`, `return "ok"`) ne prouve rien sur la fonction qui la remplacera.
    if all(isinstance(v, ast.Constant) for v in x.valeurs_rendues(definition)):
        return False
    portee = x.portee_de_fonction(module, definition, parent)
    for n in (n for instr in definition.body for n in ast.walk(instr)):
        if isinstance(
            n, ast.Global | ast.Nonlocal | ast.Await | ast.Yield | ast.YieldFrom | ast.With | ast.AsyncWith
        ):
            return False
        ecrit = isinstance(n, ast.Attribute | ast.Subscript) and not isinstance(n.ctx, ast.Load)
        if ecrit and not est_conteneur_local(n.value, portee):
            return False
        if isinstance(n, ast.Call) and not appel_pur(n, portee, profondeur + 1):
            return False
    return True
