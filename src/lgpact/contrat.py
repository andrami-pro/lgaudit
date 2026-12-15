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
from lgpact.langue import t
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
CATEGORIES_EN = {
    "journal": "logging",
    "paiement": "payment",
    "envoi": "send",
    "ecriture": "write",
    "memoire": "memory",
    "requete": "query",
    "outil": "tool",
}


def observe() -> str:
    return t(OBSERVE, "seen in the code")


def a_confirmer() -> str:
    return t(A_CONFIRMER, "team to confirm")


def categorie(nom: str) -> str:
    """La catégorie d'effet telle qu'elle s'affiche ; la valeur machine reste celle du JSON."""
    return t(nom, CATEGORIES_EN.get(nom, nom))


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
                    t(
                        f"{noeud.fichier}:{noeud.ligne} · nœud d'outils « {nom} » (ToolNode) : la liste de ses "
                        "outils n'a pas pu être lue, leurs effets de bord sont à déclarer à la main.",
                        f"{noeud.fichier}:{noeud.ligne} · tool node “{nom}” (ToolNode): its tool list could not "
                        "be read; declare their side effects by hand.",
                    )
                )
            if noeud.sous_graphe:
                obs.non_lus.append(
                    t(
                        f"{noeud.fichier}:{noeud.ligne} · nœud « {nom} » : sous-graphe ou agent préfabriqué, "
                        "ses effets de bord ne sont pas attribués à ce nœud.",
                        f"{noeud.fichier}:{noeud.ligne} · node “{nom}”: subgraph or prebuilt agent; its side "
                        "effects are not attributed to this node.",
                    )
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
                t(
                    f"{g.fichier}:{g.ligne} · graphe « {g.nom} » : une partie des nœuds ou des arêtes n'a pas pu "
                    "être résolue.",
                    f"{g.fichier}:{g.ligne} · graph “{g.nom}”: some nodes or edges could not be resolved.",
                )
            )
        if g.etat and g.etat.inconnu:
            obs.non_lus.append(
                t(
                    f"{g.etat.fichier}:{g.etat.ligne} · l'état `{g.etat.nom}` n'a pas pu être lu entièrement : "
                    "des clés personnelles peuvent manquer.",
                    f"{g.etat.fichier}:{g.etat.ligne} · state `{g.etat.nom}` could not be read in full: "
                    "personal-data keys may be missing.",
                )
            )
    obs.outils = observer_outils(projet, config, obs)
    for c in regles_non_audite(projet):
        obs.non_lus.append(f"{c.endroit.texte()} · {c.message} (LGA003)")
    obs.non_lus += [t(f"fichier non lu : {e}", f"file not read: {e}") for e in projet.erreurs_lecture]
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
                t(
                    f"{x.fichier}:{x.site.ligne} · nœud « {x.noeud} » : il exécute un outil que lgpact n'a pas pu "
                    f"identifier ({x.site.raison or 'outil choisi à l’exécution'}).",
                    f"{x.fichier}:{x.site.ligne} · node “{x.noeud}” runs a tool lgpact could not identify "
                    f"({x.site.raison or 'tool chosen at runtime'}).",
                )
            )
    return observes


# =========================================================================== écriture du TOML


def chaine(valeur: str) -> str:
    """Une chaîne TOML : les échappements JSON en sont un sous-ensemble valide."""
    return json.dumps(valeur, ensure_ascii=False)


def bloc_effet(e: EffetObserve, prefixe: str = "") -> list[str]:
    obs, conf = observe(), a_confirmer()
    via = f" via `{e.via}`" if e.via else ""
    ou = t(f"nœud « {e.noeud} »", f"node “{e.noeud}”") + via + f", {e.fichier}:{e.ligne}"
    if e.autres:
        ou += t(f", et {e.autres} autre(s) endroit(s)", f", and {e.autres} other place(s)")
    lignes = [
        f"[[{prefixe}contrat.effets]]",
        f"appel = {chaine(e.appel)}  # {obs} ({categorie(e.categorie)})",
        f"description = {chaine(t('Vu dans le ', 'Seen in ') + ou)}  # "
        + t(f"{conf} : dire ce que fait l'appel", f"{conf}: say what the call does"),
    ]
    if e.approuve:
        lignes.append(
            t(
                f"approbation = true  # {obs} : une interruption précède sur tous les chemins ; {conf}",
                f"approbation = true  # {obs}: an interrupt precedes it on every path; {conf}",
            )
        )
    else:
        lignes.append(
            t(
                f"# approbation = false  # {obs} : aucune interruption en amont ; {conf} "
                "(false dispense l'appel de LGA204, true l'exige)",
                f"# approbation = false  # {obs}: no interrupt upstream; {conf} "
                "(false exempts the call from LGA204, true requires it)",
            )
        )
    if e.cle_visible:
        lignes.append(
            t(
                f"idempotent = false  # {obs} : clé d'idempotence passée à l'appel, donc attendue ; {conf}",
                f"idempotent = false  # {obs}: the call is passed an idempotency key, so one is expected; {conf}",
            )
        )
    else:
        lignes.append(
            t(
                f"# idempotent = false  # {obs} : aucune clé d'idempotence passée à l'appel ; {conf} "
                "(false exige une clé pour LGA203, true en dispense)",
                f"# idempotent = false  # {obs}: no idempotency key passed to the call; {conf} "
                "(false requires a key for LGA203, true exempts it)",
            )
        )
    lignes.append(
        t(
            f"# sensible = true  # {conf} (lu, vérifié par aucune règle)",
            f"# sensible = true  # {conf} (read, not checked by any rule)",
        )
    )
    return lignes


def bloc_outil(o: OutilObserve, prefixe: str = "") -> list[str]:
    obs, conf = observe(), a_confirmer()
    vus = ", ".join(
        t(f"{e.categorie} : ", f"{categorie(e.categorie)}: ")
        + f"`{appel_contrat(e.appel)}`"
        + (f" via `{e.via}`" if e.via else "")
        for e in o.effets
    )
    ou = t(f"Outil défini dans {o.fichier}:{o.ligne}", f"Tool defined in {o.fichier}:{o.ligne}")
    if o.executants:
        ou += t(" ; exécuté par ", "; run by ") + ", ".join(t(f"« {n} »", f"“{n}”") for n in o.executants)
    else:
        ou += t(" ; aucun nœud rattaché", "; no node attached")
    lignes = [
        f"[[{prefixe}contrat.effets]]",
        f"outil = {chaine(o.nom)}  # {obs} ({vus})",
        f"description = {chaine(ou)}  # "
        + t(f"{conf} : dire ce que fait l'outil", f"{conf}: say what the tool does"),
    ]
    if o.approuve:
        lignes.append(
            t(
                f"approbation = true  # {obs} : une interruption précède chaque appel qui peut exécuter "
                f"cet outil ; {conf}",
                f"approbation = true  # {obs}: an interrupt precedes every call that can run this tool; {conf}",
            )
        )
    elif o.approuve is False:
        lignes.append(
            t(
                f"# approbation = false  # {obs} : un nœud l'exécute sans interruption avant ; {conf} "
                "(false dispense l'outil de LGA204, true l'exige)",
                f"# approbation = false  # {obs}: a node runs it with no interrupt before; {conf} "
                "(false exempts the tool from LGA204, true requires it)",
            )
        )
    else:
        lignes.append(
            t(
                f"# approbation = true  # {conf} : lgpact n'a pas pu dire si une interruption précède "
                "toujours cet outil (true l'exige : LGA204 le vérifie, ou LGA003 dit qu'il n'a pas pu)",
                f"# approbation = true  # {conf}: lgpact could not tell whether an interrupt always precedes "
                "this tool (true requires it: LGA204 checks it, or LGA003 reports that it could not)",
            )
        )
    if o.cle_visible:
        lignes.append(
            t(
                f"idempotent = false  # {obs} : clé d'idempotence passée aux appels de l'outil, donc "
                f"attendue ; {conf}",
                f"idempotent = false  # {obs}: the tool's calls are passed an idempotency key, so one is "
                f"expected; {conf}",
            )
        )
    else:
        lignes.append(
            t(
                f"# idempotent = false  # {obs} : aucune clé d'idempotence passée aux appels de l'outil ; "
                f"{conf} (false exige une clé pour LGA203, true en dispense)",
                f"# idempotent = false  # {obs}: no idempotency key passed to the tool's calls; "
                f"{conf} (false requires a key for LGA203, true exempts it)",
            )
        )
    lignes.append(
        t(
            f"# sensible = true  # {conf} (lu, vérifié par aucune règle)",
            f"# sensible = true  # {conf} (read, not checked by any rule)",
        )
    )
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
    vu, conf = observe(), a_confirmer()
    racine = Path(projet.racine)
    s: list[str] = [
        t(
            "# Contrat proposé par `lgpact contract`, d'après le code lu sans l'exécuter (docs/contrat.md).",
            "# Contract proposed by `lgpact contract`, from the code read without running it (docs/contrat.md).",
        ),
        t(
            f"# Chaque ligne dit d'où elle vient : « {vu} » ou « {conf} ».",
            f"# Each line says where it comes from: “{vu}” or “{conf}”.",
        ),
        t(
            "# Une ligne en commentaire n'est pas déclarée : la règle concernée garde son heuristique tant que",
            "# A commented-out line is not declared: the rule it affects keeps its heuristic until the team",
        ),
        t("# l'équipe ne l'a pas décommentée.", "# uncomments it."),
    ]
    if not projet.graphes:
        s.append("#")
        s.append(
            t(
                "# Aucun graphe LangGraph n'a été lu : ce contrat est vide, à remplir à la main.",
                "# No LangGraph graph was read: this contract is empty; fill it in by hand.",
            )
        )
    if obs.non_lus:
        s += [
            "#",
            t(
                "# Ce que lgpact n'a pas pu lire, à compléter à la main :",
                "# What lgpact could not read; complete by hand:",
            ),
        ]
        s += [f"#   - {ligne}" for ligne in obs.non_lus]
    else:
        s += [
            "#",
            t(
                "# Aucune partie non auditée (LGA003) : tous les graphes trouvés ont été lus.",
                "# Nothing left unaudited (LGA003): every graph found was read.",
            ),
        ]
    s += [
        "",
        f"[{prefixe}contrat]",
        f"agent = {chaine(racine.name)}  # " + t(f"{conf} (nom du dossier)", f"{conf} (folder name)"),
        t(
            f'# objectif = ""  # {conf} : ce que l\'agent doit faire, en une phrase',
            f'# objectif = ""  # {conf}: what the agent must do, in one sentence',
        ),
        t(
            f"# duree_fil_jours = 30  # {conf} : durée maximale d'un fil en pause (illisible dans le code)",
            f"# duree_fil_jours = 30  # {conf}: longest a thread may stay paused (not readable in the code)",
        ),
    ]
    if not obs.effets:
        s += [
            "",
            t(
                f"# Aucun effet de bord reconnu dans les nœuds ; {conf}.",
                f"# No side effect found in the nodes; {conf}.",
            ),
        ]
    for e in obs.effets:
        s += ["", *bloc_effet(e, prefixe)]
    if obs.outils:
        s += [
            "",
            t(
                '# Outils : un effet se déclare aussi par le nom de l\'outil qui le porte (`outil = "…"`). '
                "C'est ce qui",
                "# Tools: an effect can also be declared by the name of the tool that carries it "
                '(`outil = "…"`).',
            ),
            t(
                "# distingue les outils qu'un même `tool.invoke(...)` exécute.",
                "# That is how to tell apart the tools a single `tool.invoke(...)` runs.",
            ),
        ]
    for o in obs.outils:
        s += ["", *bloc_outil(o, prefixe)]

    # ------------------------------------------------------------ données
    s += ["", f"[{prefixe}contrat.donnees]"]
    cles = ", ".join(chaine(nom) for nom, _ in obs.cles_personnelles)
    origine = "; ".join(f"{nom} ({ou})" for nom, ou in obs.cles_personnelles)
    if obs.cles_personnelles:
        s.append(
            t(
                f"cles_personnelles = [{cles}]  # {vu}, d'après leur nom : {origine} ; {conf} "
                "(une fois déclarées, ces clés et elles seules comptent pour LGA301 et LGA304)",
                f"cles_personnelles = [{cles}]  # {vu}, from their names: {origine}; {conf} "
                "(once declared, these keys and only these count for LGA301 and LGA304)",
            )
        )
    else:
        # Une liste vide déclarerait qu'aucune clé n'est personnelle : elle reste en commentaire.
        s.append(
            t(
                f"# cles_personnelles = []  # {vu} : aucune clé d'état reconnue à son nom ; {conf} "
                "(une liste, même vide, remplace l'heuristique pour LGA301 et LGA304)",
                f"# cles_personnelles = []  # {vu}: no state key recognised by name; {conf} "
                "(a list, even an empty one, replaces the heuristic for LGA301 and LGA304)",
            )
        )
    retention = projet.retention_jours
    if retention is not None and retention >= 1:
        jours = math.floor(retention)
        precision = (
            ""
            if jours == retention
            else t(f", {retention:g} jour(s) arrondis", f", {retention:g} day(s) rounded down")
        )
        s.append(f"retention_jours = {jours}  # {vu} ({projet.retention_source}{precision})")
    elif retention is not None:
        s.append(
            t(
                f"# retention_jours = 1  # {vu} : {retention:g} jour ({projet.retention_source}), moins "
                f"d'un jour entier ; {conf}",
                f"# retention_jours = 1  # {vu}: {retention:g} day ({projet.retention_source}), less "
                f"than a full day; {conf}",
            )
        )
    else:
        s.append(
            t(
                f"# retention_jours = 30  # {conf} : aucune rétention lisible dans le projet",
                f"# retention_jours = 30  # {conf}: no retention readable in the project",
            )
        )
    if projet.masquage:
        s.append(
            t(
                f"traces_masquees = true  # {vu} ({projet.masquage[0]}) ; {conf}",
                f"traces_masquees = true  # {vu} ({projet.masquage[0]}); {conf}",
            )
        )
    else:
        etat = (
            t("traces activées sans masquage", "tracing on without masking")
            if projet.traces
            else t("aucune trace configurée", "no tracing configured")
        )
        s.append(
            t(
                f"traces_masquees = false  # {vu} : {etat} ; {conf}",
                f"traces_masquees = false  # {vu}: {etat}; {conf}",
            )
        )

    # ------------------------------------------------------------ évaluation
    jeu = choisir_jeu(projet.evals)
    suites = suites_trouvees(projet)
    table: list[str] = []
    if jeu:
        autres = [e for e in projet.evals if e != jeu]
        table.append(
            f"jeu = {chaine(jeu)}  # {vu}"
            + (
                t(f" (aussi : {', '.join(autres[:3])})", f" (also: {', '.join(autres[:3])})")
                if autres
                else ""
            )
            + t(f" ; {conf}", f"; {conf}")
        )
        if projet.evals_en_ci:
            table.append(f"en_ci = true  # {vu} ({projet.evals_en_ci[0]})")
        else:
            # Un jeu déclaré sans `en_ci = true` dispense de LGA602 : ces lignes restent en commentaire.
            table = [f"# {ligne}" for ligne in table]
            table.append(
                t(
                    f"# en_ci = false  # {vu} : aucune CI ne lance d'évaluation ; {conf} "
                    "(déclarer le jeu avec en_ci = false dispense de LGA602, true l'exige)",
                    f"# en_ci = false  # {vu}: no CI job runs an evaluation; {conf} "
                    "(declaring the eval set with en_ci = false exempts it from LGA602, true requires it)",
                )
            )
    if suites:
        suite, taches = next(iter(suites.items()))
        aussi = ", ".join(list(suites)[1:4])
        table.append(
            f"suite = {chaine(suite)}  # "
            + t(f"{vu} : {taches} tâche(s) avec un Task.md", f"{vu}: {taches} task(s) with a Task.md")
            + (t(f" (aussi : {aussi})", f" (also: {aussi})") if len(suites) > 1 else "")
            + t(
                f" ; {conf} (LGA605 y cherche la ligne « Effet du contrat : <appel> »)",
                f"; {conf} (LGA605 looks there for the line `Contract effect: <call>`)",
            )
        )
    if not table:
        s += [
            "",
            t(
                f"# [{prefixe}contrat.evaluation] : aucun jeu d'évaluation trouvé ; {conf}.",
                f"# [{prefixe}contrat.evaluation]: no eval set found; {conf}.",
            ),
        ]
    elif all(ligne.startswith("#") for ligne in table):
        s += ["", f"# [{prefixe}contrat.evaluation]", *table]
    else:
        s += ["", f"[{prefixe}contrat.evaluation]", *table]
    if not suites:
        s.append(
            t(
                f'# suite = "evals/<suite>"  # {vu} : aucune tâche d\'évaluation trouvée '
                f"(evals/<suite>/tasks/<tâche>/Task.md) ; {conf} (LGA605 signale chaque effet déclaré "
                "approbation = true ou idempotent = false qu'aucun Task.md ne nomme)",
                f'# suite = "evals/<suite>"  # {vu}: no eval task found '
                f"(evals/<suite>/tasks/<task>/Task.md); {conf} (LGA605 reports every effect declared "
                "approbation = true or idempotent = false that no Task.md names)",
            )
        )

    # ------------------------------------------------------------ versions
    versions, source, _ = versions_epinglees(racine, projet.fichiers_dependances)
    if versions:
        s += [
            "",
            f"[{prefixe}contrat.versions]  # "
            + t(
                f"{vu} ({source}) ; lu, vérifié par aucune règle",
                f"{vu} ({source}); read, not checked by any rule",
            ),
        ]
        s += [f"{paquet} = {chaine(version)}" for paquet, version in sorted(versions.items())]
    else:
        s += [
            "",
            t(
                f"# [{prefixe}contrat.versions] : aucune version épinglée de langchain ou langgraph lisible "
                f"(fichier de verrouillage ou pyproject.toml) ; {conf}.",
                f"# [{prefixe}contrat.versions]: no pinned langchain or langgraph version readable "
                f"(lock file or pyproject.toml); {conf}.",
            ),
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
            t(
                f"{config.source} contient déjà un contrat : rien n'a été écrit. `lgpact contract` sans "
                "--write montre les écarts entre ce contrat et le code.",
                f"{config.source} already holds a contract: nothing was written. `lgpact contract` without "
                "--write shows where that contract and the code differ.",
            )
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
    agent = contrat.agent or Path(projet.racine).name
    s = [
        t(
            f"Contrat de « {agent} » ({config.source}) comparé au code",
            f"Contract of “{agent}” ({config.source}) compared with the code",
        ),
        "",
    ]
    if not (nouveaux or outils_nouveaux or disparus or cles_nouvelles or cles_disparues or suite_a_declarer):
        s.append(
            t(
                f"Aucun écart : {len(contrat.effets)} effet(s) déclaré(s), tous retrouvés dans le code ; aucun "
                "effet ni clé personnelle en plus.",
                f"No drift: {len(contrat.effets)} declared effect(s), all found in the code; no extra effect "
                "or personal-data key.",
            )
        )
    if nouveaux:
        s += [
            t(
                f"Effets nouveaux, dans le code mais absents du contrat ({len(nouveaux)}, LGA701) :",
                f"New effects, in the code but missing from the contract ({len(nouveaux)}, LGA701):",
            ),
            "",
        ]
        for e in nouveaux:
            s += [*bloc_effet(e, prefixe), ""]
    if outils_nouveaux:
        s += [
            t(
                f"Outils à effet de bord que le contrat ne déclare pas, ni par `outil` ni par leurs appels "
                f"({len(outils_nouveaux)}) :",
                f"Tools with side effects the contract does not declare, by `outil` or by their calls "
                f"({len(outils_nouveaux)}):",
            ),
            "",
        ]
        for o in outils_nouveaux:
            s += [*bloc_outil(o, prefixe), ""]
    if disparus:
        s.append(
            t(
                f"Effets disparus, déclarés mais introuvables dans le code ({len(disparus)}, LGA702) :",
                f"Missing effects, declared but not found in the code ({len(disparus)}, LGA702):",
            )
        )
        s += [f"  - {e.nom}" + (f" ({e.description})" if e.description else "") for e in disparus]
        s.append("")
    if cles_nouvelles:
        s.append(
            t(
                "Clés personnelles nouvelles, reconnues à leur nom mais absentes de "
                f"`cles_personnelles` ({len(cles_nouvelles)}) :",
                f"New personal-data keys, recognised by name but missing from `cles_personnelles` "
                f"({len(cles_nouvelles)}):",
            )
            if declarees is not None
            else t(
                "Le contrat ne déclare pas `cles_personnelles` (l'heuristique par nom s'applique) ; clés "
                f"reconnues ({len(cles_nouvelles)}) :",
                "The contract does not declare `cles_personnelles` (the name heuristic applies); keys "
                f"recognised ({len(cles_nouvelles)}):",
            )
        )
        s += [f"  + {nom} ({ou})" for nom, ou in cles_nouvelles]
        s.append("")
    if cles_disparues:
        s.append(
            t(
                f"Clés personnelles déclarées mais absentes de tout état lu ({len(cles_disparues)}) : ",
                f"Personal-data keys declared but absent from every state read ({len(cles_disparues)}): ",
            )
            + ", ".join(cles_disparues)
        )
        s.append("")
    if suite_a_declarer:
        s += [
            t(
                f"Tâches d'évaluation trouvées ({suites[suite_a_declarer]} dans `{suite_a_declarer}/tasks/`), "
                f"mais le contrat ne déclare pas la suite. À ajouter à `[{prefixe}contrat.evaluation]` :",
                f"Eval tasks found ({suites[suite_a_declarer]} in `{suite_a_declarer}/tasks/`), but the "
                f"contract does not declare the suite. Add to `[{prefixe}contrat.evaluation]`:",
            ),
            "",
            f"suite = {chaine(suite_a_declarer)}",
            "",
        ]
    if obs.non_lus:
        s.append(
            t(
                "Non lu par lgpact, donc absent de cette comparaison :",
                "Not read by lgpact, so left out of this comparison:",
            )
        )
        s += [f"  - {ligne}" for ligne in obs.non_lus]
    return "\n".join(s).rstrip("\n") + "\n"
