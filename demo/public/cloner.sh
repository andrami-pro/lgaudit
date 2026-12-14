#!/usr/bin/env bash
# Clone le dépôt public audité dans la démo, à la révision exacte du rapport archivé.
# langchain-ai/agents-from-scratch : cours officiel LangChain (MIT), assistant e-mail avec
# validation humaine par interrupt(), déployé sur LangGraph Platform (langgraph.json).
set -euo pipefail
ICI="$(cd "$(dirname "$0")" && pwd)"
REVISION=603fc7a4ac6119004f43894395e504a1fefcc6c0
CIBLE="$ICI/agents-from-scratch"
if [ ! -d "$CIBLE/.git" ]; then
  git clone -q https://github.com/langchain-ai/agents-from-scratch.git "$CIBLE"
fi
git -C "$CIBLE" fetch -q --depth 1 origin "$REVISION" 2>/dev/null || git -C "$CIBLE" fetch -q origin
git -C "$CIBLE" checkout -q "$REVISION"
echo "Prêt : $CIBLE @ ${REVISION:0:7}"
