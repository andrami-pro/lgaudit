"""Le catalogue des règles : code stable, famille, gravité par défaut et textes en français."""

from __future__ import annotations

from dataclasses import dataclass

BLOQUANT = "bloquant"
AVERTISSEMENT = "avertissement"

FAMILLES = {
    "0": "configuration",
    "1": "compatibilité",
    "2": "rejeu",
    "3": "données personnelles",
    "4": "hygiène du graphe",
    "5": "dépendances",
    "6": "présence",
}


@dataclass(frozen=True)
class Regle:
    code: str
    titre: str
    gravite: str
    courte: str
    longue: str
    correction: str
    pour_po: str
    comparaison: bool = False  # ne s'applique que dans `lgaudit diff`

    @property
    def famille(self) -> str:
        return FAMILLES[self.code[3]]


REGLES: list[Regle] = [
    # ------------------------------------------------------------------ configuration
    Regle(
        "LGA001",
        "Dérogation sans justification",
        BLOQUANT,
        "Une dérogation doit dire pourquoi la règle ne s'applique pas ici.",
        "Une dérogation est une décision d'équipe écrite : elle désactive une règle à un endroit précis. "
        "Sans justification, personne ne peut relire la décision ni savoir quand la retirer. lgaudit refuse "
        "donc une dérogation dont le champ `justification` est vide : elle ferme la porte au lieu de l'ouvrir.",
        'Ajouter `justification = "…"` (et idéalement `auteur` et `date`) à la dérogation, ou la supprimer.',
        "Une exception à une règle de sécurité a été posée sans explication écrite.",
    ),
    Regle(
        "LGA002",
        "Dérogation qui ne couvre aucun constat",
        AVERTISSEMENT,
        "Cette dérogation ne s'applique plus à rien : elle peut être retirée.",
        "Une dérogation qui ne correspond à aucun constat est souvent le reste d'un ancien problème corrigé, "
        "ou une faute de frappe dans `regle` ou `endroit`. La laisser en place masquerait un vrai constat "
        "futur au même endroit.",
        "Supprimer la dérogation, ou corriger son code de règle ou son endroit.",
        "Une exception devenue inutile traîne dans la configuration.",
    ),
    # ------------------------------------------------------------------ compatibilité
    Regle(
        "LGA101",
        "Nœud supprimé ou renommé",
        BLOQUANT,
        "Les fils en pause sur ce nœud ne pourront plus reprendre.",
        "Un fil en cours sauvegarde, dans son point de reprise, le nom du prochain nœud à exécuter. Si ce nœud "
        "disparaît (suppression ou renommage), la reprise échoue : la documentation LangGraph admet qu'il n'existe "
        "ni épinglage de version ni index des fils en cours. Les fils en attente d'un humain sont les premiers "
        "touchés.",
        "Garder l'ancien nœud le temps que les fils en cours se terminent (il peut rediriger vers le nouveau), "
        "ou migrer les fils avant le déploiement, puis le retirer dans une version ultérieure.",
        "Des conversations en cours (par exemple en attente de validation) seront bloquées après la mise en production.",
        comparaison=True,
    ),
    Regle(
        "LGA102",
        "Clé d'état supprimée ou renommée",
        BLOQUANT,
        "Les points de reprise existants contiennent encore cette clé ; le code ne la connaît plus.",
        "L'état sauvegardé d'un fil en cours garde l'ancienne clé. Au mieux sa valeur est perdue en silence, au "
        "pire un nœud qui lit la nouvelle clé échoue sur un fil repris. Un renommage est vu comme une suppression "
        "suivie d'un ajout.",
        "Ajouter la nouvelle clé à côté de l'ancienne, lire les deux pendant la transition, puis retirer "
        "l'ancienne quand plus aucun fil ne l'utilise.",
        "Une information mémorisée par les conversations en cours sera perdue ou provoquera des erreurs.",
        comparaison=True,
    ),
    Regle(
        "LGA103",
        "Type de clé rétréci ou clé devenue obligatoire",
        BLOQUANT,
        "Des valeurs déjà sauvegardées peuvent ne plus être valides.",
        "Si le type d'une clé accepte moins de valeurs qu'avant (par exemple `str | None` devient `str`), ou si "
        "une clé facultative devient obligatoire, un fil repris peut porter une valeur ou une absence que le "
        "nouveau code refuse (validation Pydantic, `KeyError`).",
        "Élargir le type plutôt que le rétrécir, donner une valeur par défaut, ou migrer les points de reprise.",
        "Les conversations en cours risquent d'échouer à la reprise à cause d'un changement de format.",
        comparaison=True,
    ),
    Regle(
        "LGA104",
        "Réducteur ajouté, retiré ou changé",
        BLOQUANT,
        "La façon de fusionner cette clé change pour des fils déjà commencés.",
        "Le réducteur (`Annotated[list, operator.add]`, `add_messages`…) décide comment une mise à jour se combine "
        "avec la valeur existante. Le changer en cours de vie d'un fil peut doubler, écraser ou perdre des "
        "valeurs déjà accumulées (historique de messages, journal).",
        "Introduire une nouvelle clé avec le nouveau réducteur et migrer, plutôt que de changer le réducteur en place.",
        "L'historique des conversations en cours peut être dupliqué ou perdu.",
        comparaison=True,
    ),
    Regle(
        "LGA105",
        "Arête retirée vers un nœud qui interrompt",
        AVERTISSEMENT,
        "Un chemin vers un point de validation humaine a disparu.",
        "Retirer une arête qui menait à un nœud contenant une interruption change le parcours des fils en pause "
        "et peut contourner une validation humaine. Ce n'est pas toujours une erreur, mais c'est à vérifier.",
        "Vérifier que la validation humaine reste sur tous les chemins qui en ont besoin.",
        "Une étape de validation humaine n'est peut-être plus sur le chemin de certaines demandes.",
        comparaison=True,
    ),
    # ------------------------------------------------------------------ rejeu
    Regle(
        "LGA201",
        "Effet de bord avant interrupt()",
        BLOQUANT,
        "À la reprise, le nœud repart du début : cet effet de bord sera répété.",
        "Quand un humain répond à `interrupt()`, LangGraph réexécute le nœud depuis sa première ligne. Tout ce "
        "qui est placé avant l'interruption est rejoué : un paiement, un envoi, une écriture ou une requête "
        "facturée se produit deux fois (cas reproduit de double paiement, issue langgraph #9185 ; appels d'outils "
        "longs rejoués, #7417).",
        "Déplacer l'effet de bord après `interrupt()`, ou dans un nœud séparé placé après le nœud d'approbation, "
        "ou le rendre idempotent avec une clé enregistrée dans l'état.",
        "Une action réelle (paiement, envoi, requête facturée) peut être exécutée deux fois quand un humain valide.",
    ),
    Regle(
        "LGA202",
        "Interruption sans checkpointer",
        BLOQUANT,
        "`interrupt()` ou `interrupt_before/after` ne peut pas fonctionner sans checkpointer.",
        "Pour mettre un fil en pause, LangGraph doit sauvegarder son état. Sans `checkpointer` au `compile`, "
        "l'interruption lève une erreur à l'exécution, ou la validation humaine ne peut jamais reprendre. "
        "Les sous-graphes héritent du checkpointer du parent, et LangGraph Platform en fournit un : ces cas "
        "ne sont pas signalés.",
        "Passer un checkpointer à `compile(checkpointer=...)` (PostgresSaver en production, InMemorySaver en test).",
        "La validation humaine prévue dans le parcours ne peut pas fonctionner telle quelle.",
    ),
    Regle(
        "LGA203",
        "Effet de bord sans clé d'idempotence",
        AVERTISSEMENT,
        "Si le nœud est rejoué (reprise, nouvelle tentative), l'effet se répète.",
        "Un nœud peut s'exécuter plus d'une fois : reprise après une erreur, politique de nouvelle tentative, "
        "rejeu après interruption. Un effet de bord sans clé d'idempotence visible (identifiant d'opération, "
        "upsert, contrôle « déjà fait ») peut alors se produire plusieurs fois.",
        "Calculer une clé d'idempotence (par exemple à partir du thread_id et de l'étape), la passer au service "
        "appelé ou vérifier dans l'état que l'action n'a pas déjà eu lieu.",
        "En cas d'incident technique, une action réelle peut être répétée.",
    ),
    Regle(
        "LGA204",
        "Effet de bord sensible sans approbation humaine",
        AVERTISSEMENT,
        "Une exécution de requête, un envoi ou une écriture a lieu sans validation humaine en amont.",
        "Pour un agent qui exécute des requêtes, envoie des messages ou écrit des données, une validation humaine "
        "avant l'action est la barrière la plus simple contre une erreur du modèle. lgaudit cherche un nœud "
        "contenant `interrupt()` ou un `interrupt_before` sur tous les chemins qui mènent au nœud.",
        "Ajouter un nœud d'approbation avec `interrupt()` avant l'action, au moins quand elle est coûteuse ou sensible.",
        "Une action réelle est déclenchée par l'agent sans qu'un humain puisse la valider.",
    ),
    # ------------------------------------------------------------------ données personnelles
    Regle(
        "LGA301",
        "Donnée personnelle persistée sans purge",
        BLOQUANT,
        "Cette clé d'état porte une donnée personnelle et le checkpointer la conserve sans limite de durée.",
        "Chaque point de reprise est une copie complète de l'état. Une clé comme `salaire`, `email` ou "
        "`date_naissance` se retrouve donc stockée à chaque étape de chaque conversation, sans politique de "
        "purge détectée (TTL, suppression des fils, rétention). Le RGPD impose une durée de conservation "
        "limitée et justifiée.",
        "Ne garder dans l'état que des identifiants ou des agrégats, et configurer une purge (TTL du checkpointer, "
        "suppression des fils terminés, `delete_thread`).",
        "Des données personnelles sont conservées dans les sauvegardes de conversation sans durée limite (RGPD).",
    ),
    Regle(
        "LGA302",
        "Checkpointer persistant sans rétention",
        BLOQUANT,
        "Les points de reprise sont stockés durablement sans politique de purge détectée.",
        "Un checkpointer Postgres, SQLite fichier, Redis… garde tous les points de reprise de tous les fils, "
        "indéfiniment par défaut. Ils contiennent les questions, les réponses et les résultats. Sans TTL ni "
        "purge, la base grossit et les données restent au-delà de toute durée de conservation.",
        "Configurer une rétention : TTL du checkpointer (LangGraph Platform : `checkpointer.ttl` dans "
        "langgraph.json), tâche planifiée qui supprime les fils terminés (`delete_thread`), ou les deux.",
        "Les conversations sont sauvegardées sans date d'effacement prévue (RGPD : durée de conservation).",
    ),
    Regle(
        "LGA303",
        "Traces sans masquage",
        AVERTISSEMENT,
        "Les traces envoient le contenu des entrées et sorties sans masquage.",
        "LangSmith, Langfuse ou OpenTelemetry enregistrent par défaut le texte complet des entrées et sorties de "
        "chaque étape : questions, requêtes générées, résultats. Pour des données RH, c'est un transfert de "
        "données personnelles vers un outil tiers.",
        "Activer le masquage (`LANGSMITH_HIDE_INPUTS` / `LANGSMITH_HIDE_OUTPUTS`, anonymiseur, `mask=` de Langfuse) "
        "ou n'envoyer que des métadonnées.",
        "Les outils de suivi reçoivent le contenu des échanges, données personnelles comprises.",
    ),
    Regle(
        "LGA304",
        "Résultat brut dans un journal",
        AVERTISSEMENT,
        "Un journal ou une trace écrit un résultat brut plutôt qu'une empreinte.",
        "Écrire les lignes renvoyées par une requête dans un journal copie les données hors du système qui les "
        "protège (droits d'accès, masquage). Pour la traçabilité, une empreinte (hash) et un nombre de lignes "
        "suffisent à prouver ce qui a été renvoyé.",
        "Journaliser `hash` et `len` du résultat plutôt que son contenu.",
        "Les journaux techniques contiennent des données qui devraient rester dans la base.",
    ),
    # ------------------------------------------------------------------ hygiène
    Regle(
        "LGA401",
        "Cycle sans compteur ni garde",
        AVERTISSEMENT,
        "Une boucle du graphe ne montre aucun compteur ni condition d'arrêt chiffrée.",
        "Une boucle (autocorrection, agent ↔ outils) qui ne s'arrête que sur la décision du modèle peut tourner "
        "jusqu'à `recursion_limit` : coût, latence et erreur finale. lgaudit cherche une comparaison numérique "
        "dans les fonctions de routage du cycle ou un compteur dans l'état.",
        "Ajouter un compteur dans l'état (`tentatives`) et une comparaison dans la fonction de routage.",
        "Une boucle de l'agent n'a pas de limite claire : risque de coût et de lenteur.",
    ),
    Regle(
        "LGA402",
        "Nœud inaccessible",
        AVERTISSEMENT,
        "Aucun chemin ne mène de START à ce nœud.",
        "Un nœud déclaré mais jamais atteint est du code mort, ou le signe d'une arête oubliée.",
        "Relier le nœud ou le supprimer.",
        "Une étape prévue de l'agent n'est jamais exécutée.",
    ),
    Regle(
        "LGA403",
        "Nœud sans chemin vers END",
        AVERTISSEMENT,
        "Depuis ce nœud, l'exécution ne peut jamais se terminer.",
        "Si aucun chemin ne mène à END (ni à un nœud final), un fil qui passe par ce nœud tourne jusqu'à "
        "`recursion_limit` et finit en erreur.",
        "Ajouter une arête de sortie vers END ou vers un nœud final.",
        "Certaines demandes ne peuvent jamais aboutir.",
    ),
    Regle(
        "LGA404",
        "Arête conditionnelle sans path_map",
        AVERTISSEMENT,
        "Les destinations de ce routage sont invisibles pour l'audit et pour le dessin.",
        "Sans `path_map` (ni annotation `Literal[...]` sur la fonction de routage), LangGraph ne sait pas où "
        "l'arête peut mener avant l'exécution : le diagramme est incomplet et les vérifications de chemin "
        "(accessibilité, approbation en amont) deviennent incertaines.",
        "Passer la liste des destinations en troisième argument de `add_conditional_edges`, ou annoter la "
        'fonction avec `-> Literal["a", "b"]`.',
        "Une partie du parcours de l'agent n'est pas lisible sur le schéma.",
    ),
    Regle(
        "LGA405",
        "Graphe cyclique sans recursion_limit",
        AVERTISSEMENT,
        "Le graphe contient une boucle et aucune `recursion_limit` explicite n'est configurée.",
        "La limite par défaut de LangGraph s'applique en silence. Une valeur explicite, choisie pour le cas "
        "d'usage, documente le budget de l'agent et évite une erreur tardive et coûteuse.",
        'Passer `config={"recursion_limit": N}` à l\'invocation ou via `.with_config(recursion_limit=N)`.',
        "La limite de boucles de l'agent n'est pas choisie explicitement.",
    ),
    # ------------------------------------------------------------------ dépendances
    Regle(
        "LGA501",
        "Dépendance LangChain/LangGraph vulnérable",
        AVERTISSEMENT,
        "Une version de `langchain*` / `langgraph*` est touchée par un avis de sécurité connu.",
        "lgaudit lance `pip-audit` sur les versions de `langchain*`/`langgraph*` trouvées dans le lockfile ou "
        "les fichiers de dépendances. Un avis de gravité critique ferme la porte. Si `pip-audit` n'est pas "
        "disponible ou ne peut pas joindre sa base, le constat est « non vérifié » : jamais un faux vert.",
        "Mettre à jour vers une version corrigée (`fix_versions` du constat).",
        "Une bibliothèque utilisée par l'agent a une faille de sécurité connue.",
    ),
    # ------------------------------------------------------------------ présence
    Regle(
        "LGA601",
        "Aucun jeu d'évaluation",
        AVERTISSEMENT,
        "Aucun jeu d'évaluation n'a été trouvé dans le projet.",
        "Sans jeu d'évaluation (questions de référence et réponses attendues), un changement de prompt, de modèle "
        "ou de graphe ne peut pas être mesuré avant la mise en production. lgaudit cherche un dossier `evals/`, "
        "des fichiers `*eval*` ou l'usage de LangSmith `evaluate`, openevals, agentevals, deepeval, ragas.",
        "Créer un petit jeu d'évaluation (20 à 50 cas) et une commande qui le lance.",
        "La qualité des réponses n'est pas mesurée avant chaque mise en production.",
    ),
    Regle(
        "LGA602",
        "Évaluations absentes de la CI",
        AVERTISSEMENT,
        "Des évaluations existent mais aucune CI ne les lance.",
        "Des évaluations lancées seulement à la main finissent par ne plus l'être. lgaudit cherche leur mention "
        "dans les fichiers de CI (GitHub Actions, GitLab CI…) ou dans une cible `make` appelée par la CI.",
        "Lancer les évaluations dans la CI, au moins une version rapide et gratuite (modèle simulé ou cassette).",
        "Les tests de qualité existent mais ne protègent pas automatiquement la mise en production.",
    ),
    Regle(
        "LGA603",
        "Aucune télémétrie",
        AVERTISSEMENT,
        "Aucune configuration de traces (LangSmith, Langfuse, OpenTelemetry) n'a été trouvée.",
        "Sans traces, un incident en production ne peut pas être reconstitué : quelle question, quel chemin, "
        "quel coût. Les traces doivent être masquées pour des données personnelles (voir LGA303).",
        "Configurer LangSmith, Langfuse ou un export OpenTelemetry, avec masquage.",
        "En cas de problème, il sera difficile de comprendre ce que l'agent a fait.",
    ),
    Regle(
        "LGA604",
        "Modèle codé en dur",
        AVERTISSEMENT,
        "Une classe de modèle d'un fournisseur est instanciée directement dans le code.",
        "Instancier `ChatOpenAI(...)`, `ChatAnthropic(...)`… lie le code à un fournisseur : changer de modèle "
        "(coût, souveraineté, interdiction d'un fournisseur) demande une modification du code. "
        '`init_chat_model("fournisseur:modele")` lu depuis la configuration, ou un modèle injecté, évite cela.',
        "Utiliser `init_chat_model` avec un nom de modèle venu de la configuration, ou injecter le modèle.",
        "Changer de fournisseur de modèle demande de modifier le code.",
    ),
]

PAR_CODE = {r.code: r for r in REGLES}
