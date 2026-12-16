"""`lgpact contract` : proposer le contrat d'un projet existant, l'écrire, le comparer au code."""

import tomllib

from conftest import ecrire

from lgpact.cli import main
from lgpact.config import charger, lire_table, sans_arguments
from lgpact.contrat import A_CONFIRMER, OBSERVE

PG = 'PostgresSaver.from_conn_string("postgresql://localhost/db")'

# `virement.payer` : approuvé (interruption en amont) et avec clé. `requests.post` : ni l'un ni l'autre.
AGENT = f"""
from langgraph.checkpoint.postgres import PostgresSaver

class Etat(TypedDict):
    demande: str
    email: str
    montant: float

def prevenir(etat):
    requests.post("https://exemple.invalid/hook", json={{"demande": etat["demande"]}})
    return {{}}

def valider(etat):
    interrupt("ok ?")
    return {{}}

def payer(etat):
    self.virement.payer(etat["montant"], idempotency_key=etat["demande"])
    return {{}}

g = StateGraph(Etat)
g.add_node("prevenir", prevenir)
g.add_node("valider", valider)
g.add_node("payer", payer)
g.add_edge(START, "prevenir")
g.add_edge("prevenir", "valider")
g.add_edge("valider", "payer")
g.add_edge("payer", END)
app = g.compile(checkpointer={PG})
"""

PROJET = {
    "agent.py": AGENT,
    "langgraph.json": '{"graphs": {"agent": "./agent.py:app"}, "checkpointer": {"ttl": {"default_ttl": 43200}}}',
    "evals/cas.jsonl": "{}\n",
    ".github/workflows/ci.yml": "jobs:\n  evals:\n    steps:\n      - run: python evals/lancer.py\n",
    "requirements.txt": "langgraph==1.0.2\nlangchain-core==1.0.0\n",
}


def constats_check(dossier, tmp_path, nom: str) -> list[tuple[str, str]]:
    import json

    sortie = tmp_path.parent / f"{tmp_path.name}-{nom}.json"
    code = main(["check", str(dossier), "--sans-dependances", "--format", "json", "--sortie", str(sortie)])
    assert code in {0, 1}, "erreur de configuration"
    return sorted((c["code"], c["message"]) for c in json.loads(sortie.read_text())["constats"])


def test_contrat_propose_valide_et_rechargeable(tmp_path, capsys):
    ecrire(tmp_path, PROJET)
    assert main(["contract", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    donnees = tomllib.loads(sortie)
    config = lire_table(donnees, "stdout")
    assert not config.erreurs
    contrat = config.contrat
    assert [e.appel for e in contrat.effets] == ["requests.post", "virement.payer"]
    poster, payer = contrat.effets
    # Ce qui affaiblirait une règle n'est pas déclaré : la ligne reste en commentaire.
    assert (poster.approbation, poster.idempotent) == (None, None)
    assert (payer.approbation, payer.idempotent) == (True, False)
    assert "nœud « prevenir », agent.py:" in poster.description
    assert "# approbation = false" in sortie and "# idempotent = false" in sortie
    assert contrat.donnees.cles_personnelles == ["email"]
    assert contrat.donnees.retention_jours == 30 and not contrat.donnees.traces_masquees
    assert contrat.evaluation.jeu == "evals" and contrat.evaluation.en_ci
    assert contrat.versions == {"langgraph": "1.0.2", "langchain-core": "1.0.0"}
    # Chaque ligne de valeur dit d'où elle vient.
    for ligne in sortie.splitlines():
        if " = " in ligne.split("#")[0] and "contrat.versions" not in sortie[: sortie.index(ligne)]:
            assert OBSERVE in ligne or A_CONFIRMER in ligne, ligne
    assert "Aucune partie non auditée" in sortie


def test_aller_retour_ecrire_puis_check(tmp_path, capsys):
    ecrire(tmp_path, PROJET)
    avant = constats_check(tmp_path, tmp_path, "avant")
    assert main(["contract", str(tmp_path), "--write"]) == 0
    assert "lgpact.toml" in capsys.readouterr().out
    config = charger(tmp_path)
    assert not config.erreurs and len(config.contrat.effets) == 2
    apres = constats_check(tmp_path, tmp_path, "apres")
    assert not [c for c, _ in apres if c in {"LGA701", "LGA702"}]
    # Le contrat proposé ne dispense d'aucune règle : mêmes constats qu'avant. S'y ajoute LGA605, pour
    # l'effet que le brouillon déclare soumis à approbation et qu'aucune tâche d'évaluation ne nomme.
    assert [c for c in apres if c[0] != "LGA605"] == avant
    assert [m for c, m in apres if c == "LGA605"] and "virement.payer" in apres[-1][1]
    # Et il ne montre aucun écart avec le code dont il sort.
    assert main(["contract", str(tmp_path)]) == 0
    assert "Aucun écart" in capsys.readouterr().out


def test_ecrire_refuse_un_contrat_existant(tmp_path, capsys):
    ecrire(tmp_path, {**PROJET, "lgpact.toml": '[contrat]\nagent = "x"\n'})
    assert main(["contract", str(tmp_path), "--write"]) == 2
    assert "contient déjà un contrat" in capsys.readouterr().err
    assert (tmp_path / "lgpact.toml").read_text() == '[contrat]\nagent = "x"\n'


def test_ecrire_complete_la_configuration_existante(tmp_path):
    ecrire(
        tmp_path, {**PROJET, "lgpact.toml": 'exclure = ["vieux/**"]\n\n[gravites]\nLGA603 = "desactivee"\n'}
    )
    assert main(["contract", str(tmp_path), "--write"]) == 0
    config = charger(tmp_path)
    assert config.exclure == ["vieux/**"] and config.gravites == {"LGA603": "desactivee"}
    assert config.contrat is not None and not config.erreurs


def test_ecrire_dans_pyproject_quand_la_configuration_y_vit(tmp_path):
    ecrire(
        tmp_path,
        {**PROJET, "pyproject.toml": '[project]\nname = "x"\n\n[tool.lgpact]\nexclure = ["vieux/**"]\n'},
    )
    assert main(["contract", str(tmp_path), "--write"]) == 0
    assert not (tmp_path / "lgpact.toml").exists()
    assert "[tool.lgpact.contrat]" in (tmp_path / "pyproject.toml").read_text()
    config = charger(tmp_path)
    assert config.exclure == ["vieux/**"] and len(config.contrat.effets) == 2


def test_parties_non_lues_en_entete(tmp_path, capsys):
    ecrire(
        tmp_path,
        {
            "agent.py": AGENT,
            "autre.py": "from langgraph.prebuilt import create_react_agent\n\nagent = create_react_agent(m, ailleurs)\n",
            "outils.py": """
                from langgraph.prebuilt import ToolNode

                class E(TypedDict):
                    x: str

                h = StateGraph(E)
                h.add_node("outils", ToolNode([chercher]))
                h.add_edge(START, "outils")
                app2 = h.compile()
                """,
        },
    )
    assert main(["contract", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    entete = sortie[: sortie.index("[contrat]")]
    assert "n'a pas pu lire" in entete and "LGA003" in entete and "create_react_agent" in entete
    assert "nœud d'outils « outils » (ToolNode)" in entete
    assert all(ligne.startswith("#") or not ligne for ligne in entete.splitlines())
    # Rien d'observable : les tables facultatives restent en commentaire, le TOML reste valide.
    assert "# [contrat.evaluation]" in sortie and "# [contrat.versions]" in sortie
    assert not lire_table(tomllib.loads(sortie), "stdout").erreurs


def test_ecarts_entre_contrat_et_code(tmp_path, capsys):
    contrat = """
        [contrat]
        agent = "frais"

        [[contrat.effets]]
        appel = "virement.payer"

        [[contrat.effets]]
        appel = "archive.pousser"

        [contrat.donnees]
        cles_personnelles = ["demande", "ancienne"]
        """
    ecrire(tmp_path, {**PROJET, "lgpact.toml": contrat})
    assert main(["contract", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    assert "Contrat de « frais » (lgpact.toml) comparé au code" in sortie
    nouveaux, reste = sortie.split("Effets disparus")
    assert 'appel = "requests.post"' in nouveaux and "virement.payer" not in nouveaux
    assert "- archive.pousser" in reste and "LGA702" in reste
    assert "+ email (Etat, agent.py:" in reste
    assert "absentes de tout état lu (1) : ancienne" in reste


def test_appel_en_chaine_declare_sans_arguments(tmp_path, capsys):
    assert sans_arguments("s.users().messages().send(userId='me', body=f(x)).execute") == (
        "s.users().messages().send().execute"
    )
    agent = AGENT.replace(
        'requests.post("https://exemple.invalid/hook", json={{"demande": etat["demande"]}})',
        "service.users().messages().send(userId='me', body=corps(etat)).execute()",
    ).replace(
        'requests.post("https://exemple.invalid/hook", json={"demande": etat["demande"]})',
        "service.users().messages().send(userId='me', body=corps(etat)).execute()",
    )
    ecrire(tmp_path, {"agent.py": agent})
    assert main(["contract", str(tmp_path), "--write"]) == 0
    capsys.readouterr()
    assert 'appel = "service.users().messages().send().execute"' in (tmp_path / "lgpact.toml").read_text()
    assert not [c for c, _ in constats_check(tmp_path, tmp_path, "chaine") if c in {"LGA701", "LGA702"}]
