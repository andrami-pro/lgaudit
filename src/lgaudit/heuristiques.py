"""Heuristiques de nommage : effets de bord, données personnelles, journaux bruts.

Tout est fondé sur les noms écrits dans le code, découpés en mots (`ecrire_audit` → ecrire, audit ;
`sendEmail` → send, email). Les listes sont en français et en anglais, et extensibles par la
configuration pour les clés sensibles.
"""

from __future__ import annotations

import re
import unicodedata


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
}
ENVOI = {
    "send",
    "sendmail",
    "envoyer",
    "envoi",
    "notify",
    "notifier",
    "notification",
    "publish",
    "publier",
    "email",
    "mail",
    "sms",
    "slack",
    "webhook",
    "tweet",
    "post_message",
    "reply",
    "repondre_mail",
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
}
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
HTTP_RECEPTEURS = {"requests", "httpx", "session", "http", "client", "api", "aiohttp", "urllib"}
JOURNAL = {"log", "logger", "logging", "audit", "journal", "journaliser", "trace", "tracer", "span", "metric"}
OUTIL_METHODES = {"invoke", "ainvoke", "run", "arun"}


def classer_appel(texte: str) -> str | None:
    """Classe un appel d'après son texte (`client.query`, `ecrire_audit`, `requests.post`).

    Renvoie la catégorie d'effet de bord ou None.
    """
    texte = texte.strip()
    if not texte or texte.startswith(("self.assert", "print")):
        return None
    morceaux = texte.split(".")
    methode = morceaux[-1]
    recepteur = ".".join(morceaux[:-1]).lower()
    mots_methode = mots(methode)
    mots_recepteur = set(mots(recepteur))
    tous = set(mots_methode) | mots_recepteur

    if methode in {"dry_run", "get", "items", "keys", "values", "copy", "format", "join", "split"}:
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
        return "envoi"
    if set(mots_methode) & ENVOI or methode in {"send", "asend", "send_message", "sendmail"}:
        return "envoi"
    if methode in REQUETE_METHODES or (
        recepteur and set(mots_methode) & REQUETE_MOTS and "dry" not in mots_methode
    ):
        return "requete"
    if mots_recepteur & {"tool", "tools", "outil", "outils"} and methode in OUTIL_METHODES:
        return "outil"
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
        }
    ):
        return "ecriture"
    return None


IDEMPOTENCE = re.compile(
    r"idempot|dedup|d[ée]j[àa]_|already_|request_id|operation_id|cle_unique|unique_key|"
    r"upsert|on\s+conflict|\bmerge\b|if_not_exists|insert_or_ignore|insert\s+or\s+ignore",
    re.IGNORECASE,
)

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
