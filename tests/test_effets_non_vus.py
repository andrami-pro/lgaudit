"""LGA201 voit les effets que le nom de l'appel ne suffit pas à dire, sans bloquer les appels voisins."""

import pytest
from conftest import ENTETE, codes
from test_precision_rejeu import COMPILE, agent, lga201

DB = "from sqlalchemy.orm import Session, sessionmaker\nfabrique = sessionmaker()\n"
TWILIO = "from twilio.rest import Client\n"


@pytest.mark.parametrize(
    "avant, appel",
    [
        # SDK reconnu à son import
        ("import stripe", "stripe.PaymentIntent.create(amount=1)"),
        ("from stripe import PaymentIntent", "PaymentIntent.create(amount=1)"),
        ("import stripe\nsc = stripe.StripeClient('k')", "sc.payment_intents.create({'amount': 1})"),
        (TWILIO + "tel = Client()", "tel.messages.create(to='1', body='b')"),
        (TWILIO, "Client().messages.create(to='1', body='b')"),
        ("import boto3\nt = boto3.resource('dynamodb').Table('x')", "t.put_item(Item={})"),
        ("import boto3\nf = boto3.client('lambda')", "f.invoke(FunctionName='x')"),
        ("from github import Github\ndepot = Github('t').get_repo('a/b')", "depot.create_issue(title='x')"),
        ("from slack_sdk import WebClient\nw = WebClient()", "w.files_upload_v2(file='x')"),
        ("from notion_client import Client\nn = Client()", "n.blocks.children.append(block_id='b')"),
        ("from jira import JIRA\nj = JIRA('u')", "j.transition_issue('A-1', 'fait')"),
        # client HTTP dont la variable ne dit rien
        ("import httpx", "with httpx.Client() as c:\n        c.post('https://x.invalid')"),
        ("import requests\ns = requests.Session()", "s.post('https://x.invalid')"),
        ("import requests", "requests.request('POST', 'https://x.invalid')"),
        ("import httpx\nc = httpx.Client()", "c.request(method='DELETE', url='https://x.invalid')"),
        ("import httpx\ndef aide(c: httpx.Client):\n    c.post('https://x.invalid')\n", "aide(None)"),
        # base de données
        (DB, "with fabrique() as s:\n        s.add(1)\n        s.commit()"),
        ("import sqlite3\nbase = sqlite3.connect('x')", "base.commit()"),
        # vocabulaire espagnol
        ("from correo import enviar_email", "enviar_email(1)"),
        ("from db import sesion", "sesion.add(1); sesion.commit()"),
        ("from pagos import cobrar", "cobrar(1)"),
        ("from datos import guardar_pedido", "guardar_pedido(1)"),
        ("from red import cliente", "cliente.post('https://x.invalid')"),
        # outil nommé
        ("from herramientas import crear_ticket", "crear_ticket.invoke({'t': 1})"),
    ],
)
def test_lga201_effet_vu(projet, avant, appel):
    assert lga201(projet, avant + "\n", appel)


@pytest.mark.parametrize(
    "avant, appel",
    [
        # lectures des mêmes bibliothèques
        ("import stripe", "stripe.Customer.retrieve('c')"),
        (TWILIO + "tel = Client()", "tel.messages.list()"),
        ("import boto3\nt = boto3.resource('dynamodb').Table('x')", "t.get_item(Key={})"),
        ("import boto3\nm = boto3.client('bedrock-runtime')", "m.invoke_model(body='x')"),
        ("import httpx", "with httpx.Client() as c:\n        c.get('https://x.invalid')"),
        ("import requests", "requests.request('GET', 'https://x.invalid')"),
        ("import requests", "requests.request(etat['verbe'], 'https://x.invalid')"),
        ("import stripe", "stripe.Invoice.create_preview(customer='c')"),
        ("from slack_sdk import WebClient\nw = WebClient()", "w.chat_getPermalink(channel='c'); w.close()"),
        ("from slack_sdk import WebClient\nw = WebClient()", "w.ecouteurs.append(1)"),
        ("from github import Github\ndepot = Github('t').get_repo('a/b')", "depot.update()"),  # relit l'objet
        ("from twilio.twiml.voice_response import VoiceResponse\nr = VoiceResponse()", "r.update(1)"),
        # mêmes noms de méthode, autre origine
        ("from fastapi import APIRouter\nrouter = APIRouter()", "router.post('/x')"),
        ("from openai import OpenAI\nia = OpenAI()", "ia.chat.completions.create(model='m')"),
        ("vus = set()", "vus.add(1); vus.update([2])"),
        (DB, "with fabrique() as s:\n        s.add(1)"),  # sans commit, rien n'est écrit
        ("import stripe", "stripe = etat['x']; stripe.Panier.create()"),  # nom masqué dans la fonction
        # `.invoke` d'un modèle, d'un graphe, d'un agent
        ("from app import send_graph, email_agent, llm", "send_graph.invoke(1); email_agent.invoke(1)"),
        ("from app import retriever", "retriever.invoke('q')"),
        # la reprise envoie la même clé : Stripe rend la première réponse
        ("import stripe", "stripe.PaymentIntent.create(amount=1, idempotency_key=f\"p-{etat['montant']}\")"),
        # attendre une tâche n'est pas un paiement
        ("from langgraph.func import task\n@task\ndef charge(m):\n    print(m)\n", "charge(1).result()"),
    ],
)
def test_lga201_negatif_appel_voisin(projet, avant, appel):
    assert not lga201(projet, avant + "\n", appel)


@pytest.mark.parametrize(
    "avant, appel",
    [
        ("import stripe, uuid", "stripe.PaymentIntent.create(amount=1, idempotency_key=str(uuid.uuid4()))"),
        (
            "import stripe\nfrom uuid import uuid4",
            "cle = uuid4().hex; stripe.Refund.create(idempotency_key=cle)",
        ),
        ("import stripe", "stripe.PaymentIntent.create(amount=1, idempotency_key=None)"),
        ("import requests", "requests.post('https://x.invalid', json={'idempotency_key': 1})"),
    ],
)
def test_lga201_cle_qui_ne_protege_pas(projet, avant, appel):
    assert lga201(projet, avant + "\n", appel)


def test_lga201_client_d_un_autre_module(projet):
    _, constats = projet(
        {
            "app/clients.py": "import httpx\nfacturation = httpx.Client()\n",
            "app/agent.py": agent(
                "from app.clients import facturation\n", "facturation.post('https://x.invalid')"
            ),
        }
    )
    assert "LGA201" in codes(constats)


OUTIL = """import requests
from langchain_core.tools import tool
@tool
def traiter(x: str) -> str:
    "x"
    {corps}
"""


@pytest.mark.parametrize(
    "corps, attendu",
    [
        ("return requests.post('https://x.invalid').text", True),
        ("return x.upper()", False),
        ("return requests.get('https://x.invalid').text", False),
    ],
)
def test_lga201_le_corps_de_l_outil_decide(projet, corps, attendu):
    assert lga201(projet, OUTIL.format(corps=corps), "traiter.invoke({'x': 'a'})") is attendu


TOOLNODE = """
from langgraph.graph import MessagesState
from langgraph.prebuilt import ToolNode

g = StateGraph(MessagesState)
g.add_node("tools", ToolNode([traiter]))
g.add_edge(START, "tools")
g.add_edge("tools", END)
"""


@pytest.mark.parametrize(
    "corps, attendu",
    [
        ("requests.post('https://x.invalid'); interrupt('ok ?')", 1),
        ("interrupt('ok ?'); requests.post('https://x.invalid')", 0),
        ("requests.post('https://x.invalid')", 0),
    ],
)
def test_lga201_dans_un_outil_qui_interrompt(projet, corps, attendu):
    _, constats = projet({"agent.py": ENTETE + OUTIL.format(corps=corps) + TOOLNODE + COMPILE})
    trouves = [c for c in constats if c.code == "LGA201"]
    assert len(trouves) == attendu
    assert all("L'outil `traiter`" in c.message for c in trouves)


def test_lga201_boucle_en_espagnol(projet):
    """L'effet suit l'interruption, mais la boucle le rejoue à la pause suivante."""
    corps = "for ligne in [1, 2]:\n        interrupt(ligne)\n        enviar_email(ligne)"
    assert lga201(projet, "from correo import enviar_email\n", corps)
