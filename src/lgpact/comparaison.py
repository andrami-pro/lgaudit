"""Comparaison de deux versions d'un projet audité : règles de compatibilité LGA101 à LGA105.

Les deux révisions sont extraites avec `git archive` dans un dossier temporaire : l'arbre de travail
n'est jamais touché.
"""

from __future__ import annotations

import ast
import io
import subprocess
import tarfile
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from lgpact.modele import END, START, Endroit, Graphe, Projet
from lgpact.regles import Constat, constat


class ErreurGit(RuntimeError):
    pass


def git(racine: Path, *args: str) -> str:
    resultat = subprocess.run(["git", "-C", str(racine), *args], capture_output=True, text=False)
    if resultat.returncode != 0:
        raise ErreurGit(
            resultat.stderr.decode("utf-8", "replace").strip() or f"git {' '.join(args)} a échoué"
        )
    return resultat.stdout.decode("utf-8", "replace")


@contextmanager
def revision(chemin: Path, ref: str) -> Iterator[Path]:
    """Extrait le sous-dossier `chemin` du dépôt à la révision `ref` dans un dossier temporaire."""
    chemin = chemin.resolve()
    racine = Path(git(chemin, "rev-parse", "--show-toplevel").strip())
    prefixe = chemin.relative_to(racine).as_posix() if chemin != racine else ""
    git(racine, "rev-parse", "--verify", f"{ref}^{{commit}}")
    archive = subprocess.run(
        ["git", "-C", str(racine), "archive", "--format=tar", ref, *([prefixe] if prefixe else [])],
        capture_output=True,
    )
    if archive.returncode != 0:
        raise ErreurGit(archive.stderr.decode("utf-8", "replace").strip())
    with tempfile.TemporaryDirectory(prefix="lgpact-") as dossier:
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
            tar.extractall(dossier, filter="data")
        yield Path(dossier) / prefixe if prefixe else Path(dossier)


# =========================================================================== appariement des graphes


def apparier(base: Projet, tete: Projet) -> tuple[list[tuple[Graphe, Graphe]], list[Graphe]]:
    """Associe chaque graphe de la base à son équivalent dans la tête. Renvoie (paires, graphes disparus)."""
    restants = {g.ident: g for g in tete.graphes}
    paires: list[tuple[Graphe, Graphe]] = []
    orphelins: list[Graphe] = []
    for g in base.graphes:
        if g.ident in restants:
            paires.append((g, restants.pop(g.ident)))
        else:
            orphelins.append(g)
    encore: list[Graphe] = []
    for g in orphelins:
        meme_nom = [t for t in restants.values() if t.nom == g.nom]
        if len(meme_nom) == 1:
            paires.append((g, meme_nom[0]))
            del restants[meme_nom[0].ident]
        else:
            encore.append(g)
    if len(encore) == 1 and len(restants) == 1:
        paires.append((encore[0], next(iter(restants.values()))))
        encore = []
    return paires, encore


# =========================================================================== types


def membres(type_texte: str) -> set[str]:
    try:
        arbre = ast.parse(type_texte, mode="eval").body
    except SyntaxError:
        return {type_texte}
    return _membres(arbre)


def _membres(n: ast.AST) -> set[str]:
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
        return _membres(n.left) | _membres(n.right)
    if isinstance(n, ast.Subscript):
        nom = ast.unparse(n.value).split(".")[-1]
        if nom == "Optional":
            return _membres(n.slice) | {"None"}
        if nom == "Union":
            elts = n.slice.elts if isinstance(n.slice, ast.Tuple) else [n.slice]
            return set().union(*(_membres(e) for e in elts))
    if isinstance(n, ast.Constant) and n.value is None:
        return {"None"}
    return {ast.unparse(n).replace("typing.", "")}


def retrecit(ancien: str, nouveau: str) -> bool:
    if ancien == nouveau:
        return False
    a, b = membres(ancien), membres(nouveau)
    if b & {"Any", "object"}:
        return False
    return not a <= b


# =========================================================================== règles


def aretes_vers(g: Graphe) -> set[tuple[str, str]]:
    return {(s, c) for s, cibles in g.cibles(connues_seulement=True).items() for c in cibles}


def comparer(base: Projet, tete: Projet) -> list[Constat]:
    constats: list[Constat] = []
    paires, disparus = apparier(base, tete)
    for g in disparus:
        for nom, noeud in g.noeuds.items():
            constats.append(
                constat(
                    "LGA101",
                    f"Le graphe « {g.nom} » a disparu : son nœud « {nom} » n'existe plus pour les fils en cours.",
                    Endroit(noeud.fichier, noeud.ligne, noeud=nom, graphe=g.nom),
                    revision="base",
                )
            )
    for ancien, nouveau in paires:
        constats += comparer_graphes(ancien, nouveau)
    return constats


def comparer_graphes(ancien: Graphe, nouveau: Graphe) -> list[Constat]:
    constats: list[Constat] = []
    # Si la tête ajoute des nœuds de façon illisible, un nœud « disparu » existe peut-être encore.
    if not nouveau.inconnu:
        ajoutes = set(nouveau.noeuds) - set(ancien.noeuds)
        for nom in sorted(set(ancien.noeuds) - set(nouveau.noeuds)):
            noeud = ancien.noeuds[nom]
            renomme = [a for a in sorted(ajoutes) if meme_fonction(noeud, nouveau.noeuds[a])]
            suite = f" (renommé en « {renomme[0]} » ?)" if renomme else ""
            pause = (
                " Des fils peuvent être en pause sur ce nœud (interruption)."
                if nom in ancien.interruptions
                else ""
            )
            constats.append(
                constat(
                    "LGA101",
                    f"Le nœud « {nom} » a été supprimé ou renommé{suite}.{pause}",
                    Endroit(nouveau.fichier, nouveau.ligne, noeud=nom, graphe=nouveau.nom),
                    ancien_endroit=f"{noeud.fichier}:{noeud.ligne}",
                    renomme_en=renomme[0] if renomme else "",
                )
            )
    if ancien.etat and nouveau.etat and not ancien.etat.inconnu and not nouveau.etat.inconnu:
        constats += comparer_etats(ancien, nouveau)
    # LGA105 : arête retirée vers un nœud qui interrompt
    if not nouveau.inconnu:
        retirees = aretes_vers(ancien) - aretes_vers(nouveau)
        for source, cible in sorted(retirees):
            if (
                cible in ancien.interruptions
                and cible in nouveau.noeuds
                and (source in nouveau.noeuds or source == START)
            ):
                constats.append(
                    constat(
                        "LGA105",
                        f"L'arête « {source} » → « {cible} » a été retirée ; « {cible} » contient une interruption.",
                        Endroit(nouveau.fichier, nouveau.ligne, noeud=cible, graphe=nouveau.nom),
                        source=source,
                    )
                )
    return constats


def meme_fonction(avant, apres) -> bool:
    """Même fonction (même nom) ou même corps sous un autre nom."""
    a, b = avant.fonction, apres.fonction
    if a is None or b is None:
        return False
    return a.nom == b.nom or (bool(a.empreinte) and a.empreinte == b.empreinte)


def comparer_etats(ancien: Graphe, nouveau: Graphe) -> list[Constat]:
    constats: list[Constat] = []
    a, b = ancien.etat, nouveau.etat
    assert a is not None and b is not None
    ajoutees = set(b.cles) - set(a.cles)
    for nom in sorted(set(a.cles) - set(b.cles)):
        cle = a.cles[nom]
        semblables = [x for x in ajoutees if b.cles[x].type_texte == cle.type_texte]
        suite = f" (renommée en « {semblables[0]} » ?)" if len(semblables) == 1 else ""
        constats.append(
            constat(
                "LGA102",
                f"La clé d'état « {nom} » ({a.nom}) a été supprimée ou renommée{suite}.",
                Endroit(b.fichier, b.ligne, cle=nom, graphe=nouveau.nom),
                ancien_endroit=f"{a.fichier}:{cle.ligne}",
                renommee_en=semblables[0] if len(semblables) == 1 else "",
            )
        )
    for nom in sorted(set(a.cles) & set(b.cles)):
        avant, apres = a.cles[nom], b.cles[nom]
        endroit = Endroit(b.fichier, apres.ligne, cle=nom, graphe=nouveau.nom)
        if retrecit(avant.type_texte, apres.type_texte):
            constats.append(
                constat(
                    "LGA103",
                    f"Le type de « {nom} » passe de `{avant.type_texte}` à `{apres.type_texte}` : "
                    "des valeurs déjà sauvegardées peuvent ne plus être acceptées.",
                    endroit,
                    avant=avant.type_texte,
                    apres=apres.type_texte,
                )
            )
        if apres.obligatoire and not avant.obligatoire:
            constats.append(
                constat(
                    "LGA103",
                    f"La clé « {nom} » devient obligatoire : les fils sans cette clé échoueront.",
                    endroit,
                )
            )
        if avant.reducteur != apres.reducteur:
            de = f"`{avant.reducteur}`" if avant.reducteur else "aucun"
            vers = f"`{apres.reducteur}`" if apres.reducteur else "aucun"
            constats.append(
                constat(
                    "LGA104",
                    f"Le réducteur de « {nom} » change : {de} → {vers}.",
                    endroit,
                    avant=avant.reducteur,
                    apres=apres.reducteur,
                )
            )
    if b.genre in {"pydantic", "dataclass"}:
        for nom in sorted(ajoutees):
            if b.cles[nom].obligatoire:
                constats.append(
                    constat(
                        "LGA103",
                        f"La nouvelle clé « {nom} » est obligatoire et sans valeur par défaut : les "
                        "fils en cours ne l'ont pas.",
                        Endroit(b.fichier, b.cles[nom].ligne, cle=nom, graphe=nouveau.nom),
                    )
                )
    return constats


__all__ = ["END", "ErreurGit", "comparer", "revision"]
