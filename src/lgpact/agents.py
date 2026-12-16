"""Les agents préfabriqués : `create_agent`, `create_react_agent`, `create_deep_agent`.

Ces fabriques compilent elles-mêmes leur graphe : il n'y a ni nœud ni arête à lire, seulement des
arguments. Ce module lit ceux dont dépend une validation humaine :

- les outils (`tools=[…]`, fonctions simples comprises) et ce que fait leur corps ;
- l'approbation (`HumanInTheLoopMiddleware(interrupt_on=…)`, `interrupt_on=` de deepagents,
  `interrupt_before` / `interrupt_after`) ;
- le checkpointer, et qui appelle l'agent : un sous-agent exécuté dans un outil ou un nœud hérite du
  checkpointer de l'agent qui l'appelle (vérifié avec langchain 1.7.0 et LangGraph 1.3.3).

Ce qui ne se lit pas est gardé dans `non_lu` : LGA003 le dit, aucune règle ne le devine.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from lgpact.extraction import (
    FONCTIONS,
    Index,
    Module,
    Portee,
    analyser_fonction,
    carte_parents,
    classer_checkpointer,
    cle_depliee,
    constante,
    est_test,
    fonction_appelee,
    module_de_l_alias,
    texte,
)
from lgpact.langue import t
from lgpact.modele import AgentPrefabrique, Checkpointer, Fonction, Outil, Projet, SousAgent
from lgpact.outils import _outil_construit, _par_variable, definitions

PROFONDEUR = 6
# Middleware de langchain et de deepagents qui n'approuvent rien, n'interrompent pas et n'ajoutent pas d'outil.
MIDDLEWARE_NEUTRES = {
    "ContextEditingMiddleware",
    "MemoryMiddleware",
    "ModelCallLimitMiddleware",
    "ModelFallbackMiddleware",
    "ModelRefusalMiddleware",
    "ModelRetryMiddleware",
    "ModelRouterMiddleware",
    "PIIMiddleware",
    "SummarizationMiddleware",
    "ToolCallLimitMiddleware",
    "ToolErrorMiddleware",
    "ToolRetryMiddleware",
    "LLMToolSelectorMiddleware",
    "UnsupportedContentMiddleware",
}
# Ceux qui ajoutent des outils aux noms connus.
MIDDLEWARE_OUTILS = {
    "TodoListMiddleware": {"write_todos"},
    "FilesystemFileSearchMiddleware": {"glob_search", "grep_search"},
    "FilesystemMiddleware": {
        "ls",
        "read_file",
        "write_file",
        "edit_file",
        "delete",
        "glob",
        "grep",
        "execute",
    },
}
OUTILS_DEEPAGENTS = MIDDLEWARE_OUTILS["FilesystemMiddleware"] | {"task", "write_todos"}
PAQUETS_MIDDLEWARE = ("langchain", "deepagents")
MUTATIONS = {"append", "extend", "insert", "remove", "pop", "clear", "update", "setdefault", "add"}
EXECUTIONS = {
    "invoke",
    "ainvoke",
    "stream",
    "astream",
    "stream_events",
    "astream_events",
    "batch",
    "abatch",
}
ENVELOPPES = {"with_config", "with_retry", "with_types", "bind"}
DELEGATIONS = {"add_node", "create_supervisor", "create_swarm", "CompiledSubAgent", "create_deep_agent"}


def _source(module: Module, nom_pointe: str) -> str:
    racine = nom_pointe.split(".")[0]
    return module.imports.get(racine, ("", ""))[0] or module.modules_importes.get(racine, "")


def _original(module: Module, nom: str) -> str:
    """Le nom d'origine d'un import renommé (`import HumanInTheLoopMiddleware as HITL`)."""
    if "." in nom:
        return nom.split(".")[-1]
    return module.imports.get(nom, ("", nom))[1]


# =========================================================================== valeurs


def _modifiee(nom: str, module: Module) -> bool:
    """La liste ou le dictionnaire change après son affectation (`tools.append(x)`, `tools += […]`)."""
    for n in ast.walk(module.arbre):
        if isinstance(n, ast.AugAssign) and texte(n.target).split("[")[0] == nom:
            return True
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr in MUTATIONS
            and texte(n.func.value) == nom
        ):
            return True
        if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store | ast.Del) and texte(n.value) == nom:
            return True
    return False


def _valeur(expr: ast.AST, portee: Portee, index: Index) -> tuple[ast.AST, Portee] | None:
    """L'unique valeur d'un nom, dans ce module ou dans celui dont il est importé ; None si elle varie."""
    if not isinstance(expr, ast.Name):
        return None
    p: Portee | None = portee
    while p is not None:
        valeurs = p.affectations().get(expr.id)
        if valeurs:
            unique = len(valeurs) == 1 and not _modifiee(expr.id, p.module)
            return (valeurs[0], p) if unique else None
        if expr.id in p.parametres:
            return None
        p = p.parent
    suite = index.importe(portee.module, expr.id)
    if suite and suite[0] is not None and suite[1]:
        module, nom = suite
        ailleurs = Portee(module, "<module>", module.arbre.body)
        valeurs = ailleurs.affectations().get(nom)
        if valeurs and len(valeurs) == 1 and not _modifiee(nom, module):
            return valeurs[0], ailleurs
    return None


# =========================================================================== outils


@dataclass
class _Outils:
    """Les outils lus dans une liste ; `raisons` dit pourquoi elle n'est pas complète."""

    lus: dict[str, Outil] = field(default_factory=dict)
    raisons: list[str] = field(default_factory=list)

    def ajouter(self, autre: _Outils) -> None:
        for nom, outil in autre.lus.items():
            self.lus.setdefault(nom, outil)
        self.raisons += autre.raisons


def _sans_repli(expr: ast.AST | None) -> ast.AST | None:
    """`outils or None`, `outils or []` : la valeur lue est `outils`."""
    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or) and len(expr.values) == 2:
        repli = expr.values[1]
        vide = isinstance(repli, ast.List | ast.Tuple) and not repli.elts
        if vide or (isinstance(repli, ast.Constant) and repli.value is None):
            return expr.values[0]
    return expr


class Lecteur:
    """Lit les agents préfabriqués d'un projet."""

    def __init__(self, projet: Projet, index: Index):
        self.projet = projet
        self.index = index
        self._analyses: dict[int, Fonction] = {}
        self._parents: dict[str, dict[ast.AST, ast.AST]] = {}
        self._executees: set[int] | None = None
        self._methodes_appelees: set[str] = set()
        self.fonctions_outils: set[int] = {id(d.definition) for d in definitions(index) if d.definition}

    def parents(self, module: Module) -> dict[ast.AST, ast.AST]:
        if module.chemin not in self._parents:
            self._parents[module.chemin] = carte_parents(module.arbre)
        return self._parents[module.chemin]

    def portee_de(self, module: Module, noeud: ast.AST) -> Portee:
        for portee, appel in self.index.appels(module):
            if appel is noeud:
                return portee
        return Portee(module, "<module>", module.arbre.body)

    # ----------------------------------------------------------------------- outils

    def _outil(
        self, nom: str, module: Module, ligne: int, variable: str, definition: ast.AST | None
    ) -> Outil:
        fonction = None
        if isinstance(definition, FONCTIONS):
            if id(definition) not in self._analyses:
                portee = Portee(module, "<module>", module.arbre.body)
                self._analyses[id(definition)] = analyser_fonction(
                    definition, module, portee, self.index, nom=nom
                )
            fonction = self._analyses[id(definition)]
            self.fonctions_outils.add(id(definition))
        return Outil(nom, module.chemin, ligne, variable, fonction)

    def outils(self, expr: ast.AST | None, portee: Portee, profondeur: int = 0) -> _Outils:
        resultat = _Outils()
        expr = _sans_repli(expr)
        if expr is None or (isinstance(expr, ast.Constant) and expr.value is None):
            return resultat
        if profondeur <= PROFONDEUR:
            if isinstance(expr, ast.List | ast.Tuple | ast.Set):
                for element in expr.elts:
                    resultat.ajouter(self.outils(element, portee, profondeur + 1))
                return resultat
            if isinstance(expr, ast.Starred):
                return self.outils(expr.value, portee, profondeur + 1)
            if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
                resultat.ajouter(self.outils(expr.left, portee, profondeur + 1))
                resultat.ajouter(self.outils(expr.right, portee, profondeur + 1))
                return resultat
            if isinstance(expr, ast.Call):
                nom_appel = texte(expr.func).split(".")[-1]
                if nom_appel in {"ToolNode", "list", "tuple"} and len(expr.args) == 1:
                    return self.outils(expr.args[0], portee, profondeur + 1)
                construit = _outil_construit(expr, portee.module, self.index)
                if construit is not None and construit[0]:
                    nom, definition = construit
                    module = self._module_de(definition) or portee.module
                    resultat.lus[nom] = self._outil(nom, module, expr.lineno, "", definition)
                    return resultat
            if isinstance(expr, ast.Name | ast.Attribute):
                outil = self._outil_nomme(expr, portee)
                if outil is not None:
                    resultat.lus[outil.nom] = outil
                    return resultat
                suite = _valeur(expr, portee, self.index)
                if suite is not None:
                    return self.outils(suite[0], suite[1], profondeur + 1)
        resultat.raisons.append(texte(expr))
        return resultat

    def _module_de(self, definition: ast.AST | None) -> Module | None:
        for module in self.index.modules:
            if definition is not None and definition in module.fonctions.values():
                return module
        return None

    def _outil_nomme(self, expr: ast.Name | ast.Attribute, portee: Portee) -> Outil | None:
        if isinstance(expr, ast.Attribute):
            module = (
                module_de_l_alias(portee.module, expr.value.id) if isinstance(expr.value, ast.Name) else None
            )
            if module is None:
                return None
            portee, nom = Portee(module, "<module>", module.arbre.body), expr.attr
        else:
            nom = expr.id
        d = _par_variable(self.index, portee.module, nom)
        if d is not None:
            return None if d.schema else self._outil(d.nom, d.module, d.ligne, d.variable, d.definition)
        trouve = portee.chercher_fonction(nom)  # une fonction simple : son nom est celui de l'outil
        if trouve and isinstance(trouve[1], FONCTIONS):
            module, definition, _ = trouve
            if definition.decorator_list:
                return None  # un décorateur inconnu peut changer le nom ou le corps
            return self._outil(definition.name, module, definition.lineno, nom, definition)
        return None

    # ----------------------------------------------------------------------- approbation

    def approbations(
        self, expr: ast.AST | None, portee: Portee, profondeur: int = 0
    ) -> tuple[dict[str, bool], bool]:
        """`interrupt_on` : (outil -> une validation est demandée, dictionnaire lu en entier)."""
        if expr is None or (isinstance(expr, ast.Constant) and expr.value is None):
            return {}, True
        if profondeur > PROFONDEUR:
            return {}, False
        if isinstance(expr, ast.Dict):
            lues: dict[str, bool] = {}
            complet = True
            for cle, valeur in zip(expr.keys, expr.values, strict=True):
                if cle is None:  # `**communes`
                    autres, entier = self.approbations(valeur, portee, profondeur + 1)
                    lues.update(autres)
                    complet = complet and entier
                    continue
                nom = self._nom_d_outil(cle, portee)
                demande = self._demande(valeur, portee)
                if nom is None or demande is None:
                    complet = False
                    continue
                lues[nom] = demande
            return lues, complet
        if isinstance(expr, ast.DictComp) and len(expr.generators) == 1:
            # `{outil.name: True for outil in outils}`
            g = expr.generators[0]
            if not g.ifs and isinstance(g.target, ast.Name) and texte(expr.key) == f"{g.target.id}.name":
                source = self.outils(g.iter, portee)
                demande = self._demande(expr.value, portee)
                if demande is not None:
                    return dict.fromkeys(source.lus, demande), not source.raisons
            return {}, False
        suite = _valeur(expr, portee, self.index)
        return self.approbations(suite[0], suite[1], profondeur + 1) if suite else ({}, False)

    def _nom_d_outil(self, cle: ast.AST, portee: Portee) -> str | None:
        valeur = constante(cle, portee.constantes())
        if isinstance(valeur, str):
            return valeur
        if (
            isinstance(cle, ast.Attribute)
            and cle.attr in {"name", "__name__"}
            and isinstance(cle.value, ast.Name | ast.Attribute)
        ):
            outil = self._outil_nomme(cle.value, portee)
            return outil.nom if outil else None
        return None

    def _demande(self, valeur: ast.AST, portee: Portee) -> bool | None:
        if isinstance(valeur, ast.Constant) and isinstance(valeur.value, bool):
            return valeur.value
        if isinstance(valeur, ast.Dict):
            return True
        if isinstance(valeur, ast.Call):
            return True if texte(valeur.func).split(".")[-1] in {"InterruptOnConfig", "dict"} else None
        suite = _valeur(valeur, portee, self.index)
        return self._demande(*suite) if suite and not isinstance(suite[0], ast.Name) else None

    def middleware(self, expr: ast.AST | None, portee: Portee, agent: SousAgent, profondeur: int = 0) -> None:
        """Lit la liste de middleware : l'approbation, les outils ajoutés, ce qui n'est pas connu."""
        expr = _sans_repli(expr)
        if expr is None or (isinstance(expr, ast.Constant) and expr.value is None):
            return
        if isinstance(expr, ast.List | ast.Tuple) and profondeur <= PROFONDEUR:
            for element in expr.elts:
                self.middleware(element, portee, agent, profondeur + 1)
            return
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add) and profondeur <= PROFONDEUR:
            self.middleware(expr.left, portee, agent, profondeur + 1)
            self.middleware(expr.right, portee, agent, profondeur + 1)
            return
        if isinstance(expr, ast.Starred) and profondeur <= PROFONDEUR:
            return self.middleware(expr.value, portee, agent, profondeur + 1)
        if isinstance(expr, ast.Call):
            pointe = texte(expr.func)
            if _source(portee.module, pointe).startswith(PAQUETS_MIDDLEWARE):
                nom = _original(portee.module, pointe)
                if nom == "HumanInTheLoopMiddleware":
                    arguments = {kw.arg: kw.value for kw in expr.keywords}
                    valeur = arguments.get("interrupt_on", expr.args[0] if expr.args else None)
                    lues, complet = self.approbations(valeur, portee)
                    agent.approbations.update(lues)
                    if not complet or valeur is None or None in arguments:
                        agent.approbations_lues = False
                        agent.non_lu.append(self._raison_approbation())
                    return
                if nom in MIDDLEWARE_NEUTRES:
                    return
                if nom in MIDDLEWARE_OUTILS:
                    agent.outils_internes |= MIDDLEWARE_OUTILS[nom]
                    return
        suite = _valeur(expr, portee, self.index) if profondeur <= PROFONDEUR else None
        if suite is not None:
            return self.middleware(suite[0], suite[1], agent, profondeur + 1)
        agent.approbations_lues = False
        agent.outils_complets = False
        court = texte(expr.func if isinstance(expr, ast.Call) else expr)
        agent.non_lu.append(
            t(
                f"le middleware `{court}` peut demander une validation ou ajouter des outils",
                f"the `{court}` middleware may ask for approval or add tools",
            )
        )

    @staticmethod
    def _raison_approbation() -> str:
        return t("`interrupt_on` n'a pas pu être lu en entier", "`interrupt_on` could not be read in full")

    # ----------------------------------------------------------------------- l'agent

    def _arguments(self, appel: ast.Call, portee: Portee, agent: AgentPrefabrique) -> dict[str, ast.AST]:
        arguments = {kw.arg: kw.value for kw in appel.keywords if kw.arg}
        for rang, nom in enumerate(("model", "tools")):
            if rang < len(appel.args) and not any(isinstance(a, ast.Starred) for a in appel.args[: rang + 1]):
                arguments.setdefault(nom, appel.args[rang])
        for kw in appel.keywords:
            if kw.arg is not None:
                continue
            for nom in ("tools", "middleware", "interrupt_on", "interrupt_before", "interrupt_after"):
                valeur = cle_depliee(kw.value, nom, portee)
                if nom not in arguments and valeur is not None:
                    arguments[nom] = valeur
            agent.outils_complets = agent.approbations_lues = False
            agent.non_lu.append(
                t(
                    f"une partie des arguments vient de `**{texte(kw.value)}`",
                    f"some arguments come from `**{texte(kw.value)}`",
                )
            )
        return arguments

    def _renseigner(self, agent: SousAgent, arguments: dict[str, ast.AST], portee: Portee) -> None:
        """Les outils et l'approbation d'un agent, ou d'un sous-agent déclaré par un dictionnaire."""
        lus = self.outils(arguments.get("tools"), portee)
        agent.outils = lus.lus
        if lus.raisons:
            agent.outils_complets = False
            noms = ", ".join(f"`{r[:60]}`" for r in dict.fromkeys(lus.raisons))
            agent.non_lu.append(
                t(
                    f"des outils n'ont pas pu être rattachés à une fonction du projet ({noms})",
                    f"some tools could not be tied to a function of the project ({noms})",
                )
            )
        self.middleware(arguments.get("middleware"), portee, agent)
        if "interrupt_on" in arguments:
            lues, complet = self.approbations(arguments["interrupt_on"], portee)
            agent.approbations.update(lues)
            if not complet:
                agent.approbations_lues = False
                agent.non_lu.append(self._raison_approbation())

    def agent(self, appel: ast.Call, module: Module, fabrique: str) -> AgentPrefabrique:
        portee = self.portee_de(module, appel)
        agent = AgentPrefabrique(nom="", fichier=module.chemin, ligne=appel.lineno, fabrique=fabrique)
        arguments = self._arguments(appel, portee, agent)
        nom = constante(arguments["name"], portee.constantes()) if "name" in arguments else None
        parent = self.parents(module).get(appel)
        while isinstance(parent, ast.Await | ast.Attribute | ast.Call):
            parent = self.parents(module).get(parent)
        if isinstance(parent, ast.Assign) and len(parent.targets) == 1:
            agent.compile_nom = texte(parent.targets[0])
        elif isinstance(parent, ast.AnnAssign):
            agent.compile_nom = texte(parent.target)
        fonction = portee.definition.name if isinstance(portee.definition, FONCTIONS) else ""
        agent.nom = nom if isinstance(nom, str) else agent.compile_nom or fonction or fabrique
        self._renseigner(agent, arguments, portee)
        for cle in ("interrupt_before", "interrupt_after"):
            if cle in arguments and constante(arguments[cle], portee.constantes()) not in {None, ()}:
                agent.pauses_statiques.append(cle)
        if fabrique == "create_deep_agent":
            agent.outils_internes |= OUTILS_DEEPAGENTS
            if "permissions" in arguments and "interrupt" in texte(arguments["permissions"]):
                agent.pauses_statiques.append("permissions")
            self._sous_agents(agent, arguments, portee)
        deplie = next((kw.value for kw in appel.keywords if kw.arg is None), None)
        checkpointer = arguments.get("checkpointer")
        if checkpointer is None and deplie is not None:
            checkpointer = cle_depliee(deplie, "checkpointer", portee)
            if checkpointer is None:
                agent.checkpointer = Checkpointer("inconnu", f"**{texte(deplie)}", appel.lineno)
                return agent
        agent.checkpointer = classer_checkpointer(checkpointer, portee)
        return agent

    def _sous_agents(self, agent: AgentPrefabrique, arguments: dict[str, ast.AST], portee: Portee) -> None:
        """`subagents=[{"name": …, "tools": […]}]` : chacun hérite des outils et d'`interrupt_on` du parent."""
        expr = arguments.get("subagents")
        if expr is None or (isinstance(expr, ast.Constant) and expr.value is None):
            return
        portee_agent = portee
        suite = _valeur(expr, portee, self.index)
        if suite is not None:
            expr, portee = suite
        for element in expr.elts if isinstance(expr, ast.List | ast.Tuple) else [expr]:
            ou = portee
            suite = _valeur(element, portee, self.index)
            if suite is not None:
                element, ou = suite
            champs: dict[str, ast.AST] = {}
            if isinstance(element, ast.Dict):
                champs = {
                    k.value: v
                    for k, v in zip(element.keys, element.values, strict=True)
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)
                }
                lisible = len(champs) == len(element.keys)
            elif isinstance(element, ast.Call):
                champs = {kw.arg: kw.value for kw in element.keywords if kw.arg}
                lisible = texte(element.func).split(".")[-1] == "SubAgent" and not element.args
                lisible = lisible and len(champs) == len(element.keywords)
            else:
                lisible = False
            if "runnable" in champs or "graph_id" in champs:
                continue  # un agent construit ailleurs : il est lu à l'endroit où il est construit
            if not lisible:
                agent.sous_agents_lus = False
                agent.non_lu.append(
                    t(
                        "un sous-agent de `subagents` n'a pas pu être lu",
                        "a subagent in `subagents` could not be read",
                    )
                )
                continue
            nom = constante(champs["name"], ou.constantes()) if "name" in champs else None
            sous = SousAgent(str(nom or "?"), ou.module.chemin, getattr(element, "lineno", agent.ligne))
            sous.outils_internes = set(OUTILS_DEEPAGENTS)
            self._renseigner(sous, champs, ou)
            if "tools" not in champs:
                sous.outils, sous.outils_complets = agent.outils, agent.outils_complets
            if "interrupt_on" not in champs:
                # Seul `interrupt_on=` se transmet ; un middleware du parent ne couvre pas ses sous-agents.
                heritees = self.approbations(arguments.get("interrupt_on"), portee_agent)[0]
                sous.approbations = {**heritees, **sous.approbations}
                sous.approbations_lues = sous.approbations_lues and agent.approbations_lues
            agent.sous_agents.append(sous)
            agent.non_lu += [
                t(f"sous-agent « {sous.nom} » : {r}", f"subagent “{sous.nom}”: {r}") for r in sous.non_lu
            ]

    # ----------------------------------------------------------------------- qui appelle l'agent

    def executees_par_un_agent(self) -> set[int]:
        """Les fonctions qui s'exécutent dans un agent : outils, nœuds, et ce qu'elles appellent."""
        if self._executees is not None:
            return self._executees
        executees = set(self.fonctions_outils)
        noeuds = {
            (n.fonction.fichier, n.fonction.ligne)
            for g in self.projet.graphes
            for n in g.noeuds.values()
            if n.fonction
        }
        appels: list[tuple[set[int], str, int | None]] = []
        for module in self.index.modules:
            if est_test(module.chemin):
                continue
            for n in ast.walk(module.arbre):
                if not isinstance(n, FONCTIONS):
                    continue
                fonctionnelle = any(
                    texte(d.func if isinstance(d, ast.Call) else d).split(".")[-1] in {"entrypoint", "task"}
                    for d in n.decorator_list
                )
                if (module.chemin, n.lineno) in noeuds or fonctionnelle:
                    executees.add(id(n))
            for portee, appel in self.index.appels(module):
                dans = set()
                p: Portee | None = portee
                while p is not None:
                    if p.definition is not None:
                        dans.add(id(p.definition))
                    p = p.parent
                vise = fonction_appelee(appel, portee)
                attribut = appel.func.attr if isinstance(appel.func, ast.Attribute) else ""
                appels.append((dans, attribut, id(vise[1]) if vise else None))
        change = True
        while change:
            change = False
            for dans, attribut, vise_id in appels:
                if not dans & executees:
                    continue
                if vise_id is not None and vise_id not in executees:
                    executees.add(vise_id)
                    change = True
                elif vise_id is None and attribut:
                    self._methodes_appelees.add(attribut)
        self._executees = executees
        return executees

    def usage(self, appel: ast.Call, module: Module) -> str:
        """« delegue » : un autre agent l'exécute ; « seul » : rien ne l'indique ; « indecis » : à vérifier."""
        verdicts: set[str] = set()
        self._suivre(appel, module, verdicts, set())
        for verdict in ("delegue", "indecis"):
            if verdict in verdicts:
                return verdict
        return "seul"

    def _fonction_autour(self, noeud: ast.AST, module: Module) -> list[ast.AST]:
        """Les fonctions qui contiennent ce nœud, de la plus proche à la plus large."""
        parents, autour = self.parents(module), []
        courant = parents.get(noeud)
        while courant is not None:
            if isinstance(courant, FONCTIONS):
                autour.append(courant)
            courant = parents.get(courant)
        return autour

    def _execute_dans(self, noeud: ast.AST, module: Module) -> str:
        autour = self._fonction_autour(noeud, module)
        executees = self.executees_par_un_agent()
        if any(id(f) in executees for f in autour):
            return "delegue"
        for f in autour:
            # Une méthode appelée sur un objet depuis un outil, ou une fonction passée comme valeur
            # (`wrap(f)`, `outils.append(f)`) : l'appelant n'est pas connu.
            if f.name in self._methodes_appelees or self._passee_en_valeur(f.name, module):
                return "indecis"
        return "seul"

    def _passee_en_valeur(self, nom: str, module: Module) -> bool:
        for autre in self.index.modules:
            if est_test(autre.chemin) or (autre is not module and nom not in autre.source):
                continue
            parents = self.parents(autre)
            for n in ast.walk(autre.arbre):
                cite = (isinstance(n, ast.Name) and n.id == nom and isinstance(n.ctx, ast.Load)) or (
                    isinstance(n, ast.Attribute) and n.attr == nom and isinstance(n.ctx, ast.Load)
                )
                if not cite:
                    continue
                parent = parents.get(n)
                if isinstance(parent, ast.Call) and parent.func is n:
                    continue
                if isinstance(parent, ast.keyword | ast.List | ast.Tuple | ast.Dict | ast.Set) or (
                    isinstance(parent, ast.Call) and texte(parent.func) != "asyncio.run"
                ):
                    return True
        return False

    def _suivre(self, expr: ast.AST, module: Module, verdicts: set[str], vus: set) -> None:
        if id(expr) in vus or len(vus) > 400:
            return
        vus.add(id(expr))
        parents = self.parents(module)
        parent = parents.get(expr)
        if isinstance(parent, ast.Await | ast.IfExp | ast.BoolOp | ast.NamedExpr):
            return self._suivre(parent, module, verdicts, vus)
        if isinstance(parent, ast.Attribute):
            appel = parents.get(parent)
            if not (isinstance(appel, ast.Call) and appel.func is parent):
                if parent.attr in EXECUTIONS:
                    verdicts.add("indecis")  # `agent.invoke` passé comme valeur
                return
            if parent.attr in EXECUTIONS:
                verdicts.add(self._execute_dans(appel, module))
            elif parent.attr in ENVELOPPES:
                self._suivre(appel, module, verdicts, vus)
            elif parent.attr == "as_tool":
                verdicts.add("delegue")
            return
        if isinstance(parent, ast.Assign | ast.AnnAssign):
            cibles = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
            for cible in cibles:
                self._references(cible, module, verdicts, vus)
            return
        if isinstance(parent, ast.Return):
            autour = self._fonction_autour(parent, module)
            if autour:
                self._appels_de(autour[0], module, verdicts, vus)
            return
        if isinstance(parent, ast.Expr) or parent is None:
            return
        # Passé à un appel, rangé dans une liste ou un dictionnaire : on cherche qui le reçoit.
        courant: ast.AST | None = parent
        while isinstance(courant, ast.keyword | ast.List | ast.Tuple | ast.Dict | ast.Starred):
            if isinstance(courant, ast.keyword) and courant.arg == "subagents":
                verdicts.add("delegue")
                return
            if isinstance(courant, ast.Dict) and any(
                isinstance(k, ast.Constant) and k.value == "runnable" and v is expr
                for k, v in zip(courant.keys, courant.values, strict=True)
            ):
                verdicts.add("delegue")
                return
            courant = parents.get(courant)
        if isinstance(courant, ast.Call) and texte(courant.func).split(".")[-1] in DELEGATIONS:
            verdicts.add("delegue")
        else:
            verdicts.add("indecis")

    def _references(self, cible: ast.AST, module: Module, verdicts: set[str], vus: set) -> None:
        nom = texte(cible)
        if not isinstance(cible, ast.Name) and not nom.startswith(("self.", "cls.")):
            verdicts.add("indecis")  # `agents["x"] = create_agent(…)` : un registre
            return
        autour = self._fonction_autour(cible, module)
        racine = autour[0] if autour and isinstance(cible, ast.Name) else module.arbre
        for n in ast.walk(racine):
            if isinstance(n, ast.Name | ast.Attribute) and isinstance(n.ctx, ast.Load) and texte(n) == nom:
                self._suivre(n, module, verdicts, vus)
        attribut = nom.split(".")[-1]
        if not isinstance(cible, ast.Name):
            # `service.agent.invoke(…)` hors de la classe : même attribut, sur un autre nom.
            for autre, n in self._lectures_attribut(attribut):
                if texte(n) != nom:
                    self._suivre(n, autre, verdicts, vus)
        elif not autour:
            for autre in self.index.modules:
                if autre is module or est_test(autre.chemin):
                    continue
                for alias in autre.imports:
                    origine = self.index.importe(autre, alias)
                    if origine is None or origine[0] is not module or origine[1] not in {nom, ""}:
                        continue
                    lu = alias if origine[1] else f"{alias}.{nom}"
                    for n in ast.walk(autre.arbre):
                        if isinstance(n, ast.Name | ast.Attribute) and texte(n) == lu:
                            self._suivre(n, autre, verdicts, vus)

    def _lectures_attribut(self, attribut: str) -> list[tuple[Module, ast.AST]]:
        return [
            (m, n)
            for m in self.index.modules
            if not est_test(m.chemin) and attribut in m.source
            for n in ast.walk(m.arbre)
            if isinstance(n, ast.Attribute) and n.attr == attribut and isinstance(n.ctx, ast.Load)
        ]

    def _appels_de(self, definition: ast.AST, module: Module, verdicts: set[str], vus: set) -> None:
        """L'agent est rendu par une fonction : on suit la valeur de chacun de ses appels."""
        if id(definition) in vus:
            return
        vus.add(id(definition))
        for autre in self.index.modules:
            if est_test(autre.chemin):
                continue
            for portee, appel in self.index.appels(autre):
                vise = fonction_appelee(appel, portee)
                if vise is not None and vise[1] is definition:
                    self._suivre(appel, autre, verdicts, vus)
        nom = definition.name  # type: ignore[attr-defined]
        if self._passee_en_valeur(nom, module):
            verdicts.add("indecis")


def lire_agents(projet: Projet, index: Index, fabriques: set[str], paquets) -> None:
    """Remplit `projet.agents`. Les agents posés directement dans `add_node` sont lus comme délégués."""
    lecteur = Lecteur(projet, index)
    trouves: list[tuple[AgentPrefabrique, ast.Call, Module]] = []
    for module in index.modules:
        if est_test(module.chemin) or not any(f in module.source for f in fabriques):
            continue
        for n in ast.walk(module.arbre):
            if not isinstance(n, ast.Call):
                continue
            pointe = texte(n.func)
            nom = _original(module, pointe)
            if nom in fabriques and paquets.match(_source(module, pointe)):
                trouves.append((lecteur.agent(n, module, nom), n, module))
    for agent, appel, module in trouves:
        agent.usage = lecteur.usage(appel, module)
        agent.dans_add_node = _dans_add_node(appel, lecteur.parents(module))
        projet.agents.append(agent)
        # Une fonction simple passée en outil s'exécute comme un `@tool` : les règles d'outil la couvrent.
        for porteur in [agent, *agent.sous_agents]:
            for nom, outil in porteur.outils.items():
                projet.outils.setdefault(nom, outil)


def _dans_add_node(appel: ast.Call, parents: dict[ast.AST, ast.AST]) -> bool:
    parent = parents.get(appel)
    if isinstance(parent, ast.keyword):
        parent = parents.get(parent)
    return isinstance(parent, ast.Call) and texte(parent.func).split(".")[-1] == "add_node"
