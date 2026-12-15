"""Le catalogue des règles en anglais : textes complets, `rules` et `explain` sans français, docs/rules.md à jour."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from lgpact.catalogue import REGLES
from lgpact.catalogue_en import TEXTES
from lgpact.cli import main
from lgpact.langue import choisir

CHAMPS = ("titre", "courte", "longue", "correction", "pour_po")
FRANCAIS = re.compile(r"[éèêëàâîïôûùçœÉÈÀÇ«»]")
# Le repère que LGA605 lit dans les Task.md reste en français : c'est un programme qui le lit.
REPERE = "Effet du contrat : "


@pytest.fixture
def anglais():
    choisir("en")
    yield
    choisir("fr")


def test_chaque_regle_a_ses_cinq_textes_anglais():
    assert set(TEXTES) == {r.code for r in REGLES}
    for code, textes in TEXTES.items():
        assert set(textes) == set(CHAMPS), code
        for champ in CHAMPS:
            assert textes[champ].strip(), (code, champ)


def test_textes_anglais_sans_francais(anglais):
    for r in REGLES:
        for champ in CHAMPS:
            texte = getattr(r, champ)
            assert texte == TEXTES[r.code][champ]
            assert not FRANCAIS.search(texte), (r.code, champ, FRANCAIS.search(texte).group())
            assert " :" not in texte.replace(REPERE, ""), (r.code, champ)
            assert texte != getattr(r, f"{champ}_fr"), (r.code, champ)


def test_le_francais_reste_le_francais():
    r = next(r for r in REGLES if r.code == "LGA201")
    assert r.titre == "Effet de bord avant interrupt()"


def test_rules_en_anglais(anglais, capsys):
    assert main(["--lang", "en", "rules"]) == 0
    sortie = capsys.readouterr().out
    assert "Side effect before interrupt()" in sortie
    assert "Effet de bord" not in sortie
    assert not FRANCAIS.search(sortie)


def test_explain_en_anglais(anglais, capsys):
    assert main(["--lang", "en", "explain", "LGA201"]) == 0
    sortie = capsys.readouterr().out
    assert "On resume, the node restarts from the top" in sortie
    assert not FRANCAIS.search(sortie)


def test_docs_rules_a_jour(anglais, capsys):
    main(["--lang", "en", "rules", "--format", "markdown"])
    genere = capsys.readouterr().out
    fichier = Path(__file__).parent.parent / "docs" / "rules.md"
    assert fichier.read_text(encoding="utf-8").strip() == genere.strip(), "lancer `make regles`"
