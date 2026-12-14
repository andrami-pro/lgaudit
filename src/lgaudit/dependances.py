"""LGA501 : versions de langchain*/langgraph* touchées par un avis de sécurité connu (via pip-audit).

Si pip-audit est absent ou ne répond pas, le constat dit « non vérifié » : jamais un faux vert.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from pathlib import Path

from lgaudit.catalogue import BLOQUANT
from lgaudit.modele import Endroit, Projet
from lgaudit.regles import Constat, constat

SURVEILLES = re.compile(r"^(langchain|langgraph)([-_].*)?$", re.IGNORECASE)


def normaliser(nom: str) -> str:
    return re.sub(r"[-_.]+", "-", nom).lower()


def versions_epinglees(racine: Path, fichiers: list[str]) -> tuple[dict[str, str], str, bool]:
    """Renvoie ({paquet: version}, fichier source, mention non épinglée trouvée)."""
    trouves: dict[str, str] = {}
    source = ""
    non_epingle = False
    for relatif in sorted(fichiers, key=lambda f: (not f.endswith(".lock"), f)):
        chemin = racine / relatif
        try:
            contenu = chemin.read_text(encoding="utf-8")
        except OSError:
            continue
        nom = Path(relatif).name
        if nom.endswith(".lock") and nom != "Pipfile.lock":
            try:
                donnees = tomllib.loads(contenu)
            except tomllib.TOMLDecodeError:
                continue
            for paquet in donnees.get("package", []):
                if SURVEILLES.match(str(paquet.get("name", ""))) and paquet.get("version"):
                    trouves.setdefault(normaliser(paquet["name"]), str(paquet["version"]))
        elif nom == "Pipfile.lock":
            try:
                donnees = json.loads(contenu)
            except json.JSONDecodeError:
                continue
            for groupe in ("default", "develop"):
                for paquet, info in (donnees.get(groupe) or {}).items():
                    version = str(info.get("version", "")).lstrip("=")
                    if SURVEILLES.match(paquet) and version:
                        trouves.setdefault(normaliser(paquet), version)
        elif nom == "pyproject.toml":
            for exigence in exigences_pyproject(contenu):
                m = re.match(r"\s*([\w.-]+)(\[[^\]]*\])?\s*(==\s*([\w.]+))?", exigence)
                if not m or not SURVEILLES.match(m.group(1)):
                    continue
                if m.group(4):
                    trouves.setdefault(normaliser(m.group(1)), m.group(4))
                else:
                    non_epingle = True
        else:
            for ligne in contenu.splitlines():
                ligne = ligne.split("#")[0].strip()
                m = re.match(
                    r"((?:langchain|langgraph)[\w-]*)(\[[^\]]*\])?\s*==\s*([\w.]+)", ligne, re.IGNORECASE
                )
                if m:
                    trouves.setdefault(normaliser(m.group(1)), m.group(3))
                elif SURVEILLES.match(re.split(r"[<>=!~\[ ;]", ligne)[0] or "-"):
                    non_epingle = True
        if trouves and not source:
            source = relatif
    return trouves, source, non_epingle


def exigences_pyproject(contenu: str) -> list[str]:
    """Les exigences déclarées dans pyproject.toml (PEP 621, groupes, Poetry)."""
    try:
        donnees = tomllib.loads(contenu)
    except tomllib.TOMLDecodeError:
        return []
    projet = donnees.get("project", {})
    exigences = list(projet.get("dependencies", []))
    for groupe in (projet.get("optional-dependencies") or {}).values():
        exigences += groupe
    for groupe in (donnees.get("dependency-groups") or {}).values():
        exigences += [e for e in groupe if isinstance(e, str)]
    poetry = donnees.get("tool", {}).get("poetry", {})
    for nom_dep, version in (poetry.get("dependencies") or {}).items():
        version = version.get("version", "") if isinstance(version, dict) else str(version)
        exigences.append(f"{nom_dep}=={version}" if re.fullmatch(r"[\d.]+", version) else nom_dep)
    return [str(e) for e in exigences]


def commande_pip_audit() -> list[str] | None:
    if shutil.which("pip-audit"):
        return ["pip-audit"]
    try:
        import pip_audit  # noqa: F401
    except ImportError:
        return None
    return [sys.executable, "-m", "pip_audit"]


def gravite_osv(identifiant: str, delai: float = 8.0) -> str:
    try:
        with urllib.request.urlopen(f"https://api.osv.dev/v1/vulns/{identifiant}", timeout=delai) as reponse:
            donnees = json.load(reponse)
    except Exception:
        return ""
    gravite = str((donnees.get("database_specific") or {}).get("severity", "")).upper()
    if not gravite:
        for affecte in donnees.get("affected", []):
            gravite = str((affecte.get("database_specific") or {}).get("severity", "")).upper() or gravite
    return gravite


def verifier(projet: Projet, sans_reseau: bool = False) -> list[Constat]:
    racine = Path(projet.racine)
    versions, source, non_epingle = versions_epinglees(racine, projet.fichiers_dependances)
    if not versions:
        if non_epingle:
            return [
                constat(
                    "LGA501",
                    "Non vérifié : les versions de langchain*/langgraph* ne sont pas épinglées "
                    "(aucun lockfile lisible).",
                    Endroit(projet.fichiers_dependances[0]),
                    verifie=False,
                )
            ]
        return []
    endroit = Endroit(source)
    if sans_reseau:
        return [
            constat(
                "LGA501",
                f"Non vérifié : audit des dépendances désactivé (--sans-reseau), "
                f"{len(versions)} paquet(s) langchain*/langgraph* non contrôlé(s).",
                endroit,
                verifie=False,
            )
        ]
    commande = commande_pip_audit()
    if commande is None:
        return [
            constat(
                "LGA501",
                "Non vérifié : pip-audit n'est pas installé (`pip install lgaudit[deps]`).",
                endroit,
                verifie=False,
            )
        ]
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write("".join(f"{nom}=={version}\n" for nom, version in sorted(versions.items())))
        exigences = f.name
    try:
        resultat = subprocess.run(
            [
                *commande,
                "-r",
                exigences,
                "--no-deps",
                "--disable-pip",
                "--format",
                "json",
                "--progress-spinner",
                "off",
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
    except (subprocess.TimeoutExpired, OSError) as erreur:
        return [
            constat(
                "LGA501",
                f"Non vérifié : pip-audit n'a pas abouti ({erreur.__class__.__name__}).",
                endroit,
                verifie=False,
            )
        ]
    finally:
        os.unlink(exigences)
    try:
        rapport = json.loads(resultat.stdout)
    except json.JSONDecodeError:
        message = (resultat.stderr or "sortie illisible").strip().splitlines()[-1:] or ["?"]
        return [
            constat(
                "LGA501", f"Non vérifié : pip-audit a échoué ({message[0][:160]}).", endroit, verifie=False
            )
        ]
    constats: list[Constat] = []
    dependances = rapport.get("dependencies", rapport if isinstance(rapport, list) else [])
    for dep in dependances:
        for vuln in dep.get("vulns", []):
            ids = [vuln.get("id", ""), *list(vuln.get("aliases", []))]
            gravite = ""
            for ident in ids:
                if ident.startswith("GHSA") or ident.startswith("PYSEC"):
                    gravite = gravite_osv(ident)
                    if gravite:
                        break
            correctifs = ", ".join(vuln.get("fix_versions", [])) or "aucune version corrigée connue"
            c = constat(
                "LGA501",
                f"{dep['name']} {dep['version']} est touché par {vuln.get('id')} "
                f"({gravite.lower() or 'gravité inconnue'}) ; corrigé dans : {correctifs}.",
                endroit,
                paquet=dep["name"],
                version=dep["version"],
                avis=ids,
                gravite_avis=gravite,
                verifie=True,
            )
            if gravite == "CRITICAL":
                c.gravite = BLOQUANT
            constats.append(c)
    return constats
