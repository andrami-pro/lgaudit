"""Interface en ligne de commande : lgpact check | diff | contract | migrate | rules | explain.

Code de sortie : 0 porte ouverte, 1 porte fermée, 2 erreur d'usage, 3 arrêt avant le verdict.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import os
import sys
import textwrap
import traceback
from pathlib import Path

from lgpact import __version__
from lgpact.catalogue import BLOQUANT, PAR_CODE, REGLES
from lgpact.config import Configuration, charger
from lgpact.langue import LANGUES, choisir, langue, t
from lgpact.modele import Projet
from lgpact.rapports import FORMATS, Resultat
from lgpact.regles import Constat, auditer, finaliser

SORTIE_OUVERTE, SORTIE_FERMEE, SORTIE_USAGE, SORTIE_PANNE = 0, 1, 2, 3


class ErreurUsage(Exception):
    pass


def noms(fr: str, en: str) -> tuple[str, str]:
    """Les deux noms d'une option, celui de la langue active en premier (l'aide affiche cet ordre).

    Les deux marchent toujours : la GitHub Action passe les noms français.
    """
    return (en, fr) if langue() == "en" else (fr, en)


def meta_fichier() -> str:
    return t("FICHIER", "FILE")


def options_config(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--config",
        metavar=meta_fichier(),
        help=t(
            "fichier de configuration (défaut : lgpact.toml ou pyproject.toml)",
            "configuration file (default: lgpact.toml or pyproject.toml)",
        ),
    )
    p.add_argument(
        *noms("--exclure", "--exclude"),
        dest="exclure",
        action="append",
        default=[],
        metavar=t("MOTIF", "PATTERN"),
        help=t("motif de chemin à exclure (répétable)", "path pattern to exclude (repeatable)"),
    )


def option_chemin(p: argparse.ArgumentParser, fr: str, en: str) -> None:
    p.add_argument("chemin", nargs="?", default=".", metavar=t("chemin", "path"), help=t(fr, en))


def options_communes(p: argparse.ArgumentParser) -> None:
    option_chemin(p, "dossier du projet audité (défaut : .)", "folder of the audited project (default: .)")
    p.add_argument(
        "--format",
        choices=sorted(FORMATS),
        default="terminal",
        help=t("format du rapport principal", "format of the main report"),
    )
    p.add_argument(
        *noms("--sortie", "--output"),
        dest="sortie",
        metavar=meta_fichier(),
        help=t("écrire le rapport principal dans ce fichier", "write the main report to this file"),
    )
    p.add_argument(
        *noms("--rapport", "--report"),
        dest="rapport",
        action="append",
        default=[],
        metavar=t("FORMAT=FICHIER", "FORMAT=FILE"),
        help=t(
            "rapport supplémentaire, ex. --rapport sarif=lgpact.sarif (répétable)",
            "extra report, e.g. --report sarif=lgpact.sarif (repeatable)",
        ),
    )
    options_config(p)
    p.add_argument(
        "--import",
        dest="importer",
        action="store_true",
        help=t(
            "compléter le modèle en important les graphes compilés (exécute le code du projet)",
            "complete the model by importing the compiled graphs (runs the project's code)",
        ),
    )
    p.add_argument(
        "--python",
        metavar="EXECUTABLE",
        help=t(
            "interpréteur du projet pour --import (défaut : .venv du projet)",
            "the project's interpreter for --import (default: the project's .venv)",
        ),
    )
    p.add_argument(
        *noms("--sans-reseau", "--no-network"),
        dest="sans_reseau",
        action="store_true",
        help=t(
            "ne pas interroger pip-audit (LGA501 « non vérifié »)",
            "do not query pip-audit (LGA501 reports “not checked”)",
        ),
    )
    p.add_argument(
        *noms("--sans-dependances", "--no-deps"),
        dest="sans_dependances",
        action="store_true",
        help=t("ne pas lancer la règle LGA501", "skip rule LGA501"),
    )


def analyseur() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lgpact",
        description=t(
            "Audit et porte de CI pour les projets LangGraph existants.",
            "Audit and CI gate for existing LangGraph projects.",
        ),
    )
    p.add_argument("--version", action="version", version=f"lgpact {__version__}")
    p.add_argument(
        "--lang",
        choices=LANGUES,
        help=t(
            "langue des messages, n'importe où dans la ligne (défaut : en, ou LGPACT_LANG)",
            "message language, anywhere on the command line (default: en, or LGPACT_LANG)",
        ),
    )
    sous = p.add_subparsers(dest="commande", required=True)
    check = sous.add_parser("check", help=t("auditer un projet", "audit a project"))
    options_communes(check)
    diff = sous.add_parser(
        "diff",
        help=t(
            "comparer deux révisions git (règles de compatibilité)",
            "compare two git revisions (compatibility rules)",
        ),
    )
    base = t("révision de référence (ex. origin/main)", "base revision (e.g. origin/main)")
    diff.add_argument("--base", required=True, metavar="REF", help=base)
    diff.add_argument(
        "--head",
        metavar="REF",
        help=t("révision comparée (défaut : arbre de travail)", "head revision (default: working tree)"),
    )
    diff.add_argument(
        "--gate",
        choices=["new", "all"],
        default="new",
        help=t(
            "ce qui ferme la porte : new, les constats bloquants que ce changement introduit (défaut) ; "
            "all, tout constat bloquant, y compris ceux déjà présents dans la base",
            "what closes the gate: new, the blocking findings this change adds (default); "
            "all, any blocking finding, including those already in the base",
        ),
    )
    diff.add_argument(
        *noms("--fils", "--threads"),
        dest="fils",
        metavar=t("BASE", "DATABASE"),
        help=t(
            "compter les fils en cours que ce changement perdrait, en lisant la base du checkpointer en "
            "lecture seule : fichier SQLite, adresse postgresql://, ou env:NOM pour la prendre dans une "
            "variable d'environnement",
            "count the running threads this change would lose, by reading the checkpointer database "
            "read-only: SQLite file, postgresql:// address, or env:NAME to take it from an environment "
            "variable",
        ),
    )
    options_communes(diff)
    contract = sous.add_parser(
        "contract",
        help=t(
            "proposer le contrat d'un projet existant, ou comparer le contrat au code",
            "propose a contract for an existing project, or check the contract against the code",
        ),
    )
    option_chemin(contract, "dossier du projet (défaut : .)", "project folder (default: .)")
    contract.add_argument(
        "--write",
        action="store_true",
        help=t(
            "ajouter le contrat proposé à lgpact.toml (refusé si un contrat existe déjà)",
            "add the proposed contract to lgpact.toml (refused if a contract already exists)",
        ),
    )
    options_config(contract)
    migrate = sous.add_parser(
        "migrate",
        help=t(
            "écrire la migration additive des nœuds et clés d'état disparus (LGA101, LGA102)",
            "write the additive migration for removed nodes and state keys (LGA101, LGA102)",
        ),
    )
    migrate.add_argument("--base", required=True, metavar="REF", help=base)
    migrate.add_argument(
        "--head",
        metavar="REF",
        help=t(
            "révision à migrer (défaut : arbre de travail)", "revision to migrate (default: working tree)"
        ),
    )
    option_chemin(migrate, "dossier du projet (défaut : .)", "project folder (default: .)")
    migrate.add_argument(
        *noms("--sortie", "--output"),
        dest="sortie",
        metavar=meta_fichier(),
        help=t("écrire le document dans ce fichier", "write the document to this file"),
    )
    options_config(migrate)
    regles = sous.add_parser("rules", help=t("lister les règles", "list the rules"))
    regles.add_argument(
        "--format",
        choices=["terminal", "markdown", "json"],
        default="terminal",
        help=t("format de la liste", "list format"),
    )
    explain = sous.add_parser("explain", help=t("explication longue d'une règle", "explain a rule in full"))
    explain.add_argument("code", help=t("code de règle, ex. LGA201", "rule code, e.g. LGA201"))
    return p


def gravite(code: str) -> str:
    """La gravité lisible ; la valeur machine (`bloquant`, `avertissement`) reste pour le JSON."""
    if langue() == "fr":
        return code
    return "blocking" if code == BLOQUANT else "warning"


def introuvable(racine: Path) -> ErreurUsage:
    return ErreurUsage(t(f"dossier introuvable : {racine}", f"folder not found: {racine}"))


# =========================================================================== exécution


def charger_config(args, racine: Path) -> Configuration:
    try:
        config = charger(racine, Path(args.config) if args.config else None)
    except (FileNotFoundError, ValueError) as erreur:
        raise ErreurUsage(str(erreur)) from erreur
    if config.erreurs:
        raise ErreurUsage("; ".join(config.erreurs))
    config.exclure += args.exclure
    return config


def revision_git(racine: Path) -> str:
    from lgpact.comparaison import ErreurGit, git

    try:
        rev = git(racine, "rev-parse", "--short", "HEAD").strip()
        modifie = bool(git(racine, "status", "--porcelain", "--", ".").strip())
    except (ErreurGit, OSError):
        return t("hors git", "not in git")
    return rev + (t(" + modifications", " + uncommitted changes") if modifie else "")


def lire(racine: Path, config: Configuration, args) -> tuple[Projet, list[str]]:
    from lgpact.projet import lire_projet

    projet = lire_projet(racine, config)
    limites: list[str] = []
    if args.importer:
        from lgpact.importation import completer

        limites += completer(projet, racine, args.python)
    return projet, limites


def constats_audit(projet: Projet, config: Configuration, args) -> list[Constat]:
    constats = auditer(projet, config)
    if not args.sans_dependances:
        from lgpact.dependances import verifier

        constats += verifier(projet, sans_reseau=args.sans_reseau)
    return constats


def fichier_defaut(projet: Projet) -> str:
    for candidat in ("pyproject.toml", "langgraph.json", "requirements.txt"):
        if (Path(projet.racine) / candidat).is_file():
            return candidat
    return projet.fichiers_python[0] if projet.fichiers_python else ""


def commande_check(args) -> Resultat:
    racine = Path(args.chemin)
    if not racine.is_dir():
        raise introuvable(racine)
    config = charger_config(args, racine)
    projet, limites = lire(racine, config, args)
    constats = finaliser(constats_audit(projet, config, args), config)
    return Resultat(
        projet,
        constats,
        nom=racine.resolve().name,
        revision=revision_git(racine),
        date=dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z"),
        limites=limites,
        fichier_defaut=fichier_defaut(projet),
        contrat=config.contrat is not None,
    )


def commande_diff(args) -> Resultat:
    from contextlib import ExitStack

    from lgpact.comparaison import ErreurGit, apparier, comparer, marquer_origines, revision
    from lgpact.projet import lire_projet

    racine = Path(args.chemin)
    if not racine.is_dir():
        raise introuvable(racine)
    config = charger_config(args, racine)
    limites: list[str] = []
    releve = bilan_fils = None
    if args.fils is not None:
        from lgpact.fils import ErreurFils, confronter, lire_fils

        try:
            releve = lire_fils(args.fils)
        except ErreurFils as erreur:
            raise ErreurUsage(str(erreur)) from erreur
    try:
        with ExitStack() as pile:
            if args.head:
                dossier_tete = pile.enter_context(revision(racine, args.head))
                if not args.config:
                    # La configuration (contrat et dérogations compris) est celle de la révision comparée.
                    config = charger_config(args, dossier_tete)
                tete = lire_projet(dossier_tete, config)
                nom_tete = args.head
            else:
                dossier_tete = racine
                tete, limites = lire(racine, config, args)
                nom_tete = revision_git(racine)
            audit_tete = auditer(tete, config)
            dossier_base = pile.enter_context(revision(racine, args.base))
            # La base est lue et auditée avec la configuration de la tête : un constat est « hérité »
            # quand les règles d'aujourd'hui le trouvent déjà dans le code d'hier.
            config_base = copy.deepcopy(config)
            base = lire_projet(dossier_base, config_base)
            audit_base = auditer(base, config_base)
            if not args.sans_dependances:
                from lgpact.dependances import verifier

                dependances = verifier(tete, sans_reseau=args.sans_reseau)
                audit_tete += dependances
                if memes_fichiers(
                    dossier_base, dossier_tete, base.fichiers_dependances, tete.fichiers_dependances
                ):
                    audit_base += copy.deepcopy(dependances)  # mêmes dépendances : mêmes avis de sécurité
                else:
                    audit_base += verifier(base, sans_reseau=args.sans_reseau)
            compatibilite = comparer(base, tete)
            if releve is not None:
                constats_fils, bilan_fils = confronter(releve, base, tete, apparier(base, tete)[0])
                compatibilite += constats_fils
            constats = finaliser(compatibilite + audit_tete, config)
            marquer_origines(constats, finaliser(audit_base, config_base), base, tete)
            tete.racine = str(racine.resolve())
    except ErreurGit as erreur:
        raise ErreurUsage(f"git : {erreur}") from erreur
    if args.importer:
        limites.append(
            t(
                "--import complète l'arbre de travail, pas la révision de référence : un constat sur un "
                "nœud lu seulement par l'import est marqué nouveau.",
                "--import completes the working tree, not the base revision: a finding on a node that "
                "only the import could read is marked new.",
            )
        )
    return Resultat(
        tete,
        constats,
        nom=racine.resolve().name,
        revision=nom_tete,
        date=dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z"),
        mode="comparaison",
        base=args.base,
        tete=args.head or "",
        limites=limites,
        fichier_defaut=fichier_defaut(tete),
        contrat=config.contrat is not None,
        porte="tous" if args.gate == "all" else "nouveaux",
        fils=bilan_fils,
    )


def memes_fichiers(base: Path, tete: Path, fichiers_base: list[str], fichiers_tete: list[str]) -> bool:
    """Les fichiers de dépendances sont identiques dans les deux révisions."""
    if sorted(fichiers_base) != sorted(fichiers_tete):
        return False
    try:
        return all((base / f).read_bytes() == (tete / f).read_bytes() for f in fichiers_base)
    except OSError:
        return False


def commande_contract(args) -> str:
    from lgpact import contrat
    from lgpact.projet import lire_projet

    racine = Path(args.chemin)
    if not racine.is_dir():
        raise introuvable(racine)
    config = charger_config(args, racine)
    projet = lire_projet(racine, config)
    if args.write:
        try:
            cible = contrat.ecrire(projet, config, racine, Path(args.config) if args.config else None)
        except contrat.ContratExistant as erreur:
            raise ErreurUsage(str(erreur)) from erreur
        return t(
            f"Contrat proposé écrit dans {cible}. À relire : chaque ligne « à confirmer par l'équipe », "
            "et les lignes laissées en commentaire.",
            f"Proposed contract written to {cible}. Review each line marked “to be confirmed by the "
            "team”, and the lines left commented out.",
        )
    if config.contrat is not None:
        return contrat.ecarts(projet, config).rstrip("\n")
    return contrat.proposer(projet, config, contrat.cible_ecriture(racine, None)[1]).rstrip("\n")


def commande_migrate(args) -> str:
    from lgpact.comparaison import ErreurGit, revision
    from lgpact.projet import lire_projet

    racine = Path(args.chemin)
    if not racine.is_dir():
        raise introuvable(racine)
    config = charger_config(args, racine)
    try:
        with revision(racine, args.base) as dossier_base:
            base = lire_projet(dossier_base, config)
            if args.head:
                with revision(racine, args.head) as dossier_tete:
                    if not args.config:  # comme `diff` : la configuration est celle de la révision migrée
                        config = charger_config(args, dossier_tete)
                    tete = lire_projet(dossier_tete, config)
                    tete.racine = str(racine.resolve())
                    return migrer(base, tete, dossier_base, dossier_tete, config, args)
            tete = lire_projet(racine, config)
            return migrer(base, tete, dossier_base, racine, config, args)
    except ErreurGit as erreur:
        raise ErreurUsage(f"git : {erreur}") from erreur


def migrer(base: Projet, tete: Projet, dossier_base: Path, dossier_tete: Path, config, args) -> str:
    from lgpact.migration import Migration

    return Migration(
        base, tete, dossier_base, dossier_tete, config, args.base, args.head or "", dt.date.today()
    ).markdown()


def ecrire_rapports(resultat: Resultat, args) -> None:
    principal = FORMATS[args.format](resultat)
    if args.sortie:
        Path(args.sortie).write_text(principal, encoding="utf-8")
    else:
        sys.stdout.write(principal if principal.endswith("\n") else principal + "\n")
    for demande in args.rapport:
        format_, _, fichier = demande.partition("=")
        if format_ not in FORMATS or not fichier:
            formats = ", ".join(sorted(FORMATS))
            raise ErreurUsage(
                t(
                    f"--rapport attend FORMAT=FICHIER avec FORMAT parmi {formats}",
                    f"--report expects FORMAT=FILE, with FORMAT one of {formats}",
                )
            )
        Path(fichier).write_text(FORMATS[format_](resultat), encoding="utf-8")


def commande_rules(args) -> str:
    if args.format == "json":
        import json

        return json.dumps(
            [
                {
                    "code": r.code,
                    "titre": r.titre,
                    "famille": r.famille,
                    "gravite": r.gravite,
                    "explication": r.courte,
                    "comparaison": r.comparaison,
                }
                for r in REGLES
            ],
            ensure_ascii=False,
            indent=2,
        )
    if args.format == "markdown":
        return regles_markdown()
    lignes = []
    for r in REGLES:
        marque = " (diff)" if r.comparaison else ""
        lignes.append(f"{r.code}  {gravite(r.gravite):<13} {r.famille:<21} {r.titre}{marque}")
    return "\n".join(lignes)


def regles_markdown() -> str:
    sortie = [
        t("# Règles de lgpact", "# lgpact rules"),
        "",
        t(
            "Document généré par `lgpact rules --format markdown` : ne pas modifier à la main.",
            "Generated by `lgpact rules --format markdown`: do not edit by hand.",
        ),
        "",
        t(
            "Gravité par défaut : *bloquant* ferme la porte, *avertissement* la laisse ouverte. Les deux se "
            "changent par règle dans la configuration (`[tool.lgpact.gravites]`).",
            "Default severity: *blocking* closes the gate, *warning* leaves it open. Both can be changed "
            "per rule in the configuration (`[tool.lgpact.gravites]`, values `bloquant` or "
            "`avertissement`).",
        ),
        "",
        t("| Code | Famille | Gravité | Titre |", "| Code | Family | Severity | Title |"),
        "|---|---|---|---|",
    ]
    for r in REGLES:
        sortie.append(
            f"| [{r.code}](#{r.code.lower()}) | {r.famille} | {gravite(r.gravite)} | {r.titre}"
            + (t(" *(comparaison)*", " *(diff only)*") if r.comparaison else "")
            + " |"
        )
    sortie.append("")
    for r in REGLES:
        sortie += [
            f"## {r.code}",
            "",
            t(
                f"**{r.titre}** · famille {r.famille} · gravité par défaut : {r.gravite}",
                f"**{r.titre}** · family {r.famille} · default severity: {gravite(r.gravite)}",
            )
            + (t(" · seulement dans `lgpact diff`", " · only in `lgpact diff`") if r.comparaison else ""),
            "",
            r.courte,
            "",
            r.longue,
            "",
            t(f"**Correction** : {r.correction}", f"**Fix**: {r.correction}"),
            "",
            t(
                f"**Pour le PO et le DPO** : {r.pour_po}",
                f"**For the product owner and the DPO**: {r.pour_po}",
            ),
            "",
        ]
    return "\n".join(sortie)


def commande_explain(args) -> str:
    code = args.code.upper()
    if code not in PAR_CODE:
        raise ErreurUsage(
            t(
                f"règle inconnue : {args.code} (voir `lgpact rules`)",
                f"unknown rule: {args.code} (see `lgpact rules`)",
            )
        )
    r = PAR_CODE[code]
    largeur = 92
    blocs = [
        f"{r.code} · {r.titre}",
        t(
            f"Famille : {r.famille} · gravité par défaut : {r.gravite}",
            f"Family: {r.famille} · default severity: {gravite(r.gravite)}",
        )
        + (t(" · comparaison seulement", " · diff only") if r.comparaison else ""),
        "",
        textwrap.fill(r.courte, largeur),
        "",
        textwrap.fill(r.longue, largeur),
        "",
        textwrap.fill(t("Correction : ", "Fix: ") + r.correction, largeur),
        "",
        textwrap.fill(
            t("Pour le PO et le DPO : ", "For the product owner and the DPO: ") + r.pour_po, largeur
        ),
    ]
    return "\n".join(blocs)


def extraire_langue(argv: list[str]) -> tuple[list[str], str]:
    """Retire `--lang X` (ou `--lang=X`) où qu'il soit, pour que l'aide elle-même soit dans la langue."""
    defaut = os.environ.get("LGPACT_LANG", "en")
    code, reste, i = defaut if defaut in LANGUES else "en", [], 0
    while i < len(argv):
        if argv[i] == "--lang" and i + 1 < len(argv):
            code, i = argv[i + 1], i + 2
            continue
        if argv[i].startswith("--lang="):
            code = argv[i].split("=", 1)[1]
        else:
            reste.append(argv[i])
        i += 1
    return reste, code


def main(argv: list[str] | None = None) -> int:
    argv, code = extraire_langue(list(sys.argv[1:] if argv is None else argv))
    if code not in LANGUES:
        print(f"lgpact: --lang must be one of {', '.join(LANGUES)}", file=sys.stderr)
        return SORTIE_USAGE
    choisir(code)
    args = analyseur().parse_args(argv)
    try:
        if args.commande in {"check", "diff"}:
            resultat = commande_check(args) if args.commande == "check" else commande_diff(args)
            ecrire_rapports(resultat, args)
            return SORTIE_FERMEE if resultat.fermee else SORTIE_OUVERTE
        if args.commande == "migrate":
            document = commande_migrate(args)
            if args.sortie:
                Path(args.sortie).write_text(document, encoding="utf-8")
            else:
                sys.stdout.write(document)
            return SORTIE_OUVERTE
        commandes = {"contract": commande_contract, "rules": commande_rules, "explain": commande_explain}
        print(commandes[args.commande](args))
        return SORTIE_OUVERTE
    except ErreurUsage as erreur:
        print(t(f"lgpact : {erreur}", f"lgpact: {erreur}"), file=sys.stderr)
        return SORTIE_USAGE
    except Exception as erreur:  # une panne n'est pas une porte fermée : 1 voudrait dire « constat bloquant »
        traceback.print_exc()
        print(
            t(
                f"lgpact : arrêt avant la fin ({erreur.__class__.__name__}), aucun verdict. Ni porte ouverte, "
                "ni porte fermée.",
                f"lgpact: stopped before finishing ({erreur.__class__.__name__}), no verdict. The gate is "
                "neither open nor closed.",
            ),
            file=sys.stderr,
        )
        return SORTIE_PANNE


if __name__ == "__main__":
    sys.exit(main())
