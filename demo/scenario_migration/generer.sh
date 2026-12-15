#!/usr/bin/env bash
# Reconstruit le dépôt git du scénario de migration, toujours identique (dates et auteur fixes).
#
#   main      : v1, la version en production, avec des fils en pause sur le nœud « valider »
#   cassante  : « valider » renommé en « approuver », clé « commentaire » supprimée
#   additive  : la même évolution, faite sans rien retirer
#
# Usage : demo/scenario_migration/generer.sh [DOSSIER]   (défaut : demo/scenario_migration/depot)
set -euo pipefail
ICI="$(cd "$(dirname "$0")" && pwd)"
DEPOT="${1:-$ICI/depot}"
rm -rf "$DEPOT"
mkdir -p "$DEPOT"
export GIT_AUTHOR_NAME="Démo lgpact" GIT_AUTHOR_EMAIL="demo@example.invalid"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
g() { git -C "$DEPOT" -c init.defaultBranch=main -c commit.gpgsign=false "$@"; }

version() {  # version <dossier> <message> <date>
  find "$DEPOT" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
  cp -r "$ICI/commun/." "$DEPOT/"
  cp "$ICI/$1/agent.py" "$DEPOT/src/frais/agent.py"
  # Le contrat de l'agent est commun ; une version peut y ajouter ses dérogations.
  [ -f "$ICI/$1/lgpact.toml" ] && { echo; cat "$ICI/$1/lgpact.toml"; } >> "$DEPOT/lgpact.toml"
  g add -A
  GIT_AUTHOR_DATE="$3" GIT_COMMITTER_DATE="$3" g commit -qm "$2"
}

g init -q
version v1 "v1 : agent de remboursement de frais" "2026-12-01T09:00:00+01:00"
g branch -q cassante
g branch -q additive
g checkout -q cassante
version v2_cassante "Renomme valider en approuver, supprime commentaire" "2026-12-10T09:00:00+01:00"
g checkout -q additive
version v2_additive "Ajoute approuver et motif sans rien retirer" "2026-12-10T10:00:00+01:00"
g checkout -q main
echo "Dépôt prêt : $DEPOT (branches main, cassante, additive)"
