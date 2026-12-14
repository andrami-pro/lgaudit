"""Configuration : `[tool.lgaudit]` dans pyproject.toml, ou lgaudit.toml, ou un fichier passé par --config."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

GRAVITES = {"bloquant", "avertissement", "desactivee"}
EXCLUSIONS_PAR_DEFAUT = [
    ".git/**",
    ".venv/**",
    "venv/**",
    "env/**",
    ".env/**",
    "node_modules/**",
    "build/**",
    "dist/**",
    "**/site-packages/**",
    "**/__pycache__/**",
    ".tox/**",
    ".nox/**",
    ".mypy_cache/**",
    ".ruff_cache/**",
    ".pytest_cache/**",
]


@dataclass
class Derogation:
    regle: str
    endroit: str
    justification: str = ""
    auteur: str = ""
    date: str = ""
    source: str = ""  # fichier de configuration
    utilisee: bool = False


@dataclass
class Configuration:
    exclure: list[str] = field(default_factory=list)
    gravites: dict[str, str] = field(default_factory=dict)
    cles_sensibles: list[str] = field(default_factory=list)
    derogations: list[Derogation] = field(default_factory=list)
    source: str = ""
    erreurs: list[str] = field(default_factory=list)

    @property
    def exclusions(self) -> list[str]:
        return EXCLUSIONS_PAR_DEFAUT + self.exclure


def lire_table(table: dict, source: str) -> Configuration:
    config = Configuration(source=source)
    config.exclure = [str(x) for x in table.get("exclure", table.get("exclude", []))]
    config.cles_sensibles = [str(x) for x in table.get("cles_sensibles", [])]
    for code, gravite in (table.get("gravites") or {}).items():
        if gravite not in GRAVITES:
            config.erreurs.append(
                f"{source} : gravité « {gravite} » inconnue pour {code} ({', '.join(sorted(GRAVITES))})"
            )
            continue
        config.gravites[str(code).upper()] = gravite
    for brute in table.get("derogations", []) or []:
        config.derogations.append(
            Derogation(
                regle=str(brute.get("regle", "")).upper(),
                endroit=str(brute.get("endroit", "")),
                justification=str(brute.get("justification", "")).strip(),
                auteur=str(brute.get("auteur", "")),
                date=str(brute.get("date", "")),
                source=source,
            )
        )
    return config


def charger(racine: Path, fichier: Path | None = None) -> Configuration:
    """Cherche la configuration : fichier explicite, puis lgaudit.toml, puis pyproject.toml."""
    candidats: list[tuple[Path, bool]] = []
    if fichier is not None:
        candidats.append((fichier, fichier.name == "pyproject.toml"))
    else:
        candidats += [(racine / "lgaudit.toml", False), (racine / "pyproject.toml", True)]
    for chemin, est_pyproject in candidats:
        if not chemin.is_file():
            if fichier is not None:
                raise FileNotFoundError(f"fichier de configuration introuvable : {chemin}")
            continue
        try:
            donnees = tomllib.loads(chemin.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as erreur:
            raise ValueError(f"{chemin} : TOML invalide ({erreur})") from erreur
        if est_pyproject:
            table = donnees.get("tool", {}).get("lgaudit")
            if table is None:
                continue
        else:
            table = donnees.get("tool", {}).get("lgaudit", donnees)
        return lire_table(table, chemin.name if fichier is None else str(chemin))
    return Configuration()
