#!/usr/bin/env bash
# Install budget-sms plus Actual Budget with Docker Compose on a fresh
# Debian or Ubuntu machine: a Proxmox LXC container, a Proxmox VM, or any box.
#
# Run as root inside the container or VM:
#   bash install.sh
#
# Safe to run again: it updates the code and keeps your .env and data.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/Icko9/budget-sms}"
DIR="${DIR:-/opt/budget-sms}"

[ "$(id -u)" -eq 0 ] || { echo "Run this as root."; exit 1; }
. /etc/os-release
case "$ID" in
  debian|ubuntu) ;;
  *) echo "Only Debian and Ubuntu are supported, found $ID."; exit 1 ;;
esac

echo "==> Packages"
apt-get update -qq
apt-get install -y -qq ca-certificates curl git openssl >/dev/null

if ! docker compose version >/dev/null 2>&1; then
  echo "==> Docker (official apt repository)"
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID $VERSION_CODENAME stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -qq
  apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin >/dev/null
fi

if ! docker info >/dev/null 2>&1; then
  echo "Docker is installed but won't start."
  echo "On a Proxmox LXC container, turn on nesting and keyctl on the host, then restart it:"
  echo "  pct set <CTID> --features nesting=1,keyctl=1 && pct reboot <CTID>"
  exit 1
fi

echo "==> Code in $DIR"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else
  git clone "$REPO_URL" "$DIR"
fi
cd "$DIR"

NEW_ENV=0
if [ ! -f .env ]; then
  echo "==> New .env with random tokens"
  INGEST=$(openssl rand -hex 32)
  READ=$(openssl rand -hex 32)
  sed -e "s/put-a-long-random-token-here/$INGEST/" \
      -e "s/put-another-long-random-token-here/$READ/" .env.example > .env
  chmod 600 .env
  NEW_ENV=1
fi

echo "==> Starting"
docker compose up -d --build

IP=$(hostname -I 2>/dev/null | awk '{print $1}') || true
IP=${IP:-localhost}
echo
echo "Done."
echo "Actual Budget:  http://$IP:5006"
echo "budget-sms:     http://$IP:8080/healthz"
if [ "$NEW_ENV" -eq 1 ]; then
  echo
  echo "Your tokens are in $DIR/.env (INGEST_TOKENS for the phone, READ_TOKEN for reads)."
  echo "Next:"
  echo "  1. Open Actual, set a password, make a budget 'My Budget' with an account 'Checking'."
  echo "  2. Put that password in ACTUAL_PASSWORD in $DIR/.env"
  echo "  3. cd $DIR && docker compose up -d"
fi
