"""Lecture d'un projet audité : fichiers, graphes, et signaux transverses (traces, purge, évals, CI…)."""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from lgpact import extraction
from lgpact import heuristiques as h
from lgpact.config import Configuration
from lgpact.extraction import (
    FONCTIONS,
    Index,
    Portee,
    analyser_fonction,
    checkpointers_affectes,
    est_test,
    extraire_graphes,
    indexer,
    nom_module,
    texte,
)
from lgpact.langue import t
from lgpact.modele import Endroit, Fonction, Illisible, Outil, Projet
from lgpact.outils import definitions
from lgpact.provenance import ETAT_ENTIER, parametre_etat, provenance_etat

TEXTES = {".py", ".toml", ".yaml", ".yml", ".json", ".cfg", ".ini", ".sql", ".txt", ".sh"}
NOMS_TEXTES = {"Dockerfile", "Makefile", "Procfile", "Jenkinsfile", "justfile"}
TAILLE_MAX = 1_000_000
TAILLE_MAX_PYTHON = 10_000_000  # un module écrit à la main peut dépasser 1 Mo

PURGE = re.compile(
    r"delete_thread|adelete_thread|\bprune\b|\bpurge|purger|r[ée]tention|\bretention\b|\bttl\b|time_to_live|"
    r"expire_after|delete\s+from\s+checkpoint",
    re.IGNORECASE,
)
TRACES = re.compile(
    r"LANGSMITH_TRACING|LANGCHAIN_TRACING_V2|LANGSMITH_API_KEY|LANGCHAIN_API_KEY|LANGFUSE_(?:PUBLIC|SECRET)_KEY|"
    r"LANGFUSE_HOST|from\s+langfuse|import\s+langfuse|from\s+opentelemetry|import\s+opentelemetry|"
    r"OTEL_EXPORTER_OTLP|@traceable|from\s+langsmith\s+import\s+traceable|traceloop|openinference|"
    r"phoenix\.otel|mlflow\.langchain\.autolog|arize",
)
MASQUAGE = re.compile(
    r"HIDE_INPUTS|HIDE_OUTPUTS|hide_inputs|hide_outputs|create_anonymizer|anonymizer|\bmask\s*=|"
    r"CAPTURE_MESSAGE_CONTENT\s*=\s*[\"']?false|TRACELOOP_TRACE_CONTENT\s*=\s*[\"']?false|process_inputs|"
    r"process_outputs",
    re.IGNORECASE,
)
# Ce qui masque le champ d'erreur d'une trace, où part la valeur passée à interrupt() (LGA305) :
# l'anonymiseur du client LangSmith, ou un traceur qui remplace le rendu de l'erreur.
MASQUAGE_ERREURS = re.compile(r"\banonymizer\s*=|create_anonymizer|_get_stacktrace")
# Une purge observable : un appel qui supprime des fils, une requête qui vide les points de reprise.
APPELS_PURGE = {"delete_thread", "adelete_thread", "prune", "aprune", "delete_for_runs", "adelete_for_runs"}
REQUETE_PURGE = re.compile(r"delete\s+from\s+[\w.\"`]*(checkpoint|writes|thread)", re.IGNORECASE)
TTL = re.compile(r"\bttl\b|time_to_live|expire_after|default_ttl|sweep_interval", re.IGNORECASE)
TACHE = re.compile(r"(?:^|/)evals/(?!\.)[^/]+/tasks/(?!\.)[^/]+/Task\.md$")
# Un environnement d'évaluation : les tâches d'une suite et leur code commun, écrits avec des données
# synthétiques.
ENVIRONNEMENT_EVALUATION = re.compile(r"(?:^|/)evals/(?:[^/]+/)*(?:tasks|commun)/")
EFFET_DE_TACHE = re.compile(
    r"^[\s>*-]*\**\s*(?:Effets?\s+du\s+contrat|Contract\s+effects?)\s*\**\s*:\s*\**\s*(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
EVALS_CODE = re.compile(
    r"from\s+langsmith(?:\.evaluation)?\s+import\s+[^\n]*\b(?:a?evaluate|Client)\b|\baevaluate\(|\bevaluate\(|"
    r"import\s+(?:openevals|agentevals|deepeval|ragas)|from\s+(?:openevals|agentevals|deepeval|ragas)",
)
FICHIERS_CI = (
    ".github/workflows/",
    ".gitlab-ci.yml",
    "azure-pipelines.yml",
    "Jenkinsfile",
    ".circleci/",
    "bitbucket-pipelines.yml",
    ".woodpecker",
    ".drone.yml",
    "cloudbuild.yaml",
    "cloudbuild.yml",
)
FOURNISSEURS = re.compile(r"^(langchain_(?!core)\w+|langchain\.chat_models|langchain_community\.chat_models)")
CONTEXTE_PURGE = re.compile(r"checkpoint|thread|saver|\bfils?\b|langgraph", re.IGNORECASE)
DOSSIERS_EVALS = {"evals", "eval", "evaluation", "evaluations", "evaluators"}
DEPENDANCES = ("pyproject.toml", "uv.lock", "poetry.lock", "Pipfile.lock", "pdm.lock")
# Ce que lgpact ne modélise pas : l'API fonctionnelle et les agents préfabriqués (LGA003).
PAQUETS_AGENTS = re.compile(r"^(langgraph|langchain|deepagents)(\b|_)")
DECORATEURS_FONCTIONNELS = {"entrypoint", "task"}
IMPORT_AGENTS = re.compile(r"^\s*(?:from|import)\s+(?:langgraph|langchain|deepagents)(?:\b|_)", re.MULTILINE)
AGENTS_PREFABRIQUES = {"create_agent", "create_react_agent", "create_deep_agent"}


TABLE_LGPACT = re.compile(r"^\[\[?tool\.lgpact\b[^\n]*\n(?:(?!\[)[^\n]*\n?)*", re.MULTILINE)


def sans_config_lgpact(relatif: str, contenu: str) -> str:
    """Le texte d'un fichier sans la configuration de lgpact, à lignes constantes.

    Le contrat déclare une rétention (`retention_jours`) et une dérogation peut parler de purge : ce
    sont des intentions, pas la preuve qu'une purge existe dans le projet.
    """
    if relatif == "lgpact.toml":
        return ""
    if relatif.rsplit("/", 1)[-1] == "pyproject.toml":
        return TABLE_LGPACT.sub(lambda m: "\n" * m.group(0).count("\n"), contenu)
    return contenu


def exclu(relatif: str, motifs: list[str]) -> bool:
    return any(fnmatch.fnmatch(relatif, m) or fnmatch.fnmatch(relatif + "/", m) for m in motifs)


def lister(racine: Path, motifs: list[str]) -> list[str]:
    fichiers: list[str] = []
    for dossier, sous, noms in os.walk(racine):
        rel_dossier = os.path.relpath(dossier, racine)
        rel_dossier = "" if rel_dossier == "." else rel_dossier.replace(os.sep, "/")
        sous[:] = sorted(
            d for d in sous if d != ".git" and not exclu(f"{rel_dossier}/{d}/x".lstrip("/"), motifs)
        )
        for nom in sorted(noms):
            relatif = f"{rel_dossier}/{nom}".lstrip("/")
            if not exclu(relatif, motifs):
                fichiers.append(relatif)
    return fichiers


def lire(racine: Path, relatif: str) -> str | None:
    chemin = racine / relatif
    try:
        if chemin.stat().st_size > (TAILLE_MAX_PYTHON if relatif.endswith(".py") else TAILLE_MAX):
            return None
        return chemin.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def illisible(racine: Path, relatif: str, erreur: Exception | None = None) -> Illisible:
    """Décrit un fichier Python non lu : syntaxe refusée, trop gros ou inaccessible."""
    try:
        contenu = (racine / relatif).read_bytes()
    except OSError:
        contenu = b""
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    if erreur is not None:
        ligne = getattr(erreur, "lineno", None)
        detail = getattr(erreur, "msg", None) or str(erreur)
        raison = t(
            f"Python {version} ne peut pas l'analyser ({f'ligne {ligne} : ' if ligne else ''}{detail})",
            f"Python {version} cannot parse it ({f'line {ligne}: ' if ligne else ''}{detail})",
        )
    elif contenu:
        raison = t(
            f"il dépasse {TAILLE_MAX_PYTHON // 1_000_000} Mo",
            f"it is larger than {TAILLE_MAX_PYTHON // 1_000_000} MB",
        )
    else:
        raison = t("il est inaccessible", "it cannot be opened")
    return Illisible(
        relatif,
        raison,
        empreinte=hashlib.sha256(contenu).hexdigest()[:16],
        syntaxe=erreur is not None,
        critique=bool(IMPORT_AGENTS.search(contenu.decode("utf-8", "replace"))),
    )


def importes_par_un_graphe(modules: list) -> set[str]:
    """Les modules qu'importe directement un fichier où un graphe est construit."""
    noms: set[str] = set()
    for module in modules:
        if "StateGraph" not in module.source or est_test(module.chemin):
            continue
        noms |= set(module.modules_importes.values())
        for source, original in module.imports.values():
            noms |= {source, f"{source}.{original}" if source else original}
    return noms - {""}


def lire_projet(racine: Path, config: Configuration) -> Projet:
    racine = racine.resolve()
    projet = Projet(racine=str(racine))
    fichiers = lister(racine, config.exclusions)
    textes: dict[str, str] = {}
    for relatif in fichiers:
        nom = relatif.rsplit("/", 1)[-1]
        suffixe = os.path.splitext(nom)[1]
        if (
            suffixe in TEXTES
            or nom in NOMS_TEXTES
            or nom.startswith(".env")
            or relatif.startswith(FICHIERS_CI)
        ):
            contenu = lire(racine, relatif)
            if contenu is not None:
                textes[relatif] = contenu
            elif suffixe == ".py" and not est_test(relatif):
                projet.illisibles.append(illisible(racine, relatif))

    # ---------------------------------------------------------------- graphes
    modules = []
    for relatif, contenu in textes.items():
        if not relatif.endswith(".py"):
            continue
        projet.fichiers_python.append(relatif)
        try:
            modules.append(indexer(relatif, contenu))
        except (SyntaxError, ValueError) as erreur:
            if not est_test(relatif):
                projet.illisibles.append(illisible(racine, relatif, erreur))
    importes = importes_par_un_graphe(modules)
    for fichier in projet.illisibles:
        nom = nom_module(fichier.chemin)
        fichier.critique = fichier.critique or any(nom == i or nom.endswith(f".{i}") for i in importes)
    index = Index(modules, config.contrat)
    extraction.INDEX_COURANT = index
    for module in modules:
        if est_test(module.chemin):
            continue
        if "StateGraph" not in module.source:
            continue
        projet.graphes.extend(extraire_graphes(module, index))
    checkpointers_affectes(projet.graphes, index)
    suite = config.contrat.evaluation.suite.removeprefix("./").rstrip("/") if config.contrat else ""
    projet.environnements_evaluation = {
        m.chemin for m in modules if est_environnement_evaluation(m.chemin, suite)
    }

    # ---------------------------------------------------------------- outils
    for d in definitions(index):
        # Une classe `@tool` n'exécute rien : son « corps » est vide. Un corps hors du projet reste None.
        fonction = Fonction(d.nom, d.module.chemin, d.ligne) if d.schema else None
        if isinstance(d.definition, FONCTIONS):
            portee = Portee(d.module, "<module>", d.module.arbre.body)
            fonction = analyser_fonction(d.definition, d.module, portee, index, nom=d.nom)
        projet.outils.setdefault(d.nom, Outil(d.nom, d.module.chemin, d.ligne, d.variable, fonction))

    # ---------------------------------------------------------------- plateforme LangGraph
    # Les graphes déclarés dans langgraph.json reçoivent le checkpointer Postgres de la plateforme.
    if "langgraph.json" in textes:
        projet.plateforme = True
        try:
            donnees = json.loads(textes["langgraph.json"])
        except json.JSONDecodeError:
            donnees = {}
        checkpointer = donnees.get("checkpointer") or {}
        ttl = checkpointer.get("ttl") if isinstance(checkpointer, dict) else None
        projet.plateforme_ttl = bool(ttl)
        if projet.plateforme_ttl:
            projet.purge.append(t("langgraph.json : checkpointer.ttl", "langgraph.json: checkpointer.ttl"))
        minutes = ttl.get("default_ttl") if isinstance(ttl, dict) else None
        if isinstance(minutes, int | float) and not isinstance(minutes, bool) and minutes > 0:
            projet.retention_jours = minutes / 1440  # `default_ttl` est en minutes
            projet.retention_source = "langgraph.json"
        declares = set()
        for cible in (donnees.get("graphs") or {}).values():
            chemin = cible.get("path", "") if isinstance(cible, dict) else str(cible)
            declares.add(chemin.split(":")[0].removeprefix("./"))
        for g in projet.graphes:
            if g.compile and g.checkpointer.genre == "absent" and g.fichier in declares:
                g.checkpointer.genre = "plateforme"

    # ---------------------------------------------------------------- signaux textuels
    for relatif, contenu in textes.items():
        if relatif.endswith((".lock", ".md")) or relatif == "langgraph.json":
            continue
        if "recursion_limit" in contenu:
            projet.recursion_limit = True
        if (
            relatif.endswith(".py")
            or relatif.startswith(".env")
            or "/.env" in relatif
            or relatif.endswith((".toml", ".yaml", ".yml", ".json", ".sql", ".cfg", ".ini"))
            or relatif.rsplit("/", 1)[-1] in NOMS_TEXTES
        ):
            hors_config = sans_config_lgpact(relatif, contenu)
            for m in PURGE.finditer(hors_config) if CONTEXTE_PURGE.search(hors_config) else []:
                projet.purge.append(
                    f"{relatif}:{hors_config.count(chr(10), 0, m.start()) + 1} ({m.group(0)})"
                )
            # Hors configuration de lgpact aussi : un appel déclaré au contrat n'est pas une trace.
            for m in TRACES.finditer(hors_config):
                projet.traces.append(f"{relatif}:{contenu.count(chr(10), 0, m.start()) + 1} ({m.group(0)})")
            for m in MASQUAGE.finditer(hors_config):
                projet.masquage.append(f"{relatif}:{contenu.count(chr(10), 0, m.start()) + 1} ({m.group(0)})")
            for m in MASQUAGE_ERREURS.finditer(hors_config) if not est_test(relatif) else []:
                projet.masquage_erreurs.append(
                    f"{relatif}:{contenu.count(chr(10), 0, m.start()) + 1} ({m.group(0)})"
                )
        if relatif.startswith(FICHIERS_CI) or relatif in FICHIERS_CI:
            projet.fichiers_ci.append(relatif)
        if relatif.endswith(".py") and EVALS_CODE.search(contenu) and "lgpact" not in relatif:
            projet.evals.append(relatif)

    for relatif in fichiers:
        nom = relatif.rsplit("/", 1)[-1]
        if nom in DEPENDANCES or re.fullmatch(r"requirements[\w.-]*\.(txt|in)", nom):
            projet.fichiers_dependances.append(relatif)
        parties = relatif.split("/")
        bas = [p.lower() for p in parties]
        indice = next((i for i, p in enumerate(bas[:-1]) if p in DOSSIERS_EVALS), None)
        if indice is not None:
            projet.evals.append("/".join(parties[: indice + 1]))
        elif (
            re.search(r"(^|[_/])evals?([_.]|$)", bas[-1])
            and bas[-1].endswith((".py", ".yaml", ".yml", ".jsonl"))
        ) or bas[-1].startswith("promptfooconfig"):
            projet.evals.append(relatif)
    # Le jeu d'évaluation déclaré au contrat compte, quel que soit son nom.
    jeu = config.contrat.evaluation.jeu.removeprefix("./").rstrip("/") if config.contrat else ""
    if jeu and any(f == jeu or f.startswith(jeu + "/") for f in fichiers):
        projet.evals.append(jeu)
    projet.evals = sorted(set(projet.evals))

    # ---------------------------------------------------------------- tâches d'évaluation (LGA605)
    for relatif in fichiers:
        dans_la_suite = relatif.startswith(f"{suite}/tasks/") and relatif.count("/") == suite.count("/") + 3
        if not (dans_la_suite and relatif.endswith("/Task.md") if suite else TACHE.search(relatif)):
            continue
        projet.taches[relatif] = effets_nommes(lire(racine, relatif) or "")

    # ---------------------------------------------------------------- purges observables
    _purges_observees(modules, textes, projet)

    # ---------------------------------------------------------------- évals lancées en CI
    if projet.evals and projet.fichiers_ci:
        makefile = textes.get("Makefile", "")
        for ci in projet.fichiers_ci:
            contenu = textes.get(ci, "")
            if re.search(r"eval", contenu, re.IGNORECASE) or (jeu and jeu in contenu):
                projet.evals_en_ci.append(ci)
                continue
            for cible in re.findall(r"make\s+([\w-]+)", contenu):
                if _cible_make_lance_evals(makefile, cible):
                    projet.evals_en_ci.append(f"{ci} (make {cible})")
                    break

    # ---------------------------------------------------------------- journaux et modèles
    fonctions_de_noeud = {
        (n.fonction.fichier, n.fonction.ligne)
        for g in projet.graphes
        for n in g.noeuds.values()
        if n.fonction
    }
    for module in modules:
        if est_test(module.chemin):
            continue
        _signaux_code(module, projet, config, fonctions_de_noeud)
    return projet


def est_environnement_evaluation(relatif: str, suite: str = "") -> bool:
    """Fichier d'un environnement d'évaluation : sous la suite déclarée, ou sous `evals/**/tasks|commun/`."""
    return bool(suite and relatif.startswith(suite + "/")) or bool(ENVIRONNEMENT_EVALUATION.search(relatif))


def _provenances(module, fonctions_de_noeud: set[tuple[str, int]]) -> dict[int, dict[str, set[str]]]:
    """Pour chaque appel écrit dans une fonction de nœud, la provenance des variables de cette fonction."""
    contexte: dict[int, dict[str, set[str]]] = {}
    for definition in ast.walk(module.arbre):
        if (
            not isinstance(definition, FONCTIONS)
            or (module.chemin, definition.lineno) not in fonctions_de_noeud
        ):
            continue
        provenance = provenance_etat(definition, parametre_etat(definition))
        if provenance:
            for n in ast.walk(definition):
                if isinstance(n, ast.Call):
                    contexte[id(n)] = provenance
    return contexte


def effets_nommes(tache: str) -> list[str]:
    """Les effets qu'un Task.md déclare couvrir : `Effet du contrat : client.query` ou `Contract effect: client.query`."""
    nommes: list[str] = []
    for ligne in EFFET_DE_TACHE.findall(tache):
        for morceau in re.split(r"[,;]| et ", ligne):
            appel = morceau.strip().strip("`*. ").removesuffix("()")
            for prefixe in ("self.", "cls."):
                appel = appel.removeprefix(prefixe)
            if appel:
                nommes.append(appel)
    return list(dict.fromkeys(nommes))


def _purges_observees(modules: list, textes: dict[str, str], projet: Projet) -> None:
    """Les purges qu'on peut constater, pas seulement lire dans un nom (LGA302 avec `retention_jours`).

    Compte : le TTL de langgraph.json ; un TTL passé au checkpointer ou écrit dans un fichier de
    configuration ; un appel de purge (`delete_thread`, `DELETE FROM checkpoints`…) au niveau d'un
    module, ou dans une fonction que le projet appelle ou qu'un fichier de CI, un Makefile ou un
    script nomme. Une fonction de purge que rien n'appelle ne purge rien.
    """
    if projet.plateforme_ttl:
        projet.purges_observees.append(
            t("langgraph.json : checkpointer.ttl", "langgraph.json: checkpointer.ttl")
        )
    hors_tests = [m for m in modules if not est_test(m.chemin)]
    fonctions: dict[str, str] = {}  # nom de la fonction qui purge -> « fichier:ligne (appel) »

    def purge_dans(appel: ast.Call) -> str:
        nom = texte(appel.func)
        court = nom.split(".")[-1]
        if court in APPELS_PURGE or nom.endswith(("threads.delete", "threads.adelete")):
            return court if court in APPELS_PURGE else "threads.delete"
        arguments = [*appel.args, *(kw.value for kw in appel.keywords)]
        for n in (x for a in arguments for x in ast.walk(a)):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and REQUETE_PURGE.search(n.value):
                return "DELETE FROM"
        if re.search(r"saver|checkpoint", nom, re.IGNORECASE) and any(
            kw.arg and TTL.search(kw.arg) for kw in appel.keywords
        ):
            return "ttl"
        return ""

    def visiter(noeud: ast.AST, fonction: ast.AST | None, module) -> None:
        for enfant in ast.iter_child_nodes(noeud):
            if isinstance(enfant, ast.FunctionDef | ast.AsyncFunctionDef):
                visiter(enfant, enfant, module)
                continue
            if isinstance(enfant, ast.Call) and (quoi := purge_dans(enfant)):
                ou = f"{module.chemin}:{enfant.lineno} ({quoi})"
                if fonction is None or quoi == "ttl":
                    projet.purges_observees.append(ou)  # exécuté au chargement, ou TTL posé à la construction
                else:
                    fonctions.setdefault(fonction.name, ou)  # type: ignore[attr-defined]
            visiter(enfant, fonction, module)

    for module in hors_tests:
        visiter(module.arbre, None, module)

    for nom, ou in fonctions.items():
        appelant = _reference(hors_tests, nom)
        if not appelant:
            motif = re.compile(rf"\b{re.escape(nom)}\b")
            appelant = next(
                (
                    relatif
                    for relatif, contenu in textes.items()
                    if not relatif.endswith((".py", ".md", ".lock"))
                    and relatif != "lgpact.toml"
                    and motif.search(sans_config_lgpact(relatif, contenu))
                ),
                "",
            )
        if appelant:
            projet.purges_observees.append(
                t(
                    f"{ou}, dans `{nom}`, appelée depuis {appelant}",
                    f"{ou}, in `{nom}`, called from {appelant}",
                )
            )
        else:
            projet.purges_non_appelees.append(f"`{nom}`, {ou.split(' ')[0]}")

    for relatif, contenu in textes.items():
        if relatif.endswith((".py", ".md", ".lock")) or relatif in {"lgpact.toml", "langgraph.json"}:
            continue
        hors_config = sans_config_lgpact(relatif, contenu)
        m = REQUETE_PURGE.search(hors_config) or (
            TTL.search(hors_config) if CONTEXTE_PURGE.search(hors_config) else None
        )
        if m:
            projet.purges_observees.append(
                f"{relatif}:{hors_config.count(chr(10), 0, m.start()) + 1} ({m.group(0)})"
            )


def _reference(modules: list, nom: str) -> str:
    """Où le projet cite la fonction `nom` (appel, tâche planifiée…), hors de son propre corps."""
    for module in modules:
        if nom not in module.source:
            continue
        propres: set[int] = set()
        for f in ast.walk(module.arbre):
            if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) and f.name == nom:
                propres.update(id(n) for n in ast.walk(f))
        for n in ast.walk(module.arbre):
            cite = (isinstance(n, ast.Name) and n.id == nom) or (
                isinstance(n, ast.Attribute) and n.attr == nom
            )
            if cite and id(n) not in propres:
                return f"{module.chemin}:{n.lineno}"
    return ""


def _cible_make_lance_evals(makefile: str, cible: str, profondeur: int = 0) -> bool:
    if not makefile or profondeur > 3:
        return False
    m = re.search(rf"^{re.escape(cible)}\s*:([^\n]*)\n((?:\t[^\n]*\n?)*)", makefile, re.MULTILINE)
    if not m:
        return False
    prerequis, recette = m.group(1), m.group(2)
    if re.search(r"eval", recette, re.IGNORECASE):
        return True
    return any(_cible_make_lance_evals(makefile, p, profondeur + 1) for p in prerequis.split())


def _importe_de_agents(module, nom_pointe: str) -> bool:
    """Vrai si ce nom (`create_agent`, `func.entrypoint`) vient de langgraph, langchain ou deepagents."""
    racine = nom_pointe.split(".")[0]
    source = module.imports.get(racine, ("", ""))[0] or module.modules_importes.get(racine, "")
    return bool(PAQUETS_AGENTS.match(source))


def _non_modelises(module, projet: Projet) -> None:
    fonctionnels: list[tuple[int, str]] = []
    dans_add_node: set[int] = set()
    for noeud in ast.walk(module.arbre):
        if isinstance(noeud, ast.FunctionDef | ast.AsyncFunctionDef):
            for decorateur in noeud.decorator_list:
                cible = decorateur.func if isinstance(decorateur, ast.Call) else decorateur
                nom = texte(cible)
                if (module.chemin, noeud.lineno) in extraction.INDEX_COURANT.taches_lues:
                    continue  # `@task` appelée par un nœud : ses effets ont été lus avec lui
                if nom.split(".")[-1] in DECORATEURS_FONCTIONNELS and _importe_de_agents(module, nom):
                    fonctionnels.append((noeud.lineno, f"`@{nom.split('.')[-1]}` {noeud.name}"))
        elif isinstance(noeud, ast.Call):
            nom = texte(noeud.func)
            if nom.split(".")[-1] == "add_node":
                # Un agent préfabriqué posé comme nœud d'un StateGraph est déjà lu comme sous-graphe.
                dans_add_node.update(id(a) for a in [*noeud.args, *(kw.value for kw in noeud.keywords)])
    for noeud in ast.walk(module.arbre):
        if not isinstance(noeud, ast.Call) or id(noeud) in dans_add_node:
            continue
        nom = texte(noeud.func)
        if nom.split(".")[-1] in AGENTS_PREFABRIQUES and _importe_de_agents(module, nom):
            projet.non_modelises.append(
                (
                    Endroit(module.chemin, noeud.lineno),
                    t(
                        f"`{nom.split('.')[-1]}(...)` construit un agent préfabriqué : ses outils, ses "
                        "interruptions et son checkpointer ne sont pas lus.",
                        f"`{nom.split('.')[-1]}(...)` builds a prebuilt agent: its tools, interrupts and "
                        "checkpointer are not read.",
                    ),
                )
            )
    if fonctionnels:
        fonctionnels.sort()
        projet.non_modelises.append(
            (
                Endroit(module.chemin, fonctionnels[0][0]),
                t(
                    f"API fonctionnelle de LangGraph ({', '.join(nom for _, nom in fonctionnels)}) : les effets "
                    "de bord, les interruptions et le checkpointer de ces fonctions ne sont pas lus.",
                    f"LangGraph Functional API ({', '.join(nom for _, nom in fonctionnels)}): side effects, "
                    "interrupts and the checkpointer of these functions are not read.",
                ),
            )
        )


def _signaux_code(
    module, projet: Projet, config: Configuration, fonctions_de_noeud: set[tuple[str, int]] | None = None
) -> None:
    importes_langchain = {
        alias for alias, (source, _) in module.imports.items() if FOURNISSEURS.match(source)
    }
    sources = [source for source, _ in module.imports.values()] + list(module.modules_importes.values())
    if any(PAQUETS_AGENTS.match(source) for source in sources):
        projet.imports_agents.append(module.chemin)
        _non_modelises(module, projet)
    contrat = config.contrat
    cles_declarees = contrat.donnees.cles_personnelles if contrat else None
    provenances = _provenances(module, fonctions_de_noeud or set())
    synthetique = module.chemin in projet.environnements_evaluation
    outils_declares = {e.outil for e in contrat.outils} if contrat else set()
    for noeud in ast.walk(module.arbre):
        if isinstance(noeud, ast.Constant) and noeud.value in outils_declares:
            projet.outils_cites.setdefault(noeud.value, f"{module.chemin}:{noeud.lineno}")
        if not isinstance(noeud, ast.Call):
            continue
        t = texte(noeud.func)
        if contrat:
            declare = contrat.effet(t)
            if declare:
                projet.appels_declares.add(declare.appel)
                projet.appels_vus.setdefault(declare.appel, f"{module.chemin}:{noeud.lineno}")
        court = t.split(".")[-1]
        racine = t.split(".")[0]
        if re.fullmatch(r"(Azure)?Chat[A-Z]\w+", court) and (
            court in importes_langchain or FOURNISSEURS.match(module.modules_importes.get(racine, ""))
        ):
            projet.modeles_en_dur.append((Endroit(module.chemin, noeud.lineno), court))
        elif court == "init_chat_model":
            projet.modeles_configures.append(Endroit(module.chemin, noeud.lineno))
        # Un environnement d'évaluation journalise des données synthétiques : hors données personnelles.
        if h.est_appel_journal(t) and not synthetique:
            brut = _argument_brut(noeud, cles_declarees, provenances.get(id(noeud)))
            if brut:
                projet.journaux_bruts.append((Endroit(module.chemin, noeud.lineno, cle=brut[0]), brut[1]))


def _argument_brut(
    appel: ast.Call, cles_declarees: list[str] | None = None, provenance: dict[str, set[str]] | None = None
) -> tuple[str, str] | None:
    """Un résultat brut passé à un journal, s'il n'est pas enveloppé dans une empreinte : (nom, variable).

    Sans contrat, un résultat brut se reconnaît à son nom (`rows`, `resultats`…). Quand le contrat
    déclare les clés personnelles, ce sont elles, et elles seules, qui comptent. Dans la fonction d'un
    nœud, une variable locale qui dérive d'une telle clé d'état (`texte = formater(state["rows"])`)
    compte aussi : le nom rendu est la clé, `variable` la variable journalisée.
    """

    def brut(nom: str) -> bool:
        if cles_declarees is not None:
            return nom in cles_declarees
        return bool(set(h.mots(nom)) & h.RESULTATS_BRUTS)

    pile: list[ast.AST] = [*appel.args, *(kw.value for kw in appel.keywords)]
    while pile:
        n = pile.pop()
        if isinstance(n, ast.Call):
            nom = texte(n.func).split(".")[-1]
            if set(h.mots(nom)) & h.ENVELOPPES_SURES:
                continue
            if (
                nom == "get"
                and n.args
                and isinstance(n.args[0], ast.Constant)
                and isinstance(n.args[0].value, str)
                and brut(n.args[0].value)
            ):
                return n.args[0].value, ""
            if cles_declarees is None and set(h.mots(nom)) & {
                "fetchall",
                "fetchmany",
                "to_dict",
                "to_json",
                "to_csv",
            }:
                return nom, ""
        elif isinstance(n, ast.Name) and brut(n.id):
            return n.id, ""
        elif isinstance(n, ast.Name) and provenance and provenance.get(n.id):
            derivee = next((k for k in sorted(provenance[n.id]) if k != ETAT_ENTIER and brut(k)), None)
            if derivee:
                return derivee, n.id
        elif isinstance(n, ast.Attribute) and brut(n.attr):
            return n.attr, ""
        elif (
            isinstance(n, ast.Subscript)
            and isinstance(n.slice, ast.Constant)
            and isinstance(n.slice.value, str)
            and brut(n.slice.value)
        ):
            return n.slice.value, ""
        if isinstance(n, ast.Dict):
            pile.extend(v for v in n.values if v is not None)
            continue
        if isinstance(n, ast.Lambda):
            continue
        pile.extend(ast.iter_child_nodes(n))
    return None
