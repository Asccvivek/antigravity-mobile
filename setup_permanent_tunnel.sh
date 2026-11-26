#!/usr/bin/env bash
# Installs and starts a permanent Cloudflare Zero Trust Named Tunnel as a macOS LaunchAgent.
# Usage: ./setup_permanent_tunnel.sh "<TUNNEL_TOKEN>" "[https://your-permanent-domain.com]"
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <CLOUDFLARE_TUNNEL_TOKEN> [PUBLIC_URL]"
  exit 1
fi

RAW_INPUT="$1"
PUBLIC_URL="${2:-}"

# Allow passing either just the token or the full `cloudflared service install <TOKEN>` command
TOKEN="$(echo "$RAW_INPUT" | awk '{print $NF}')"
if [[ -z "$TOKEN" || ${#TOKEN} -lt 20 ]]; then
  echo "Error: Invalid Cloudflare Tunnel Token."
  exit 1
fi

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAUNCH_DIR="$HOME/Library/LaunchAgents"
PLIST_PATH="$LAUNCH_DIR/com.antigravity.mobile-tunnel.plist"
RUNNER_SCRIPT="$APP_DIR/run_tunnel.sh"
TOKEN_FILE="$APP_DIR/.cloudflared.env"
LOG_FILE="$APP_DIR/tunnel.log"
UID_NUM="$(id -u)"

mkdir -p "$LAUNCH_DIR"

# Stop any ephemeral quick tunnels pointing to 8080
pkill -f "cloudflared tunnel --url http://127.0.0.1:8080" 2>/dev/null || true
pkill -f "cloudflared tunnel --url http://localhost:8080" 2>/dev/null || true

# Store token securely (not exposed in `ps aux` arguments)
cat > "$TOKEN_FILE" <<EOF
TUNNEL_TOKEN=$TOKEN
EOF
chmod 600 "$TOKEN_FILE"

cat > "$RUNNER_SCRIPT" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
set -a
source "$APP_DIR/.cloudflared.env"
set +a
exec /opt/homebrew/bin/cloudflared tunnel --no-autoupdate run
EOF
chmod 700 "$RUNNER_SCRIPT"

# Unload existing tunnel agent if present
launchctl bootout "gui/$UID_NUM/com.antigravity.mobile-tunnel" 2>/dev/null || true

cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.antigravity.mobile-tunnel</string>
    <key>ProgramArguments</key>
    <array>
        <string>$RUNNER_SCRIPT</string>
    </array>
    <key>WorkingDirectory</key>
    <string>$APP_DIR</string>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>5</integer>
    <key>StandardOutPath</key>
    <string>$LOG_FILE</string>
    <key>StandardErrorPath</key>
    <string>$LOG_FILE</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    </dict>
</dict>
</plist>
EOF

launchctl bootstrap "gui/$UID_NUM" "$PLIST_PATH"
sleep 3

# Update .env and phone_push_config.json if PUBLIC_URL is provided
if [[ -n "$PUBLIC_URL" ]]; then
  PUBLIC_URL="${PUBLIC_URL%/}"
  /usr/bin/python3 - "$APP_DIR/.env" "$PUBLIC_URL" <<'PYEOF'
import sys
env_path, url = sys.argv[1], sys.argv[2]
with open(env_path, "r", encoding="utf-8") as f:
    lines = f.read().splitlines()
new_lines = [l for l in lines if not l.startswith("AGY_PUBLIC_URL=")]
new_lines.append(f"AGY_PUBLIC_URL={url}")
with open(env_path, "w", encoding="utf-8") as f:
    f.write("\n".join(new_lines) + "\n")
PYEOF

  PUSH_CFG="$APP_DIR/phone_push_config.json"
  if [[ -f "$PUSH_CFG" ]]; then
    /usr/bin/python3 - "$PUSH_CFG" "$PUBLIC_URL" <<'PYEOF'
import json, sys
cfg_path, url = sys.argv[1], sys.argv[2]
with open(cfg_path, "r", encoding="utf-8") as f:
    data = json.load(f)
data["public_url"] = url
with open(cfg_path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2)
PYEOF
  fi
fi

echo "Permanent tunnel LaunchAgent installed and started."
launchctl print "gui/$UID_NUM/com.antigravity.mobile-tunnel" | grep -E "state =|pid =" || true
tail -n 15 "$LOG_FILE" 2>/dev/null || true
