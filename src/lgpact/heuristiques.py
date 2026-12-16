"""Heuristiques de nommage : effets de bord, données personnelles, journaux bruts.

Tout est fondé sur les noms écrits dans le code, découpés en mots (`ecrire_audit` → ecrire, audit ;
`sendEmail` → send, email). Les listes sont en français, en anglais et en espagnol, et extensibles par la
configuration pour les clés sensibles.
"""

from __future__ import annotations

import re
import unicodedata

from lgpact.langue import t

# Les catégories restent des valeurs machine (JSON) ; ce libellé ne sert qu'aux messages.
LIBELLES_EN = {
    "journal": "log",
    "paiement": "payment",
    "envoi": "send",
    "memoire": "memory",
    "requete": "query",
    "outil": "tool",
    "ecriture": "write",
    "contrat": "contract",
}


def libelle_categorie(categorie: str) -> str:
    """La catégorie d'un effet telle qu'un message l'affiche : la valeur brute en français."""
    return t(categorie, LIBELLES_EN.get(categorie, categorie))


def sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn")


def mots(nom: str) -> list[str]:
    """Découpe un identifiant en mots minuscules sans accents."""
    nom = sans_accents(nom)
    morceaux = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", nom)
    return [m.lower() for m in morceaux]


# --------------------------------------------------------------------------- effets de bord

PAIEMENT = {
    "pay",
    "payer",
    "paiement",
    "payment",
    "payments",
    "charge",
    "refund",
    "rembourser",
    "remboursement",
    "transfer",
    "virement",
    "checkout",
    "debit",
    "debiter",
    "payout",
    "pagar",
    "cobrar",
    "reembolsar",
    "transferir",
}
# Des verbes seulement : « parse_email » ou « format_email_markdown » n'envoient rien.
ENVOI = {
    "send",
    "sendmail",
    "envoyer",
    "envoi",
    "notify",
    "notifier",
    "publish",
    "publier",
    "reply",
    "forward",
    "transmettre",
    "tweet",
    "broadcast",
    "diffuser",
    "relancer",
    "enviar",
    "reenviar",
    "notificar",
    "publicar",
    "difundir",
}
REQUETE_METHODES = {
    "execute",
    "executemany",
    "executescript",
    "executer",
    "query",
    "run_query",
    "aexecute",
    "aquery",
    "execute_query",
    "executer_requete",
    "run_sql",
    "read_sql",
    "read_sql_query",
    "read_sql_table",
    "read_gbq",
}
# `db.run(sql)` (SQLDatabase de LangChain), `session.run` (Neo4j) : le récepteur dit que c'est une requête.
REQUETE_RUN = {"run", "arun", "run_no_throw"}
RECEPTEURS_SQL = {
    "db",
    "database",
    "bdd",
    "sql",
    "sqldb",
    "dwh",
    "warehouse",
    "entrepot",
    "bigquery",
    "bq",
    "cursor",
    "curseur",
    "conn",
    "connection",
    "connexion",
    "conexion",
}
# `engine.connect().execute(sql)`, `conn.cursor().execute(sql)` : une connexion ouverte en ligne.
CONNEXIONS = {"cursor", "connect", "connection", "session", "begin", "curseur", "connexion"}
REQUETE_MOTS = {"executer", "execute", "requete", "query"}
ECRITURE = {
    "write",
    "writes",
    "ecrire",
    "save",
    "sauvegarder",
    "enregistrer",
    "insert",
    "inserer",
    "upsert",
    "delete",
    "supprimer",
    "remove",
    "unlink",
    "rmtree",
    "upload",
    "commit",
    "dump",
    "persist",
    "persister",
    "create",
    "creer",
    "drop",
    "escribir",
    "guardar",
    "insertar",
    "eliminar",
    "borrar",
    "crear",
}
ECRITURE_METHODES = {
    "write",
    "write_text",
    "write_bytes",
    "writelines",
    "to_csv",
    "to_parquet",
    "to_sql",
    "to_json",
    "to_excel",
    "insert_one",
    "insert_many",
    "insert_rows",
    "insert_rows_json",
    "upload_file",
    "upload_blob",
    "put_object",
    "commit",
    "save",
    "dump",
    "aput",
    "put",
    "adelete",
    "unlink",
    "rmtree",
    "remove",
    "delete_many",
    "delete_one",
    "update_one",
    "update_many",
}
HTTP_METHODES = {"post", "put", "patch", "delete", "apost", "aput", "apatch", "adelete"}
HTTP_RECEPTEURS = {
    "requests",
    "httpx",
    "session",
    "http",
    "client",
    "api",
    "aiohttp",
    "urllib",
    "sesion",
    "cliente",
}
JOURNAL = {"log", "logger", "logging", "audit", "journal", "journaliser", "trace", "tracer", "span", "metric"}
OUTIL_METHODES = {"invoke", "ainvoke", "run", "arun"}


def classer_appel(texte: str) -> str | None:
    """Classe un appel d'après son texte (`client.query`, `ecrire_audit`, `requests.post`).

    Renvoie la catégorie d'effet de bord ou None.
    """
    texte = texte.strip()
    if not texte or texte.startswith(("self.assert", "print")):
        return None
    if texte.endswith((").execute", ").aexecute")):
        return classer_execute(texte)
    morceaux = texte.split(".")
    methode = morceaux[-1]
    recepteur = ".".join(morceaux[:-1]).lower()
    mots_methode = mots(methode)
    mots_recepteur = set(mots(recepteur))
    tous = set(mots_methode) | mots_recepteur

    # `charge(m).result()` attend une tâche : l'effet est l'appel à `charge`, vu pour lui-même.
    if methode in {"dry_run", "get", "items", "keys", "values", "copy", "format", "join", "split", "result"}:
        return None
    journal = methode in {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"} or set(
        mots_methode
    ) & (JOURNAL | ECRITURE)
    if tous & JOURNAL and not (set(mots_methode) & PAIEMENT) and journal:
        return "journal"
    if methode in {"debug", "info", "warning", "warn", "error", "exception", "critical"} and recepteur:
        return "journal"
    if tous & PAIEMENT:
        return "paiement"
    if methode.lower() in HTTP_METHODES and mots_recepteur & HTTP_RECEPTEURS:
        return "envoi" if methode.lower() in {"post", "apost"} else "ecriture"
    if "post" in mots_methode and set(mots_methode) & {
        "message",
        "messages",
        "mail",
        "email",
        "tweet",
        "status",
    }:
        return "envoi"
    if set(mots_methode) & ENVOI or methode in {"send", "asend", "send_message", "sendmail"}:
        return "envoi"
    if methode in {"put", "aput", "delete", "adelete"} and mots_recepteur & {"store", "memory", "memoire"}:
        return "memoire"
    if methode in REQUETE_METHODES or (
        recepteur and set(mots_methode) & REQUETE_MOTS and "dry" not in mots_methode
    ):
        return "requete"
    dernier_recepteur = mots(morceaux[-2])[-1:] if len(morceaux) > 1 and mots(morceaux[-2]) else []
    recepteur_outil = set(dernier_recepteur) & {"tool", "outil"} or (
        len(morceaux) > 1 and morceaux[-2].endswith("]") and "tool" in morceaux[-2].lower()
    )
    if recepteur_outil and methode in OUTIL_METHODES:
        return "outil"
    if methode in REQUETE_RUN and len(morceaux) > 1 and set(mots(morceaux[-2])) & RECEPTEURS_SQL:
        return "requete"
    if recepteur in {"subprocess", "os"} and methode in {
        "run",
        "call",
        "check_call",
        "check_output",
        "Popen",
        "system",
    }:
        return "ecriture"
    if methode in ECRITURE_METHODES and recepteur:
        if methode in {"put", "aput", "remove", "delete", "commit", "dump", "save"} and not (
            mots_recepteur
            & {
                "store",
                "db",
                "session",
                "sesion",
                "conexion",
                "conn",
                "connection",
                "cursor",
                "bucket",
                "blob",
                "table",
                "client",
                "s3",
                "fs",
                "file",
                "fichier",
                "json",
                "pickle",
                "os",
                "shutil",
                "path",
                "repo",
                "repository",
                "model",
                "memoire",
                "memory",
            }
        ):
            return None
        return "ecriture"
    if (
        not recepteur
        and set(mots_methode) & ECRITURE
        and set(mots_methode)
        & {
            "fichier",
            "file",
            "db",
            "base",
            "table",
            "ligne",
            "row",
            "rows",
            "record",
            "disk",
            "disque",
            "s3",
            "bucket",
            "ticket",
            "commande",
            "order",
            "user",
            "utilisateur",
            "client",
            "dossier",
            "document",
            "csv",
            "json",
            "parquet",
            "bigquery",
            "bq",
            "sql",
            "event",
            "evenement",
            "fichero",
            "archivo",
            "fila",
            "registro",
            "pedido",
            "usuario",
            "documento",
            "evento",
        }
    ):
        return "ecriture"
    return None


LECTURES_API = {"list", "get", "search", "watch", "query", "lookup", "fetch", "read", "count"}
ECRITURES_API = {
    "modify",
    "update",
    "patch",
    "insert",
    "create",
    "delete",
    "trash",
    "untrash",
    "batch_modify",
    "batch_delete",
    "import",
    "move",
    "copy",
    "remove",
    "set",
    "clear",
    "append",
}


def classer_execute(texte: str) -> str | None:
    """`service.users().messages().send(...).execute` : c'est `send` qui décide."""
    precedent = re.sub(r"\([^()]*\)", "", texte.rsplit(".", 1)[0])  # retire les arguments simples
    precedent = precedent.rstrip(")").rsplit(".", 1)[-1].split("(")[0]
    jetons = set(mots(precedent))
    if jetons & CONNEXIONS:
        return "requete"
    if jetons & LECTURES_API:
        return None
    if jetons & (ENVOI | {"send"}):
        return "envoi"
    if jetons & ECRITURES_API:
        return "ecriture"
    return None


# Une clé d'idempotence se reconnaît à son nom ; elle ne compte que passée à l'appel de l'effet.
CLE_IDEMPOTENCE = re.compile(r"idempot|dedup|request_id|operation_id|cle_unique|unique_key", re.IGNORECASE)
# Un contrôle qui rend l'effet idempotent sans clé : écrit dans une requête ou un nom d'appel.
CONTROLE_IDEMPOTENCE = re.compile(
    r"upsert|on\s+conflict|\bmerge\b|if_not_exists|insert_or_ignore|insert\s+or\s+ignore", re.IGNORECASE
)
# Un test « déjà fait » : il ne compte que dans une condition.
DEJA_FAIT = re.compile(r"idempot|dedup|d[ée]j[àa]_|already_|request_id|operation_id", re.IGNORECASE)

# --------------------------------------------------------------------------- données personnelles

DONNEES_PERSONNELLES: list[tuple[str, ...]] = [
    ("salaire",),
    ("salaires",),
    ("salary",),
    ("salaries",),
    ("remuneration",),
    ("wage",),
    ("wages",),
    ("paie",),
    ("payroll",),
    ("nir",),
    ("ssn",),
    ("secu",),
    ("securite", "sociale"),
    ("social", "security"),
    ("iban",),
    ("bic",),
    ("rib",),
    ("email",),
    ("emails",),
    ("mail",),
    ("courriel",),
    ("telephone",),
    ("tel",),
    ("phone",),
    ("mobile",),
    ("adresse",),
    ("address",),
    ("date", "naissance"),
    ("naissance",),
    ("birth",),
    ("birthdate",),
    ("birthday",),
    ("dob",),
    ("sante",),
    ("health",),
    ("medical",),
    ("medicale",),
    ("maladie",),
    ("arret", "maladie"),
    ("sick",),
    ("handicap",),
    ("disability",),
    ("religion",),
    ("ethnie",),
    ("ethnicity",),
    ("syndical",),
    ("passeport",),
    ("passport",),
    ("carte", "identite"),
    ("id", "card"),
    ("geoloc",),
    ("geolocation",),
]


def est_donnee_personnelle(nom: str, supplementaires: list[str] | None = None) -> bool:
    jetons = mots(nom)
    motifs = list(DONNEES_PERSONNELLES)
    for extra in supplementaires or []:
        motifs.append(tuple(mots(extra)))
    for motif in motifs:
        n = len(motif)
        if n and any(tuple(jetons[i : i + n]) == motif for i in range(len(jetons) - n + 1)):
            return True
    return False


# --------------------------------------------------------------------------- journaux et traces

RESULTATS_BRUTS = {
    "rows",
    "row",
    "lignes",
    "results",
    "resultats",
    "resultat",
    "result",
    "records",
    "fetchall",
    "brut",
    "bruts",
    "raw",
    "dataframe",
    "df",
}
ENVELOPPES_SURES = {
    "hash",
    "sha",
    "sha256",
    "sha1",
    "md5",
    "blake2b",
    "empreinte",
    "digest",
    "len",
    "count",
    "mask",
    "masquer",
    "anonymize",
    "anonymiser",
    "redact",
    "hasher",
    "hachage",
    "pseudonymiser",
    "pseudonymize",
}
APPELS_JOURNAL = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}


def est_appel_journal(texte: str) -> bool:
    morceaux = texte.split(".")
    methode = morceaux[-1]
    recepteur = ".".join(morceaux[:-1])
    if (
        recepteur
        and methode in APPELS_JOURNAL
        and set(mots(recepteur)) & {"log", "logger", "logging", "journal"}
    ):
        return True
    if methode in {"set_attribute", "set_attributes", "add_event", "add_outputs", "add_metadata"}:
        return True
    return bool(not recepteur and set(mots(methode)) & {"audit", "journal", "journaliser", "log", "tracer"})
