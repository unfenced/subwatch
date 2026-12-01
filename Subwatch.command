#!/bin/bash
# Double-click to scan your mail for subscriptions. Everything runs on this computer.
cd "$(dirname "$0")" || exit 1
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
if [ ! -x "$UV" ]; then
  echo "subwatch needs uv, which wasn't found. See https://docs.astral.sh/uv/ to install it."
  read -r -p "Press Enter to close."
  exit 1
fi
if [ ! -f "${SUBWATCH_HOME:-$HOME/.subwatch}/config.toml" ]; then
  read -r -p "Your email address: " EMAIL
  "$UV" run --quiet subwatch init --email "$EMAIL" || exit 1
  echo
  echo "Make an app-specific password for $EMAIL first (see README.md), then:"
  "$UV" run --quiet subwatch auth add "$EMAIL"
fi
"$UV" run --quiet subwatch scan
echo
read -r -p "Press Enter to close."
