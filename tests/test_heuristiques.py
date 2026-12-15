"""Classement des appels en effets de bord, et noms de données personnelles."""

import pytest

from lgpact.heuristiques import classer_appel, est_donnee_personnelle, mots


@pytest.mark.parametrize(
    ("appel", "attendu"),
    [
        ("send_email", "envoi"),
        ("requests.post", "envoi"),
        ("slack.chat_postMessage", "envoi"),
        ("requests.delete", "ecriture"),
        ("virement.payer", "paiement"),
        ("stripe.Charge.create", "paiement"),
        ("client.query", "requete"),
        ("cursor.execute", "requete"),
        ("conn.execute", "requete"),
        ("engine.connect().execute", "requete"),
        ("conn.cursor().execute", "requete"),
        ("db.run", "requete"),
        ("self.db.run", "requete"),
        ("db.run_no_throw", "requete"),
        ("pd.read_sql", "requete"),
        ("pd.read_sql_query", "requete"),
        ("bigquery_client.query", "requete"),
        ("moteur.executer", "requete"),
        ("tool.invoke", "outil"),
        ("tools_by_name[nom].invoke", "outil"),
        ("f.write", "ecriture"),
        ("json.dump", "ecriture"),
        ("store.put", "memoire"),
        ("ecrire_audit", "journal"),
        ("logger.info", "journal"),
        ("service.users().messages().send(userId='me', body=b).execute", "envoi"),
        ("service.users().messages().modify(userId='me', id=i).execute", "ecriture"),
        ("service.users().messages().list(userId='me', q=q).execute", None),
        ("parse_email", None),
        ("format_email_markdown", None),
        ("llm_with_tools.invoke", None),
        ("moteur.dry_run", None),
        ("charger_utilisateur", None),
        ("arbre.sql", None),
        ("items.remove", None),
        ("agent.run", None),
        ("chain.run", None),
        ("asyncio.run", None),
        ("app.run", None),
        ("service.spreadsheets().values().get(spreadsheetId=i).execute", None),
    ],
)
def test_classer_appel(appel, attendu):
    assert classer_appel(appel) == attendu


def test_mots():
    assert mots("ecrireAuditJSON") == ["ecrire", "audit", "json"]
    assert mots("date_de_naissance") == ["date", "de", "naissance"]


@pytest.mark.parametrize(
    "nom", ["salaire", "salaire_brut", "email_input", "dateNaissance", "arret_maladie", "NIR", "iban"]
)
def test_donnees_personnelles(nom):
    assert est_donnee_personnelle(nom)


@pytest.mark.parametrize(
    "nom", ["question", "sql", "tentatives", "nom_table", "messages", "mailbox_id_count"]
)
def test_pas_des_donnees_personnelles(nom):
    assert not est_donnee_personnelle(nom)
