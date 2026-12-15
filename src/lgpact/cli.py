"""Interface en ligne de commande : lgpact check | diff | contract | migrate | rules | explain.

Code de sortie : 0 porte ouverte, 1 porte fermée, 2 erreur d'usage.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import sys
import textwrap
from pathlib import Path

from lgpact import __version__
from lgpact.catalogue import PAR_CODE, REGLES
from lgpact.config import Configuration, charger
from lgpact.modele import Projet
from lgpact.rapports import FORMATS, Resultat
from lgpact.regles import Constat, auditer, finaliser

SORTIE_OUVERTE, SORTIE_FERMEE, SORTIE_USAGE = 0, 1, 2


class ErreurUsage(Exception):
    pass


def options_config(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--config",
        metavar="FICHIER",
        help="fichier de configuration (défaut : lgpact.toml ou pyproject.toml)",
    )
    p.add_argument(
        "--exclure",
        action="append",
        default=[],
        metavar="MOTIF",
        help="motif de chemin à exclure (répétable)",
    )


def options_communes(p: argparse.ArgumentParser) -> None:
    p.add_argument("chemin", nargs="?", default=".", help="dossier du projet audité (défaut : .)")
    p.add_argument(
        "--format", choices=sorted(FORMATS), default="terminal", help="format du rapport principal"
    )
    p.add_argument("--sortie", metavar="FICHIER", help="écrire le rapport principal dans ce fichier")
    p.add_argument(
        "--rapport",
        action="append",
        default=[],
        metavar="FORMAT=FICHIER",
        help="rapport supplémentaire, ex. --rapport sarif=lgpact.sarif (répétable)",
    )
    options_config(p)
    p.add_argument(
        "--import",
        dest="importer",
        action="store_true",
        help="compléter le modèle en important les graphes compilés (exécute le code du projet)",
    )
    p.add_argument(
        "--python",
        metavar="EXECUTABLE",
        help="interpréteur du projet pour --import (défaut : .venv du projet)",
    )
    p.add_argument(
        "--sans-reseau", action="store_true", help="ne pas interroger pip-audit (LGA501 « non vérifié »)"
    )
    p.add_argument("--sans-dependances", action="store_true", help="ne pas lancer la règle LGA501")


def analyseur() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lgpact",
        description="Audit et porte de CI pour les projets LangGraph existants.",
    )
    p.add_argument("--version", action="version", version=f"lgpact {__version__}")
    sous = p.add_subparsers(dest="commande", required=True)
    check = sous.add_parser("check", help="auditer un projet")
    options_communes(check)
    diff = sous.add_parser("diff", help="comparer deux révisions git (règles de compatibilité)")
    diff.add_argument("--base", required=True, metavar="REF", help="révision de référence (ex. origin/main)")
    diff.add_argument("--head", metavar="REF", help="révision comparée (défaut : arbre de travail)")
    diff.add_argument(
        "--gate",
        choices=["new", "all"],
        default="new",
        help="ce qui ferme la porte : new, les constats bloquants que ce changement introduit (défaut) ; "
        "all, tout constat bloquant, y compris ceux déjà présents dans la base",
    )
    options_communes(diff)
    contract = sous.add_parser(
        "contract", help="proposer le contrat d'un projet existant, ou comparer le contrat au code"
    )
    contract.add_argument("chemin", nargs="?", default=".", help="dossier du projet (défaut : .)")
    contract.add_argument(
        "--write",
        action="store_true",
        help="ajouter le contrat proposé à lgpact.toml (refusé si un contrat existe déjà)",
    )
    options_config(contract)
    migrate = sous.add_parser(
        "migrate", help="écrire la migration additive des nœuds et clés d'état disparus (LGA101, LGA102)"
    )
    migrate.add_argument(
        "--base", required=True, metavar="REF", help="révision de référence (ex. origin/main)"
    )
    migrate.add_argument("--head", metavar="REF", help="révision à migrer (défaut : arbre de travail)")
    migrate.add_argument("chemin", nargs="?", default=".", help="dossier du projet (défaut : .)")
    migrate.add_argument("--sortie", metavar="FICHIER", help="écrire le document dans ce fichier")
    options_config(migrate)
    regles = sous.add_parser("rules", help="lister les règles")
    regles.add_argument("--format", choices=["terminal", "markdown", "json"], default="terminal")
    explain = sous.add_parser("explain", help="explication longue d'une règle")
    explain.add_argument("code", help="code de règle, ex. LGA201")
    return p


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
        return "hors git"
    return rev + (" + modifications" if modifie else "")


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
        raise ErreurUsage(f"dossier introuvable : {racine}")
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

    from lgpact.comparaison import ErreurGit, comparer, marquer_origines, revision
    from lgpact.projet import lire_projet

    racine = Path(args.chemin)
    if not racine.is_dir():
        raise ErreurUsage(f"dossier introuvable : {racine}")
    config = charger_config(args, racine)
    limites: list[str] = []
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
            constats = finaliser(comparer(base, tete) + audit_tete, config)
            marquer_origines(constats, finaliser(audit_base, config_base), base, tete)
            tete.racine = str(racine.resolve())
    except ErreurGit as erreur:
        raise ErreurUsage(f"git : {erreur}") from erreur
    if args.importer:
        limites.append(
            "--import complète l'arbre de travail, pas la révision de référence : un constat sur un nœud "
            "lu seulement par l'import est marqué nouveau."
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
        raise ErreurUsage(f"dossier introuvable : {racine}")
    config = charger_config(args, racine)
    projet = lire_projet(racine, config)
    if args.write:
        try:
            cible = contrat.ecrire(projet, config, racine, Path(args.config) if args.config else None)
        except contrat.ContratExistant as erreur:
            raise ErreurUsage(str(erreur)) from erreur
        return (
            f"Contrat proposé écrit dans {cible}. À relire : chaque ligne « à confirmer par l'équipe », "
            "et les lignes laissées en commentaire."
        )
    if config.contrat is not None:
        return contrat.ecarts(projet, config).rstrip("\n")
    return contrat.proposer(projet, config, contrat.cible_ecriture(racine, None)[1]).rstrip("\n")


def commande_migrate(args) -> str:
    from lgpact.comparaison import ErreurGit, revision
    from lgpact.projet import lire_projet

    racine = Path(args.chemin)
    if not racine.is_dir():
        raise ErreurUsage(f"dossier introuvable : {racine}")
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
            raise ErreurUsage(
                f"--rapport attend FORMAT=FICHIER avec FORMAT parmi {', '.join(sorted(FORMATS))}"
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
        lignes.append(f"{r.code}  {r.gravite:<13} {r.famille:<21} {r.titre}{marque}")
    return "\n".join(lignes)


def regles_markdown() -> str:
    sortie = [
        "# Règles de lgpact",
        "",
        "Document généré par `lgpact rules --format markdown` : ne pas modifier à la main.",
        "",
        "Gravité par défaut : *bloquant* ferme la porte, *avertissement* la laisse ouverte. Les deux se "
        "changent par règle dans la configuration (`[tool.lgpact.gravites]`).",
        "",
        "| Code | Famille | Gravité | Titre |",
        "|---|---|---|---|",
    ]
    for r in REGLES:
        sortie.append(
            f"| [{r.code}](#{r.code.lower()}) | {r.famille} | {r.gravite} | {r.titre}"
            + (" *(comparaison)*" if r.comparaison else "")
            + " |"
        )
    sortie.append("")
    for r in REGLES:
        sortie += [
            f"## {r.code}",
            "",
            f"**{r.titre}** · famille {r.famille} · gravité par défaut : {r.gravite}"
            + (" · seulement dans `lgpact diff`" if r.comparaison else ""),
            "",
            r.courte,
            "",
            r.longue,
            "",
            f"**Correction** : {r.correction}",
            "",
            f"**Pour le PO et le DPO** : {r.pour_po}",
            "",
        ]
    return "\n".join(sortie)


def commande_explain(args) -> str:
    code = args.code.upper()
    if code not in PAR_CODE:
        raise ErreurUsage(f"règle inconnue : {args.code} (voir `lgpact rules`)")
    r = PAR_CODE[code]
    largeur = 92
    blocs = [
        f"{r.code} · {r.titre}",
        f"Famille : {r.famille} · gravité par défaut : {r.gravite}"
        + (" · comparaison seulement" if r.comparaison else ""),
        "",
        textwrap.fill(r.courte, largeur),
        "",
        textwrap.fill(r.longue, largeur),
        "",
        textwrap.fill("Correction : " + r.correction, largeur),
        "",
        textwrap.fill("Pour le PO et le DPO : " + r.pour_po, largeur),
    ]
    return "\n".join(blocs)


def main(argv: list[str] | None = None) -> int:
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
        print(f"lgpact : {erreur}", file=sys.stderr)
        return SORTIE_USAGE


if __name__ == "__main__":
    sys.exit(main())
