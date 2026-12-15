"""Huit défauts trouvés à l'essai sur un projet réel, chacun reproduit sur le projet miniature de `essai/`.

Le projet d'origine est un assistant de courrier en plusieurs fichiers : trois d'entre eux définissent
un graphe `agent_builder` avec les mêmes nœuds, et les outils s'exécutent par leur nom.
"""

import json
import shutil

import pytest
from conftest import ecrire
from essai.projet import ALIAS, CONTRAT, GRAPHE, HITL, OUTILS, RENOMME, TRACES, assistant, depot
from essai.projet import git as git_
from test_commande_migrate import JOUR, appliquer, blocs

from lgpact.cli import main
from lgpact.comparaison import comparer, marquer_origines
from lgpact.config import charger
from lgpact.migration import Migration
from lgpact.projet import lire_projet
from lgpact.regles import auditer, finaliser

OPTIONS = ["--sans-reseau", "--sans-dependances"]


def de(constats, code):
    return [c for c in constats if c.code == code]


def lire(dossier):
    config = charger(dossier)
    p = lire_projet(dossier, config)
    return p, config, finaliser(auditer(p, config), config)


def deux_revisions(tmp_path, avant: dict[str, str], apres: dict[str, str]):
    base, tete = ecrire(tmp_path / "base", avant), ecrire(tmp_path / "tete", apres)
    config = charger(tete)
    return base, tete, config, lire_projet(base, config), lire_projet(tete, config)


def migration(tmp_path, avant: dict[str, str], apres: dict[str, str]) -> str:
    base, tete, config, p_base, p_tete = deux_revisions(tmp_path, avant, apres)
    return Migration(p_base, p_tete, base, tete, config, "main", "", JOUR).markdown()


@pytest.fixture
def git():
    if shutil.which("git") is None:
        pytest.skip("git absent")


def diff_json(depot_, tmp_path, tete: str, *options: str) -> tuple[int, dict]:
    sortie = tmp_path / f"{tete}.json"
    code = main(["diff", "--base", "main", "--head", tete, str(depot_), *OPTIONS, *options, "--format", "json", "--sortie", str(sortie)])  # fmt: skip
    return code, json.loads(sortie.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- 1. le bon fichier


def test_graphes_homonymes_apparies_par_fichier(tmp_path):
    # Trois fichiers ont un graphe `agent_builder` ; le nœud n'est renommé que dans l'un.
    _, _, _config, p_base, p_tete = deux_revisions(tmp_path, assistant(), assistant(RENOMME))
    (c,) = comparer(p_base, p_tete)
    assert c.code == "LGA101" and c.endroit.fichier == HITL and c.details["renomme_en"] == "validation"
    assert c.details["graphe_ident"].startswith(HITL + "::")


def test_graphes_homonymes_negatif_rien_ne_change(tmp_path):
    # Un graphe ajouté dans un quatrième fichier, sous le même nom, ne s'apparie avec aucun ancien.
    apres = assistant() | {"src/assistant/autre.py": RENOMME}
    _, _, _config, p_base, p_tete = deux_revisions(tmp_path, assistant(), apres)
    assert comparer(p_base, p_tete) == []


def test_migrate_ecrit_pour_le_fichier_renomme(tmp_path):
    document = migration(tmp_path, assistant(), assistant(RENOMME))
    assert f"## LGA101 · nœud « relecture » (graphe `agent_builder`, `{HITL}`)" in document
    assert f"À ajouter dans `{HITL}`, après la ligne" in document
    assert "simple.py" not in document and "memoire.py" not in document
    # La même déduction que `diff` (« renommé en « validation » ? ») et la fonction de la révision migrée.
    assert "renommé en « validation » ?" in document
    (fragment,) = blocs(document, "python")
    assert fragment.startswith(
        'agent_builder.add_node("relecture", validation)  # ancien nom de « validation »'
    )
    assert "sans remplaçant reconnaissable" not in document


def test_migrate_applique_tel_quel_ouvre_la_porte(tmp_path, git, capsys):
    d = depot(tmp_path / "depot", {"main": assistant(), "renomme": assistant(RENOMME)})
    assert main(["diff", "--base", "main", "--head", "renomme", str(d), *OPTIONS]) == 1
    capsys.readouterr()
    assert main(["migrate", "--base", "main", "--head", "renomme", str(d)]) == 0
    document = capsys.readouterr().out
    # Appliqué sur la branche migrée, puis comparé depuis l'arbre de travail.
    git_(d, "checkout", "-q", "renomme")
    appliquer(document, d)
    assert main(["diff", "--base", "main", str(d), *OPTIONS]) == 0
    sortie = capsys.readouterr().out
    assert "LGA101" not in sortie and "DÉROGATION LGA402" in sortie
    assert "Porte ouverte : 0 constat(s) bloquant(s) nouveau(x)" in sortie.replace("\n", " ")


def test_migrate_ne_propose_pas_un_add_node_en_double(tmp_path):
    # L'ancien nom est déjà enregistré, dans une fonction que lgpact ne rattache pas au graphe.
    deja = RENOMME + (
        '\n\ndef completer(agent_builder):\n    agent_builder.add_node("relecture", validation)\n'
    )
    document = migration(tmp_path, assistant(), assistant(deja))
    assert "Pas de fragment proposé" in document and "enregistre déjà un nœud « relecture »" in document
    assert not blocs(document, "python") and not blocs(document, "toml")


def test_migrate_negatif_add_node_d_un_autre_graphe_du_fichier(tmp_path):
    # Un autre graphe du même fichier a un nœud « relecture » : ce n'est pas un doublon.
    autre = RENOMME + (
        "\n\nsecond = StateGraph(Etat)\n"
        'second.add_node("relecture", rediger)\n'
        'second.add_edge(START, "relecture")\n'
        "second_compile = second.compile()\n"
    )
    document = migration(tmp_path, assistant(), assistant(autre))
    assert "Pas de fragment proposé" not in document
    assert 'agent_builder.add_node("relecture", validation)' in blocs(document, "python")[0]


# --------------------------------------------------------------------------- 2. la dérogation étroite


def test_derogation_proposee_nomme_le_fichier(tmp_path):
    document = migration(tmp_path, assistant(), assistant(RENOMME))
    (derogation,) = blocs(document, "toml")
    assert f'endroit = "{HITL}:relecture"' in derogation


def test_derogation_avec_graphe_quand_le_fichier_a_un_homonyme(tmp_path):
    second = (
        "\n\nsecond = StateGraph(Etat)\n"
        'second.add_node("relecture", rediger)\n'
        'second.add_edge(START, "relecture")\n'
        "second_compile = second.compile()\n"
    )
    document = migration(tmp_path, assistant(GRAPHE + second), assistant(RENOMME + second))
    (derogation,) = blocs(document, "toml")
    assert f'endroit = "{HITL}:agent_builder:relecture"' in derogation


@pytest.mark.parametrize(
    ("endroit", "couverts"),
    [
        ("relecture", 3),  # le nom seul : les trois fichiers
        (f"{HITL}:relecture", 1),
        (f"{HITL}:agent_builder:relecture", 1),
        (f"{HITL}:autre_graphe:relecture", 0),
        ("src/assistant/absent.py:relecture", 0),
    ],
)
def test_derogation_fichier_noeud_ne_couvre_que_ce_fichier(tmp_path, endroit, couverts):
    derogation = (
        f'\n[[derogations]]\nregle = "LGA201"\nendroit = "{endroit}"\n'
        'justification = "Rejeu accepté : les outils lus avant la validation ne font que lire."\n'
        'auteur = "essai"\ndate = "2026-12-15"\n'
    )
    _, _, constats = lire(ecrire(tmp_path, assistant(contrat=CONTRAT + derogation)))
    lga201 = de(constats, "LGA201")
    assert len(lga201) == 3 and sum(not c.bloque for c in lga201) == couverts
    if couverts == 1:
        assert [c.endroit.fichier for c in lga201 if not c.bloque] == [HITL]


# --------------------------------------------------------------------------- 3. nouveau ou hérité


@pytest.fixture
def branches(tmp_path, git):
    sans_filtre = GRAPHE.replace('if appel["name"] not in ["envoyer_email"]:', "if appel:")
    return depot(
        tmp_path / "depot",
        {
            "main": assistant(**TRACES),
            "renomme": assistant(RENOMME),
            "alias": assistant(ALIAS),
            "deplace": assistant("# un commentaire qui décale toutes les lignes\n" + GRAPHE),
            "aggrave": assistant(sans_filtre),
        },
    )


def test_diff_ne_ferme_que_sur_un_bloquant_nouveau(branches, tmp_path, capsys):
    # La dette de `main` (LGA201 et LGA202 dans trois fichiers) ne ferme pas la porte d'un changement neutre.
    assert main(["check", str(branches), *OPTIONS]) == 1
    capsys.readouterr()
    code, rapport = diff_json(branches, tmp_path, "deplace")
    assert code == 0 and rapport["porte"] == "ouverte" and rapport["porte_sur"] == "nouveaux"
    assert rapport["resume"]["nouveaux"] == {"bloquants": 0, "avertissements": 0, "derogations": 0}
    assert rapport["resume"]["herites"]["bloquants"] == 6
    assert {c["origine"] for c in rapport["constats"]} == {"herite"}


def test_diff_gate_all_ferme_sur_tout_bloquant(branches, tmp_path):
    code, rapport = diff_json(branches, tmp_path, "deplace", "--gate", "all")
    assert code == 1 and rapport["porte"] == "fermee" and rapport["porte_sur"] == "tous"


def test_diff_renommage_un_nouveau_le_reste_herite(branches, tmp_path, capsys):
    code, rapport = diff_json(branches, tmp_path, "renomme")
    assert code == 1 and rapport["resume"]["nouveaux"]["bloquants"] == 1
    nouveaux = [c for c in rapport["constats"] if c["origine"] == "nouveau"]
    assert [c["code"] for c in nouveaux] == ["LGA101"]
    # Les constats du nœud renommé restent hérités : même règle, même fichier, même nœud sous son nouveau nom.
    herites = [c for c in rapport["constats"] if c["endroit"]["fichier"] == HITL and c["code"] == "LGA201"]
    assert [(c["endroit"]["noeud"], c["origine"]) for c in herites] == [("validation", "herite")]
    assert rapport["resume"]["herites"]["bloquants"] == 6

    assert main(["diff", "--base", "main", "--head", "renomme", str(branches), *OPTIONS]) == 1
    sortie = capsys.readouterr().out
    assert "BLOQUANT LGA101" in sortie and "BLOQUANT LGA201" not in sortie
    assert "HÉRITÉ LGA201 Effet de bord avant interrupt() : 3 bloquant(s)" in sortie
    derniere = " ".join(sortie.strip().split("\n\n")[-1].split())
    assert derniere.startswith(
        "Porte fermée : 1 constat(s) bloquant(s) nouveau(x), 0 avertissement(s) nouveau(x)"
    )
    assert "hérités de main (ne ferment pas cette porte) : 6 bloquant(s), 16 avertissement(s)" in derniere


def test_diff_bloquant_introduit_par_le_changement(branches, tmp_path):
    # Le filtre par nom retiré : `envoyer_email` atteint un appel sans interruption. Nouveau, et bloquant.
    code, rapport = diff_json(branches, tmp_path, "aggrave")
    nouveaux = [
        (c["code"], c["endroit"]["fichier"]) for c in rapport["constats"] if c["origine"] == "nouveau"
    ]
    assert code == 1 and ("LGA204", HITL) in nouveaux
    assert all(fichier == HITL for _, fichier in nouveaux)


def test_diff_origine_en_sarif_et_markdown(branches, tmp_path):
    sarif, md = tmp_path / "r.sarif", tmp_path / "r.md"
    base = ["diff", "--base", "main", "--head", "renomme", str(branches), *OPTIONS]
    assert main([*base, "--format", "sarif", "--sortie", str(sarif)]) == 1
    etats = [(r["ruleId"], r["baselineState"]) for r in json.loads(sarif.read_text())["runs"][0]["results"]]
    assert ("LGA101", "new") in etats and ("LGA201", "unchanged") in etats
    assert {e for _, e in etats} == {"new", "unchanged"}
    assert main([*base, "--format", "markdown", "--sortie", str(md)]) == 1
    texte = md.read_text(encoding="utf-8")
    assert "Hérités de `main`" in texte and "| LGA201 " in texte


def test_check_ne_marque_aucune_origine(branches, tmp_path):
    sortie = tmp_path / "check.json"
    assert main(["check", str(branches), *OPTIONS, "--format", "json", "--sortie", str(sortie)]) == 1
    rapport = json.loads(sortie.read_text(encoding="utf-8"))
    assert rapport["porte_sur"] == "tous" and all(c["origine"] is None for c in rapport["constats"])
    assert "nouveaux" not in rapport["resume"] or rapport["resume"]["nouveaux"]["bloquants"] == 6


def test_marquer_origines_un_constat_de_plus_est_nouveau(tmp_path):
    # Deux nœuds identiques dans la base, trois dans la tête : un seul constat est nouveau.
    _, _, config, p_base, p_tete = deux_revisions(
        tmp_path, assistant(), assistant() | {"src/assistant/quatrieme.py": GRAPHE}
    )
    tete = finaliser(auditer(p_tete, config), config)
    marquer_origines(tete, finaliser(auditer(p_base, config), config), p_base, p_tete)
    nouveaux = [c for c in tete if c.origine == "nouveau"]
    assert nouveaux and {c.endroit.fichier for c in nouveaux} == {"src/assistant/quatrieme.py"}
    assert {c.origine for c in tete if c.endroit.fichier == HITL} == {"herite"}


# --------------------------------------------------------------------------- 4. deux noms, un constat


def test_alias_de_migration_signale_une_fois(tmp_path):
    _, _, constats = lire(ecrire(tmp_path, assistant(ALIAS, **TRACES)))
    for code in ("LGA201", "LGA203", "LGA305"):
        (c,) = [c for c in de(constats, code) if c.endroit.fichier == HITL and c.endroit.noeud]
        assert c.endroit.noeud == "validation" and c.details["alias"] == ["relecture"], code
        assert "« validation » (aussi enregistré sous « relecture »)" in c.message


def test_alias_negatif_deux_fonctions_deux_constats(tmp_path):
    # Deux nœuds qui exécutent deux fonctions différentes, même corps : deux constats, sans alias.
    deux = RENOMME.replace(
        "\n\nagent_builder = ", "\n\n" + _fonction("relecture") + "\n\nagent_builder = "
    ).replace(
        'agent_builder.add_node("validation", validation)\n',
        'agent_builder.add_node("validation", validation)\nagent_builder.add_node("relecture", relecture)\n'
        'agent_builder.add_edge("validation", "relecture")\n',
    )
    _, _, constats = lire(ecrire(tmp_path, assistant(deux)))
    lga201 = [c for c in de(constats, "LGA201") if c.endroit.fichier == HITL]
    assert sorted(c.endroit.noeud for c in lga201) == ["relecture", "validation"]
    assert all("aussi enregistré" not in c.message for c in lga201)


def _fonction(nom: str) -> str:
    debut = GRAPHE.index("def relecture")
    return GRAPHE[debut : GRAPHE.index("\n\n\nagent_builder")].replace("relecture", nom)


def test_derogation_sur_l_ancien_nom_couvre_le_constat(tmp_path):
    derogation = (
        f'\n[[derogations]]\nregle = "LGA201"\nendroit = "{HITL}:relecture"\n'
        'justification = "Rejeu accepté pendant la migration des fils en pause."\n'
        'auteur = "essai"\ndate = "2026-12-15"\n'
    )
    _, _, constats = lire(ecrire(tmp_path, assistant(ALIAS, contrat=CONTRAT + derogation)))
    (c,) = [c for c in de(constats, "LGA201") if c.endroit.fichier == HITL]
    assert not c.bloque and c.derogation is not None


# --------------------------------------------------------------------------- 5. la provenance des variables


def test_lga305_suit_la_variable_locale_jusqu_a_la_cle(tmp_path):
    # `resume` vient de `auteur` et `sujet`, eux-mêmes lus dans `courriel = etat["courriel"]`.
    _, _, constats = lire(ecrire(tmp_path, assistant(**TRACES)))
    lga305 = de(constats, "LGA305")
    assert len(lga305) == 3
    c = next(c for c in lga305 if c.endroit.fichier == HITL)
    assert c.details["cles"] == ["courriel"]
    assert "passe « courriel » (par la variable `resume`) à `interrupt()`" in c.message
    assert "le contrat déclare ces clés données personnelles" in c.message


@pytest.mark.parametrize(
    "derive",
    [
        'resume = f"{len(courriel)} pièce(s)"',  # une mesure ne porte pas la donnée
        'resume = hash(courriel["de"])',
        'resume = masquer(courriel["de"])',
        'resume = etat["messages"][-1].content',  # une autre clé, non déclarée personnelle
        'resume = "à valider"',
    ],
)
def test_lga305_negatif_la_variable_ne_derive_pas_de_la_cle(tmp_path, derive):
    sans = GRAPHE.replace('resume = f"{auteur} : {sujet}"', derive)
    assert sans != GRAPHE
    _, _, constats = lire(ecrire(tmp_path, assistant(sans, **TRACES)))
    assert [c.endroit.fichier for c in de(constats, "LGA305") if c.endroit.fichier == HITL] == []


@pytest.mark.parametrize(
    "derive",
    [
        "resume = courriel",
        'resume = etat.get("courriel")',
        'resume = formater(courriel)["texte"]',
        'parties = []\n    parties.append(sujet)\n    resume = " ".join(parties)',
        'resume = "Objet : %s" % sujet',
    ],
)
def test_lga305_formes_de_derivation(tmp_path, derive):
    avec = GRAPHE.replace('resume = f"{auteur} : {sujet}"', derive)
    _, _, constats = lire(ecrire(tmp_path, assistant(avec, **TRACES)))
    (c,) = [c for c in de(constats, "LGA305") if c.endroit.fichier == HITL]
    assert c.details["cles"] == ["courriel"]


JOURNAL = """
import logging

logger = logging.getLogger(__name__)
"""
JOURNALISE = (JOURNAL + GRAPHE).replace(
    "    resultats = []\n", '    resultats = []\n    logger.info("à valider : %s", resume)\n'
)


def test_lga304_suit_la_meme_provenance(tmp_path):
    _, _, constats = lire(ecrire(tmp_path, assistant(JOURNALISE)))
    (c,) = de(constats, "LGA304")
    assert c.endroit.fichier == HITL and "courriel" in c.message and "`resume`" in c.message
    # Négatif : la variable journalisée ne dérive d'aucune clé déclarée.
    neutre = JOURNALISE.replace(
        'logger.info("à valider : %s", resume)', 'logger.info("%s outil(s)", len(resultats))'
    )
    _, _, constats = lire(ecrire(tmp_path / "neutre", assistant(neutre)))
    assert not de(constats, "LGA304")


def test_contract_write_puis_check_garde_lga305(tmp_path, capsys):
    # Avant : `contract --write` écrivait `cles_personnelles` et LGA305 disparaissait (feu vert trompeur),
    # parce que la règle comparait le nom de la variable locale à la liste déclarée.
    sans_contrat = GRAPHE.replace("courriel", "email_input").replace("resume", "email_markdown")
    fichiers = {f"src/assistant/{nom}.py": sans_contrat for nom in ("simple", "hitl", "memoire")}
    dossier = ecrire(tmp_path, fichiers | {"src/assistant/outils.py": OUTILS} | TRACES)
    _, _, avant = lire(dossier)
    assert len(de(avant, "LGA305")) == 3
    assert main(["contract", str(dossier), "--write"]) == 0
    capsys.readouterr()
    _, config, apres = lire(dossier)
    assert "email_input" in config.contrat.donnees.cles_personnelles
    assert len(de(apres, "LGA305")) == 3
    assert all("« email_input » (par la variable `email_markdown`)" in c.message for c in de(apres, "LGA305"))
    assert not de(apres, "LGA701") and not de(apres, "LGA702")


# --------------------------------------------------------------------------- 6. les outils choisis à l'exécution


def contrat_outil(nom: str = "envoyer_email", champs: str = "approbation = true\nidempotent = false") -> str:
    return f'[contrat]\nobjectif = "Répondre au courrier"\n\n[[contrat.effets]]\noutil = "{nom}"\n{champs}\n'


def test_outils_du_projet_extraits(tmp_path):
    p, _, _ = lire(ecrire(tmp_path, assistant()))
    assert sorted(p.outils) == ["archiver", "envoyer_email", "lire_agenda"]
    envoi = p.outils["envoyer_email"]
    assert envoi.fichier == "src/assistant/outils.py"
    assert [e.appel for e in envoi.fonction.effets_tous] == ["requests.post"]
    relecture = next(g for g in p.graphes if g.fichier == HITL).noeuds["relecture"]
    sites = [e.execution for e in relecture.fonction.effets_tous if e.execution]
    assert len(sites) == 2
    # Avant l'interruption : tout sauf `envoyer_email`. Après : l'outil filtré, précédé d'un `interrupt()`.
    assert [s.possible("envoyer_email") for s in sites] == [False, True]
    assert [s.interruption for s in sites] == ["non", "oui"]


def test_lga204_outil_approuve_par_le_filtre_par_nom(tmp_path):
    _, _, constats = lire(ecrire(tmp_path, assistant()))
    assert not de(constats, "LGA204") and not de(constats, "LGA003") and not de(constats, "LGA702")
    # LGA203 descend dans le corps de l'outil déclaré non idempotent.
    (c,) = [c for c in de(constats, "LGA203") if c.endroit.fichier == "src/assistant/outils.py"]
    assert "L'outil `envoyer_email` a un effet de bord (`requests.post`" in c.message
    assert "alors que le contrat déclare l'outil `envoyer_email` non idempotent" in c.message


@pytest.mark.parametrize(
    "filtre",
    [
        'if appel["name"] not in ["lire_agenda"]:',  # l'envoi passe par la branche sans interruption
        'if appel["name"] in ["envoyer_email", "lire_agenda"]:',
        'if appel["name"] == "envoyer_email":',
    ],
)
def test_lga204_bloquant_quand_l_outil_evite_l_interruption(tmp_path, filtre):
    ouvert = GRAPHE.replace('if appel["name"] not in ["envoyer_email"]:', filtre)
    _, _, constats = lire(ecrire(tmp_path, assistant(ouvert)))
    (c,) = [c for c in de(constats, "LGA204") if c.endroit.fichier == HITL]
    assert c.bloque and c.endroit.noeud == "relecture" and "`envoyer_email`" in c.message
    assert "alors que le contrat déclare l'outil `envoyer_email` soumis à approbation" in c.message


def test_lga204_filtre_par_une_liste_nommee(tmp_path):
    nommee = GRAPHE.replace('not in ["envoyer_email"]', "not in A_VALIDER").replace(
        "class Etat", 'A_VALIDER = ["envoyer_email"]\n\n\nclass Etat'
    )
    _, _, constats = lire(ecrire(tmp_path, assistant(nommee)))
    assert not [c for c in de(constats, "LGA204") + de(constats, "LGA003") if c.endroit.fichier == HITL]


def test_lga003_outil_non_verifie_quand_le_filtre_est_illisible(tmp_path):
    illisible = GRAPHE.replace('if appel["name"] not in ["envoyer_email"]:', "if sans_risque(appel):")
    _, _, constats = lire(ecrire(tmp_path, assistant(illisible)))
    assert not [c for c in de(constats, "LGA204") if c.endroit.fichier == HITL and c.bloque]
    (c,) = [c for c in de(constats, "LGA003") if c.endroit.fichier == HITL]
    assert c.message.startswith("Outil non vérifié : ") and "`envoyer_email`" in c.message
    assert "LGA204 n'a pas pu trancher" in c.message


def test_lga003_effet_declare_non_verifie(tmp_path):
    # `archiver` existe dans le code, mais aucune liste d'outils d'un nœud ne le contient.
    _, _, constats = lire(ecrire(tmp_path, assistant(contrat=contrat_outil("archiver"))))
    (c,) = de(constats, "LGA003")
    assert c.message.startswith("Effet déclaré non vérifié : l'outil `archiver` existe dans le code")
    assert c.endroit.fichier == "src/assistant/outils.py" and not de(constats, "LGA702")


def test_lga003_appel_declare_hors_de_tout_noeud(tmp_path):
    contrat = (
        '[contrat]\nobjectif = "x"\n\n[[contrat.effets]]\nappel = "requests.delete"\napprobation = true\n'
    )
    _, _, constats = lire(ecrire(tmp_path, assistant(contrat=contrat)))
    (c,) = de(constats, "LGA003")
    assert c.message.startswith("Effet déclaré non vérifié : `requests.delete` existe dans le code")
    assert not de(constats, "LGA702")


def test_appel_declare_dans_le_corps_d_un_outil(tmp_path):
    # L'appel réel est déclaré : il est vérifié par les nœuds qui exécutent l'outil qui le contient.
    contrat = '[contrat]\nobjectif = "x"\n\n[[contrat.effets]]\nappel = "requests.post"\napprobation = true\n'
    _, _, constats = lire(ecrire(tmp_path, assistant(contrat=contrat)))
    assert not de(constats, "LGA204") and not de(constats, "LGA003") and not de(constats, "LGA702")
    ouvert = GRAPHE.replace('not in ["envoyer_email"]', 'not in ["lire_agenda"]')
    _, _, constats = lire(ecrire(tmp_path / "ouvert", assistant(ouvert, contrat=contrat)))
    (c,) = [c for c in de(constats, "LGA204") if c.endroit.fichier == HITL]
    assert c.bloque and "`requests.post`" in c.message and "`envoyer_email`" in c.message


def test_lga702_outil_declare_inconnu(tmp_path):
    _, _, constats = lire(ecrire(tmp_path, assistant(contrat=contrat_outil("envoyer_fax"))))
    (c,) = de(constats, "LGA702")
    assert "envoyer_fax" in c.message and not de(constats, "LGA003")


def test_outil_execute_par_toolnode(tmp_path):
    toolnode = GRAPHE.replace(
        "from assistant.outils import PAR_NOM",
        "from langgraph.prebuilt import ToolNode\n\nfrom assistant.outils import OUTILS, PAR_NOM",
    ).replace(
        'agent_builder.add_edge(START, "rediger")',
        'agent_builder.add_node("outils", ToolNode(OUTILS))\nagent_builder.add_edge("rediger", "outils")\n'
        'agent_builder.add_edge(START, "rediger")',
    )
    _, _, constats = lire(ecrire(tmp_path, assistant(toolnode)))
    # Le `ToolNode` exécute `envoyer_email` sans qu'aucun nœud d'approbation ne le précède.
    (c,) = [c for c in de(constats, "LGA204") if c.endroit.fichier == HITL]
    assert c.bloque and c.endroit.noeud == "outils" and "`envoyer_email`" in c.message


@pytest.mark.parametrize(
    ("effet", "erreur"),
    [
        ('description = "sans nom"', "n'a pas de champ `appel` ni de champ `outil`"),
        ('appel = "requests.post"\noutil = "envoyer_email"', "déclare à la fois `appel` et `outil`"),
        ('outil = "envoyer_email"\n\n[[contrat.effets]]\noutil = "envoyer_email"', "est déclaré deux fois"),
    ],
)
def test_contrat_outil_erreurs_de_configuration(tmp_path, effet, erreur):
    ecrire(tmp_path, {"lgpact.toml": f'[contrat]\nobjectif = "x"\n\n[[contrat.effets]]\n{effet}\n'})
    assert erreur in " ; ".join(charger(tmp_path).erreurs)


def test_contract_propose_un_bloc_par_outil_a_effet(tmp_path, capsys):
    dossier = ecrire(tmp_path, assistant(contrat=None))
    assert main(["contract", str(dossier)]) == 0
    brouillon = capsys.readouterr().out
    assert 'outil = "envoyer_email"' in brouillon and "`requests.post`" in brouillon
    assert 'outil = "archiver"' in brouillon and "aucun nœud rattaché" in brouillon
    assert 'outil = "lire_agenda"' not in brouillon  # son corps n'a aucun effet de bord reconnu
    # Une fois écrit, le contrat ne produit ni LGA701 ni LGA702, et dit ce qui reste non vérifié.
    assert main(["contract", str(dossier), "--write"]) == 0
    _, config, constats = lire(dossier)
    assert config.contrat.outil("envoyer_email") is not None
    assert not de(constats, "LGA701") and not de(constats, "LGA702")
    assert ["archiver" in c.message for c in de(constats, "LGA003")] == [True]


def test_lga605_par_le_nom_de_l_outil(tmp_path):
    _, _, constats = lire(ecrire(tmp_path, assistant()))
    (c,) = de(constats, "LGA605")
    assert "L'outil `envoyer_email`" in c.message and "`Effet du contrat : envoyer_email`" in c.message
    tache = {"evals/courrier/tasks/envoi/Task.md": "# Envoi\n\nEffet du contrat : envoyer_email\n"}
    _, _, constats = lire(ecrire(tmp_path / "couvert", assistant(**tache)))
    assert not de(constats, "LGA605")


# --------------------------------------------------------------------------- 7. un constat par appel

DEUX_EFFETS = """
class Etat(TypedDict, total=False):
    fil: str

def planifier(etat):
    client.runs.delete(etat["fil"])
    requests.post(URL, json={"fil": etat["fil"], "role": "assistant"})
    requests.post(URL, json={"fil": etat["fil"], "role": "rappel"})
    return {}

g = StateGraph(Etat)
g.add_node("planifier", planifier)
g.add_edge(START, "planifier")
g.add_edge("planifier", END)
graphe = g.compile()
"""


def test_lga203_un_constat_par_appel_distinct(projet):
    _, constats = projet({"agent.py": DEUX_EFFETS})
    lga203 = de(constats, "LGA203")
    # Deux appels distincts : deux constats. Le même appel écrit deux fois n'en fait qu'un.
    assert sorted(c.details["appel"] for c in lga203) == ["client.runs.delete", "requests.post"]
    assert all(c.endroit.noeud == "planifier" for c in lga203)


def test_lga203_negatif_un_seul_appel_sans_cle(projet):
    avec_cle = (
        DEUX_EFFETS.replace(
            'requests.post(URL, json={"fil": etat["fil"], "role": "assistant"})',
            'requests.post(URL, json={"fil": etat["fil"]}, idempotency_key=cle)',
        )
        .replace('    requests.post(URL, json={"fil": etat["fil"], "role": "rappel"})\n', "")
        .replace("def planifier(etat):", 'def planifier(etat):\n    cle = etat["fil"] + ":planifier"')
    )
    _, constats = projet({"agent.py": avec_cle})
    assert [c.details["appel"] for c in de(constats, "LGA203")] == ["client.runs.delete"]


# --------------------------------------------------------------------------- 8. messages et évaluations


def test_lga203_meme_tournure_pour_tous_les_effets_declares(projet):
    contrat = (
        '[contrat]\nobjectif = "x"\n\n[[contrat.effets]]\nappel = "client.runs.delete"\nidempotent = false\n\n'
        '[[contrat.effets]]\nappel = "requests.post"\nidempotent = false\n'
    )
    _, constats = projet({"agent.py": DEUX_EFFETS, "lgpact.toml": contrat})
    messages = sorted(c.message for c in de(constats, "LGA203"))
    assert len(messages) == 2
    for message, appel in zip(messages, ["client.runs.delete", "requests.post"], strict=True):
        assert message.endswith(f", alors que le contrat déclare `{appel}` non idempotent.")


def test_lga203_negatif_sans_contrat_la_phrase_s_arrete_a_l_appel(projet):
    _, constats = projet({"agent.py": DEUX_EFFETS})
    assert de(constats, "LGA203") and all(
        "alors que le contrat" not in c.message for c in de(constats, "LGA203")
    )


@pytest.mark.parametrize(
    ("chemin", "exclu"),
    [
        ("evals/courrier/tasks/envoi/environment/agent.py", True),
        ("evals/courrier/commun/agent.py", True),
        ("evals/courrier/agent.py", False),  # sous `evals/`, mais ni tâche, ni commun, ni suite déclarée
        ("src/assistant/environnement.py", False),
    ],
)
def test_donnees_personnelles_hors_des_environnements_d_evaluation(tmp_path, chemin, exclu):
    _, _, constats = lire(ecrire(tmp_path, assistant(**{chemin: JOURNALISE}, **TRACES)))
    ici = [c.code for c in constats if c.endroit.fichier == chemin]
    for code in ("LGA304", "LGA305"):
        assert (code not in ici) is exclu, code
    assert "LGA201" in ici  # les autres règles s'y appliquent comme ailleurs


def test_suite_d_evaluation_declaree_exclue(tmp_path):
    chemin = "bancs/courrier/agent.py"
    suite = CONTRAT + '\n[contrat.evaluation]\nsuite = "bancs/courrier"\n'
    _, _, constats = lire(ecrire(tmp_path, assistant(contrat=suite, **{chemin: JOURNALISE}, **TRACES)))
    assert not [c for c in constats if c.endroit.fichier == chemin and c.code in ("LGA304", "LGA305")]
    _, _, constats = lire(ecrire(tmp_path / "sans", assistant(**{chemin: JOURNALISE}, **TRACES)))
    assert {"LGA304", "LGA305"} <= {c.code for c in constats if c.endroit.fichier == chemin}
