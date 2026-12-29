#!/usr/bin/env python3
"""Send iOS OTA installation notification to iPhone via Bark push API."""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def _parse_bark_endpoint(raw_url: str) -> tuple[str, str]:
    """Normalize a Bark URL like https://api.day.app/<device_key> into (push_url, device_key)."""
    cleaned = raw_url.strip().rstrip("/")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("BARK_URL must be a valid http(s):// URL")

    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        raise ValueError("BARK_URL must include your Bark device key path segment")

    # Standard Bark format: https://api.day.app/<device_key>
    # If the user already passed /push, keep it as-is.
    if parts[-1] == "push":
        return cleaned, ""

    device_key = parts[-1]
    prefix_parts = parts[:-1]
    base_path = ("/" + "/".join(prefix_parts)) if prefix_parts else ""
    push_url = f"{parsed.scheme}://{parsed.netloc}{base_path}/push"
    return push_url, device_key


def send_bark(
    *,
    bark_url: str,
    title: str,
    body: str,
    url: str,
    icon: str | None = None,
    group: str = "AlphaLoop-iOS",
    sound: str = "minuet",
) -> dict:
    push_url, device_key = _parse_bark_endpoint(bark_url)
    payload: dict[str, object] = {
        "title": title,
        "body": body,
        "url": url,
        "group": group,
        "sound": sound,
        "level": "timeSensitive",
        "isArchive": 1,
    }
    if device_key:
        payload["device_key"] = device_key
    if icon:
        payload["icon"] = icon

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        push_url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip().startswith("{") else {"status": resp.status, "raw": raw}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--title", required=True)
    parser.add_argument("--body", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--icon", default="")
    parser.add_argument("--group", default="AlphaLoop-iOS")
    args = parser.parse_args()

    bark_url = os.environ.get("BARK_URL", "").strip()
    if not bark_url:
        print("BARK_URL is not set; skipping Bark push notification.", file=sys.stderr)
        return 0

    try:
        res = send_bark(
            bark_url=bark_url,
            title=args.title,
            body=args.body,
            url=args.url,
            icon=args.icon or None,
            group=args.group,
        )
        print("Bark notification sent:", json.dumps(res, ensure_ascii=False))
        return 0
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:300]
        print(f"Bark HTTP error {exc.code}: {err_body}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Bark notification failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
