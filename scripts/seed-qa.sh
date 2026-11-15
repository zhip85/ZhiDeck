#!/usr/bin/env sh
# Seed (or refresh) the QA workspace in the development stack. The generated passwords go to the git-ignored .local/qa-accounts.json
# and are never printed. Re-running keeps the same passwords.
set -eu
cd "$(dirname "$0")/.."
mkdir -p .local
FILE=.local/qa-accounts.json
EXISTING="{}"
[ -f "$FILE" ] && EXISTING="$(cat "$FILE")"
OUT="$(docker compose exec -T -e QA_ACCOUNTS="$EXISTING" api python /app/scripts/seed_qa_data.py)" || { printf '%s\n' "$OUT" | grep -v '^ACCOUNTS_JSON=' ; exit 1; }
printf '%s\n' "$OUT" | grep -v '^ACCOUNTS_JSON=' || true
printf '%s\n' "$OUT" | grep '^ACCOUNTS_JSON=' | sed 's/^ACCOUNTS_JSON=//' > "$FILE"
chmod 600 "$FILE"
echo "Accounts written to $FILE (not printed)."
