"""Les effets que le nom de l'appel ne dit pas, mais que l'origine du récepteur prouve.

`stripe.PaymentIntent.create(...)`, `c.post(...)` où `c` vient de `httpx.AsyncClient()`,
`s.commit()` où `s` vient d'une `Session` SQLAlchemy : `create`, `post` et `commit` sont des noms trop
courants pour compter seuls (`router.post` est un décorateur de FastAPI). Ils comptent quand on peut
remonter du récepteur jusqu'à un import connu : variable, `with … as`, annotation d'un paramètre, ou
variable d'un autre module du projet.
"""

from __future__ import annotations

import ast
import re

from lgpact import extraction as x
from lgpact import heuristiques as h
from lgpact import purete

PROFONDEUR = 6
CLIENTS_HTTP = re.compile(
    r"(httpx\.(Client|AsyncClient)|requests\.([Ss]ession|sessions\.Session)|aiohttp\.(client\.)?ClientSession)$"
)
REQUETE_HTTP = re.compile(r"(requests|httpx)(\.api)?$")
BASES_SQL = {"sqlalchemy", "sqlmodel", "sqlite3", "psycopg", "psycopg2", "pymysql", "mysql", "duckdb"}
# Les bibliothèques clientes d'un service extérieur : ce que font leurs écritures, et les méthodes qui
# écrivent. Un motif par service, relevé sur les méthodes réelles : `close()` ferme une connexion,
# `update()` de PyGithub relit l'objet, `chat_getPermalink` est une lecture.
AWS = re.compile(
    r"(batch_write_item|create|delete|invoke$|publish|put|send|start_execution|terminate|transact_write|update"
    r"|upload)(_|$)"
)
SERVICES = {
    "stripe": (
        "paiement",
        re.compile(
            r"(add|cancel|capture|confirm|create(?!_preview)|delete|finalize|modify|pay|refund|send|update|void)"
            r"(_|$)"
        ),
    ),
    "twilio": ("envoi", re.compile(r"(create|delete|update)(_|$)")),
    "slack_sdk": (
        "envoi",
        re.compile(r"chat_(delete|me|post|schedule(?!dMessages)|update)|files_(upload|completeUpload)"),
    ),
    "boto3": ("ecriture", AWS),
    "aioboto3": ("ecriture", AWS),
    "github": (
        "ecriture",
        re.compile(r"(add|cancel|create(?!_jwt|_from_raw)|delete|edit|upload)(_|$)|update_|(merge|publish)$"),
    ),
    "jira": ("ecriture", re.compile(r"(add|create|delete|transition|update)(_|$)")),
    "notion_client": ("ecriture", re.compile(r"(append|create|delete|update)$")),
}
# Construits dans le processus, rien ne part : les réponses TwiML et les jetons de Twilio.
CONSTRUCTIONS_LOCALES = re.compile(r"twilio\.(twiml|jwt)\b")
# Une valeur neuve à chaque exécution : la reprise en calcule une autre, la clé ne protège de rien.
VALEUR_NEUVE = {
    "uuid",
    "uuid1",
    "uuid4",
    "uuid7",
    "ulid",
    "time",
    "now",
    "utcnow",
    "random",
    "secrets",
    "token",
}
ARGUMENT_CLE = re.compile(r"idempotency[_-]key", re.IGNORECASE)

OUTIL_METHODES = {"invoke", "ainvoke", "run", "arun"}
# `refund_graph.invoke`, `email_agent.invoke` : un graphe ou un modèle, pas un outil.
PAS_UN_OUTIL = {"agent", "graph", "graphe", "chain", "chaine", "llm", "model", "modele", "app", "workflow"}


def origine(expr: ast.AST, portee: x.Portee, profondeur: int = 0) -> str:
    """Le nom pointé d'où vient une valeur : `c` → `httpx.AsyncClient` ; "" si on ne peut pas remonter."""
    if profondeur > PROFONDEUR:
        return ""
    if isinstance(expr, ast.Await):
        return origine(expr.value, portee, profondeur)
    if isinstance(expr, ast.Call):
        return origine(expr.func, portee, profondeur + 1)
    if isinstance(expr, ast.Attribute):
        base = origine(expr.value, portee, profondeur + 1)
        return f"{base}.{expr.attr}" if base else ""
    if not isinstance(expr, ast.Name):
        return ""
    p: x.Portee | None = portee
    while p is not None:
        valeurs = p.affectations().get(expr.id)
        if valeurs:
            return next(filter(None, (origine(v, p, profondeur + 1) for v in valeurs)), "")
        if expr.id in p.parametres:
            annotation = _annotation(p.definition, expr.id)
            return origine(annotation, p.parent or p, profondeur + 1) if annotation is not None else ""
        p = p.parent
    return _importe(expr.id, portee.module, profondeur)


def _annotation(definition: ast.AST | None, nom: str) -> ast.AST | None:
    arguments = getattr(definition, "args", None)
    if arguments is None:
        return None
    tous = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
    return next((a.annotation for a in tous if a.arg == nom), None)


def _importe(nom: str, module: x.Module, profondeur: int) -> str:
    index = x.INDEX_COURANT
    if nom in module.modules_importes:
        source = module.modules_importes[nom]
        source = nom if source.split(".")[0] == nom else source  # `import urllib.parse` lie `urllib`
        return "" if index and source.split(".")[0] in index.par_nom else source
    if nom not in module.imports:
        return ""
    source, original = module.imports[nom]
    if _connue(source) and not (index and source.split(".")[0] in index.par_nom):
        return f"{source}.{original}"
    # `from app.clients import facturation` : la variable est écrite dans un autre module du projet.
    suite = index.importe(module, nom) if index else None
    if suite and suite[0] is not module and suite[1]:
        portee = x.Portee(suite[0], "<module>", suite[0].arbre.body)
        return origine(ast.Name(id=suite[1], ctx=ast.Load()), portee, profondeur + 1)
    return ""


def _connue(source: str) -> bool:
    racine = source.split(".")[0]
    return racine in SERVICES or racine in BASES_SQL or racine in {"httpx", "requests", "aiohttp"}


def classer_par_origine(appel: ast.Call, portee: x.Portee) -> str | None:
    """La catégorie d'un appel dont le récepteur vient d'une bibliothèque connue, ou None."""
    f = appel.func
    if not isinstance(f, ast.Attribute):
        return None
    http = f.attr in h.HTTP_METHODES or f.attr == "request"
    if not http and f.attr != "commit" and not any(m.match(f.attr) for _, m in SERVICES.values()):
        return None  # la plupart des appels : inutile de remonter
    source = origine(f.value, portee)
    racine = source.split(".")[0]
    if http and (CLIENTS_HTTP.match(source) or (f.attr == "request" and REQUETE_HTTP.match(source))):
        return _verbe_http(f.attr, appel)
    if f.attr == "commit" and racine in BASES_SQL:
        return "ecriture"
    if racine in SERVICES and not CONSTRUCTIONS_LOCALES.match(source):
        categorie, ecrit = SERVICES[racine]
        return categorie if ecrit.match(f.attr) else None
    return None


def _verbe_http(methode: str, appel: ast.Call) -> str | None:
    if methode == "request":
        verbe = next((kw.value for kw in appel.keywords if kw.arg == "method"), None)
        verbe = verbe or (appel.args[0] if appel.args else None)
        if not isinstance(verbe, ast.Constant) or not isinstance(verbe.value, str):
            return None  # verbe inconnu : ce peut être une lecture
        methode = verbe.value.lower()
    if methode not in h.HTTP_METHODES:
        return None
    return "envoi" if methode == "post" else "ecriture"


# =========================================================================== clé d'idempotence


def cle_stable(appel: ast.Call, portee: x.Portee) -> bool:
    """Stripe reçoit une clé d'idempotence que la reprise recalcule à l'identique.

    Seul Stripe est concerné : son API rend la première réponse pour une clé déjà vue. Ailleurs, un
    argument qui porte ce nom ne prouve pas que le service en tient compte.
    """
    if origine(appel.func, portee).split(".")[0] != "stripe":
        return False
    for n in ast.walk(appel):
        if isinstance(n, ast.keyword) and n.arg and ARGUMENT_CLE.fullmatch(n.arg):
            valeurs = [n.value]
        elif isinstance(n, ast.Dict):
            valeurs = [
                v
                for k, v in zip(n.keys, n.values, strict=True)
                if isinstance(k, ast.Constant)
                and isinstance(k.value, str)
                and ARGUMENT_CLE.fullmatch(k.value)
            ]
        else:
            continue
        if valeurs:
            return all(not x.est_nul(v, portee) and not _neuve(v, portee) for v in valeurs)
    return False


def _neuve(expr: ast.AST, portee: x.Portee, profondeur: int = 0) -> bool:
    if profondeur > PROFONDEUR:
        return True  # sans preuve, la clé ne compte pas
    for n in ast.walk(expr):
        if isinstance(n, ast.Call):
            if set(h.mots(x.texte(n.func))) & VALEUR_NEUVE or set(x.texte(n.func).split(".")) & VALEUR_NEUVE:
                return True
            cible = x.fonction_appelee(n, portee)
            if cible is not None and any(
                _neuve(v, x.portee_de_fonction(*cible), profondeur + 1) for v in x.valeurs_rendues(cible[1])
            ):
                return True
        elif isinstance(n, ast.Name) and any(
            _neuve(v, portee, profondeur + 1) for v in x.valeurs_locales(n.id, portee) or []
        ):
            return True
    return False


# =========================================================================== outils nommés


def outil_nomme(appel: ast.Call, portee: x.Portee, index: x.Index):
    """`creer_ticket.invoke(args)` : l'outil du projet que cet appel exécute, ou None."""
    from lgpact import outils

    f = appel.func
    if not isinstance(f, ast.Attribute) or f.attr not in OUTIL_METHODES or not isinstance(f.value, ast.Name):
        return None
    if f.value.id in portee.parametres:
        return None
    return outils._par_variable(index, portee.module, f.value.id)


def outil_importe(appel: ast.Call, portee: x.Portee, index: x.Index) -> str | None:
    """`creer_ticket.invoke(args)` quand `creer_ticket` vient d'un paquet hors du projet : seul son nom
    peut dire l'effet."""
    f = appel.func
    if not isinstance(f, ast.Attribute) or f.attr not in OUTIL_METHODES or not isinstance(f.value, ast.Name):
        return None
    nom, module = f.value.id, portee.module
    if purete.est_locale(nom, portee) or nom not in module.imports or index.importe(module, nom) is not None:
        return None
    if set(h.mots(nom)) & PAS_UN_OUTIL:
        return None
    categorie = h.classer_appel(nom)
    return None if categorie == "journal" else categorie
