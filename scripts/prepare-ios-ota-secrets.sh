#!/usr/bin/env bash
# Helper to inspect a .p12 + .mobileprovision pair and generate single-line Base64
# values ready to paste into GitHub Actions `production` environment secrets.
#
# Usage:
#   bash scripts/prepare-ios-ota-secrets.sh /path/to/cert.p12 /path/to/profile.mobileprovision
set -euo pipefail

if [[ $# -lt 2 ]]; then
  echo "Usage: $0 <cert.p12> <profile.mobileprovision>" >&2
  exit 1
fi

P12_FILE="$1"
PROFILE_FILE="$2"

[[ -f "$P12_FILE" ]] || { echo "Error: .p12 not found: $P12_FILE" >&2; exit 1; }
[[ -f "$PROFILE_FILE" ]] || { echo "Error: .mobileprovision not found: $PROFILE_FILE" >&2; exit 1; }

TMP_PLIST="$(mktemp /tmp/alphaloop-profile.XXXXXX.plist)"
trap 'rm -f "$TMP_PLIST"' EXIT

security cms -D -i "$PROFILE_FILE" > "$TMP_PLIST"
NAME=$(/usr/libexec/PlistBuddy -c "Print :Name" "$TMP_PLIST" 2>/dev/null || echo "unknown")
TEAM=$(/usr/libexec/PlistBuddy -c "Print :TeamIdentifier:0" "$TMP_PLIST" 2>/dev/null || echo "unknown")
APP_ID=$(/usr/libexec/PlistBuddy -c "Print :Entitlements:application-identifier" "$TMP_PLIST" 2>/dev/null || echo "unknown")
EXPIRES=$(/usr/libexec/PlistBuddy -c "Print :ExpirationDate" "$TMP_PLIST" 2>/dev/null || echo "unknown")

echo "=== Provisioning Profile Summary ==="
echo "  Name       : $NAME"
echo "  Team ID    : $TEAM"
echo "  App ID     : $APP_ID"
echo "  Expires    : $EXPIRES"
echo ""

OUT_DIR="$(mktemp -d /tmp/alphaloop-ios-secrets.XXXXXX)"
base64 -i "$P12_FILE" | tr -d '\n' > "$OUT_DIR/IOS_P12_BASE64.txt"
base64 -i "$PROFILE_FILE" | tr -d '\n' > "$OUT_DIR/IOS_PROVISION_PROFILE_BASE64.txt"
chmod 600 "$OUT_DIR"/*.txt

echo "Generated single-line Base64 files (mode 0600, remember to delete after pasting):"
echo "  IOS_P12_BASE64               -> $OUT_DIR/IOS_P12_BASE64.txt"
echo "  IOS_PROVISION_PROFILE_BASE64 -> $OUT_DIR/IOS_PROVISION_PROFILE_BASE64.txt"
echo ""
echo "Copy to clipboard commands:"
echo "  pbcopy < \"$OUT_DIR/IOS_P12_BASE64.txt\""
echo "  pbcopy < \"$OUT_DIR/IOS_PROVISION_PROFILE_BASE64.txt\""
echo ""
echo "Add these 4 secrets to GitHub -> Settings -> Environments -> production:"
echo "  1. IOS_P12_BASE64"
echo "  2. IOS_P12_PASSWORD"
echo "  3. IOS_PROVISION_PROFILE_BASE64"
echo "  4. BARK_URL   (e.g. https://api.day.app/<your-key>)"
