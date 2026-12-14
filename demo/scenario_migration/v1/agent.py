"""Agent de démonstration : traite une demande de remboursement de frais.

    START -> lire_demande -> valider (interrupt si montant élevé) -> rembourser -> notifier -> END
"""

import hashlib
import operator
import os
from typing import Annotated, Literal, TypedDict

from langchain.chat_models import init_chat_model
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from frais.services import messagerie, virement

SEUIL_APPROBATION = 100.0
modele = init_chat_model(os.environ.get("MODELE", "mistralai:mistral-small-latest"))


class EtatDemande(TypedDict, total=False):
    demande_id: str
    montant: float
    categorie: str
    commentaire: str
    decision: str
    reference_virement: str
    historique: Annotated[list[str], operator.add]


def lire_demande(etat: EtatDemande) -> dict:
    categorie = modele.invoke(f"Catégorie de la dépense : {etat.get('commentaire', '')}").content
    return {"categorie": str(categorie), "historique": ["lecture"]}


def valider(etat: EtatDemande) -> dict:
    if etat["montant"] < SEUIL_APPROBATION:
        return {"decision": "auto", "historique": ["validation automatique"]}
    # La reprise rejoue ce nœud depuis le début : rien d'irréversible avant interrupt().
    reponse = interrupt({"demande": etat["demande_id"], "montant": etat["montant"], "question": "Approuver ?"})
    decision = "approuvee" if str(reponse).lower() in {"oui", "yes"} else "refusee"
    return {"decision": decision, "historique": [f"validation humaine : {decision}"]}


def apres_validation(etat: EtatDemande) -> Literal["rembourser", "__end__"]:
    return "rembourser" if etat["decision"] in {"auto", "approuvee"} else END


def cle(etat: EtatDemande, etape: str) -> str:
    return hashlib.sha256(f"{etat['demande_id']}:{etape}".encode()).hexdigest()


def rembourser(etat: EtatDemande) -> dict:
    reference = virement.payer(etat["montant"], etat["demande_id"], idempotency_key=cle(etat, "virement"))
    return {"reference_virement": reference, "historique": ["remboursement"]}


def notifier(etat: EtatDemande) -> dict:
    messagerie.envoyer(etat["demande_id"], "Votre demande est remboursée.", idempotency_key=cle(etat, "message"))
    return {"historique": ["notification"]}


def construire(conn_string: str):
    graphe = StateGraph(EtatDemande)
    graphe.add_node("lire_demande", lire_demande)
    graphe.add_node("valider", valider)
    graphe.add_node("rembourser", rembourser)
    graphe.add_node("notifier", notifier)
    graphe.add_edge(START, "lire_demande")
    graphe.add_edge("lire_demande", "valider")
    graphe.add_conditional_edges("valider", apres_validation)
    graphe.add_edge("rembourser", "notifier")
    graphe.add_edge("notifier", END)
    return graphe.compile(checkpointer=PostgresSaver.from_conn_string(conn_string))
