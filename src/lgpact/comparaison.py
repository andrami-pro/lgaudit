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

from lgpact.catalogue import BLOQUANT, PAR_CODE
from lgpact.config import sans_arguments
from lgpact.langue import t
from lgpact.modele import END, START, Endroit, Graphe, Projet
from lgpact.regles import Constat, constat


class ErreurGit(RuntimeError):
    pass


def git(racine: Path, *args: str) -> str:
    resultat = subprocess.run(["git", "-C", str(racine), *args], capture_output=True, text=False)
    if resultat.returncode != 0:
        raise ErreurGit(
            resultat.stderr.decode("utf-8", "replace").strip()
            or t(f"git {' '.join(args)} a échoué", f"git {' '.join(args)} failed")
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
    """Associe chaque graphe de la base à son équivalent dans la tête. Renvoie (paires, graphes disparus).

    Un graphe se reconnaît à son fichier, sa portée et sa variable (`ident`). Plusieurs fichiers peuvent
    définir un graphe du même nom (`agent_builder`) : le nom seul ne suffit jamais quand le fichier
    tranche. À défaut d'identité exacte, dans l'ordre : même fichier et même nom (par position), seul
    graphe déplacé du fichier (variable renommée), même nom dans un autre fichier s'il est unique des
    deux côtés (fichier déplacé), puis le dernier graphe restant de chaque côté.
    """
    restants = {g.ident: g for g in tete.graphes}
    liens: dict[str, Graphe] = {}
    orphelins: list[Graphe] = []

    def lier(ancien: Graphe, nouveau: Graphe) -> None:
        liens[ancien.ident] = nouveau
        del restants[nouveau.ident]
        if ancien in orphelins:
            orphelins.remove(ancien)

    for g in base.graphes:
        if g.ident in restants:
            lier(g, restants[g.ident])
        else:
            orphelins.append(g)
    for fichier, nom in dict.fromkeys((g.fichier, g.nom) for g in orphelins):
        anciens = sorted(
            (g for g in orphelins if (g.fichier, g.nom) == (fichier, nom)), key=lambda g: g.ligne
        )
        nouveaux = sorted(
            (t for t in restants.values() if (t.fichier, t.nom) == (fichier, nom)), key=lambda t: t.ligne
        )
        for ancien, nouveau in zip(anciens, nouveaux, strict=False):
            lier(ancien, nouveau)
    for fichier in dict.fromkeys(g.fichier for g in orphelins):
        anciens = [g for g in orphelins if g.fichier == fichier]
        nouveaux = [t for t in restants.values() if t.fichier == fichier]
        if len(anciens) == 1 and len(nouveaux) == 1:
            lier(anciens[0], nouveaux[0])
    for g in list(orphelins):
        meme_nom = [t for t in restants.values() if t.nom == g.nom]
        if len(meme_nom) == 1 and sum(1 for o in orphelins if o.nom == g.nom) == 1:
            lier(g, meme_nom[0])
    if len(orphelins) == 1 and len(restants) == 1:
        lier(orphelins[0], next(iter(restants.values())))
    paires = [(g, liens[g.ident]) for g in base.graphes if g.ident in liens]
    return paires, orphelins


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
    non_lus = {f.chemin for f in tete.illisibles}
    critiques = {f.chemin for f in tete.illisibles if f.critique}
    for f in base.illisibles:
        if f.critique and f.chemin not in non_lus:
            constats.append(
                constat(
                    "LGA003",
                    t(
                        f"Compatibilité non vérifiée : ce fichier n'a pas pu être lu dans la révision de base "
                        f"({f.raison}).",
                        f"Compatibility not checked: this file could not be read in the base revision "
                        f"({f.raison}).",
                    ),
                    Endroit(f.chemin),
                    valeur="base illisible",
                )
            )
    for g in disparus:
        if g.fichier in critiques:
            continue  # le graphe n'a pas disparu : son fichier n'a pas pu être lu, LGA003 ferme la porte
        for nom, noeud in g.noeuds.items():
            constats.append(
                constat(
                    "LGA101",
                    t(
                        f"Le graphe « {g.nom} » a disparu : son nœud « {nom} » n'existe plus pour les fils en cours.",
                        f"Graph “{g.nom}” was removed: its node “{nom}” no longer exists for running threads.",
                    ),
                    Endroit(noeud.fichier, noeud.ligne, noeud=nom, graphe=g.nom),
                    revision="base",
                    graphe_base=g.ident,
                )
            )
    for ancien, nouveau in paires:
        propres = comparer_graphes(ancien, nouveau)
        for c in propres:
            # Le nom d'un graphe n'est pas unique dans un projet : son identité suit le constat.
            c.details.update(graphe_ident=nouveau.ident, graphe_base=ancien.ident)
        constats += propres
    return constats


def noeuds_renommes(ancien: Graphe, nouveau: Graphe) -> dict[str, str]:
    """Les nœuds disparus qu'un nœud ajouté remplace : ancien nom -> nouveau nom.

    Un nœud est « renommé » quand un nœud ajouté exécute la même fonction (même nom, ou même corps
    sous un autre nom). C'est la seule déduction de renommage : `diff`, `migrate` et l'origine des
    constats (nouveau ou hérité) la partagent.
    """
    ajoutes = sorted(set(nouveau.noeuds) - set(ancien.noeuds))
    renommes: dict[str, str] = {}
    for nom in sorted(set(ancien.noeuds) - set(nouveau.noeuds)):
        candidats = [a for a in ajoutes if meme_fonction(ancien.noeuds[nom], nouveau.noeuds[a])]
        if candidats:
            renommes[nom] = candidats[0]
    return renommes


def comparer_graphes(ancien: Graphe, nouveau: Graphe) -> list[Constat]:
    constats: list[Constat] = []
    # Si la tête ajoute des nœuds de façon illisible, un nœud « disparu » existe peut-être encore.
    if not nouveau.inconnu:
        renommes = noeuds_renommes(ancien, nouveau)
        for nom in sorted(set(ancien.noeuds) - set(nouveau.noeuds)):
            noeud = ancien.noeuds[nom]
            renomme = [renommes[nom]] if nom in renommes else []
            suite = (
                t(f" (renommé en « {renomme[0]} » ?)", f" (renamed to “{renomme[0]}”?)") if renomme else ""
            )
            pause = (
                t(
                    " Des fils peuvent être en pause sur ce nœud (interruption).",
                    " Threads may be paused on this node (interrupt).",
                )
                if nom in ancien.interruptions
                else ""
            )
            if noeud.nom_suppose:
                continue  # « n » dans `for n in ...` : ce n'est pas un nom de nœud
            constats.append(
                constat(
                    "LGA101",
                    t(
                        f"Le nœud « {nom} » a été supprimé ou renommé{suite}.{pause}",
                        f"Node “{nom}” was removed or renamed{suite}.{pause}",
                    ),
                    Endroit(nouveau.fichier, nouveau.ligne, noeud=nom, graphe=nouveau.nom),
                    ancien_endroit=f"{noeud.fichier}:{noeud.ligne}",
                    renomme_en=renomme[0] if renomme else "",
                )
            )
    constats += noeuds_non_verifies(ancien, nouveau)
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
                        t(
                            f"L'arête « {source} » → « {cible} » a été retirée ; « {cible} » contient une "
                            "interruption.",
                            f"Edge “{source}” → “{cible}” was removed; “{cible}” contains an interrupt.",
                        ),
                        Endroit(nouveau.fichier, nouveau.ligne, noeud=cible, graphe=nouveau.nom),
                        source=source,
                    )
                )
    return constats


def noeuds_non_verifies(ancien: Graphe, nouveau: Graphe) -> list[Constat]:
    """LGA003 quand LGA101 ne peut pas conclure : une des deux révisions du graphe n'est lue qu'en partie.

    Si c'est la tête, la base avait des nœuds qu'on ne retrouve pas : un fil en pause peut être perdu,
    et la porte se ferme. Si c'est la base, rien ne dit que le changement retire un nœud : avertissement.
    """
    absents = [n for n in ancien.noeuds if n not in nouveau.noeuds]
    connus = [n for n in absents if not ancien.noeuds[n].nom_suppose]
    if nouveau.inconnu and connus:
        pauses = [n for n in connus if n in ancien.interruptions]
        noms = ", ".join(f"« {n} »" for n in connus)
        names = ", ".join(f"“{n}”" for n in connus)
        c = constat(
            "LGA003",
            t(
                f"Compatibilité non vérifiée : le graphe « {nouveau.nom} » n'est plus lisible en entier, et "
                f"lgpact n'y retrouve pas {noms}. Si un de ces nœuds a été renommé ou supprimé, les fils en "
                "cours sont perdus.",
                f"Compatibility not checked: graph “{nouveau.nom}” can no longer be read in full, and lgpact "
                f"cannot find {names} in it. If one of these nodes was renamed or removed, running threads "
                "are lost.",
            )
            + (
                t(
                    f" Des fils peuvent être en pause sur : {', '.join(pauses)}.",
                    f" Threads may be paused on: {', '.join(pauses)}.",
                )
                if pauses
                else ""
            ),
            Endroit(nouveau.fichier, nouveau.ligne, graphe=nouveau.nom),
            valeur="comparaison",
            absents=connus,
        )
        c.gravite = BLOQUANT
    elif len(absents) > len(connus):
        c = constat(
            "LGA003",
            t(
                f"Compatibilité non vérifiée : dans la révision de base, les nœuds de « {ancien.nom} » n'ont "
                "pas tous pu être lus.",
                f"Compatibility not checked: in the base revision, not all nodes of “{ancien.nom}” could be "
                "read.",
            ),
            Endroit(nouveau.fichier, nouveau.ligne, graphe=nouveau.nom),
            valeur="comparaison",
        )
    else:
        return []
    c.correction = t(
        "Écrire les noms de nœuds en clair dans `add_node` et `add_edge`, ou vérifier à la main que les noms "
        "n'ont pas changé et poser une dérogation LGA003 justifiée sur ce graphe.",
        "Write node names as literals in `add_node` and `add_edge`, or check by hand that the names did not "
        "change and add a justified LGA003 waiver on this graph.",
    )
    return [c]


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
    retirees = set(a.cles) - set(b.cles)
    for nom in sorted(retirees):
        cle = a.cles[nom]
        semblables = [x for x in ajoutees if b.cles[x].type_texte == cle.type_texte]
        suite = (
            t(f" (renommée en « {semblables[0]} » ?)", f" (renamed to “{semblables[0]}”?)")
            if len(semblables) == 1
            else ""
        )
        constats.append(
            constat(
                "LGA102",
                t(
                    f"La clé d'état « {nom} » ({a.nom}) a été supprimée ou renommée{suite}.",
                    f"State key “{nom}” ({a.nom}) was removed or renamed{suite}.",
                ),
                Endroit(b.fichier, b.ligne, cle=nom, graphe=nouveau.nom),
                ancien_endroit=f"{a.fichier}:{cle.ligne}",
                renommee_en=semblables[0] if len(semblables) == 1 else "",
            )
        )
        # Une clé retirée est inoffensive ; une clé renommée perd la valeur des fils en cours.
        if len(semblables) == 1 and sum(a.cles[x].type_texte == cle.type_texte for x in retirees) == 1:
            constats[-1].gravite = BLOQUANT
    for nom in sorted(set(a.cles) & set(b.cles)):
        avant, apres = a.cles[nom], b.cles[nom]
        endroit = Endroit(b.fichier, apres.ligne, cle=nom, graphe=nouveau.nom)
        if retrecit(avant.type_texte, apres.type_texte):
            constats.append(
                constat(
                    "LGA103",
                    t(
                        f"Le type de « {nom} » passe de `{avant.type_texte}` à `{apres.type_texte}` : "
                        "des valeurs déjà sauvegardées peuvent ne plus être acceptées.",
                        f"The type of “{nom}” changes from `{avant.type_texte}` to `{apres.type_texte}`: "
                        "values already saved may no longer be accepted.",
                    ),
                    endroit,
                    avant=avant.type_texte,
                    apres=apres.type_texte,
                )
            )
        if apres.obligatoire and not avant.obligatoire:
            constats.append(
                constat(
                    "LGA103",
                    t(
                        f"La clé « {nom} » devient obligatoire : les fils sans cette clé échoueront.",
                        f"Key “{nom}” becomes required: threads without this key will fail.",
                    ),
                    endroit,
                )
            )
        if avant.reducteur != apres.reducteur:
            de = f"`{avant.reducteur}`" if avant.reducteur else t("aucun", "none")
            vers = f"`{apres.reducteur}`" if apres.reducteur else t("aucun", "none")
            constats.append(
                constat(
                    "LGA104",
                    t(
                        f"Le réducteur de « {nom} » change : {de} → {vers}.",
                        f"The reducer of “{nom}” changes: {de} → {vers}.",
                    ),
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
                        t(
                            f"La nouvelle clé « {nom} » est obligatoire et sans valeur par défaut : les "
                            "fils en cours ne l'ont pas.",
                            f"New key “{nom}” is required and has no default: running threads do not "
                            "have it.",
                        ),
                        Endroit(b.fichier, b.cles[nom].ligne, cle=nom, graphe=nouveau.nom),
                    )
                )
    return constats


# =========================================================================== nouveau ou hérité

DISCRIMINANTS = ("outil", "appel", "classe", "valeur", "regle", "paquet", "empreinte")


def _discriminant(c: Constat) -> str:
    """Ce qui distingue deux constats de la même règle au même endroit, sans numéro de ligne."""
    for cle in DISCRIMINANTS:
        valeur = c.details.get(cle)
        if isinstance(valeur, str) and valeur:
            return sans_arguments(valeur)
    cles = c.details.get("cles")
    return ",".join(sorted(cles)) if isinstance(cles, list) else ""


def _noms(c: Constat) -> set[str]:
    """Les noms de nœud du constat : le sien, et ceux que la même fonction porte aussi (alias)."""
    cycle = c.details.get("noeuds", [])  # LGA401, LGA405 : la boucle entière, quel que soit le nœud cité
    return {n for n in [c.endroit.noeud, *c.details.get("alias", []), *cycle] if n}


def marquer_origines(
    tete: list[Constat], base: list[Constat], projet_base: Projet, projet_tete: Projet
) -> None:
    """Marque chaque constat de la tête « nouveau » ou « herite » (déjà présent dans la base).

    Deux constats sont le même quand ils ont la même règle, le même fichier, le même nœud (ou l'un
    de ses noms : un nœud renommé ou gardé sous son ancien nom reste le même), la même clé et le
    même appel. Le numéro de ligne ne compte pas. Un constat de compatibilité (LGA1xx) est nouveau
    par définition. Un constat qui bloque dans la tête alors qu'il ne bloquait pas dans la base
    (avertissement, ou dérogation retirée par le code) est nouveau : c'est ce changement qui le
    rend bloquant.
    """
    paires, _ = apparier(projet_base, projet_tete)
    renommes: dict[tuple[str, str], str] = {}
    deplaces: dict[str, str] = {}
    for ancien, nouveau in paires:
        if ancien.fichier != nouveau.fichier:
            deplaces[ancien.fichier] = nouveau.fichier
        for avant, apres in noeuds_renommes(ancien, nouveau).items():
            for fichier in {ancien.fichier, ancien.noeuds[avant].fichier}:
                renommes[(fichier, avant)] = apres
    connus: dict[tuple, list[dict]] = {}
    for c in base:
        fichier = c.endroit.fichier
        noms = {renommes.get((fichier, n), n) for n in _noms(c)}
        cle = (c.code, deplaces.get(fichier, fichier), c.endroit.cle, _discriminant(c))
        connus.setdefault(cle, []).append({"noms": noms, "bloque": c.bloque, "pris": False})
    for c in tete:
        if PAR_CODE[c.code].comparaison:
            c.origine = "nouveau"
            continue
        noms = _noms(c)
        cle = (c.code, c.endroit.fichier, c.endroit.cle, _discriminant(c))
        candidats = [
            x for x in connus.get(cle, []) if not x["pris"] and (noms & x["noms"] or not (noms or x["noms"]))
        ]
        # D'abord un constat de même gravité : un bloquant hérité ne « couvre » pas un avertissement.
        candidats.sort(key=lambda x: x["bloque"] != c.bloque)
        if not candidats:
            c.origine = "nouveau"
            continue
        candidats[0]["pris"] = True
        aggrave = c.bloque and not candidats[0]["bloque"]
        c.origine = "nouveau" if aggrave else "herite"
        if aggrave:
            c.details["aggrave"] = True


__all__ = ["END", "ErreurGit", "apparier", "comparer", "marquer_origines", "noeuds_renommes", "revision"]
