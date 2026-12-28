#!/usr/bin/env bash
# Send Markdown or ActionCard notifications to a DingTalk custom group robot.
# Supports optional HMAC-SHA256 signing (SEC...) and safely no-ops when webhook is unset.
#
# Usage:
#   DINGTALK_DEPLOY_WEBHOOK="https://oapi.dingtalk.com/robot/send?access_token=..." \
#   DINGTALK_DEPLOY_SECRET="SEC..." \
#   DINGTALK_ACTION_URL="https://app.novspaceai.xyz" \
#   DINGTALK_ACTION_TITLE="打开线上终端" \
#   scripts/notify-dingtalk.sh "<title>" "<markdown_body>"
set -euo pipefail

WEBHOOK="${DINGTALK_DEPLOY_WEBHOOK:-}"
SECRET="${DINGTALK_DEPLOY_SECRET:-}"
ACTION_URL="${DINGTALK_ACTION_URL:-}"
ACTION_TITLE="${DINGTALK_ACTION_TITLE:-打开查看}"
BTNS_JSON="${DINGTALK_BTNS_JSON:-}"
TITLE="${1:-AlphaLoop 部署通知}"
BODY="${2:-}"

if [[ -z "$WEBHOOK" ]]; then
  echo "[notify-dingtalk] DINGTALK_DEPLOY_WEBHOOK is not set; skipping notification."
  exit 0
fi

python3 - "$WEBHOOK" "$SECRET" "$TITLE" "$BODY" "$ACTION_URL" "$ACTION_TITLE" "$BTNS_JSON" <<'PY'
import base64
import hashlib
import hmac
import json
import sys
import time
import urllib.parse
import urllib.request

webhook, secret, title, body, action_url, action_title, btns_json = sys.argv[1:8]
url = webhook.strip()

if secret.strip():
    ts = str(int(time.time() * 1000))
    string_to_sign = f"{ts}\n{secret.strip()}".encode("utf-8")
    digest = hmac.new(secret.strip().encode("utf-8"), string_to_sign, hashlib.sha256).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))
    sep = "&" if "?" in url else "?"
    url = f"{url}{sep}timestamp={ts}&sign={sign}"

btns = []
if btns_json.strip():
    try:
        parsed = json.loads(btns_json)
        if isinstance(parsed, list):
            btns = [b for b in parsed if isinstance(b, dict) and b.get("title") and b.get("actionURL")]
    except Exception:
        btns = []

text = body or title
if len(btns) >= 2:
    msg = {
        "msgtype": "actionCard",
        "actionCard": {
            "title": title,
            "text": text,
            "btnOrientation": "1",
            "btns": btns,
        },
    }
elif len(btns) == 1:
    msg = {
        "msgtype": "actionCard",
        "actionCard": {
            "title": title,
            "text": text,
            "singleTitle": btns[0]["title"],
            "singleURL": btns[0]["actionURL"],
        },
    }
elif action_url.strip():
    msg = {
        "msgtype": "actionCard",
        "actionCard": {
            "title": title,
            "text": text,
            "singleTitle": action_title.strip() or "打开查看",
            "singleURL": action_url.strip(),
        },
    }
else:
    msg = {
        "msgtype": "markdown",
        "markdown": {
            "title": title,
            "text": text,
        },
    }

payload = json.dumps(msg, ensure_ascii=False).encode("utf-8")

req = urllib.request.Request(
    url,
    data=payload,
    headers={"Content-Type": "application/json; charset=utf-8"},
    method="POST",
)
try:
    with urllib.request.urlopen(req, timeout=8) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        print(f"[notify-dingtalk] HTTP {resp.status}: {raw[:200]}")
except Exception as exc:
    # Never fail a deployment just because the notification webhook timed out
    print(f"[notify-dingtalk] warning: failed to send notification: {exc}", file=sys.stderr)
PY
