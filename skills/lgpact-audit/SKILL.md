---
name: lgpact-audit
description: Lance lgpact sur un projet LangGraph et parcourt les constats avec l'utilisateur, du plus grave au moins grave, en proposant correction ou dérogation pour chacun. À utiliser quand l'utilisateur demande d'auditer un projet LangGraph, « est-ce que mon graphe est prêt pour la prod ? », « lance lgpact », ou avant de fusionner un changement de graphe.
---

# Auditer un projet LangGraph avec lgpact

## 1. Lancer

- Vérifie que la commande existe : `lgpact --version`. Sinon : `pip install git+https://github.com/andrami-pro/lgpact` (ou `uvx --from git+https://github.com/andrami-pro/lgpact lgpact`).
- Changement en cours sur une branche : `lgpact diff --base origin/main --format json --sortie /tmp/lgpact.json`.
- Sinon : `lgpact check --format json --sortie /tmp/lgpact.json`.
- Code de sortie : 0 porte ouverte, 1 porte fermée, 2 erreur d'usage (lis le message et corrige la commande), 3 arrêt sans verdict (ne conclus rien ; montre l'erreur).
- Ajoute `--sans-reseau` si la machine n'a pas d'accès réseau (la règle LGA501 sera « non vérifiée »).

## 2. Résumer

En trois lignes au plus : la porte (ouverte ou fermée), le nombre de bloquants et d'avertissements par famille, et le constat le plus grave. Rien d'autre avant que l'utilisateur ait lu.

## 3. Parcourir

Un constat à la fois, les bloquants d'abord. Pour chacun, applique la méthode de la skill `lgpact-explain` : ce qui a été vu, le scénario concret, la correction minimale, la dérogation possible. Demande ensuite : corriger, déroger ou passer au suivant.

- Regroupe les constats identiques (même règle, même cause) pour ne pas répéter la même explication.
- Les avertissements de la famille présence (LGA6xx) se traitent ensemble, à la fin.
- N'édite aucun fichier sans accord. Une dérogation exige une justification écrite par l'équipe : ne l'invente pas.

## 4. Conclure

Relance la même commande et montre la dernière ligne (la porte). Si l'utilisateur veut un document pour le PO ou le DPO : `lgpact check --format markdown --sortie rapport-lgpact.md`. La partie « Pour le PO et le DPO » de ce rapport est écrite pour eux.

## Limites à rappeler si on te les demande

lgpact lit le code sans l'exécuter. Un graphe très dynamique peut être incomplet ; ce que lgpact ne résout pas ne produit jamais de constat bloquant. `--import` complète la lecture en important les graphes compilés, mais exécute alors le code du projet.
