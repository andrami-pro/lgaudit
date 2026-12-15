"""Cinq faiblesses trouvées sur un agent réel écrit avec un contrat, chacune avec son cas positif et négatif.

L'agent du jeu d'essai traduit une question en SQL, la fait approuver, puis l'exécute. Il tient en
plusieurs modules, comme le projet d'origine : le checkpointer est construit dans `persistance.py`
et passé à `construire(checkpointer)` par `main()`.
"""

import itertools
import tomllib

import pytest
from conftest import ecrire

from lgpact.cli import main
from lgpact.config import charger, lire_table
from lgpact.projet import lire_projet
from lgpact.regles import auditer, finaliser

GRAPHE = """
import logging
import os

from langgraph.checkpoint.base import BaseCheckpointSaver

class Etat(TypedDict, total=False):
    question: str
    sql: str
    lignes: list
    cle_idempotence: str

def generer(etat):
    return {"sql": "SELECT 1"}

def approuver(etat):
    decision = interrupt({"type": "approbation", "question": etat["question"], "sql": etat["sql"]})
    return {"decision": decision}

def executer(etat, runtime):
    client = runtime.context.client
    cle_idempotence = calculer_cle(runtime.execution_info.thread_id, etat["sql"])
    travail = client.query(etat["sql"], job_id=cle_idempotence)
    return {"lignes": travail.result(), "cle_idempotence": cle_idempotence}

def calculer_cle(fil, sql):
    return f"{fil}|{sql}"

def apres_generation(etat) -> Literal["approuver", "__end__"]:
    return "approuver" if etat.get("sql") else END

def construire(checkpointer: BaseCheckpointSaver):
    g = StateGraph(Etat)
    g.add_node("generer", generer)
    g.add_node("approuver", approuver)
    g.add_node("executer", executer)
    g.add_edge(START, "generer")
    g.add_conditional_edges("generer", apres_generation)
    g.add_edge("approuver", "executer")
    g.add_edge("executer", END)
    return g.compile(checkpointer=checkpointer)
"""

PERSISTANCE = """
import sqlite3

from langgraph.checkpoint.sqlite import SqliteSaver

RETENTION_JOURS = 30


def ouvrir_checkpointer(chemin="fils.sqlite"):
    checkpointer = SqliteSaver(sqlite3.connect(chemin))
    checkpointer.setup()
    purger_fils_expires(checkpointer)
    return checkpointer


def purger_fils_expires(checkpointer):
    for fil in fils_expires(checkpointer):
        checkpointer.delete_thread(fil)
"""

PRINCIPAL = """
from agent.graphe import construire
from agent.persistance import ouvrir_checkpointer


def main():
    checkpointer = ouvrir_checkpointer()
    graphe = construire(checkpointer)
    return graphe.invoke({"question": "?"})
"""

CONTRAT = """
[contrat]
agent = "sql"
duree_fil_jours = 7

[[contrat.effets]]
appel = "client.query"
approbation = true
idempotent = false

[contrat.donnees]
cles_personnelles = ["question", "sql", "lignes"]
retention_jours = 30
traces_masquees = true
"""

TACHE = "# Approuvé, exécuté une seule fois\n\nEffet du contrat : client.query\n"
TACHES = {"evals/contrat/tasks/approuve-une-fois/Task.md": TACHE}


def agent(graphe: str = GRAPHE, persistance: str = PERSISTANCE, contrat: str | None = CONTRAT, **autres):
    fichiers = {
        "src/agent/__init__.py": "",
        "src/agent/graphe.py": graphe,
        "src/agent/persistance.py": persistance,
        "src/agent/principal.py": PRINCIPAL,
        **TACHES,
        **{chemin.replace("__", "/"): contenu for chemin, contenu in autres.items()},
    }
    if contrat is not None:
        fichiers["lgpact.toml"] = contrat
    return fichiers


@pytest.fixture
def projet(tmp_path):
    """Comme la fixture commune, mais chaque appel écrit dans un dossier neuf : un fichier retiré l'est vraiment."""
    rang = itertools.count()

    def fabriquer(fichiers: dict[str, str]):
        dossier = ecrire(tmp_path / f"essai{next(rang)}", fichiers)
        config = charger(dossier)
        p = lire_projet(dossier, config)
        return p, finaliser(auditer(p, config), config)

    return fabriquer


def de(constats, code):
    return [c for c in constats if c.code == code]


def test_l_agent_de_reference_ne_produit_aucun_des_constats_vises(projet):
    p, constats = projet(agent())
    # Restent les règles de présence que ce jeu d'essai ne cherche pas à satisfaire (CI, télémétrie).
    assert {c.code for c in constats} <= {"LGA602", "LGA603"}
    assert p.graphes[0].checkpointer.genre == "persistant"


# --------------------------------------------------------------------------- 1. approbation sautée

SAUTE = GRAPHE.replace('Literal["approuver", "__end__"]', 'Literal["approuver", "executer", "__end__"]')


def test_lga204_bloquant_quand_une_arete_saute_l_approbation_exigee(projet):
    _, constats = projet(agent(SAUTE))
    (c,) = de(constats, "LGA204")
    assert c.bloque and c.endroit.noeud == "executer"
    assert "le contrat déclare `client.query` soumis à approbation" in c.message
    assert "START → generer → executer" in c.message


def test_lga204_negatif_sans_arete_qui_saute_et_avertissement_sans_exigence(projet):
    _, constats = projet(agent())
    assert not de(constats, "LGA204")
    # Sans contrat, ou quand le contrat ne se prononce pas, la règle reste un avertissement.
    _, constats = projet(agent(SAUTE, contrat=None))
    assert [c.bloque for c in de(constats, "LGA204")] == [False]
    _, constats = projet(agent(SAUTE, contrat=CONTRAT.replace("approbation = true\n", "")))
    assert [c.bloque for c in de(constats, "LGA204")] == [False]
    _, constats = projet(agent(SAUTE, contrat=CONTRAT.replace("approbation = true", "approbation = false")))
    assert not de(constats, "LGA204")


# --------------------------------------------------------------------------- 2. clé d'idempotence

APPEL = """    cle_idempotence = calculer_cle(runtime.execution_info.thread_id, etat["sql"])
    travail = client.query(etat["sql"], job_id=cle_idempotence)
"""


def avec_appel(lignes: str) -> str:
    assert APPEL in GRAPHE
    return GRAPHE.replace(APPEL, lignes)


def test_lga203_cle_calculee_mais_jamais_passee_a_l_appel(projet):
    _, constats = projet(
        agent(avec_appel('    cle_idempotence = None\n    travail = client.query(etat["sql"])\n'))
    )
    (c,) = de(constats, "LGA203")
    assert "sans clé d'idempotence passée à l'appel" in c.message and c.details["cle"] == "absente"
    # Calculée pour de bon, mais rangée dans l'état au lieu d'aller à l'appel : rien ne protège l'appel.
    _, constats = projet(agent(avec_appel(APPEL.replace(", job_id=cle_idempotence", ""))))
    assert len(de(constats, "LGA203")) == 1


def test_lga203_cle_nulle_passee_a_l_appel(projet):
    nulle = '    cle_idempotence = None\n    travail = client.query(etat["sql"], job_id=cle_idempotence)\n'
    _, constats = projet(agent(avec_appel(nulle)))
    (c,) = de(constats, "LGA203")
    assert (
        "clé d'idempotence est nulle (`job_id=cle_idempotence`" in c.message and c.details["cle"] == "nulle"
    )
    for vide in ("idempotency_key=None", 'idempotency_key=""', 'headers={"Idempotency-Key": None}'):
        _, constats = projet(agent(avec_appel(f'    travail = client.query(etat["sql"], {vide})\n')))
        assert [c.details["cle"] for c in de(constats, "LGA203")] == ["nulle"], vide


def test_lga203_negatif_cle_passee_a_l_appel(projet):
    passees = [
        APPEL,  # par nom, la valeur est une variable qui porte un nom de clé
        '    travail = client.query(etat["sql"], calculer_cle_idempotence(etat))\n',  # positionnel
        '    travail = client.query(etat["sql"], idempotency_key=etat["sql"])\n',  # le nom de l'argument
        '    job = calculer_cle_idempotence(etat)\n    travail = client.query(etat["sql"], job_id=job)\n',  # dérivée
        '    travail = client.query(etat["sql"], headers={"Idempotency-Key": etat["sql"]})\n',
        '    travail = client.query(etat["sql"], job_id=etat["cle_idempotence"])\n',  # lue dans l'état
        '    travail = client.with_idempotency_key(etat["sql"]).query(etat["sql"])\n',  # maillon de la chaîne
    ]
    for lignes in passees:
        _, constats = projet(agent(avec_appel(lignes)))
        assert not de(constats, "LGA203"), lignes


def test_lga203_un_controle_compte_une_docstring_non(projet):
    sans_cle = '    travail = client.query(etat["sql"])\n'
    docstring = avec_appel(sans_cle).replace(
        "def executer(etat, runtime):\n",
        'def executer(etat, runtime):\n    """Idempotent : upsert dédupliqué par request_id côté entrepôt."""\n',
    )
    assert '"""Idempotent' in docstring
    _, constats = projet(agent(docstring))
    assert len(de(constats, "LGA203")) == 1
    commentaire = avec_appel("    # idempotent grâce à l'upsert\n" + sans_cle)
    _, constats = projet(agent(commentaire))
    assert len(de(constats, "LGA203")) == 1
    deja_fait = avec_appel('    if etat.get("deja_execute"):\n        return {}\n' + sans_cle)
    _, constats = projet(agent(deja_fait))
    assert not de(constats, "LGA203")
    requete = avec_appel('    travail = client.query("INSERT INTO t VALUES (1) ON CONFLICT DO NOTHING")\n')
    _, constats = projet(agent(requete))
    assert not de(constats, "LGA203")


# --------------------------------------------------------------------------- 3. checkpointer en paramètre

SANS_PURGE = PERSISTANCE[: PERSISTANCE.index("def purger_fils_expires")].replace(
    "    purger_fils_expires(checkpointer)\n", ""
)


def test_lga302_checkpointer_persistant_passe_par_parametre_sans_purge(projet):
    assert "RETENTION_JOURS = 30" in SANS_PURGE  # une constante n'est pas une purge
    p, constats = projet(agent(persistance=SANS_PURGE))
    (c,) = de(constats, "LGA302")
    assert c.bloque and c.endroit.fichier == "src/agent/graphe.py"
    assert "SqliteSaver(sqlite3.connect(chemin))" in c.message and "src/agent/principal.py" in c.message
    assert "le contrat déclare une rétention de 30 jour(s), mais aucune purge observable" in c.message
    assert {c.endroit.cle for c in de(constats, "LGA301")} == {"question", "sql", "lignes"}
    assert not p.purges_observees and not de(constats, "LGA003")


def test_lga302_sans_contrat_le_parametre_est_suivi_aussi(projet):
    # Sans contrat, « RETENTION_JOURS » suffisait à taire la règle : on retire aussi ce mot.
    sans_mot = SANS_PURGE.replace("RETENTION_JOURS = 30\n", "")
    _, constats = projet(agent(persistance=sans_mot, contrat=None))
    (c,) = de(constats, "LGA302")
    assert "aucune politique de rétention ou de purge" in c.message
    _, constats = projet(agent(persistance=SANS_PURGE, contrat=None))
    assert not de(constats, "LGA302")  # sans contrat, un indice écrit suffit toujours


def test_lga302_negatif_purge_appelee_ou_checkpointer_en_memoire(projet):
    p, constats = projet(agent())
    assert not de(constats, "LGA302") and not de(constats, "LGA301")
    assert "purger_fils_expires" in p.purges_observees[0]
    memoire = "from langgraph.checkpoint.memory import InMemorySaver\n\ndef ouvrir_checkpointer():\n    return InMemorySaver()\n"
    p, constats = projet(agent(persistance=memoire))
    assert p.graphes[0].checkpointer.genre == "memoire"
    assert not de(constats, "LGA302") and not de(constats, "LGA003")


def test_lga302_une_fonction_de_purge_que_rien_n_appelle_ne_purge_rien(projet):
    jamais_appelee = PERSISTANCE.replace("    purger_fils_expires(checkpointer)\n", "")
    p, constats = projet(agent(persistance=jamais_appelee))
    (c,) = de(constats, "LGA302")
    assert "une fonction de purge existe, `purger_fils_expires`" in c.message
    assert p.purges_non_appelees and not p.purges_observees
    # Planifiée par un fichier de CI qui la nomme : elle compte.
    cron = "on:\n  schedule:\n    - cron: '0 3 * * *'\njobs:\n  purge:\n    steps:\n      - run: python -c 'from agent.persistance import purger_fils_expires'\n"
    _, constats = projet(agent(persistance=jamais_appelee, **{".github__workflows__purge.yml": cron}))
    assert not de(constats, "LGA302")


def test_lga302_negatif_ttl_de_la_plateforme_ou_du_checkpointer(projet):
    ttl = '{"graphs": {}, "checkpointer": {"ttl": {"strategy": "delete", "default_ttl": 43200}}}'
    _, constats = projet(agent(persistance=SANS_PURGE, **{"langgraph.json": ttl}))
    assert not de(constats, "LGA302")
    redis = "from langgraph.checkpoint.redis import RedisSaver\n\ndef ouvrir_checkpointer():\n    return RedisSaver(url, ttl={'default_ttl': 43200})\n"
    p, constats = projet(agent(persistance=redis))
    assert p.graphes[0].checkpointer.genre == "persistant" and not de(constats, "LGA302")


def test_lga003_checkpointer_non_identifie(projet):
    # Personne n'appelle `construire` hors des tests, et l'annotation ne dit pas quelle classe arrive.
    fichiers = agent(persistance=SANS_PURGE)
    fichiers["src/agent/principal.py"] = "def main():\n    return None\n"
    fichiers["tests/test_graphe.py"] = (
        "from langgraph.checkpoint.memory import InMemorySaver\nfrom agent.graphe import construire\n\n"
        "def test_graphe():\n    construire(InMemorySaver())\n"
    )
    p, constats = projet(fichiers)
    (c,) = de(constats, "LGA003")
    assert "Checkpointer non identifié" in c.message and c.endroit.fichier == "src/agent/graphe.py"
    assert p.graphes[0].checkpointer.genre == "inconnu" and not c.bloque and not de(constats, "LGA302")


def test_lga003_negatif_annotation_du_parametre(projet):
    fichiers = agent(
        GRAPHE.replace("checkpointer: BaseCheckpointSaver", "checkpointer: PostgresSaver"), SANS_PURGE
    )
    fichiers["src/agent/principal.py"] = "def main():\n    return None\n"
    p, constats = projet(fichiers)
    assert p.graphes[0].checkpointer.genre == "persistant"
    assert not de(constats, "LGA003") and len(de(constats, "LGA302")) == 1


# --------------------------------------------------------------------------- 4. interrupt() dans les traces

TRACES = {".env.example": "LANGSMITH_TRACING=true\nLANGSMITH_HIDE_INPUTS=true\nLANGSMITH_HIDE_OUTPUTS=true\n"}


def test_lga305_bloquant_quand_le_contrat_promet_des_traces_masquees(projet):
    _, constats = projet(agent(**TRACES))
    (c,) = de(constats, "LGA305")
    assert c.bloque and c.endroit.noeud == "approuver" and c.details["cles"] == ["question", "sql"]
    assert "champ d'erreur des traces" in c.message and "le contrat déclare des traces masquées" in c.message
    assert not de(constats, "LGA303")  # le masquage des entrées et des sorties est bien configuré
    assert "intercepte l'envoi réel" in c.correction and "GraphInterrupt" in c.regle.longue


def test_lga305_avertissement_sans_contrat_cle_reconnue_a_son_nom(projet):
    par_nom = GRAPHE.replace('"question": etat["question"], ', '"email": etat["email_demandeur"], ')
    _, constats = projet(agent(par_nom, contrat=None, **TRACES))
    (c,) = de(constats, "LGA305")
    assert not c.bloque and c.details["cles"] == ["email", "email_demandeur"]
    # Sans contrat, « question » et « sql » ne sont pas reconnues comme personnelles.
    _, constats = projet(agent(contrat=None, **TRACES))
    assert not de(constats, "LGA305")


def test_lga305_etat_entier_passe_a_interrupt(projet):
    entier = GRAPHE.replace(
        '{"type": "approbation", "question": etat["question"], "sql": etat["sql"]}', "etat"
    )
    _, constats = projet(agent(entier, **TRACES))
    (c,) = de(constats, "LGA305")
    assert "l'état entier" in c.message and c.details["cles"] == ["question", "sql", "lignes"]


def test_lga305_negatif(projet):
    _, constats = projet(agent())  # aucune trace
    assert not de(constats, "LGA305")
    sans_donnee = GRAPHE.replace('"question": etat["question"], "sql": etat["sql"]', '"fil": etat["fil"]')
    _, constats = projet(agent(sans_donnee, **TRACES))  # rien de personnel dans la valeur
    assert not de(constats, "LGA305")
    empreinte = GRAPHE.replace(
        '"question": etat["question"], "sql": etat["sql"]', '"empreinte": hash(etat["question"])'
    )
    _, constats = projet(agent(empreinte, **TRACES))
    assert not de(constats, "LGA305")


def test_lga305_negatif_champ_d_erreur_masque(projet):
    for masque in (
        "from langsmith import Client\n\nclient = Client(anonymizer=masquer)\n",
        "class Traceur(LangChainTracer):\n    _get_stacktrace = staticmethod(erreur_sans_contenu)\n",
    ):
        p, constats = projet(agent(**TRACES, **{"src__agent__tracage.py": masque}))
        assert p.masquage_erreurs and not de(constats, "LGA305"), masque
    # `hide_inputs` et `hide_outputs` ne masquent pas le champ d'erreur.
    cache = "from langsmith import Client\n\nclient = Client(hide_inputs=True, hide_outputs=True)\n"
    p, constats = projet(agent(**TRACES, **{"src__agent__tracage.py": cache}))
    assert not p.masquage_erreurs and len(de(constats, "LGA305")) == 1


def test_lga303_la_correction_ne_promet_plus_que_masquer_suffit():
    from lgpact.catalogue import PAR_CODE

    correction = PAR_CODE["LGA303"].correction
    assert (
        "ne suffit pas" in correction and "LGA305" in correction and "intercepte l'envoi réel" in correction
    )


# --------------------------------------------------------------------------- 5. effets sans évaluation


def test_lga605_effet_sans_tache_d_evaluation(projet):
    fichiers = agent()
    del fichiers["evals/contrat/tasks/approuve-une-fois/Task.md"]
    _, constats = projet(fichiers)
    (c,) = de(constats, "LGA605")
    assert not c.bloque and c.regle.famille == "présence" and c.endroit.cle == "client.query"
    assert "approbation exigée et clé d'idempotence attendue" in c.message
    assert "`Effet du contrat : client.query`" in c.message
    # Une tâche qui nomme un autre effet ne couvre pas celui-ci.
    fichiers["evals/contrat/tasks/autre/Task.md"] = "Effet du contrat : messagerie.envoyer\n"
    _, constats = projet(fichiers)
    assert len(de(constats, "LGA605")) == 1


def test_lga605_negatif(projet):
    _, constats = projet(agent())
    assert not de(constats, "LGA605")
    for ligne in (
        "- **Effet du contrat** : `self.client.query`",
        "Effets du contrat : autre.appel, client.query()",
    ):
        fichiers = agent()
        fichiers["evals/contrat/tasks/approuve-une-fois/Task.md"] = f"# Tâche\n\n{ligne}\n"
        _, constats = projet(fichiers)
        assert not de(constats, "LGA605"), ligne
    # Ni approbation exigée ni clé attendue : l'effet n'a pas à être évalué. Sans contrat : rien.
    fichiers = agent(
        contrat=CONTRAT.replace("approbation = true\nidempotent = false\n", "idempotent = true\n")
    )
    del fichiers["evals/contrat/tasks/approuve-une-fois/Task.md"]
    _, constats = projet(fichiers)
    assert not de(constats, "LGA605")
    fichiers = agent(contrat=None)
    del fichiers["evals/contrat/tasks/approuve-une-fois/Task.md"]
    _, constats = projet(fichiers)
    assert not de(constats, "LGA605")


def test_lga605_suite_declaree_au_contrat(projet, tmp_path):
    declaree = CONTRAT + '\n[contrat.evaluation]\nsuite = "evals/contrat"\n'
    ecrire(tmp_path, {"lgpact.toml": declaree})
    assert charger(tmp_path).contrat.evaluation.suite == "evals/contrat" and not charger(tmp_path).erreurs
    _, constats = projet(agent(contrat=declaree))
    assert not de(constats, "LGA605")
    # La tâche d'une autre suite ne compte pas quand le contrat en désigne une.
    ailleurs = CONTRAT + '\n[contrat.evaluation]\nsuite = "evals/securite"\n'
    _, constats = projet(agent(contrat=ailleurs, **{"evals__securite__tasks__vide__Task.md": "# Rien\n"}))
    (c,) = de(constats, "LGA605")
    assert "aucun `Task.md` de `evals/securite/tasks/` ne le nomme" in c.message
    introuvable = CONTRAT + '\n[contrat.evaluation]\nsuite = "evals/absente"\n'
    _, constats = projet(agent(contrat=introuvable))
    assert (
        "la suite déclarée au contrat (`evals/absente`) est introuvable" in de(constats, "LGA605")[0].message
    )


def test_contract_propose_la_suite_quand_des_taches_existent(tmp_path, capsys):
    ecrire(tmp_path, agent(contrat=None))
    assert main(["contract", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    config = lire_table(tomllib.loads(sortie), "stdout")
    assert not config.erreurs and config.contrat.evaluation.suite == "evals/contrat"
    assert 'suite = "evals/contrat"  # observé dans le code : 1 tâche(s) avec un Task.md' in sortie
    # Un contrat en place qui ne déclare pas la suite : la comparaison la propose.
    ecrire(tmp_path, {"lgpact.toml": CONTRAT})
    assert main(["contract", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    assert "le contrat ne déclare pas la suite" in sortie and 'suite = "evals/contrat"' in sortie


def test_contract_sans_tache_laisse_la_suite_en_commentaire(tmp_path, capsys):
    fichiers = agent(contrat=None)
    del fichiers["evals/contrat/tasks/approuve-une-fois/Task.md"]
    ecrire(tmp_path, fichiers)
    assert main(["contract", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    assert '# suite = "evals/<suite>"' in sortie and "LGA605" in sortie
    assert lire_table(tomllib.loads(sortie), "stdout").contrat.evaluation.suite == ""
