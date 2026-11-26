#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
set -a
source "$APP_DIR/.cloudflared.env"
set +a
exec /opt/homebrew/bin/cloudflared tunnel --no-autoupdate run
