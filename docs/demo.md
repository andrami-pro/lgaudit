# Démo de lgpact en 5 minutes

Script de démonstration, minuté. Tout se lance depuis la racine du dépôt lgpact.

## Avant la démo (une fois)

```bash
uv sync --all-extras
demo/scenario_migration/generer.sh     # dépôt git du scénario de migration (branches main, cassante, additive)
demo/public/cloner.sh                  # langchain-ai/agents-from-scratch à la révision 603fc7a
alias lgpact="uv run lgpact"
```

Ouvrir dans un onglet [demo/public/rapport-agents-from-scratch.md](../demo/public/rapport-agents-from-scratch.md) (rendu GitHub, avec les diagrammes) et préparer un terminal large.

## 0:00, le problème (30 s)

« Pour créer un agent LangGraph, il y a les skills officielles. Pour l'observer, LangSmith ou Langfuse. Entre les deux, au moment de fusionner un changement, rien ne dit : ce renommage va casser les conversations en pause, cet envoi d'e-mail va partir deux fois après validation humaine, ces données personnelles restent dans les points de reprise pour toujours. lgpact est cette porte : des règles déterministes, sans modèle, qui lisent le code sans l'exécuter. »

## 0:30, un audit sur un vrai projet public (1 min 30)

```bash
lgpact check demo/public/agents-from-scratch --sans-reseau
```

Le projet : le cours officiel `agents-from-scratch` de LangChain, un assistant e-mail avec validation humaine par `interrupt()`.

Montrer, dans cet ordre :

1. La dernière ligne : **porte fermée**, et le code de sortie (`echo $?` donne 1) : c'est ce qui bloque une pull request.
2. **LGA201** sur `interrupt_handler` : « l'outil `write_email` est exécuté dans la même boucle que `interrupt()`. Si le modèle propose deux actions à valider, la reprise après la deuxième validation repart du début du nœud et renvoie le premier e-mail. » Ouvrir le fichier à la ligne indiquée.
3. **LGA302** : « déployé sur LangGraph Platform, sans `checkpointer.ttl` dans langgraph.json : les fils et leurs e-mails restent indéfiniment. »
4. Dans le rapport Markdown, la partie **« Pour le PO et le DPO »**, puis un **diagramme Mermaid** avec le nœud en rouge.

Phrase clé : « Chaque constat a un code stable, un endroit précis, une correction, et une explication pour le PO. »

## 2:00, la comparaison de deux versions (1 min 30)

Le scénario : un agent de remboursement de frais en production, avec des demandes en pause sur le nœud `valider`.

```bash
lgpact diff --base main --head cassante demo/scenario_migration/depot --sans-reseau
```

« Quelqu'un renomme `valider` en `approuver` et supprime la clé `commentaire`. lgpact compare les deux révisions, sans toucher à l'arbre de travail : **LGA101** (il a même reconnu le renommage) ferme la porte, **LGA102** avertit pour la clé retirée. Les demandes en attente de validation ne pourraient plus reprendre. »

```bash
lgpact diff --base main --head additive demo/scenario_migration/depot --sans-reseau
```

« La même évolution, faite de façon additive : le nouveau nœud est ajouté, l'ancien reste le temps que les fils se terminent. Porte ouverte. L'ancien nœud est inaccessible, c'est voulu : l'équipe l'a écrit dans une **dérogation**, avec sa justification et sa date de retrait, et le rapport l'affiche. »

## 3:30, dans la CI (30 s)

Montrer `action.yml` et l'exemple du README :

```yaml
- uses: actions/checkout@v5
- uses: andrami-pro/lgpact@v0
```

« Sur chaque pull request : comparaison avec la branche cible, rapport dans le résumé du job, SARIF dans l'onglet sécurité. GitLab CI et pre-commit sont documentés. »

## 4:00, le modèle explique, il ne décide pas (45 s)

« Les règles n'utilisent aucun modèle : la porte est reproductible, gratuite, et aucun extrait de code ne sort. Le modèle intervient après, dans une skill qui explique un constat et propose un correctif minimal, sans rien modifier sans accord. La même skill tourne dans Claude Code et dans Pi, avec n'importe quel fournisseur. »

Montrer [demo/pi-mistral/sortie-expliquer.md](../demo/pi-mistral/sortie-expliquer.md) : la skill lancée dans Pi avec un modèle **Mistral**, qui explique le double envoi et propose de séparer validation et exécution. Ajouter honnêtement : « sa deuxième suggestion ne marcherait pas, c'est pour ça que l'outil ne modifie rien sans relecture. »

## 4:45, limites et proposition (15 s)

« C'est une v0.1 : un prototype qui fonctionne, prêt à piloter, pas un produit éprouvé en production. Lecture statique, donc des graphes très dynamiques peuvent échapper à l'audit, mais ce qui est inconnu ne bloque jamais. Proposition : on le branche en avertissement sur un dépôt pendant deux semaines, on note les faux positifs, puis on décide quelles règles ferment la porte. »

## En cas de question

- « Et sur notre code ? » : `lgpact check chemin/du/projet --format markdown --sortie rapport.md`, quelques secondes, sans installer les dépendances du projet.
- « Ça ne remplace pas une AIPD ? » : non, le rapport le dit lui-même ; il signale des risques dans le code, il ne fait pas l'analyse d'impact.
- « Pourquoi pas un audit par LLM ? » : ADR 0001, une porte de CI doit donner la même réponse à chaque fois, sans envoyer le code à un tiers.
- « Pas de réseau en CI ? » : `--sans-reseau`, LGA501 devient « non vérifié », jamais un faux vert.
