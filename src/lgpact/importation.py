"""Option --import : compléter le modèle statique en important les graphes compilés.

Exécute le code du projet audité (ADR 0003 : seulement à la demande de l'équipe), dans un
sous-processus et avec l'interpréteur du projet, pour lire `graph.get_graph()`.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

from lgpact.langue import t
from lgpact.modele import Arete, Projet

SCRIPT = r"""
import importlib.util, json, sys
racine, cibles = sys.argv[1], json.loads(sys.argv[2])
sys.path[:0] = [racine, racine + "/src"]
sortie = []
for fichier, variable in cibles:
    try:
        spec = importlib.util.spec_from_file_location("_lgpact_cible", racine + "/" + fichier)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        objet = getattr(module, variable)
        if callable(objet) and not hasattr(objet, "get_graph"):
            objet = objet()
        dessin = objet.get_graph()
        sortie.append({"fichier": fichier, "variable": variable,
                       "noeuds": list(dessin.nodes),
                       "aretes": [[a.source, a.target, bool(a.conditional)] for a in dessin.edges]})
    except Exception as erreur:
        sortie.append({"fichier": fichier, "variable": variable, "erreur": f"{type(erreur).__name__}: {erreur}"})
print(json.dumps(sortie))
"""


def cibles(projet: Projet, racine: Path) -> list[tuple[str, str]]:
    trouves: list[tuple[str, str]] = []
    config = racine / "langgraph.json"
    if config.is_file():
        try:
            graphes = json.loads(config.read_text(encoding="utf-8")).get("graphs", {})
        except (json.JSONDecodeError, OSError):
            graphes = {}
        for chemin in graphes.values():
            chemin = chemin.get("path", "") if isinstance(chemin, dict) else str(chemin)
            if ":" in chemin:
                fichier, variable = chemin.rsplit(":", 1)
                trouves.append((fichier.removeprefix("./"), variable))
    fichiers = {g.fichier for g in projet.graphes}
    for fichier in sorted(fichiers):
        try:
            arbre = ast.parse((racine / fichier).read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for instr in arbre.body:
            if (
                isinstance(instr, ast.Assign)
                and len(instr.targets) == 1
                and isinstance(instr.targets[0], ast.Name)
                and isinstance(instr.value, ast.Call)
                and ast.unparse(instr.value.func).endswith("compile")
            ):
                cible = (fichier, instr.targets[0].id)
                if cible not in trouves:
                    trouves.append(cible)
    return trouves


def completer(projet: Projet, racine: Path, python: str | None) -> list[str]:
    racine = racine.resolve()
    limites: list[str] = []
    a_lire = cibles(projet, racine)
    if not a_lire:
        return [
            t(
                "--import : aucun graphe compilé au niveau module ni dans langgraph.json ; rien à importer.",
                "--import: no compiled graph at module level or in langgraph.json; nothing to import.",
            )
        ]
    interpreteur = python or next(
        (str(p) for p in (racine / ".venv/bin/python", racine / "venv/bin/python") if p.exists()),
        sys.executable,
    )
    try:
        resultat = subprocess.run(
            [interpreteur, "-c", SCRIPT, str(racine), json.dumps(a_lire)],
            capture_output=True,
            text=True,
            timeout=120,
            cwd=racine,
        )
        lus = json.loads(resultat.stdout.strip().splitlines()[-1])
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError, IndexError) as erreur:
        return [
            t(
                f"--import : échec de l'import ({erreur.__class__.__name__}).",
                f"--import: import failed ({erreur.__class__.__name__}).",
            )
        ]
    for lu in lus:
        if "erreur" in lu:
            limites.append(
                t(
                    f"--import : {lu['fichier']}:{lu['variable']} non importé ({lu['erreur'][:160]}).",
                    f"--import: {lu['fichier']}:{lu['variable']} not imported ({lu['erreur'][:160]}).",
                )
            )
            continue
        graphes = [g for g in projet.graphes if g.fichier == lu["fichier"] and not g.sous_graphe] or [
            g for g in projet.graphes if g.fichier == lu["fichier"]
        ]
        if not graphes:
            continue
        g = graphes[0]
        connues = {(a.source, a.cible) for a in g.aretes}
        ajoutees = 0
        for source, cible, conditionnelle in lu["aretes"]:
            if (source, cible) in connues:
                continue
            for c in g.conditionnelles:
                if c.source == source and conditionnelle:
                    if cible not in c.destinations:
                        c.destinations.append(cible)
                    c.inconnu = False
                    break
            else:
                g.aretes.append(Arete(source, cible, 0, conditionnelle))
            ajoutees += 1
        manquants = [n for n in lu["noeuds"] if n not in g.noeuds and not n.startswith("__")]
        if manquants:
            limites.append(
                t(
                    f"--import : {g.nom} a des nœuds que la lecture statique n'a pas vus : {', '.join(manquants)}.",
                    f"--import: {g.nom} has nodes that static reading missed: {', '.join(manquants)}.",
                )
            )
        g.inconnu = g.inconnu and bool(manquants)
        limites.append(
            t(
                f"--import : {g.nom} complété par le graphe compilé ({ajoutees} arête(s) ajoutée(s)).",
                f"--import: {g.nom} completed from the compiled graph ({ajoutees} edge(s) added).",
            )
        )
    return limites
