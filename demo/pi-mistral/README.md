# La skill `lgpact-explain` exécutée dans Pi avec un modèle Mistral

Preuve d'indépendance vis-à-vis du fournisseur : la même skill (`skills/lgpact-explain/SKILL.md`) tourne dans Pi avec un modèle Mistral, sans modification.

- Date : 2026-12-14
- Agent : Pi (`pi -p`), outils limités à `read` et `bash` (aucune écriture possible)
- Modèle : `mistralai/mistral-large-4-1t-a52b`, servi par le fournisseur NVIDIA de Pi
- Entrée : `constat-LGA201.json`, un constat du rapport sur `langchain-ai/agents-from-scratch`
- Sortie : `sortie-expliquer.md`, archivée telle quelle

Commande (depuis `demo/public/agents-from-scratch`, avec `lgpact` dans le PATH) :

```bash
pi -p --no-session --provider nvidia --model mistralai/mistral-large-4-1t-a52b \
  --tools read,bash --no-extensions --no-mcp --no-context-files \
  --skill ../../../skills/lgpact-explain \
  "Utilise la skill lgpact-explain pour expliquer ce constat lgpact. Ne modifie aucun fichier. Constat : $(cat ../../pi-mistral/constat-LGA201.json)"
```

Le premier essai, avec `mistralai/mistral-medium-3-5` via OpenRouter, a été refusé par OpenRouter (erreur 402 : crédit insuffisant sur le compte). Le modèle a été pris chez un autre hébergeur, mais il reste un modèle Mistral.

Relecture humaine de la sortie : l'explication du double envoi et la correction principale (séparer l'approbation et l'exécution dans un nœud `execute_tools`) sont justes. L'« alternative plus courte » proposée à la fin ne fonctionnerait pas en l'état : une clé écrite dans l'état pendant l'exécution du nœud n'est sauvegardée qu'à la fin du nœud, pas avant l'interruption suivante. C'est la raison pour laquelle la skill ne modifie rien sans accord.
