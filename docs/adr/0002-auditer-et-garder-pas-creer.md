# lgpact audite et garde des projets existants ; il ne les crée pas

**Remplacée par l'[ADR 0004](0004-creer-adopter-garder-sous-contrat.md) le 2026-12-15.**

La création d'un projet LangGraph avec un agent de code est déjà couverte par les skills officielles de LangChain (`langchain-ai/langchain-skills`, MIT, maintenues), alors qu'aucun outil mûr ne vérifie la compatibilité des fils en cours, le rejeu après une interruption ou les données personnelles dans l'état (veille du 2026-12-14). lgpact se limite donc à l'audit et à la comparaison de versions, et renvoie vers ces skills pour la création au lieu de les réécrire.
