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

from lgpact.catalogue import BLOQUANT
from lgpact.langue import t
from lgpact.modele import Endroit, Projet
from lgpact.regles import Constat, constat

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


def _cle_version(version: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.+-]", version))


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
                    t(
                        "Non vérifié : les versions de langchain*/langgraph* ne sont pas épinglées "
                        "(aucun lockfile lisible).",
                        "Not checked: langchain*/langgraph* versions are not pinned (no readable lockfile).",
                    ),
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
                t(
                    f"Non vérifié : audit des dépendances désactivé (--sans-reseau), "
                    f"{len(versions)} paquet(s) langchain*/langgraph* non contrôlé(s).",
                    f"Not checked: dependency audit turned off (--no-network), "
                    f"{len(versions)} langchain*/langgraph* package(s) not checked.",
                ),
                endroit,
                verifie=False,
            )
        ]
    commande = commande_pip_audit()
    if commande is None:
        return [
            constat(
                "LGA501",
                t(
                    "Non vérifié : pip-audit n'est pas installé (`pip install lgpact[deps]`).",
                    "Not checked: pip-audit is not installed (`pip install lgpact[deps]`).",
                ),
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
                t(
                    f"Non vérifié : pip-audit n'a pas abouti ({erreur.__class__.__name__}).",
                    f"Not checked: pip-audit did not finish ({erreur.__class__.__name__}).",
                ),
                endroit,
                verifie=False,
            )
        ]
    finally:
        os.unlink(exigences)
    try:
        rapport = json.loads(resultat.stdout)
    except json.JSONDecodeError:
        message = (resultat.stderr or t("sortie illisible", "unreadable output")).strip().splitlines()[
            -1:
        ] or ["?"]
        return [
            constat(
                "LGA501",
                t(
                    f"Non vérifié : pip-audit a échoué ({message[0][:160]}).",
                    f"Not checked: pip-audit failed ({message[0][:160]}).",
                ),
                endroit,
                verifie=False,
            )
        ]
    constats: list[Constat] = []
    dependances = rapport.get("dependencies", rapport if isinstance(rapport, list) else [])
    ordre = {"CRITICAL": 4, "HIGH": 3, "MODERATE": 2, "MEDIUM": 2, "LOW": 1, "": 0}
    for dep in dependances:
        vulns = dep.get("vulns", [])
        if not vulns:
            continue
        avis = []
        vus: set[str] = set()
        for vuln in vulns:
            if vuln.get("id", "") in vus:
                continue
            vus.add(vuln.get("id", ""))
            ids = [vuln.get("id", ""), *vuln.get("aliases", [])]
            gravite = ""
            for ident in ids:
                if ident.startswith(("GHSA", "PYSEC")):
                    gravite = gravite_osv(ident)
                    if gravite:
                        break
            avis.append(
                {
                    "id": vuln.get("id", ""),
                    "alias": ids[1:],
                    "gravite": gravite,
                    "corrige_dans": vuln.get("fix_versions", []),
                }
            )
        pire = max((a["gravite"] for a in avis), key=lambda g: ordre.get(g, 0))
        correctifs = sorted({v for a in avis for v in a["corrige_dans"]}, key=_cle_version)
        cible = (
            correctifs[-1] if correctifs else t("aucune version corrigée connue", "no known fixed version")
        )
        liste = ", ".join(f"{a['id']} ({a['gravite'].lower() or '?'})" for a in avis[:6])
        suite = t(f" et {len(avis) - 6} autre(s)", f" and {len(avis) - 6} more") if len(avis) > 6 else ""
        c = constat(
            "LGA501",
            t(
                f"{dep['name']} {dep['version']} : {len(avis)} avis de sécurité ({liste}{suite}) ; "
                f"version qui les corrige tous : {cible}.",
                f"{dep['name']} {dep['version']}: {len(avis)} security advisory(ies) ({liste}{suite}); "
                f"version that fixes them all: {cible}.",
            ),
            endroit,
            paquet=dep["name"],
            version=dep["version"],
            avis=avis,
            gravite_max=pire,
            verifie=True,
        )
        if pire == "CRITICAL":
            c.gravite = BLOQUANT
        constats.append(c)
    return constats
