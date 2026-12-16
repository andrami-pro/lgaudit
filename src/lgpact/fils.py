"""Les fils réellement en cours : ce que le checkpointer contient, confronté aux deux versions du code.

`lgpact diff --threads` ouvre la base en lecture seule et n'y lit que la mécanique de LangGraph : les
canaux, leurs versions et les nœuds qui attendent. Ni le contenu des conversations ni les identifiants
de fil ne sortent d'ici : seuls des comptes par nœud sont gardés (ADR 0005).

Rien n'est reconstruit : le désérialiseur de LangGraph importe des classes et appelle des
constructeurs ; celui-ci garde les objets étendus sous forme d'octets.
"""

from __future__ import annotations

import json
import os
import sqlite3
import struct
from dataclasses import dataclass, field
from pathlib import Path

from lgpact.catalogue import AVERTISSEMENT
from lgpact.langue import t
from lgpact.modele import Endroit, Graphe, Projet
from lgpact.regles import Constat, constat

TACHES = "__pregel_tasks"
INTERRUPTION = "__interrupt__"
VERS = "branch:to:"
# Écritures qui ne disent pas qu'une tâche a fini : elle attend, elle a échoué, ou on lui a répondu.
EN_SUSPENS = {INTERRUPTION, "__error__", "__resume__", "__scheduled__", "__error_source_node__"}


class ErreurFils(RuntimeError):
    """La base des fils n'a pas pu être lue. Le message ne contient jamais l'adresse donnée."""


# =========================================================================== décodage


@dataclass(frozen=True)
class Etendu:
    """Un objet sérialisé par LangGraph (message, `Send`, ensemble…), laissé en octets."""

    donnees: bytes


def depaqueter(octets: bytes) -> object:
    """Décode du msgpack sans rien construire d'autre que des types simples."""
    valeur, fin = _lire(memoryview(octets), 0, 0)
    if fin != len(octets):
        raise ValueError("msgpack")
    return valeur


_FIXES = {
    0xCA: ">f", 0xCB: ">d", 0xCC: ">B", 0xCD: ">H", 0xCE: ">I", 0xCF: ">Q",
    0xD0: ">b", 0xD1: ">h", 0xD2: ">i", 0xD3: ">q",
}  # fmt: skip
_TAILLES = {1: ">B", 2: ">H", 4: ">I"}


def _lire(b: memoryview, i: int, profondeur: int) -> tuple[object, int]:
    if profondeur > 200:
        raise ValueError("msgpack")
    code = b[i]
    i += 1

    def entier(taille: int) -> int:
        return struct.unpack_from(_TAILLES[taille], b, i)[0]

    def tranche(debut: int, taille: int) -> bytes:
        if debut + taille > len(b):
            raise ValueError("msgpack")
        return bytes(b[debut : debut + taille])

    def liste(debut: int, nombre: int) -> tuple[list, int]:
        sortie = []
        for _ in range(nombre):
            valeur, debut = _lire(b, debut, profondeur + 1)
            sortie.append(valeur)
        return sortie, debut

    def table(debut: int, nombre: int) -> tuple[dict, int]:
        plat, fin = liste(debut, 2 * nombre)
        return {
            c if isinstance(c, str | int) else repr(c): v for c, v in zip(plat[::2], plat[1::2], strict=True)
        }, fin

    if code <= 0x7F:
        return code, i
    if code >= 0xE0:
        return code - 256, i
    if code <= 0x8F:
        return table(i, code & 0x0F)
    if code <= 0x9F:
        return liste(i, code & 0x0F)
    if code <= 0xBF:
        n = code & 0x1F
        return tranche(i, n).decode("utf-8", "replace"), i + n
    if code in (0xC0, 0xC2, 0xC3):
        return {0xC0: None, 0xC2: False, 0xC3: True}[code], i
    if code in _FIXES:
        return struct.unpack_from(_FIXES[code], b, i)[0], i + struct.calcsize(_FIXES[code])
    if code in (0xC4, 0xC5, 0xC6, 0xD9, 0xDA, 0xDB):  # octets, texte
        texte = code >= 0xD9
        taille = 1 << (code - (0xD9 if texte else 0xC4))
        n = entier(taille)
        donnees = tranche(i + taille, n)
        return (donnees.decode("utf-8", "replace") if texte else donnees), i + taille + n
    if code in (0xC7, 0xC8, 0xC9):  # objet étendu de taille variable
        taille = 1 << (code - 0xC7)
        n = entier(taille)
        return Etendu(tranche(i + taille + 1, n)), i + taille + 1 + n
    if 0xD4 <= code <= 0xD8:  # objet étendu de taille fixe
        n = 1 << (code - 0xD4)
        return Etendu(tranche(i + 1, n)), i + 1 + n
    if code in (0xDC, 0xDD):
        taille = 2 if code == 0xDC else 4
        return liste(i + taille, entier(taille))
    if code in (0xDE, 0xDF):
        taille = 2 if code == 0xDE else 4
        return table(i + taille, entier(taille))
    raise ValueError("msgpack")


def decoder(genre: str | None, donnees: bytes | str | None) -> object:
    """Une valeur du checkpointer. Lève ValueError pour un format inconnu (chiffré, pickle…)."""
    if genre in (None, "", "json") and donnees is not None:
        return json.loads(donnees)
    if genre == "msgpack" and isinstance(donnees, bytes):
        try:
            return depaqueter(donnees)
        except (IndexError, struct.error) as erreur:
            raise ValueError("msgpack") from erreur
    raise ValueError("format")


def _objet(valeur: object) -> tuple[str, list]:
    """(nom de la classe, arguments) d'un objet sérialisé par LangGraph, sans le construire."""
    if isinstance(valeur, Etendu):
        contenu = decoder("msgpack", valeur.donnees)
        if isinstance(contenu, list) and len(contenu) >= 3:
            arguments = contenu[2]
            return str(contenu[1]), arguments if isinstance(arguments, list) else [arguments]
    if isinstance(valeur, dict) and isinstance(valeur.get("id"), list) and valeur["id"]:  # ancien JSON
        arguments = valeur.get("args") or list((valeur.get("kwargs") or {}).values())
        return str(valeur["id"][-1]), list(arguments)
    return "", []


def noms_envoyes(valeur: object) -> list[str]:
    """Les nœuds visés par les `Send` en attente, dans l'ordre. Leurs arguments sont ignorés."""
    noms = []
    for envoi in valeur if isinstance(valeur, list) else []:
        classe, arguments = _objet(envoi)
        if classe != "Send" or not arguments or not isinstance(arguments[0], str):
            raise ValueError("Send")
        noms.append(arguments[0])
    return noms


def jonction_complete(canal: str, valeur: object) -> bool:
    """`join:a+b:c` ne lance `c` que quand `a` et `b` ont fini tous les deux."""
    attendus = set(canal.split(":")[1].split("+"))
    if isinstance(valeur, Etendu | dict):
        arguments = _objet(valeur)[1]
        valeur = arguments[0] if len(arguments) == 1 and isinstance(arguments[0], list) else arguments
    return isinstance(valeur, list) and attendus <= {v for v in valeur if isinstance(v, str)}


# =========================================================================== lecture des bases


@dataclass
class Point:
    """Le dernier point de reprise d'un fil (ou d'un de ses sous-graphes)."""

    fil: str
    espace: str
    ident: str
    versions: dict
    vues: dict
    canaux: dict  # canaux présents ; la valeur n'est gardée que pour les jonctions et les `Send`
    parents: dict
    ecritures: list[tuple[str, str, str]] = field(default_factory=list)  # (tâche, chemin, canal)


@dataclass(frozen=True)
class Attente:
    """Un nœud qu'un fil doit encore exécuter. `humain` : il attend la réponse d'une personne."""

    fil: str
    noeud: str
    humain: bool
    vus: frozenset[str]  # les nœuds que le fil a déjà exécutés dans ce graphe


@dataclass
class Releve:
    """Ce que la base contient, réduit à ce que la comparaison utilise."""

    fils: int = 0
    attentes: list[Attente] = field(default_factory=list)
    illisibles: int = 0


def _utile(canal: str) -> bool:
    return canal == TACHES or canal.startswith("join:")


def lire_fils(source: str) -> Releve:
    """`source` : un fichier SQLite, une adresse postgresql://, ou `env:NOM` qui contient l'un des deux."""
    if source.startswith("env:"):
        nom = source[4:]
        source = os.environ.get(nom, "")
        if not source:
            raise ErreurFils(
                t(
                    f"la variable d'environnement {nom} est vide ou absente",
                    f"environment variable {nom} is empty or not set",
                )
            )
    if source.startswith(("postgres://", "postgresql://")):
        return relever(*_postgres(source))
    if "://" in source:
        raise ErreurFils(
            t(
                "base non prise en charge : un fichier SQLite ou une adresse postgresql:// sont attendus",
                "unsupported database: expected a SQLite file or a postgresql:// address",
            )
        )
    return relever(*_sqlite(source))


def _tables_absentes() -> ErreurFils:
    return ErreurFils(
        t(
            "cette base n'a pas les tables d'un checkpointer LangGraph (`checkpoints` et ses écritures)",
            "this database does not have the tables of a LangGraph checkpointer (`checkpoints` and its writes)",
        )
    )


def _sqlite(source: str) -> tuple[list[Point], set[str], set[str]]:
    chemin = Path(source)
    if not chemin.is_file():
        # Le nom n'est pas répété : une adresse Postgres mal écrite arrive ici, mot de passe compris.
        raise ErreurFils(
            t(
                "le fichier SQLite donné à --threads est introuvable",
                "the SQLite file given to --threads was not found",
            )
        )
    points, fils, illisibles = [], set(), set()
    adresse = f"{chemin.resolve().as_uri()}?mode=ro"
    if not os.access(chemin.resolve().parent, os.W_OK) and not Path(f"{chemin.resolve()}-wal").exists():
        # En mode WAL, SQLite crée des fichiers voisins même pour lire. Dans un dossier protégé et sans
        # écriture en attente, le fichier seul suffit.
        adresse += "&immutable=1"
    try:
        connexion = sqlite3.connect(adresse, uri=True)
        try:
            connexion.execute("BEGIN")  # une seule photo de la base, même si l'agent y écrit
            colonnes = {c[1] for c in connexion.execute("PRAGMA table_info(writes)")}
            presentes = {c[1] for c in connexion.execute("PRAGMA table_info(checkpoints)")}
            if not colonnes or not {"thread_id", "checkpoint_ns", "checkpoint_id"} <= presentes:
                raise _tables_absentes()
            chemin_tache = "task_path" if "task_path" in colonnes else "''"
            derniers = connexion.execute(
                "SELECT c.thread_id, c.checkpoint_ns, c.checkpoint_id, c.type, c.checkpoint, c.metadata "
                "FROM checkpoints c JOIN (SELECT thread_id, checkpoint_ns, max(checkpoint_id) AS dernier "
                "FROM checkpoints GROUP BY thread_id, checkpoint_ns) d ON c.thread_id = d.thread_id "
                "AND c.checkpoint_ns = d.checkpoint_ns AND c.checkpoint_id = d.dernier"
            )
            for fil, espace, ident, genre, donnees, meta in derniers:
                fils.add(fil)
                try:
                    contenu = decoder(genre, donnees)
                    valeurs = contenu["channel_values"]
                    if contenu.get("pending_sends"):  # LangGraph 0.4 et avant rangeait les `Send` à part
                        valeurs = {**valeurs, TACHES: contenu["pending_sends"]}
                    points.append(
                        Point(
                            fil,
                            espace,
                            ident,
                            contenu["channel_versions"],
                            contenu["versions_seen"],
                            {c: v if _utile(c) else None for c, v in valeurs.items()},
                            _parents(meta),
                            connexion.execute(
                                f"SELECT task_id, {chemin_tache}, channel FROM writes "
                                "WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
                                (fil, espace, ident),
                            ).fetchall(),
                        )
                    )
                except (ValueError, KeyError, TypeError, AttributeError):
                    illisibles.add(fil)
        finally:
            connexion.close()
    except sqlite3.Error as erreur:
        raise ErreurFils(
            t(f"SQLite : lecture impossible ({erreur})", f"SQLite: could not read ({erreur})")
        ) from erreur
    return points, fils, illisibles


def _parents(meta: bytes | str | None) -> dict:
    """`parents` des métadonnées : le point de reprise du graphe appelant, pour un sous-graphe."""
    if meta is None:
        return {}
    try:
        contenu = json.loads(meta)
    except ValueError:
        contenu = decoder("msgpack", meta if isinstance(meta, bytes) else meta.encode())
    parents = contenu.get("parents") if isinstance(contenu, dict) else None
    return parents if isinstance(parents, dict) else {}


_DERNIERS = (
    "WITH d AS (SELECT DISTINCT ON (thread_id, checkpoint_ns) thread_id, checkpoint_ns, checkpoint_id, "
    "parent_checkpoint_id, checkpoint, metadata FROM checkpoints ORDER BY thread_id, checkpoint_ns, checkpoint_id DESC) "
)


def _postgres(adresse: str) -> tuple[list[Point], set[str], set[str]]:
    try:
        import psycopg
    except ImportError as erreur:
        raise ErreurFils(
            t(
                'lire une base Postgres demande psycopg : pip install "lgpact[postgres] @ '
                'git+https://github.com/andrami-pro/lgpact"',
                'reading a Postgres database needs psycopg: pip install "lgpact[postgres] @ '
                'git+https://github.com/andrami-pro/lgpact"',
            )
        ) from erreur
    points: dict[tuple[str, str], Point] = {}
    fils: set[str] = set()
    illisibles: set[str] = set()
    try:
        with psycopg.connect(adresse, connect_timeout=15) as connexion:
            connexion.read_only = True
            connexion.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ  # une seule photo
            for fil, espace, ident, versions, vues, canaux, parents in connexion.execute(
                _DERNIERS + "SELECT thread_id, checkpoint_ns, checkpoint_id, checkpoint->'channel_versions', "
                "checkpoint->'versions_seen', ARRAY(SELECT jsonb_object_keys("
                "COALESCE(checkpoint->'channel_values', '{}'::jsonb))), metadata->'parents' FROM d"
            ):
                fils.add(fil)
                if not isinstance(versions, dict) or not isinstance(vues, dict):
                    illisibles.add(fil)
                    continue
                points[(fil, espace)] = Point(
                    fil,
                    espace,
                    ident,
                    versions,
                    vues,
                    {c: None for c in canaux if not _utile(c)},
                    parents if isinstance(parents, dict) else {},
                )
            # Les versions anciennes rangent tous les canaux ici. Le contenu n'est demandé au serveur
            # que pour les jonctions et les `Send` ; des autres, seul le nom voyage.
            for fil, espace, canal, genre, donnees in connexion.execute(
                _DERNIERS + "SELECT b.thread_id, b.checkpoint_ns, b.channel, b.type, "
                "CASE WHEN b.channel = %s OR b.channel LIKE %s THEN b.blob END FROM d "
                "JOIN checkpoint_blobs b ON b.thread_id = d.thread_id AND b.checkpoint_ns = d.checkpoint_ns "
                "AND b.version = d.checkpoint->'channel_versions'->>b.channel "
                "WHERE b.type <> 'empty'",
                (TACHES, "join:%"),
            ):
                try:
                    if (fil, espace) in points:
                        valeur = decoder(genre, donnees) if _utile(canal) else None
                        points[(fil, espace)].canaux[canal] = valeur
                except ValueError:
                    illisibles.add(fil)
            # LangGraph 0.4 et avant : les `Send` en attente sont dans les écritures du point précédent.
            for fil, espace, genre, donnees in connexion.execute(
                _DERNIERS + "SELECT w.thread_id, w.checkpoint_ns, w.type, w.blob FROM d "
                "JOIN checkpoint_writes w ON w.thread_id = d.thread_id AND w.checkpoint_ns = d.checkpoint_ns "
                "AND w.checkpoint_id = d.parent_checkpoint_id WHERE w.channel = %s "
                "AND (d.checkpoint->>'v')::int < 4 "
                "ORDER BY COALESCE(to_jsonb(w)->>'task_path', ''), w.task_id, w.idx",
                (TACHES,),
            ):
                try:
                    if (fil, espace) in points:
                        envois = points[(fil, espace)].canaux.setdefault(TACHES, [])
                        envois.append(decoder(genre, donnees))
                except ValueError:
                    illisibles.add(fil)
            for fil, espace, *ecriture in connexion.execute(
                _DERNIERS + "SELECT w.thread_id, w.checkpoint_ns, w.task_id, "
                "COALESCE(to_jsonb(w)->>'task_path', ''), w.channel FROM d JOIN checkpoint_writes w "
                "ON w.thread_id = d.thread_id AND w.checkpoint_ns = d.checkpoint_ns "
                "AND w.checkpoint_id = d.checkpoint_id"
            ):
                if (fil, espace) in points:
                    points[(fil, espace)].ecritures.append(tuple(ecriture))
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn) as erreur:
        raise _tables_absentes() from erreur
    except psycopg.Error as erreur:
        # Le texte de psycopg nomme le serveur et l'utilisateur : il finirait dans un journal de CI.
        precision = f"{type(erreur).__name__}{f', {erreur.sqlstate}' if erreur.sqlstate else ''}"
        raise ErreurFils(
            t(
                f"Postgres : connexion ou lecture impossible ({precision})",
                f"Postgres: could not connect or read ({precision})",
            )
        ) from None
    return list(points.values()), fils, illisibles


# =========================================================================== nœuds en attente


def _plus_recent(version: object, vue: object) -> bool:
    if vue is None:
        return True
    if isinstance(version, str) != isinstance(vue, str):
        raise ValueError("version")
    return version > vue


def attentes_du_point(p: Point) -> dict[str, bool]:
    """Les nœuds que ce point doit encore exécuter : {nœud: attend une réponse humaine}.

    LangGraph lance un nœud quand un canal qui le déclenche est plus récent que la version que le
    nœud a vue. `branch:to:X` et `join:a+b:X` portent le nom du nœud ; les `Send` aussi. Lève
    ValueError quand le point vient d'une version de LangGraph dont les canaux ne nomment pas le nœud.

    Le checkpointer SQLite 2.x n'enregistre pas quelle tâche a écrit quoi : un nœud qui a fini
    pendant que son voisin attend compte alors comme en attente lui aussi.
    """
    tirees: dict[str, set[str]] = {}
    poussees: dict[int, set[str]] = {}
    for _tache, chemin, canal in p.ecritures:
        genre, _, reste = chemin.lstrip("~").partition(", ")
        if genre == "__pregel_pull" and reste:
            tirees.setdefault(reste.split(", ")[0], set()).add(canal)
        elif genre == "__pregel_push" and reste.split(", ")[0].isdigit():
            poussees.setdefault(int(reste.split(", ")[0]), set()).add(canal)

    sans_chemin = any(canal == INTERRUPTION and not chemin for _, chemin, canal in p.ecritures)
    prets: dict[str, bool] = {}
    for canal, valeur in p.canaux.items():
        if canal.startswith(VERS):
            noeud = canal[len(VERS) :]
        elif canal.startswith("join:") and canal.count(":") >= 2:
            noeud = canal.split(":", 2)[2]
            if not jonction_complete(canal, valeur):
                continue
        elif canal.startswith(("branch:", "start:")):  # LangGraph 0.2 et avant
            noeud = canal.rsplit(":", 1)[1]
        elif canal in p.vues:
            # LangGraph 0.2 : le canal porte le nom du nœud qui vient de finir, pas du suivant.
            raise ValueError("canal")
        else:
            continue
        if not _plus_recent(p.versions.get(canal), (p.vues.get(noeud) or {}).get(canal)):
            continue
        ecrits = tirees.get(noeud, set())
        if ecrits and not ecrits & EN_SUSPENS:
            continue  # la tâche a fini : seule une voisine retient le fil
        prets[noeud] = INTERRUPTION in ecrits
    for rang, noeud in enumerate(noms_envoyes(p.canaux.get(TACHES))):
        ecrits = poussees.get(rang, set())
        if ecrits and not ecrits & EN_SUSPENS:
            continue
        prets[noeud] = prets.get(noeud, False) or INTERRUPTION in ecrits
    for noeud, ecrits in tirees.items():  # le chemin de la tâche suffit quand le canal ne dit rien
        if INTERRUPTION in ecrits:
            prets[noeud] = True
    if sans_chemin:
        prets = dict.fromkeys(prets, True)
    if not prets and any(c == INTERRUPTION for _, _, c in p.ecritures):
        raise ValueError("interruption sans nœud")
    return {n: h for n, h in prets.items() if not n.startswith("__")}


def relever(points: list[Point], fils: set[str], illisibles: set[str]) -> Releve:
    dernier = {(p.fil, p.espace): p.ident for p in points}
    attentes: set[Attente] = set()
    for p in points:
        # Un sous-graphe laisse ses points derrière lui : il n'est en cours que si le graphe qui
        # l'appelle est encore au point de reprise d'où il est parti.
        if p.espace and any(dernier.get((p.fil, e)) != i for e, i in p.parents.items()):
            continue
        try:
            vus = frozenset(n for n in p.vues if not n.startswith("__"))
            attentes |= {Attente(p.fil, n, h, vus) for n, h in attentes_du_point(p).items()}
        except (ValueError, TypeError, AttributeError):
            illisibles.add(p.fil)
    return Releve(len(fils), sorted(attentes, key=lambda a: (a.noeud, a.fil)), len(illisibles))


# =========================================================================== confrontation au code

PRESENT, RETIRE, DEJA_PERDU, NON_LU, AGENT, INCONNU = (
    "present",
    "retire",
    "deja_perdu",
    "non_verifiable",
    "agent_prefabrique",
    "non_rattache",
)


@dataclass
class Ligne:
    """Les fils en attente sur un nœud, et ce que la nouvelle version en fait."""

    noeud: str
    graphe: str
    sort: str
    fils: int
    humains: int


@dataclass
class BilanFils:
    fils: int
    en_cours: int
    illisibles: int
    lignes: list[Ligne]


def noeud_d_agent(nom: str) -> bool:
    """Un nœud que `create_agent` fabrique lui-même : `diff` ne compare pas ces agents."""
    return nom in {"model", "tools", "agent"} or any(
        nom.endswith(f".{crochet}")
        for crochet in ("before_agent", "before_model", "after_model", "after_agent")
    )


def _candidats(a: Attente, graphes: list[Graphe]) -> list[Graphe]:
    """Les graphes qui ont ce nœud ; entre plusieurs, ceux qui ont le plus des nœuds déjà exécutés."""
    avec = [g for g in graphes if a.noeud in g.noeuds and not g.noeuds[a.noeud].nom_suppose]
    meilleur = max((len(a.vus & set(g.noeuds)) for g in avec), default=0)
    return [g for g in avec if len(a.vus & set(g.noeuds)) == meilleur]


def confronter(
    releve: Releve, base: Projet, tete: Projet, paires: list[tuple[Graphe, Graphe]]
) -> tuple[list[Constat], BilanFils]:
    suite = {ancien.ident: nouveau for ancien, nouveau in paires}
    critiques = {f.chemin for f in tete.illisibles if f.critique}
    groupes: dict[tuple[str, str, str], list[Attente]] = {}
    endroits: dict[tuple[str, str, str], tuple[Endroit, bool]] = {}

    for a in releve.attentes:
        graphe, endroit, certain = "", None, True
        candidats = _candidats(a, base.graphes)
        if candidats:
            sorts = []
            for g in candidats:
                nouveau = suite.get(g.ident)
                if nouveau is not None and a.noeud in nouveau.noeuds:
                    sorts.append((PRESENT, g, nouveau))
                elif (nouveau is not None and nouveau.inconnu) or (
                    nouveau is None and g.fichier in critiques
                ):
                    sorts.append((NON_LU, g, nouveau))
                else:
                    sorts.append((RETIRE, g, nouveau))
            choisi = next((s for s in sorts if s[0] == RETIRE), sorts[0])
            sort, g, nouveau = choisi
            certain = all(s[0] == RETIRE for s in sorts)
            graphe = (nouveau or g).nom
            noeud = g.noeuds[a.noeud]
            endroit = (
                Endroit(nouveau.fichier, nouveau.ligne, noeud=a.noeud, graphe=nouveau.nom)
                if nouveau is not None
                else Endroit(noeud.fichier, noeud.ligne, noeud=a.noeud, graphe=g.nom)
            )
        elif nouveaux := _candidats(a, tete.graphes):
            sort, graphe = PRESENT, nouveaux[0].nom
        elif noeud_d_agent(a.noeud):
            sort = AGENT
        else:
            # Ni l'ancienne version ni la nouvelle n'a ce nœud. Le fil est à ce projet si ce graphe
            # a la plupart des nœuds qu'il a exécutés ; sinon la base sert aussi à un autre agent.
            proches = [g for g in tete.graphes if a.vus and 2 * len(a.vus & set(g.noeuds)) > len(a.vus)]
            proches.sort(key=lambda g: -len(a.vus & set(g.noeuds)))
            if proches and not proches[0].inconnu:
                sort, graphe = DEJA_PERDU, proches[0].nom
                endroit = Endroit(proches[0].fichier, proches[0].ligne, noeud=a.noeud, graphe=graphe)
            else:
                sort = INCONNU
        cle = (a.noeud, graphe, sort)
        groupes.setdefault(cle, []).append(a)
        if endroit is not None:
            endroits[cle] = (endroit, certain and endroits.get(cle, (endroit, True))[1])

    constats: list[Constat] = []
    lignes: list[Ligne] = []
    for (nom, graphe, sort), attentes in sorted(groupes.items()):
        n = len({a.fil for a in attentes})
        humains = len({a.fil for a in attentes if a.humain})
        lignes.append(Ligne(nom, graphe, sort, n, humains))
        if sort in (RETIRE, DEJA_PERDU):
            constats.append(_constat_fils(nom, sort, n, humains, *endroits[(nom, graphe, sort)]))
    hors = [a for (_, _, sort), attentes in groupes.items() if sort == INCONNU for a in attentes]
    if hors or releve.illisibles:
        constats.append(_constat_non_verifie(hors, releve))
    en_cours = len({a.fil for a in releve.attentes})
    return constats, BilanFils(releve.fils, en_cours, releve.illisibles, lignes)


def _constat_fils(nom: str, sort: str, n: int, humains: int, endroit: Endroit, certain: bool) -> Constat:
    combien = t(
        f"{n} fil(s) en cours attendent le nœud « {nom} », dont {humains} une réponse humaine",
        f"{n} running thread(s) are waiting on node “{nom}”, {humains} of them for a human answer",
    )
    if sort == DEJA_PERDU:
        c = constat(
            "LGA106",
            t(
                f"{combien}, et ni la révision de base ni celle-ci n'a ce nœud : ils sont déjà bloqués, "
                "avant ce changement.",
                f"{combien}, and neither the base revision nor this one has it: they are already stuck, "
                "before this change.",
            ),
            endroit,
            fils=n,
            humains=humains,
            sort=sort,
        )
        c.gravite = AVERTISSEMENT
        c.correction = t(
            "Remettre un nœud de ce nom dans le graphe, sans arête entrante, puis reprendre ces fils. Si la "
            "réponse humaine a déjà été donnée, il faut la donner de nouveau.",
            "Put a node with this name back in the graph, with no incoming edge, then resume these threads. "
            "If the human already answered, the answer must be given again.",
        )
        return c
    c = constat(
        "LGA106",
        t(
            f"{combien}. Cette version ne l'a plus : à la reprise, ces fils se terminent sans l'exécuter.",
            f"{combien}. This version no longer has it: when resumed, these threads end without running it.",
        )
        + (
            ""
            if certain
            else t(
                " Un autre graphe du projet a un nœud de ce nom et le garde : une partie de ces fils peut "
                "être à lui.",
                " Another graph of the project has a node with this name and keeps it: some of these threads "
                "may belong to it.",
            )
        ),
        endroit,
        fils=n,
        humains=humains,
        sort=sort,
    )
    return c


def _constat_non_verifie(hors: list[Attente], releve: Releve) -> Constat:
    phrases = []
    if hors:
        n = len({a.fil for a in hors})
        noeuds = sorted({a.noeud for a in hors})
        suite = "…" if len(noeuds) > 5 else ""
        noms = ", ".join(f"« {x} »" for x in noeuds[:5]) + suite
        names = ", ".join(f"“{x}”" for x in noeuds[:5]) + suite
        phrases.append(
            t(
                f"{n} fil(s) en cours attendent un nœud qu'aucun graphe lu n'a ({noms}) : ils viennent d'un "
                "autre agent, ou d'un graphe que lgpact ne lit pas.",
                f"{n} running thread(s) are waiting on a node that no graph lgpact read has ({names}): they "
                "belong to another agent, or to a graph lgpact does not read.",
            )
        )
    if releve.illisibles:
        phrases.append(
            t(
                f"{releve.illisibles} fil(s) n'ont pas pu être lus (état chiffré, ou écrit par une version "
                "de LangGraph que lgpact ne connaît pas).",
                f"{releve.illisibles} thread(s) could not be read (encrypted state, or written by a LangGraph "
                "version lgpact does not know).",
            )
        )
    c = constat(
        "LGA003",
        t("Fils en cours non vérifiés. ", "Running threads not checked. ") + " ".join(phrases),
        Endroit(""),
        valeur="fils",
    )
    c.correction = t(
        "Vérifier ces fils à la main avant de déployer.", "Check these threads by hand before deploying."
    )
    return c


def sort_texte(sort: str) -> str:
    return {
        PRESENT: t("oui", "yes"),
        RETIRE: t("NON, retiré par ce changement", "NO, removed by this change"),
        DEJA_PERDU: t("NON, absent aussi de la base", "NO, missing in the base too"),
        NON_LU: t("non vérifiable (graphe illisible)", "cannot tell (graph not readable)"),
        AGENT: t("non comparé (agent préfabriqué)", "not compared (prebuilt agent)"),
        INCONNU: t("nœud inconnu du projet", "node unknown to the project"),
    }[sort]


def phrase_bilan(b: BilanFils) -> str:
    return t(
        f"{b.fils} fil(s) dans le checkpointer, {b.en_cours} en cours",
        f"{b.fils} thread(s) in the checkpointer, {b.en_cours} running",
    )


__all__ = ["BilanFils", "ErreurFils", "confronter", "lire_fils", "phrase_bilan"]
