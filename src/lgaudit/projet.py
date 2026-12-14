"""Lecture d'un projet audité : fichiers, graphes, et signaux transverses (traces, purge, évals, CI…)."""

from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
from pathlib import Path

from lgaudit import heuristiques as h
from lgaudit.config import Configuration
from lgaudit.extraction import Index, extraire_graphes, indexer, texte
from lgaudit.modele import Endroit, Projet

TEXTES = {".py", ".toml", ".yaml", ".yml", ".json", ".cfg", ".ini", ".sql", ".txt", ".sh"}
NOMS_TEXTES = {"Dockerfile", "Makefile", "Procfile", "Jenkinsfile", "justfile"}
TAILLE_MAX = 1_000_000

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


def exclu(relatif: str, motifs: list[str]) -> bool:
    return any(fnmatch.fnmatch(relatif, m) or fnmatch.fnmatch(relatif + "/", m) for m in motifs)


def est_test(relatif: str) -> bool:
    parties = relatif.split("/")
    nom = parties[-1]
    return (
        any(p in {"tests", "test", "testing"} for p in parties[:-1])
        or nom.startswith("test_")
        or nom.endswith("_test.py")
        or nom == "conftest.py"
    )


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
        if chemin.stat().st_size > TAILLE_MAX:
            return None
        return chemin.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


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

    # ---------------------------------------------------------------- graphes
    modules = []
    for relatif, contenu in textes.items():
        if not relatif.endswith(".py"):
            continue
        projet.fichiers_python.append(relatif)
        try:
            modules.append(indexer(relatif, contenu))
        except (SyntaxError, ValueError) as erreur:
            projet.erreurs_lecture.append(f"{relatif} : illisible ({erreur.__class__.__name__})")
    index = Index(modules)
    for module in modules:
        if est_test(module.chemin):
            continue
        if "StateGraph" not in module.source:
            continue
        projet.graphes.extend(extraire_graphes(module, index))

    # ---------------------------------------------------------------- plateforme LangGraph
    # Les graphes déclarés dans langgraph.json reçoivent le checkpointer Postgres de la plateforme.
    if "langgraph.json" in textes:
        projet.plateforme = True
        try:
            donnees = json.loads(textes["langgraph.json"])
        except json.JSONDecodeError:
            donnees = {}
        checkpointer = donnees.get("checkpointer") or {}
        projet.plateforme_ttl = isinstance(checkpointer, dict) and bool(checkpointer.get("ttl"))
        if projet.plateforme_ttl:
            projet.purge.append("langgraph.json : checkpointer.ttl")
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
            for m in PURGE.finditer(contenu) if CONTEXTE_PURGE.search(contenu) else []:
                projet.purge.append(f"{relatif}:{contenu.count(chr(10), 0, m.start()) + 1} ({m.group(0)})")
            for m in TRACES.finditer(contenu):
                projet.traces.append(f"{relatif}:{contenu.count(chr(10), 0, m.start()) + 1} ({m.group(0)})")
            for m in MASQUAGE.finditer(contenu):
                projet.masquage.append(f"{relatif}:{contenu.count(chr(10), 0, m.start()) + 1} ({m.group(0)})")
        if relatif.startswith(FICHIERS_CI) or relatif in FICHIERS_CI:
            projet.fichiers_ci.append(relatif)
        if relatif.endswith(".py") and EVALS_CODE.search(contenu) and "lgaudit" not in relatif:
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
    projet.evals = sorted(set(projet.evals))

    # ---------------------------------------------------------------- évals lancées en CI
    if projet.evals and projet.fichiers_ci:
        makefile = textes.get("Makefile", "")
        for ci in projet.fichiers_ci:
            contenu = textes.get(ci, "")
            if re.search(r"eval", contenu, re.IGNORECASE):
                projet.evals_en_ci.append(ci)
                continue
            for cible in re.findall(r"make\s+([\w-]+)", contenu):
                if _cible_make_lance_evals(makefile, cible):
                    projet.evals_en_ci.append(f"{ci} (make {cible})")
                    break

    # ---------------------------------------------------------------- journaux et modèles
    for module in modules:
        if est_test(module.chemin):
            continue
        _signaux_code(module, projet)
    return projet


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


def _signaux_code(module, projet: Projet) -> None:
    importes_langchain = {
        alias for alias, (source, _) in module.imports.items() if FOURNISSEURS.match(source)
    }
    for noeud in ast.walk(module.arbre):
        if not isinstance(noeud, ast.Call):
            continue
        t = texte(noeud.func)
        court = t.split(".")[-1]
        racine = t.split(".")[0]
        if re.fullmatch(r"(Azure)?Chat[A-Z]\w+", court) and (
            court in importes_langchain or FOURNISSEURS.match(module.modules_importes.get(racine, ""))
        ):
            projet.modeles_en_dur.append((Endroit(module.chemin, noeud.lineno), court))
        elif court == "init_chat_model":
            projet.modeles_configures.append(Endroit(module.chemin, noeud.lineno))
        if h.est_appel_journal(t):
            brut = _argument_brut(noeud)
            if brut:
                projet.journaux_bruts.append(Endroit(module.chemin, noeud.lineno, cle=brut))


def _argument_brut(appel: ast.Call) -> str | None:
    """Nom d'un résultat brut passé à un journal, s'il n'est pas enveloppé dans une empreinte."""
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
                and set(h.mots(n.args[0].value)) & h.RESULTATS_BRUTS
            ):
                return n.args[0].value
            if set(h.mots(nom)) & {"fetchall", "fetchmany", "to_dict", "to_json", "to_csv"}:
                return nom
        elif isinstance(n, ast.Name) and set(h.mots(n.id)) & h.RESULTATS_BRUTS:
            return n.id
        elif isinstance(n, ast.Attribute) and set(h.mots(n.attr)) & h.RESULTATS_BRUTS:
            return n.attr
        elif (
            isinstance(n, ast.Subscript)
            and isinstance(n.slice, ast.Constant)
            and isinstance(n.slice.value, str)
            and set(h.mots(n.slice.value)) & h.RESULTATS_BRUTS
        ):
            return n.slice.value
        if isinstance(n, ast.Dict):
            pile.extend(v for v in n.values if v is not None)
            continue
        if isinstance(n, ast.Lambda):
            continue
        pile.extend(ast.iter_child_nodes(n))
    return None
