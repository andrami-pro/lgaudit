"""Le modèle du graphe : ce que lgpact sait d'un projet audité, extrait du code sans l'exécuter.

Tout ce qui ne peut pas être résolu statiquement vaut `INCONNU` ; aucune règle ne devine un défaut
à partir d'une valeur inconnue. Ce qui n'a pas été lu se dit avec LGA003, qui ferme la porte quand
c'est l'agent lui-même, ou la comparaison avec la base, qui n'a pas pu être vérifié.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from lgpact.langue import t

INCONNU = "?"
START = "__start__"
END = "__end__"


@dataclass
class Endroit:
    fichier: str = ""
    ligne: int = 0
    noeud: str = ""
    cle: str = ""
    graphe: str = ""

    def texte(self) -> str:
        morceaux = []
        if self.fichier:
            morceaux.append(f"{self.fichier}:{self.ligne}" if self.ligne else self.fichier)
        if self.graphe:
            morceaux.append(t(f"graphe {self.graphe}", f"graph {self.graphe}"))
        if self.noeud:
            morceaux.append(t(f"nœud {self.noeud}", f"node {self.noeud}"))
        if self.cle:
            morceaux.append(t(f"clé {self.cle}", f"key {self.cle}"))
        return " · ".join(morceaux) or t("projet", "project")


@dataclass
class EffetDeBord:
    """Un appel qui laisse une trace hors de l'état."""

    categorie: str  # requete | envoi | paiement | ecriture | outil | journal | contrat
    appel: str  # texte de l'appel, ex. « client.query »
    ligne: int
    colonne: int
    fichier: str
    via: str = ""  # fonction intermédiaire si l'appel est dans une fonction appelée par le nœud
    declare: str = ""  # l'`appel` du contrat auquel il correspond, s'il est déclaré
    cle: str = ""  # clé d'idempotence passée à l'appel : « passee », « nulle » (None ou vide) ou ""
    cle_texte: str = ""  # comment la clé est écrite dans l'appel
    tache: bool = False  # dans un `@task` de LangGraph : la reprise du nœud ne le rejoue pas
    cle_stable: bool = False  # le service reconnaît la clé passée : rejoué, l'appel ne refait rien
    execution: ExecutionOutil | None = None  # `tool.invoke(...)` : les outils que cet appel peut exécuter

    @property
    def reconnu(self) -> bool:
        """L'heuristique de nommage y voit un effet sensible."""
        return self.categorie in {"requete", "envoi", "paiement", "ecriture", "outil"}

    @property
    def sensible(self) -> bool:
        return self.reconnu or bool(self.declare)


@dataclass
class ExecutionOutil:
    """Un appel qui exécute un outil choisi à l'exécution (`tools_by_name[nom].invoke(args)`).

    `noms` liste les outils qui peuvent arriver à cet appel, une fois lus les filtres par nom du nœud
    (`if tool_call["name"] in hitl_tools`). `connus` est faux quand la liste des outils ou un filtre
    n'a pas pu être lu : `noms` n'est alors pas exhaustive, et seuls `exclus` sont sûrs.
    """

    ligne: int
    noms: list[str] = field(default_factory=list)
    exclus: list[str] = field(default_factory=list)  # outils qu'un filtre écarte de cet appel
    connus: bool = False
    interruption: str = "non"  # un interrupt() précède dans le même passage : « oui », « non », « indecis »
    raison: str = ""  # ce qui n'a pas pu être lu, quand `connus` est faux ou l'interruption indécise
    filtre_illisible: bool = False  # un test sur le nom de l'outil précède l'appel et n'a pas pu être lu

    def possible(self, outil: str) -> bool | None:
        """Cet outil peut-il s'exécuter ici ? None : indécidable."""
        if outil in self.exclus:
            return False
        if self.filtre_illisible:
            return None  # un filtre par nom que lgpact n'a pas lu peut l'écarter
        if outil in self.noms:
            return True
        return False if self.connus else None


@dataclass
class Outil:
    """Un outil du projet : fonction `@tool`, `StructuredTool`, `Tool`."""

    nom: str  # le nom que le modèle appelle
    fichier: str
    ligne: int
    variable: str = ""  # le nom Python qui le porte
    fonction: Fonction | None = None  # ce que lgpact a lu dans son corps ; None : corps hors du projet


@dataclass
class ChargeInterruption:
    """La valeur passée à un `interrupt()` : ce qu'elle cite de l'état."""

    ligne: int
    noms: list[str] = field(default_factory=list)  # clés et noms cités dans la valeur
    etat_entier: bool = False  # l'état complet est passé tel quel
    # Variables locales citées qui dérivent de l'état : nom -> clés d'état lues pour les calculer.
    derivees: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class Fonction:
    """Ce que lgpact a lu dans la fonction d'un nœud."""

    nom: str
    fichier: str
    ligne: int
    interruptions: list[int] = field(default_factory=list)  # lignes des appels interrupt()
    effets: list[EffetDeBord] = field(default_factory=list)  # effets placés avant une interruption
    effets_tous: list[EffetDeBord] = field(default_factory=list)
    destinations_command: list[str] = field(default_factory=list)  # Command(goto=...) résolus
    command_inconnu: bool = False  # Command(goto=...) non résolu
    idempotence: bool = False  # un contrôle d'idempotence est visible (upsert, test « déjà fait »)
    charges: list[ChargeInterruption] = field(default_factory=list)  # valeurs passées à interrupt()
    empreinte: str = ""  # empreinte du corps, pour reconnaître un nœud renommé


@dataclass
class Noeud:
    nom: str
    fichier: str
    ligne: int
    fonction: Fonction | None = None
    sous_graphe: bool = False
    outils: bool = False  # ToolNode
    outils_noms: list[str] | None = None  # outils passés au ToolNode ; None : liste non lue
    nom_suppose: bool = False  # le nom est celui d'une variable de boucle, pas celui du nœud

    @property
    def interrompt(self) -> bool:
        return bool(self.fonction and self.fonction.interruptions)


@dataclass
class Arete:
    source: str
    cible: str
    ligne: int
    conditionnelle: bool = False
    etiquette: str = ""


@dataclass
class AreteConditionnelle:
    source: str
    ligne: int
    fonction: str  # nom de la fonction de routage
    path_map: bool  # destinations déclarées (path_map ou Literal)
    destinations: list[str] = field(default_factory=list)
    inconnu: bool = False  # destinations impossibles à connaître
    garde: bool = False  # la fonction de routage compare un compteur


@dataclass
class Cle:
    nom: str
    type_texte: str
    reducteur: str = ""
    obligatoire: bool = False
    ligne: int = 0


@dataclass
class Etat:
    nom: str
    fichier: str
    ligne: int
    genre: str  # typeddict | pydantic | dataclass | inconnu
    cles: dict[str, Cle] = field(default_factory=dict)
    inconnu: bool = False  # une partie de l'état n'a pas pu être lue (héritage hors projet…)


@dataclass
class Checkpointer:
    genre: str  # absent | memoire | persistant | plateforme | inconnu
    texte: str = ""
    ligne: int = 0


@dataclass
class Graphe:
    ident: str  # fichier::portée::variable, stable entre deux révisions
    nom: str  # nom court affiché
    fichier: str
    ligne: int
    etat: Etat | None = None
    noeuds: dict[str, Noeud] = field(default_factory=dict)
    aretes: list[Arete] = field(default_factory=list)
    conditionnelles: list[AreteConditionnelle] = field(default_factory=list)
    compile: bool = False
    compile_ligne: int = 0
    compile_nom: str = ""  # la variable qui reçoit le graphe compilé
    checkpointer: Checkpointer = field(default_factory=lambda: Checkpointer("absent"))
    interrupt_before: list[str] = field(default_factory=list)
    interrupt_after: list[str] = field(default_factory=list)
    sous_graphe: bool = False  # utilisé comme nœud d'un autre graphe
    inconnu: bool = False  # nœuds ou arêtes ajoutés de façon non résolue

    def cibles(self, connues_seulement: bool = True) -> dict[str, set[str]]:
        """Arêtes sortantes de chaque nœud (y compris START), conditionnelles et Command comprises.

        Avec connues_seulement=False, une destination inconnue relie le nœud à tous les nœuds et à END.
        """
        tous = set(self.noeuds) | {END}
        sortie: dict[str, set[str]] = {n: set() for n in [START, *self.noeuds]}
        for a in self.aretes:
            sortie.setdefault(a.source, set()).add(a.cible)
        for c in self.conditionnelles:
            sortie.setdefault(c.source, set()).update(c.destinations)
            if c.inconnu and not connues_seulement:
                sortie[c.source].update(tous)
        for nom, n in self.noeuds.items():
            if n.fonction:
                sortie[nom].update(n.fonction.destinations_command)
                if n.fonction.command_inconnu and not connues_seulement:
                    sortie[nom].update(tous)
        return sortie

    @property
    def interruptions(self) -> set[str]:
        """Nœuds où un fil peut se mettre en pause."""
        noms = {n for n, noeud in self.noeuds.items() if noeud.interrompt}
        noms |= {n for n in self.interrupt_before + self.interrupt_after if n in self.noeuds}
        return noms


@dataclass
class SousAgent:
    """Les outils d'un agent préfabriqué et l'approbation qui les couvre."""

    nom: str
    fichier: str
    ligne: int
    outils: dict[str, Outil] = field(default_factory=dict)  # par nom, tel que le modèle les appelle
    outils_complets: bool = True  # faux : au moins un outil n'a pas pu être lu
    outils_internes: set[str] = field(default_factory=set)  # ajoutés par la fabrique ou un middleware connu
    approbations: dict[str, bool] = field(
        default_factory=dict
    )  # `interrupt_on` : outil -> validation demandée
    approbations_lues: bool = True
    non_lu: list[str] = field(default_factory=list)  # ce qui n'a pas pu être lu, en clair


@dataclass
class AgentPrefabrique(SousAgent):
    """Un agent construit par `create_agent`, `create_react_agent` ou `create_deep_agent`."""

    fabrique: str = ""
    compile_nom: str = ""  # la variable qui reçoit l'agent
    checkpointer: Checkpointer = field(default_factory=lambda: Checkpointer("absent"))
    pauses_statiques: list[str] = field(
        default_factory=list
    )  # interrupt_before, interrupt_after, permissions
    sous_agents: list[SousAgent] = field(default_factory=list)  # `subagents=` de deepagents
    sous_agents_lus: bool = True
    usage: str = "seul"  # « delegue » : exécuté par un autre agent, dont il hérite le checkpointer
    dans_add_node: bool = False
    compile: bool = True  # la fabrique compile toujours : mêmes champs que Graphe pour le checkpointer

    @property
    def compile_ligne(self) -> int:
        return self.ligne

    @property
    def pauses(self) -> list[str]:
        """Ce qui met l'agent en pause, tel qu'on l'écrit dans un constat."""
        motifs = [f"`{p}`" for p in self.pauses_statiques]
        for porteur in [self, *self.sous_agents]:
            connus = set(porteur.outils) | porteur.outils_internes
            for nom, demande in porteur.approbations.items():
                # Un nom que l'agent n'a pas ne le met jamais en pause (LGA205).
                if demande and (nom in connus or not porteur.outils_complets):
                    motifs.append(f"`interrupt_on` ({nom})")
            for nom, outil in porteur.outils.items():
                if outil.fonction and outil.fonction.interruptions:
                    motifs.append(f"`interrupt()` ({nom})")
        return list(dict.fromkeys(motifs))


@dataclass
class Illisible:
    """Un fichier Python que lgpact n'a pas pu lire (hors tests)."""

    chemin: str
    raison: str
    empreinte: str  # du contenu : un fichier illisible modifié est un constat nouveau dans `lgpact diff`
    syntaxe: bool = False  # l'analyse a échoué, peut-être faute d'un Python assez récent
    critique: bool = False  # il importe langgraph, langchain ou deepagents, ou un graphe l'importe


@dataclass
class Fichier:
    chemin: str
    texte: str


@dataclass
class Projet:
    racine: str
    graphes: list[Graphe] = field(default_factory=list)
    agents: list[AgentPrefabrique] = field(default_factory=list)  # create_agent, create_react_agent…
    fichiers_python: list[str] = field(default_factory=list)
    illisibles: list[Illisible] = field(default_factory=list)
    # Signaux transverses
    recursion_limit: bool = False
    purge: list[str] = field(default_factory=list)  # indices d'une politique de purge ou de rétention
    purges_observees: list[str] = field(default_factory=list)  # TTL configuré, purge appelée ou planifiée
    purges_non_appelees: list[str] = field(default_factory=list)  # fonctions de purge que rien n'appelle
    traces: list[str] = field(default_factory=list)  # où des traces sont activées ou prévues
    masquage: list[str] = field(default_factory=list)  # où un masquage des traces est configuré
    masquage_erreurs: list[str] = field(default_factory=list)  # où le champ d'erreur des traces est masqué
    # (endroit, variable locale journalisée quand la valeur dérive d'une clé d'état, sinon "")
    journaux_bruts: list[tuple[Endroit, str]] = field(default_factory=list)
    modeles_en_dur: list[tuple[Endroit, str]] = field(default_factory=list)
    modeles_configures: list[Endroit] = field(default_factory=list)
    evals: list[str] = field(default_factory=list)
    evals_en_ci: list[str] = field(default_factory=list)
    taches: dict[str, list[str]] = field(default_factory=dict)  # Task.md -> effets du contrat qu'il nomme
    fichiers_ci: list[str] = field(default_factory=list)
    fichiers_dependances: list[str] = field(default_factory=list)
    plateforme: bool = False  # langgraph.json : le checkpointer est fourni par LangGraph Platform
    plateforme_ttl: bool = False
    retention_jours: float | None = None  # rétention lue dans le projet, quand elle est écrite en clair
    retention_source: str = ""
    # Ce que lgpact n'a pas su modéliser (LGA003)
    imports_agents: list[str] = field(default_factory=list)  # fichiers qui importent langgraph, langchain…
    non_modelises: list[tuple[Endroit, str]] = field(default_factory=list)
    appels_declares: set[str] = field(default_factory=set)  # effets du contrat vus dans le code
    appels_vus: dict[str, str] = field(default_factory=dict)  # effet déclaré -> premier « fichier:ligne »
    outils: dict[str, Outil] = field(default_factory=dict)  # outils définis dans le projet, par nom
    outils_cites: dict[str, str] = field(default_factory=dict)  # nom d'outil déclaré -> « fichier:ligne »
    # Fichiers Python des environnements d'évaluation (données synthétiques) : hors données personnelles.
    environnements_evaluation: set[str] = field(default_factory=set)
