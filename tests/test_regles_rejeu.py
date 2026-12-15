"""Famille rejeu : LGA201 à LGA204."""

from conftest import codes

ETAT = """
class Etat(TypedDict):
    montant: int
"""


def graphe(noeuds: str, aretes: str, compile_: str = "checkpointer=InMemorySaver()") -> str:
    return (
        ETAT
        + noeuds
        + f"""
g = StateGraph(Etat)
{aretes}
app = g.compile({compile_})
"""
    )


# --------------------------------------------------------------------------- LGA201


def test_lga201_paiement_avant_interrupt(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def payer_et_valider(etat):
    stripe_client.charge(etat["montant"])
    decision = interrupt("valider ?")
    return {}
""",
                'g.add_node("payer", payer_et_valider)\ng.add_edge(START, "payer")\ng.add_edge("payer", END)',
            )
        }
    )
    assert "LGA201" in codes(constats)
    c = next(c for c in constats if c.code == "LGA201")
    assert c.endroit.noeud == "payer" and c.endroit.ligne > 0 and c.bloque


def test_lga201_effet_dans_une_fonction_appelee(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def envoyer_facture(montant):
    requests.post("https://facturation.example", json={"m": montant})

def noeud(etat):
    envoyer_facture(etat["montant"])
    interrupt("ok ?")
    return {}
""",
                'g.add_node("n", noeud)\ng.add_edge(START, "n")\ng.add_edge("n", END)',
            )
        }
    )
    c = next(c for c in constats if c.code == "LGA201")
    assert "envoyer_facture" in c.message


def test_lga201_negatif_effet_apres_interrupt(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def valider_puis_payer(etat):
    decision = interrupt("valider ?")
    if decision == "oui":
        stripe_client.charge(etat["montant"])
    return {}
""",
                'g.add_node("payer", valider_puis_payer)\ng.add_edge(START, "payer")\ng.add_edge("payer", END)',
            )
        }
    )
    assert "LGA201" not in codes(constats)


def test_lga201_negatif_branche_qui_sort_avant(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def noeud(etat):
    if etat["montant"] == 0:
        send_email("rien à payer")
        return {}
    interrupt("valider ?")
    return {}
""",
                'g.add_node("n", noeud)\ng.add_edge(START, "n")\ng.add_edge("n", END)',
            )
        }
    )
    assert "LGA201" not in codes(constats)


def test_lga201_negatif_journal_avant_interrupt(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
import logging
logger = logging.getLogger(__name__)

def noeud(etat):
    logger.info("demande d'approbation")
    interrupt("valider ?")
    return {}
""",
                'g.add_node("n", noeud)\ng.add_edge(START, "n")\ng.add_edge("n", END)',
            )
        }
    )
    assert "LGA201" not in codes(constats)


# --------------------------------------------------------------------------- LGA202


def test_lga202_interrupt_sans_checkpointer(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def noeud(etat):
    interrupt("ok ?")
    return {}
""",
                'g.add_node("n", noeud)\ng.add_edge(START, "n")\ng.add_edge("n", END)',
                compile_="",
            )
        }
    )
    assert "LGA202" in codes(constats)


def test_lga202_interrupt_before_sans_checkpointer(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def noeud(etat):
    return {}
""",
                'g.add_node("n", noeud)\ng.add_edge(START, "n")\ng.add_edge("n", END)',
                compile_='interrupt_before=["n"]',
            )
        }
    )
    assert "LGA202" in codes(constats)


def test_lga202_negatif_checkpointer_ou_plateforme(projet):
    source = graphe(
        """
def noeud(etat):
    interrupt("ok ?")
    return {}
""",
        'g.add_node("n", noeud)\ng.add_edge(START, "n")\ng.add_edge("n", END)',
        compile_="",
    )
    _, constats = projet({"agent.py": source, "langgraph.json": '{"graphs": {"agent": "./agent.py:app"}}'})
    assert "LGA202" not in codes(constats)


def test_lga202_negatif_checkpointer_injecte(projet):
    _, constats = projet(
        {
            "agent.py": ETAT
            + """
def construire(checkpointer):
    def noeud(etat):
        interrupt("ok ?")
        return {}
    g = StateGraph(Etat)
    g.add_node("n", noeud)
    g.add_edge(START, "n")
    return g.compile(checkpointer=checkpointer)
"""
        }
    )
    assert "LGA202" not in codes(constats)


# --------------------------------------------------------------------------- LGA203


def test_lga203_envoi_sans_idempotence(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def notifier(etat):
    slack.send_message(channel="#rh", text="fait")
    return {}
""",
                'g.add_node("notifier", notifier)\ng.add_edge(START, "notifier")\ng.add_edge("notifier", END)',
            )
        }
    )
    assert "LGA203" in codes(constats)


def test_lga203_negatif_cle_idempotence(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def notifier(etat):
    slack.send_message(channel="#rh", text="fait", idempotency_key=etat["montant"])
    return {}
""",
                'g.add_node("notifier", notifier)\ng.add_edge(START, "notifier")\ng.add_edge("notifier", END)',
            )
        }
    )
    assert "LGA203" not in codes(constats)


# --------------------------------------------------------------------------- LGA204


def test_lga204_requete_sans_approbation(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def generer(etat):
    return {}

def executer(etat):
    client.query(etat["sql"])
    return {}
""",
                'g.add_node("generer", generer)\ng.add_node("executer", executer)\n'
                'g.add_edge(START, "generer")\ng.add_edge("generer", "executer")\ng.add_edge("executer", END)',
            )
        }
    )
    assert "LGA204" in codes(constats)


def test_lga204_negatif_noeud_approbation_en_amont(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def approuver(etat):
    interrupt("exécuter ?")
    return {}

def executer(etat):
    client.query(etat["sql"])
    return {}
""",
                'g.add_node("approuver", approuver)\ng.add_node("executer", executer)\n'
                'g.add_edge(START, "approuver")\ng.add_edge("approuver", "executer")\ng.add_edge("executer", END)',
            )
        }
    )
    assert "LGA204" not in codes(constats)


def test_lga204_negatif_interrupt_before(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def executer(etat):
    client.query(etat["sql"])
    return {}
""",
                'g.add_node("executer", executer)\ng.add_edge(START, "executer")\ng.add_edge("executer", END)',
                compile_='checkpointer=InMemorySaver(), interrupt_before=["executer"]',
            )
        }
    )
    assert "LGA204" not in codes(constats)


def test_lga201_outil_dans_la_meme_boucle_que_interrupt(projet):
    # Cas de l'assistant e-mail officiel : un outil accepté au tour 1 est rejoué quand le tour 2 interrompt.
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def gerer(etat):
    for appel in etat["appels"]:
        reponse = interrupt(appel)
        if reponse == "accept":
            tool = outils[appel["name"]]
            tool.invoke(appel["args"])
    return {}
""",
                'g.add_node("gerer", gerer)\ng.add_edge(START, "gerer")\ng.add_edge("gerer", END)',
            )
        }
    )
    c = next(c for c in constats if c.code == "LGA201")
    assert "même boucle" in c.message


def test_lga201_negatif_fonctions_pures_et_appel_llm(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def preparer(etat):
    auteur, sujet = parse_email(etat["email_input"])
    texte = format_email_markdown(sujet, auteur)
    avis = llm_with_tools.invoke(texte)
    interrupt({"texte": texte, "avis": avis})
    return {}
""",
                'g.add_node("preparer", preparer)\ng.add_edge(START, "preparer")\ng.add_edge("preparer", END)',
            )
        }
    )
    assert "LGA201" not in codes(constats)


# --------------------------------------------------------------------------- vocabulaire SQL


def test_lga201_requete_sql_avant_interrupt(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def executer_puis_valider(etat):
    lignes = db.run(etat["sql"])
    tableau = pd.read_sql(etat["sql"], moteur)
    with moteur.connect() as connexion:
        connexion.execute(etat["sql"])
    interrupt({"lignes": lignes})
    return {}
""",
                'g.add_node("executer", executer_puis_valider)\ng.add_edge(START, "executer")\n'
                'g.add_edge("executer", END)',
            )
        }
    )
    c = next(c for c in constats if c.code == "LGA201")
    assert c.details["appels"] == ["db.run", "pd.read_sql", "connexion.execute"]
    assert c.details["categorie"] == "requete" and c.bloque
    assert "LGA203" not in codes(constats)  # une lecture rejouée coûte mais ne corrompt rien


def test_lga201_negatif_requete_sql_apres_interrupt(projet):
    _, constats = projet(
        {
            "agent.py": graphe(
                """
def valider_puis_executer(etat):
    interrupt("exécuter ?")
    return {"lignes": db.run(etat["sql"])}
""",
                'g.add_node("executer", valider_puis_executer)\ng.add_edge(START, "executer")\n'
                'g.add_edge("executer", END)',
            )
        }
    )
    assert "LGA201" not in codes(constats)
