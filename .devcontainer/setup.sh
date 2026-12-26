#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
sudo apt-get update -qq
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  python3-venv python3-dev build-essential postgresql-16 libpq-dev libldap2-dev \
  libsasl2-dev libxml2-dev libxslt1-dev libjpeg-dev curl
mkdir -p "$HOME/.fieldhub"
chmod 700 "$HOME/.fieldhub"
python3 -m venv "$HOME/.fieldhub/venv"
"$HOME/.fieldhub/venv/bin/pip" install -r requirements.txt -r .devcontainer/fieldhub-requirements.txt markdown2
