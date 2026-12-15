"""`lgpact contract` : proposer le contrat d'un projet existant, ou comparer le contrat au code.

Le brouillon est écrit à partir de ce que lgpact observe sans exécuter le code. Chaque ligne dit si
elle vient du code (« observé dans le code ») ou si l'équipe doit la trancher (« à confirmer par
l'équipe »). Une observation qui affaiblirait une règle (aucune approbation, aucune clé d'idempotence)
est écrite en commentaire : tant que l'équipe ne la décommente pas, l'heuristique continue de s'appliquer.
"""

from __future__ import annotations

import json
import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from lgpact import heuristiques as h
from lgpact.config import Configuration, lire_table, sans_arguments
from lgpact.dependances import versions_epinglees
from lgpact.modele import EffetDeBord, Projet
from lgpact.regles import (
    approbation_de_l_execution,
    effets_de_l_outil,
    executions,
    noeuds_sans_approbation,
    regles_non_audite,
)

OBSERVE = "observé dans le code"
A_CONFIRMER = "à confirmer par l'équipe"


@dataclass
class EffetObserve:
    appel: str  # tel qu'il s'écrira au contrat (sans `self.`)
    categorie: str
    noeud: str
    graphe: str
    fichier: str
    ligne: int
    via: str = ""
    autres: int = 0  # autres endroits où le même appel a été vu
    approuve: bool = True  # une validation humaine précède, partout où l'appel a été vu
    cle_visible: bool = True  # une clé d'idempotence est passée à l'appel, partout où il a été vu
    declare: bool = False  # le contrat en place le déclare déjà


@dataclass
class OutilObserve:
    """Un outil du projet dont le corps contient un effet de bord."""

    nom: str
    fichier: str
    ligne: int
    effets: list[EffetDeBord] = field(default_factory=list)  # un par appel distinct
    executants: list[str] = field(default_factory=list)  # nœuds qui l'exécutent, à coup sûr
    approuve: bool | None = None  # None : aucun nœud rattaché, ou un appel indécidable
    cle_visible: bool = True
    declare: bool = False  # déclaré par `outil = "…"`, ou tous ses effets le sont par `appel`


@dataclass
class Observation:
    outils: list[OutilObserve] = field(default_factory=list)
    effets: list[EffetObserve] = field(default_factory=list)
    cles_personnelles: list[tuple[str, str]] = field(default_factory=list)  # (clé, « Etat, fichier:ligne »)
    cles_etat: set[str] = field(default_factory=set)
    non_lus: list[str] = field(default_factory=list)


def appel_contrat(appel: str) -> str:
    """L'appel tel qu'on le déclare : sans le récepteur `self`, sans les arguments d'une chaîne d'appels."""
    for prefixe in ("self.", "cls."):
        appel = appel.removeprefix(prefixe)
    return sans_arguments(appel)


def observer(projet: Projet, config: Configuration) -> Observation:
    obs = Observation()
    par_appel: dict[str, EffetObserve] = {}
    vues: set[str] = set()
    for g in projet.graphes:
        sans_validation = noeuds_sans_approbation(g)
        for nom, noeud in g.noeuds.items():
            if noeud.outils and noeud.outils_noms is None:
                obs.non_lus.append(
                    f"{noeud.fichier}:{noeud.ligne} · nœud d'outils « {nom} » (ToolNode) : la liste de ses "
                    "outils n'a pas pu être lue, leurs effets de bord sont à déclarer à la main."
                )
            if noeud.sous_graphe:
                obs.non_lus.append(
                    f"{noeud.fichier}:{noeud.ligne} · nœud « {nom} » : sous-graphe ou agent préfabriqué, "
                    "ses effets de bord ne sont pas attribués à ce nœud."
                )
            for e in noeud.fonction.effets_tous if noeud.fonction else []:
                if not e.sensible:
                    continue
                appel = appel_contrat(e.appel)
                effet = par_appel.get(appel)
                if effet is None:
                    effet = par_appel[appel] = EffetObserve(
                        appel, e.categorie, nom, g.nom, e.fichier, e.ligne, e.via, declare=bool(e.declare)
                    )
                    obs.effets.append(effet)
                elif (e.fichier, e.ligne, nom) != (effet.fichier, effet.ligne, effet.noeud):
                    effet.autres += 1
                effet.approuve = effet.approuve and nom not in sans_validation
                effet.cle_visible = effet.cle_visible and (e.cle == "passee" or noeud.fonction.idempotence)
                effet.declare = effet.declare and bool(e.declare)
        if g.etat is not None:
            for cle in g.etat.cles.values():
                obs.cles_etat.add(cle.nom)
                if cle.nom not in vues and h.est_donnee_personnelle(cle.nom, config.cles_sensibles):
                    vues.add(cle.nom)
                    obs.cles_personnelles.append((cle.nom, f"{g.etat.nom}, {g.etat.fichier}:{cle.ligne}"))
        if g.inconnu:
            obs.non_lus.append(
                f"{g.fichier}:{g.ligne} · graphe « {g.nom} » : une partie des nœuds ou des arêtes n'a pas pu "
                "être résolue."
            )
        if g.etat and g.etat.inconnu:
            obs.non_lus.append(
                f"{g.etat.fichier}:{g.etat.ligne} · l'état `{g.etat.nom}` n'a pas pu être lu entièrement : "
                "des clés personnelles peuvent manquer."
            )
    obs.outils = observer_outils(projet, config, obs)
    for c in regles_non_audite(projet):
        obs.non_lus.append(f"{c.endroit.texte()} · {c.message} (LGA003)")
    obs.non_lus += [f"fichier non lu : {e}" for e in projet.erreurs_lecture]
    obs.non_lus = list(dict.fromkeys(obs.non_lus))
    return obs


def observer_outils(projet: Projet, config: Configuration, obs: Observation) -> list[OutilObserve]:
    """Les outils du projet dont le corps contient un effet de bord, avec les nœuds qui les exécutent."""
    contrat = config.contrat
    sites = executions(projet)
    observes: list[OutilObserve] = []
    for nom, outil in projet.outils.items():
        effets = effets_de_l_outil(projet, nom)
        if not effets:
            continue
        distincts: dict[str, EffetDeBord] = {}
        for e in effets:
            distincts.setdefault(appel_contrat(e.appel), e)
        certains = [x for x in sites if x.site.possible(nom) is True]
        possibles = [x for x in sites if x.site.possible(nom) is None]
        verdicts = [approbation_de_l_execution(x) for x in certains]
        if any(v is False for v in verdicts):
            approuve: bool | None = False
        elif not certains or any(v is None for v in verdicts):
            approuve = None
        else:
            # Un appel dont l'outil n'a pas pu être identifié, et sans validation : on ne conclut pas.
            approuve = True if all(approbation_de_l_execution(x) is True for x in possibles) else None
        fonction = outil.fonction
        observes.append(
            OutilObserve(
                nom,
                outil.fichier,
                outil.ligne,
                list(distincts.values()),
                sorted({x.noeud for x in certains}),
                approuve,
                cle_visible=bool(
                    fonction and (fonction.idempotence or all(e.cle == "passee" for e in effets))
                ),
                declare=bool(contrat and (contrat.outil(nom) or all(e.declare for e in effets))),
            )
        )
    for x in sites:
        if not x.site.connus:
            obs.non_lus.append(
                f"{x.fichier}:{x.site.ligne} · nœud « {x.noeud} » : il exécute un outil que lgpact n'a pas pu "
                f"identifier ({x.site.raison or 'outil choisi à l’exécution'})."
            )
    return observes


# =========================================================================== écriture du TOML


def chaine(valeur: str) -> str:
    """Une chaîne TOML : les échappements JSON en sont un sous-ensemble valide."""
    return json.dumps(valeur, ensure_ascii=False)


def bloc_effet(e: EffetObserve, prefixe: str = "") -> list[str]:
    ou = f"nœud « {e.noeud} »" + (f" via `{e.via}`" if e.via else "") + f", {e.fichier}:{e.ligne}"
    if e.autres:
        ou += f", et {e.autres} autre(s) endroit(s)"
    lignes = [
        f"[[{prefixe}contrat.effets]]",
        f"appel = {chaine(e.appel)}  # {OBSERVE} ({e.categorie})",
        f"description = {chaine('Vu dans le ' + ou)}  # {A_CONFIRMER} : dire ce que fait l'appel",
    ]
    if e.approuve:
        lignes.append(
            f"approbation = true  # {OBSERVE} : une interruption précède sur tous les chemins ; {A_CONFIRMER}"
        )
    else:
        lignes.append(
            f"# approbation = false  # {OBSERVE} : aucune interruption en amont ; {A_CONFIRMER} "
            "(false dispense l'appel de LGA204, true l'exige)"
        )
    if e.cle_visible:
        lignes.append(
            f"idempotent = false  # {OBSERVE} : clé d'idempotence passée à l'appel, donc attendue ; "
            f"{A_CONFIRMER}"
        )
    else:
        lignes.append(
            f"# idempotent = false  # {OBSERVE} : aucune clé d'idempotence passée à l'appel ; {A_CONFIRMER} "
            "(false exige une clé pour LGA203, true en dispense)"
        )
    lignes.append(f"# sensible = true  # {A_CONFIRMER} (lu, vérifié par aucune règle)")
    return lignes


def bloc_outil(o: OutilObserve, prefixe: str = "") -> list[str]:
    vus = ", ".join(
        f"{e.categorie} : `{appel_contrat(e.appel)}`" + (f" via `{e.via}`" if e.via else "") for e in o.effets
    )
    ou = f"Outil défini dans {o.fichier}:{o.ligne}"
    ou += (
        " ; exécuté par " + ", ".join(f"« {n} »" for n in o.executants)
        if o.executants
        else " ; aucun nœud rattaché"
    )
    lignes = [
        f"[[{prefixe}contrat.effets]]",
        f"outil = {chaine(o.nom)}  # {OBSERVE} ({vus})",
        f"description = {chaine(ou)}  # {A_CONFIRMER} : dire ce que fait l'outil",
    ]
    if o.approuve:
        lignes.append(
            f"approbation = true  # {OBSERVE} : une interruption précède chaque appel qui peut exécuter "
            f"cet outil ; {A_CONFIRMER}"
        )
    elif o.approuve is False:
        lignes.append(
            f"# approbation = false  # {OBSERVE} : un nœud l'exécute sans interruption avant ; {A_CONFIRMER} "
            "(false dispense l'outil de LGA204, true l'exige)"
        )
    else:
        lignes.append(
            f"# approbation = true  # {A_CONFIRMER} : lgpact n'a pas pu dire si une interruption précède "
            "toujours cet outil (true l'exige : LGA204 le vérifie, ou LGA003 dit qu'il n'a pas pu)"
        )
    if o.cle_visible:
        lignes.append(
            f"idempotent = false  # {OBSERVE} : clé d'idempotence passée aux appels de l'outil, donc "
            f"attendue ; {A_CONFIRMER}"
        )
    else:
        lignes.append(
            f"# idempotent = false  # {OBSERVE} : aucune clé d'idempotence passée aux appels de l'outil ; "
            f"{A_CONFIRMER} (false exige une clé pour LGA203, true en dispense)"
        )
    lignes.append(f"# sensible = true  # {A_CONFIRMER} (lu, vérifié par aucune règle)")
    return lignes


def suites_trouvees(projet: Projet) -> dict[str, int]:
    """Les suites de tâches d'évaluation du projet (« evals/contrat »), avec leur nombre de tâches."""
    suites: dict[str, int] = {}
    for tache in sorted(projet.taches):
        suite = tache.rsplit("/tasks/", 1)[0]
        suites[suite] = suites.get(suite, 0) + 1
    return suites


def choisir_jeu(evals: list[str]) -> str:
    """Le jeu d'évaluation le plus probable : un dossier ou un fichier de cas plutôt qu'un script."""
    donnees = [e for e in evals if not e.endswith(".py")]
    return (donnees or evals)[0] if evals else ""


def proposer(projet: Projet, config: Configuration, prefixe: str = "") -> str:
    """Le bloc TOML `[contrat]` proposé pour ce projet. `prefixe` vaut « tool.lgpact. » dans pyproject.toml."""
    obs = observer(projet, config)
    racine = Path(projet.racine)
    s: list[str] = [
        "# Contrat proposé par `lgpact contract`, d'après le code lu sans l'exécuter (docs/contrat.md).",
        f"# Chaque ligne dit d'où elle vient : « {OBSERVE} » ou « {A_CONFIRMER} ».",
        "# Une ligne en commentaire n'est pas déclarée : la règle concernée garde son heuristique tant que",
        "# l'équipe ne l'a pas décommentée.",
    ]
    if not projet.graphes:
        s.append("#")
        s.append("# Aucun graphe LangGraph n'a été lu : ce contrat est vide, à remplir à la main.")
    if obs.non_lus:
        s += ["#", "# Ce que lgpact n'a pas pu lire, à compléter à la main :"]
        s += [f"#   - {ligne}" for ligne in obs.non_lus]
    else:
        s += ["#", "# Aucune partie non auditée (LGA003) : tous les graphes trouvés ont été lus."]
    s += [
        "",
        f"[{prefixe}contrat]",
        f"agent = {chaine(racine.name)}  # {A_CONFIRMER} (nom du dossier)",
        f'# objectif = ""  # {A_CONFIRMER} : ce que l\'agent doit faire, en une phrase',
        f"# duree_fil_jours = 30  # {A_CONFIRMER} : durée maximale d'un fil en pause (illisible dans le code)",
    ]
    if not obs.effets:
        s += ["", f"# Aucun effet de bord reconnu dans les nœuds ; {A_CONFIRMER}."]
    for e in obs.effets:
        s += ["", *bloc_effet(e, prefixe)]
    if obs.outils:
        s += [
            "",
            '# Outils : un effet se déclare aussi par le nom de l\'outil qui le porte (`outil = "…"`). '
            "C'est ce qui",
            "# distingue les outils qu'un même `tool.invoke(...)` exécute.",
        ]
    for o in obs.outils:
        s += ["", *bloc_outil(o, prefixe)]

    # ------------------------------------------------------------ données
    s += ["", f"[{prefixe}contrat.donnees]"]
    cles = ", ".join(chaine(nom) for nom, _ in obs.cles_personnelles)
    origine = "; ".join(f"{nom} ({ou})" for nom, ou in obs.cles_personnelles)
    if obs.cles_personnelles:
        s.append(
            f"cles_personnelles = [{cles}]  # {OBSERVE}, d'après leur nom : {origine} ; {A_CONFIRMER} "
            "(une fois déclarées, ces clés et elles seules comptent pour LGA301 et LGA304)"
        )
    else:
        # Une liste vide déclarerait qu'aucune clé n'est personnelle : elle reste en commentaire.
        s.append(
            f"# cles_personnelles = []  # {OBSERVE} : aucune clé d'état reconnue à son nom ; {A_CONFIRMER} "
            "(une liste, même vide, remplace l'heuristique pour LGA301 et LGA304)"
        )
    retention = projet.retention_jours
    if retention is not None and retention >= 1:
        jours = math.floor(retention)
        precision = "" if jours == retention else f", {retention:g} jour(s) arrondis"
        s.append(f"retention_jours = {jours}  # {OBSERVE} ({projet.retention_source}{precision})")
    elif retention is not None:
        s.append(
            f"# retention_jours = 1  # {OBSERVE} : {retention:g} jour ({projet.retention_source}), moins "
            f"d'un jour entier ; {A_CONFIRMER}"
        )
    else:
        s.append(f"# retention_jours = 30  # {A_CONFIRMER} : aucune rétention lisible dans le projet")
    if projet.masquage:
        s.append(f"traces_masquees = true  # {OBSERVE} ({projet.masquage[0]}) ; {A_CONFIRMER}")
    else:
        etat = "traces activées sans masquage" if projet.traces else "aucune trace configurée"
        s.append(f"traces_masquees = false  # {OBSERVE} : {etat} ; {A_CONFIRMER}")

    # ------------------------------------------------------------ évaluation
    jeu = choisir_jeu(projet.evals)
    suites = suites_trouvees(projet)
    table: list[str] = []
    if jeu:
        autres = [e for e in projet.evals if e != jeu]
        table.append(
            f"jeu = {chaine(jeu)}  # {OBSERVE}"
            + (f" (aussi : {', '.join(autres[:3])})" if autres else "")
            + f" ; {A_CONFIRMER}"
        )
        if projet.evals_en_ci:
            table.append(f"en_ci = true  # {OBSERVE} ({projet.evals_en_ci[0]})")
        else:
            # Un jeu déclaré sans `en_ci = true` dispense de LGA602 : ces lignes restent en commentaire.
            table = [f"# {ligne}" for ligne in table]
            table.append(
                f"# en_ci = false  # {OBSERVE} : aucune CI ne lance d'évaluation ; {A_CONFIRMER} "
                "(déclarer le jeu avec en_ci = false dispense de LGA602, true l'exige)"
            )
    if suites:
        suite, taches = next(iter(suites.items()))
        table.append(
            f"suite = {chaine(suite)}  # {OBSERVE} : {taches} tâche(s) avec un Task.md"
            + (f" (aussi : {', '.join(list(suites)[1:4])})" if len(suites) > 1 else "")
            + f" ; {A_CONFIRMER} (LGA605 y cherche la ligne « Effet du contrat : <appel> »)"
        )
    if not table:
        s += ["", f"# [{prefixe}contrat.evaluation] : aucun jeu d'évaluation trouvé ; {A_CONFIRMER}."]
    elif all(ligne.startswith("#") for ligne in table):
        s += ["", f"# [{prefixe}contrat.evaluation]", *table]
    else:
        s += ["", f"[{prefixe}contrat.evaluation]", *table]
    if not suites:
        s.append(
            f'# suite = "evals/<suite>"  # {OBSERVE} : aucune tâche d\'évaluation trouvée '
            f"(evals/<suite>/tasks/<tâche>/Task.md) ; {A_CONFIRMER} (LGA605 signale chaque effet déclaré "
            "approbation = true ou idempotent = false qu'aucun Task.md ne nomme)"
        )

    # ------------------------------------------------------------ versions
    versions, source, _ = versions_epinglees(racine, projet.fichiers_dependances)
    if versions:
        s += ["", f"[{prefixe}contrat.versions]  # {OBSERVE} ({source}) ; lu, vérifié par aucune règle"]
        s += [f"{paquet} = {chaine(version)}" for paquet, version in sorted(versions.items())]
    else:
        s += [
            "",
            f"# [{prefixe}contrat.versions] : aucune version épinglée de langchain ou langgraph lisible "
            f"(fichier de verrouillage ou pyproject.toml) ; {A_CONFIRMER}.",
        ]
    return "\n".join(s) + "\n"


# =========================================================================== écriture dans le fichier


class ContratExistant(Exception):
    pass


def cible_ecriture(racine: Path, fichier: Path | None) -> tuple[Path, str]:
    """Le fichier où écrire le contrat, et le préfixe de ses tables.

    lgpact.toml par défaut ; pyproject.toml si la configuration de lgpact y vit déjà (un
    lgpact.toml créé à côté la masquerait).
    """
    if fichier is None:
        fichier = racine / "lgpact.toml"
        pyproject = racine / "pyproject.toml"
        if not fichier.is_file() and pyproject.is_file():
            try:
                donnees = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            except (tomllib.TOMLDecodeError, OSError):
                donnees = {}
            if "lgpact" in donnees.get("tool", {}):
                fichier = pyproject
    imbrique = fichier.name == "pyproject.toml"
    if fichier.is_file() and not imbrique:
        donnees = tomllib.loads(fichier.read_text(encoding="utf-8"))
        imbrique = "lgpact" in donnees.get("tool", {})
    return fichier, "tool.lgpact." if imbrique else ""


def ecrire(projet: Projet, config: Configuration, racine: Path, fichier: Path | None = None) -> Path:
    """Ajoute le contrat proposé au fichier de configuration, sans jamais écraser un contrat en place."""
    if config.contrat is not None:
        raise ContratExistant(
            f"{config.source} contient déjà un contrat : rien n'a été écrit. `lgpact contract` sans "
            "--write montre les écarts entre ce contrat et le code."
        )
    cible, prefixe = cible_ecriture(racine, fichier)
    bloc = proposer(projet, config, prefixe)
    avant = cible.read_text(encoding="utf-8") if cible.is_file() else ""
    apres = (avant.rstrip("\n") + "\n\n" if avant.strip() else "") + bloc
    donnees = tomllib.loads(apres)  # ce qui est écrit doit se relire
    table = donnees.get("tool", {}).get("lgpact", donnees) if prefixe else donnees
    erreurs = lire_table(table, cible.name).erreurs
    if erreurs:  # pragma: no cover - le bloc généré est valide par construction
        raise ValueError("; ".join(erreurs))
    cible.write_text(apres, encoding="utf-8")
    return cible


# =========================================================================== écarts avec un contrat en place


def ecarts(projet: Projet, config: Configuration) -> str:
    """Ce qui diffère entre le contrat déclaré et le code observé."""
    contrat = config.contrat
    assert contrat is not None
    obs = observer(projet, config)
    prefixe = "tool.lgpact." if config.source.endswith("pyproject.toml") else ""
    nouveaux = [e for e in obs.effets if not e.declare]
    outils_nouveaux = [o for o in obs.outils if not o.declare]
    disparus = [
        e
        for e in contrat.effets
        if (e.appel and e.appel not in projet.appels_declares)
        or (e.outil and e.outil not in projet.outils and e.outil not in projet.outils_cites)
    ]
    declarees = contrat.donnees.cles_personnelles
    cles_nouvelles = [(nom, ou) for nom, ou in obs.cles_personnelles if nom not in (declarees or [])]
    cles_disparues = [nom for nom in declarees or [] if nom not in obs.cles_etat]
    suites = suites_trouvees(projet)
    suite_a_declarer = next(iter(suites), "") if not contrat.evaluation.suite else ""
    s = [f"Contrat de « {contrat.agent or Path(projet.racine).name} » ({config.source}) comparé au code", ""]
    if not (nouveaux or outils_nouveaux or disparus or cles_nouvelles or cles_disparues or suite_a_declarer):
        s.append(
            f"Aucun écart : {len(contrat.effets)} effet(s) déclaré(s), tous retrouvés dans le code ; aucun "
            "effet ni clé personnelle en plus."
        )
    if nouveaux:
        s += [f"Effets nouveaux, dans le code mais absents du contrat ({len(nouveaux)}, LGA701) :", ""]
        for e in nouveaux:
            s += [*bloc_effet(e, prefixe), ""]
    if outils_nouveaux:
        s += [
            f"Outils à effet de bord que le contrat ne déclare pas, ni par `outil` ni par leurs appels "
            f"({len(outils_nouveaux)}) :",
            "",
        ]
        for o in outils_nouveaux:
            s += [*bloc_outil(o, prefixe), ""]
    if disparus:
        s.append(f"Effets disparus, déclarés mais introuvables dans le code ({len(disparus)}, LGA702) :")
        s += [f"  - {e.nom}" + (f" ({e.description})" if e.description else "") for e in disparus]
        s.append("")
    if cles_nouvelles:
        s.append(
            "Clés personnelles nouvelles, reconnues à leur nom mais absentes de "
            f"`cles_personnelles` ({len(cles_nouvelles)}) :"
            if declarees is not None
            else "Le contrat ne déclare pas `cles_personnelles` (l'heuristique par nom s'applique) ; clés "
            f"reconnues ({len(cles_nouvelles)}) :"
        )
        s += [f"  + {nom} ({ou})" for nom, ou in cles_nouvelles]
        s.append("")
    if cles_disparues:
        s.append(
            f"Clés personnelles déclarées mais absentes de tout état lu ({len(cles_disparues)}) : "
            + ", ".join(cles_disparues)
        )
        s.append("")
    if suite_a_declarer:
        s += [
            f"Tâches d'évaluation trouvées ({suites[suite_a_declarer]} dans `{suite_a_declarer}/tasks/`), "
            f"mais le contrat ne déclare pas la suite. À ajouter à `[{prefixe}contrat.evaluation]` :",
            "",
            f"suite = {chaine(suite_a_declarer)}",
            "",
        ]
    if obs.non_lus:
        s.append("Non lu par lgpact, donc absent de cette comparaison :")
        s += [f"  - {ligne}" for ligne in obs.non_lus]
    return "\n".join(s).rstrip("\n") + "\n"
