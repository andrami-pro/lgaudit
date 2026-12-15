"""Configuration : `[tool.lgpact]` dans pyproject.toml, ou lgpact.toml, ou un fichier passé par --config."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from lgpact.langue import t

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


def sans_arguments(appel: str) -> str:
    """`service.messages().send(userId="me").execute` → `service.messages().send().execute`.

    Un appel en chaîne se déclare sans ses arguments : le contrat ne périme pas quand ils changent.
    """
    if "(" not in appel:
        return appel
    sortie: list[str] = []
    profondeur = 0
    for c in appel:
        if c == "(":
            profondeur += 1
            if profondeur == 1:
                sortie.append("()")
        elif c == ")":
            profondeur = max(0, profondeur - 1)
        elif profondeur == 0:
            sortie.append(c)
    return "".join(sortie)


@dataclass
class EffetDeclare:
    """Un effet de bord que le contrat autorise. `None` : le contrat ne se prononce pas."""

    appel: str = ""  # fin du nom pointé, tel qu'il est écrit dans le code (« client.query »)
    outil: str = ""  # ou le nom d'un outil (« send_email_tool ») : l'un des deux, jamais les deux
    description: str = ""
    approbation: bool | None = None  # True : une interruption doit précéder, dans un nœud en amont
    idempotent: bool | None = None  # False : une clé d'idempotence est attendue
    sensible: bool | None = None

    @property
    def nom(self) -> str:
        """Ce qui nomme l'effet au contrat et dans un `Task.md` : l'appel, ou le nom de l'outil."""
        return self.appel or self.outil

    @property
    def designation(self) -> str:
        if self.outil:
            return t(f"l'outil `{self.outil}`", f"the tool `{self.outil}`")
        return t(f"l'effet `{self.appel}`", f"the side effect `{self.appel}`")

    def correspond(self, texte: str) -> bool:
        if not self.appel:
            return False
        texte = sans_arguments(texte)
        return texte == self.appel or texte.endswith("." + self.appel)


@dataclass
class DonneesDeclarees:
    cles_personnelles: list[str] | None = None  # None : non déclaré, l'heuristique par nom s'applique
    retention_jours: int | None = None
    traces_masquees: bool = False


@dataclass
class EvaluationDeclaree:
    jeu: str = ""
    en_ci: bool = False
    suite: str = ""  # dossier des tâches d'évaluation (« evals/<suite> ») ; vide : evals/*/tasks/


@dataclass
class Contrat:
    """Ce que l'équipe déclare de son agent (docs/contrat.md)."""

    agent: str = ""
    objectif: str = ""
    duree_fil_jours: int | None = None
    effets: list[EffetDeclare] = field(default_factory=list)
    donnees: DonneesDeclarees = field(default_factory=DonneesDeclarees)
    evaluation: EvaluationDeclaree = field(default_factory=EvaluationDeclaree)
    versions: dict[str, str] = field(default_factory=dict)

    def effet(self, texte: str) -> EffetDeclare | None:
        """L'effet déclaré auquel correspond un appel ; le plus précis d'abord."""
        candidats = [e for e in self.effets if e.correspond(texte)]
        return max(candidats, key=lambda e: len(e.appel)) if candidats else None

    def outil(self, nom: str) -> EffetDeclare | None:
        """L'effet déclaré par `outil = "nom"`."""
        return next((e for e in self.effets if e.outil and e.outil == nom), None)

    def nomme(self, texte: str) -> EffetDeclare | None:
        """L'effet qu'un `Task.md` nomme : un appel (fin du nom pointé) ou un outil."""
        return self.effet(texte) or self.outil(texte)

    @property
    def outils(self) -> list[EffetDeclare]:
        return [e for e in self.effets if e.outil]


@dataclass
class Configuration:
    exclure: list[str] = field(default_factory=list)
    gravites: dict[str, str] = field(default_factory=dict)
    cles_sensibles: list[str] = field(default_factory=list)
    derogations: list[Derogation] = field(default_factory=list)
    contrat: Contrat | None = None  # None : pas de table [contrat]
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
                t(
                    f"{source} : gravité « {gravite} » inconnue pour {code} ({', '.join(sorted(GRAVITES))})",
                    f"{source}: unknown severity “{gravite}” for {code} ({', '.join(sorted(GRAVITES))})",
                )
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
    if "contrat" in table:
        config.contrat = lire_contrat(table["contrat"], source, config.erreurs)
    return config


# --------------------------------------------------------------------------- contrat

CLES_CONTRAT = {"agent", "objectif", "duree_fil_jours", "effets", "donnees", "evaluation", "versions"}
CLES_EFFET = {"appel", "outil", "description", "approbation", "idempotent", "sensible"}
CLES_DONNEES = {"cles_personnelles", "retention_jours", "traces_masquees"}
CLES_EVALUATION = {"jeu", "en_ci", "suite"}


class _Lecteur:
    """Lit une table du contrat en vérifiant les types ; chaque écart devient une erreur de configuration."""

    def __init__(self, table: object, ou: str, source: str, erreurs: list[str], connues: set[str]):
        self.ou, self.source, self.erreurs = ou, source, erreurs
        if not isinstance(table, dict):
            self.erreur(t(f"{ou} doit être une table", f"{ou} must be a table"))
            table = {}
        self.table = table
        for cle in sorted(set(table) - connues):
            self.erreur(
                t(
                    f"clé inconnue « {cle} » dans {ou} ({', '.join(sorted(connues))})",
                    f"unknown key “{cle}” in {ou} ({', '.join(sorted(connues))})",
                )
            )

    def erreur(self, message: str) -> None:
        self.erreurs.append(t(f"{self.source} : {message}", f"{self.source}: {message}"))

    def lire(self, cle: str, genre: type, defaut, attendu: str):
        if cle not in self.table:
            return defaut
        valeur = self.table[cle]
        # bool est un int en Python : `duree_fil_jours = true` n'est pas un nombre de jours.
        if not isinstance(valeur, genre) or (genre is int and isinstance(valeur, bool)):
            self.erreur(t(f"{self.ou}.{cle} doit être {attendu}", f"{self.ou}.{cle} must be {attendu}"))
            return defaut
        return valeur

    def texte(self, cle: str) -> str:
        return self.lire(cle, str, "", t("une chaîne", "a string"))

    def booleen(self, cle: str, defaut: bool | None = None) -> bool | None:
        return self.lire(cle, bool, defaut, t("true ou false", "true or false"))

    def jours(self, cle: str) -> int | None:
        valeur = self.lire(cle, int, None, t("un nombre entier de jours", "a whole number of days"))
        if valeur is not None and valeur <= 0:
            self.erreur(
                t(f"{self.ou}.{cle} doit être supérieur à zéro", f"{self.ou}.{cle} must be greater than zero")
            )
            return None
        return valeur


def lire_contrat(brut: object, source: str, erreurs: list[str]) -> Contrat:
    lecteur = _Lecteur(brut, "[contrat]", source, erreurs, CLES_CONTRAT)
    contrat = Contrat(
        agent=lecteur.texte("agent"),
        objectif=lecteur.texte("objectif"),
        duree_fil_jours=lecteur.jours("duree_fil_jours"),
    )
    effets = lecteur.lire(
        "effets",
        list,
        [],
        t("une liste de tables ([[contrat.effets]])", "a list of tables ([[contrat.effets]])"),
    )
    for rang, brut_effet in enumerate(effets, start=1):
        ou = t(f"[[contrat.effets]] n° {rang}", f"[[contrat.effets]] #{rang}")
        l_effet = _Lecteur(brut_effet, ou, source, erreurs, CLES_EFFET)
        appel = sans_arguments(l_effet.texte("appel").strip()).removesuffix("()").lstrip(".")
        outil = l_effet.texte("outil").strip()
        if not appel and not outil:
            l_effet.erreur(
                t(
                    f"{ou} n'a pas de champ `appel` ni de champ `outil`",
                    f"{ou} has neither an `appel` nor an `outil` field",
                )
            )
            continue
        if appel and outil:
            l_effet.erreur(
                t(
                    f"{ou} déclare à la fois `appel` et `outil` : un effet se déclare par l'un ou par l'autre",
                    f"{ou} sets both `appel` and `outil`: declare an effect with one or the other",
                )
            )
            continue
        if appel and any(e.appel == appel for e in contrat.effets):
            l_effet.erreur(
                t(
                    f"{ou} : l'appel « {appel} » est déclaré deux fois",
                    f"{ou}: call “{appel}” is declared twice",
                )
            )
            continue
        if outil and any(e.outil == outil for e in contrat.effets):
            l_effet.erreur(
                t(
                    f"{ou} : l'outil « {outil} » est déclaré deux fois",
                    f"{ou}: tool “{outil}” is declared twice",
                )
            )
            continue
        contrat.effets.append(
            EffetDeclare(
                appel=appel,
                outil=outil,
                description=l_effet.texte("description"),
                approbation=l_effet.booleen("approbation"),
                idempotent=l_effet.booleen("idempotent"),
                sensible=l_effet.booleen("sensible"),
            )
        )
    if "donnees" in lecteur.table:
        l_donnees = _Lecteur(lecteur.table["donnees"], "[contrat.donnees]", source, erreurs, CLES_DONNEES)
        cles = l_donnees.lire(
            "cles_personnelles", list, None, t("une liste de noms de clés", "a list of key names")
        )
        if cles is not None and not all(isinstance(c, str) and c for c in cles):
            l_donnees.erreur(
                t(
                    "[contrat.donnees].cles_personnelles doit être une liste de noms de clés",
                    "[contrat.donnees].cles_personnelles must be a list of key names",
                )
            )
            cles = None
        contrat.donnees = DonneesDeclarees(
            cles_personnelles=cles,
            retention_jours=l_donnees.jours("retention_jours"),
            traces_masquees=bool(l_donnees.booleen("traces_masquees", False)),
        )
    if "evaluation" in lecteur.table:
        l_eval = _Lecteur(
            lecteur.table["evaluation"], "[contrat.evaluation]", source, erreurs, CLES_EVALUATION
        )
        contrat.evaluation = EvaluationDeclaree(
            jeu=l_eval.texte("jeu").strip(),
            en_ci=bool(l_eval.booleen("en_ci", False)),
            suite=l_eval.texte("suite").strip(),
        )
    versions = lecteur.lire(
        "versions", dict, {}, t("une table paquet = version", "a table of package = version")
    )
    contrat.versions = {str(paquet): str(version) for paquet, version in versions.items()}
    return contrat


def charger(racine: Path, fichier: Path | None = None) -> Configuration:
    """Cherche la configuration : fichier explicite, puis lgpact.toml, puis pyproject.toml."""
    candidats: list[tuple[Path, bool]] = []
    if fichier is not None:
        candidats.append((fichier, fichier.name == "pyproject.toml"))
    else:
        candidats += [(racine / "lgpact.toml", False), (racine / "pyproject.toml", True)]
    for chemin, est_pyproject in candidats:
        if not chemin.is_file():
            if fichier is not None:
                raise FileNotFoundError(
                    t(
                        f"fichier de configuration introuvable : {chemin}",
                        f"configuration file not found: {chemin}",
                    )
                )
            continue
        try:
            donnees = tomllib.loads(chemin.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as erreur:
            raise ValueError(
                t(f"{chemin} : TOML invalide ({erreur})", f"{chemin}: invalid TOML ({erreur})")
            ) from erreur
        if est_pyproject:
            table = donnees.get("tool", {}).get("lgpact")
            if table is None:
                continue
        else:
            table = donnees.get("tool", {}).get("lgpact", donnees)
        return lire_table(table, chemin.name if fichier is None else str(chemin))
    return Configuration()
