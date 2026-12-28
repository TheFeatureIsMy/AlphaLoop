#!/usr/bin/env python3
"""Single-card live deployment progress notifier for DingTalk.

Supports two automatic modes (zero external dependencies, Python 3 stdlib only):

1. Interactive Card Mode (in-place single-message progress updates):
   Activated when all four environment variables are set:
     - DINGTALK_APP_CLIENT_ID
     - DINGTALK_APP_CLIENT_SECRET
     - DINGTALK_DEPLOY_OPEN_CONVERSATION_ID
     - DINGTALK_DEPLOY_CARD_TEMPLATE_ID
   Optional:
     - DINGTALK_APP_ROBOT_CODE (defaults to DINGTALK_APP_CLIENT_ID)

   Uses DingTalk OpenAPI:
     - POST /v1.0/oauth2/accessToken
     - POST /v1.0/card/instances/createAndDeliver  (on --phase start, or fallback)
     - PUT  /v1.0/card/instances                   (on --phase update / finish)

2. Anti-Spam ActionCard Webhook Fallback Mode:
   Activated when Enterprise App secrets are not yet configured and
   DINGTALK_DEPLOY_WEBHOOK is set:
     - Skips intermediate start/update pushes so the group never gets spammed.
     - Sends ONE clean ActionCard with clickable buttons on --phase finish.

Never fails CI/CD deployments on transient DingTalk API errors (prints warning
to stderr and exits 0 unless --strict is passed).
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DINGTALK_API_BASE = "https://api.dingtalk.com"

STATUS_META: dict[str, tuple[str, str]] = {
    "running": ("🔄", "部署中"),
    "success": ("🟢", "已生效"),
    "failed": ("🔴", "发布异常"),
    "cancelled": ("⚪", "已取消"),
}

STEP_ICON: dict[str, str] = {
    "done": "✅",
    "running": "🔄",
    "pending": "⏳",
    "failed": "❌",
    "skipped": "⏭️",
}


def build_progress_bar(progress: int, width: int = 14) -> str:
    """Render a compact unicode progress bar string, e.g. '▓▓▓▓▓▓▓▓▓░░░░░ 65%'."""
    clamped = max(0, min(100, int(progress)))
    filled = round((clamped / 100.0) * width)
    return f"{'▓' * filled}{'░' * (width - filled)} {clamped}%"


def parse_step_specs(raw_steps: list[str]) -> list[tuple[str, str, str]]:
    """Parse --step 'label|state|note' entries (pipe-delimited, note optional)."""
    parsed: list[tuple[str, str, str]] = []
    for item in raw_steps:
        parts = [p.strip() for p in item.split("|")]
        if not parts or not parts[0]:
            continue
        label = parts[0]
        state = parts[1].lower() if len(parts) > 1 and parts[1] else "pending"
        if state not in STEP_ICON:
            state = "pending"
        note = parts[2] if len(parts) > 2 else ""
        parsed.append((label, state, note))
    return parsed


def build_steps_markdown(steps: list[tuple[str, str, str]], summary: str = "") -> str:
    """Format deployment steps as concise DingTalk-friendly markdown lines."""
    lines: list[str] = []
    for idx, (label, state, note) in enumerate(steps, start=1):
        icon = STEP_ICON.get(state, "⏳")
        suffix = f" · {note}" if note else ""
        if state == "running":
            lines.append(f"{idx}. {icon} **{label}**{suffix}")
        else:
            lines.append(f"{idx}. {icon} {label}{suffix}")
    if summary.strip():
        lines.append("")
        lines.append(f"> {summary.strip()}")
    return "\n".join(lines)


def _now_utc8_str() -> str:
    tz = dt.timezone(dt.timedelta(hours=8))
    return dt.datetime.now(tz).strftime("%m-%d %H:%M:%S")


def build_card_param_map(
    *,
    title: str,
    status: str,
    progress: int,
    commit_sha: str,
    commit_msg: str,
    steps: list[tuple[str, str, str]],
    summary: str = "",
    run_url: str = "",
    app_url: str = "",
    actor: str = "",
) -> dict[str, str]:
    """Build string-only cardParamMap matching DingTalk Card Platform constraints."""
    icon, label = STATUS_META.get(status, ("🔄", "部署中"))
    bar = build_progress_bar(progress)
    steps_md = build_steps_markdown(steps, summary=summary)
    short_sha = (commit_sha or "")[:12]
    clean_msg = (commit_msg or "").replace("\n", " ").strip()[:180]
    header_title = f"{icon} {title.strip()}"[:90]

    # All cardParamMap values MUST be strings for DingTalk Card API.
    return {
        "title": header_title,
        "status": status,
        "status_badge": f"{icon} {label}",
        "progress": str(max(0, min(100, int(progress)))),
        "progress_bar": bar,
        "commit_sha": short_sha or "manual",
        "commit_msg": clean_msg or "—",
        "actor": (actor or "").strip()[:60],
        "steps_md": steps_md[:950],
        "summary": (summary or "").strip()[:300],
        "updated_at": _now_utc8_str(),
        "run_url": (run_url or "").strip()[:400],
        "app_url": (app_url or "").strip()[:400],
    }


def build_webhook_action_card(
    *,
    title: str,
    status: str,
    progress: int,
    commit_sha: str,
    commit_msg: str,
    steps: list[tuple[str, str, str]],
    summary: str = "",
    run_url: str = "",
    app_url: str = "",
    app_btn_title: str = "打开线上终端",
) -> dict[str, Any]:
    """Build a DingTalk custom robot ActionCard payload with clickable buttons."""
    icon, badge = STATUS_META.get(status, ("🔄", "部署中"))
    short_sha = (commit_sha or "")[:8]
    clean_msg = (commit_msg or "").replace("\n", " ").strip()[:180]
    steps_md = build_steps_markdown(steps, summary=summary)
    text_lines = [
        f"### {icon} {title.strip()}",
        f"- **状态**：{badge}（{build_progress_bar(progress)}）",
    ]
    if short_sha:
        text_lines.append(f"- **版本**：`sha-{short_sha}`")
    if clean_msg:
        text_lines.append(f"- **提交**：{clean_msg}")
    if steps_md:
        text_lines.append("")
        text_lines.append(steps_md)

    btns: list[dict[str, str]] = []
    if app_url.strip():
        btns.append({"title": app_btn_title, "actionURL": app_url.strip()})
    if run_url.strip():
        btns.append({"title": "查看流水线日志", "actionURL": run_url.strip()})

    card_text = "\n".join(text_lines)
    if len(btns) == 1:
        return {
            "msgtype": "actionCard",
            "actionCard": {
                "title": f"{icon} {title.strip()}",
                "text": card_text,
                "singleTitle": btns[0]["title"],
                "singleURL": btns[0]["actionURL"],
            },
        }
    if len(btns) >= 2:
        return {
            "msgtype": "actionCard",
            "actionCard": {
                "title": f"{icon} {title.strip()}",
                "text": card_text,
                "btnOrientation": "1",
                "btns": btns,
            },
        }
    return {
        "msgtype": "markdown",
        "markdown": {"title": f"{icon} {title.strip()}", "text": card_text},
    }


def _http_json(
    method: str,
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
    timeout_s: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_headers = {"Content-Type": "application/json; charset=utf-8"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                parsed = {"raw": raw[:300]}
            return resp.status, parsed if isinstance(parsed, dict) else {"data": parsed}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw[:300]}
        return exc.code, parsed if isinstance(parsed, dict) else {"raw": str(parsed)[:300]}


def get_app_access_token(client_id: str, client_secret: str) -> str:
    status, body = _http_json(
        "POST",
        f"{DINGTALK_API_BASE}/v1.0/oauth2/accessToken",
        {"appKey": client_id, "appSecret": client_secret},
    )
    token = body.get("accessToken")
    if status != 200 or not token:
        raise RuntimeError(f"DingTalk accessToken failed (HTTP {status}): {body}")
    return str(token)


def create_and_deliver_card(
    *,
    access_token: str,
    template_id: str,
    out_track_id: str,
    open_conversation_id: str,
    robot_code: str,
    param_map: dict[str, str],
) -> tuple[int, dict[str, Any]]:
    open_space_id = (
        open_conversation_id
        if open_conversation_id.startswith("dtv1.card//")
        else f"dtv1.card//IM_GROUP.{open_conversation_id}"
    )
    payload: dict[str, Any] = {
        "cardTemplateId": template_id,
        "outTrackId": out_track_id,
        "cardData": {"cardParamMap": param_map},
        "openSpaceId": open_space_id,
        "imGroupOpenSpaceModel": {
            "supportForward": True,
            "lastMessageI18n": {"zh_CN": param_map.get("title", "AlphaLoop 发布进度")},
        },
        "imGroupOpenDeliverModel": {
            "robotCode": robot_code,
        },
    }
    return _http_json(
        "POST",
        f"{DINGTALK_API_BASE}/v1.0/card/instances/createAndDeliver",
        payload,
        headers={"x-acs-dingtalk-access-token": access_token},
    )


def update_card_instance(
    *,
    access_token: str,
    out_track_id: str,
    param_map: dict[str, str],
) -> tuple[int, dict[str, Any]]:
    payload: dict[str, Any] = {
        "outTrackId": out_track_id,
        "cardData": {"cardParamMap": param_map},
        "cardUpdateOptions": {
            "updateCardDataByKey": True,
        },
    }
    return _http_json(
        "PUT",
        f"{DINGTALK_API_BASE}/v1.0/card/instances",
        payload,
        headers={"x-acs-dingtalk-access-token": access_token},
    )


def sign_webhook_url(webhook_url: str, secret: str) -> str:
    url = webhook_url.strip()
    sec = secret.strip()
    if not sec:
        return url
    ts = str(int(time.time() * 1000))
    string_to_sign = f"{ts}\n{sec}".encode("utf-8")
    digest = hmac.new(sec.encode("utf-8"), string_to_sign, hashlib.sha256).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}timestamp={ts}&sign={sign}"


def send_webhook_action_card(webhook_url: str, secret: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    signed = sign_webhook_url(webhook_url, secret)
    return _http_json("POST", signed, payload)


def _run(args: argparse.Namespace) -> int:
    steps = parse_step_specs(args.step or [])
    client_id = (os.getenv("DINGTALK_APP_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("DINGTALK_APP_CLIENT_SECRET") or "").strip()
    conv_id = (os.getenv("DINGTALK_DEPLOY_OPEN_CONVERSATION_ID") or "").strip()
    template_id = (os.getenv("DINGTALK_DEPLOY_CARD_TEMPLATE_ID") or "").strip()
    robot_code = (os.getenv("DINGTALK_APP_ROBOT_CODE") or client_id).strip()

    webhook = (os.getenv("DINGTALK_DEPLOY_WEBHOOK") or "").strip()
    webhook_secret = (os.getenv("DINGTALK_DEPLOY_SECRET") or "").strip()

    has_card_mode = bool(client_id and client_secret and conv_id and template_id)

    if has_card_mode:
        param_map = build_card_param_map(
            title=args.title,
            status=args.status,
            progress=args.progress,
            commit_sha=args.commit_sha,
            commit_msg=args.commit_msg,
            steps=steps,
            summary=args.summary,
            run_url=args.run_url,
            app_url=args.app_url,
            actor=args.actor,
        )
        token = get_app_access_token(client_id, client_secret)
        if args.phase == "start":
            code, body = create_and_deliver_card(
                access_token=token,
                template_id=template_id,
                out_track_id=args.track_id,
                open_conversation_id=conv_id,
                robot_code=robot_code,
                param_map=param_map,
            )
            print(f"[notify-dingtalk-card] createAndDeliver HTTP {code}: {json.dumps(body, ensure_ascii=False)[:240]}")
            if code >= 300:
                raise RuntimeError(f"createAndDeliver failed: HTTP {code} {body}")
            return 0

        # update or finish: try in-place PUT first; if card doesn't exist yet (e.g. rollback skipped build), create it.
        code, body = update_card_instance(
            access_token=token,
            out_track_id=args.track_id,
            param_map=param_map,
        )
        print(f"[notify-dingtalk-card] updateCard HTTP {code}: {json.dumps(body, ensure_ascii=False)[:240]}")
        if code in (400, 404):
            print("[notify-dingtalk-card] card instance not found yet; creating and delivering now.")
            code2, body2 = create_and_deliver_card(
                access_token=token,
                template_id=template_id,
                out_track_id=args.track_id,
                open_conversation_id=conv_id,
                robot_code=robot_code,
                param_map=param_map,
            )
            print(f"[notify-dingtalk-card] fallback createAndDeliver HTTP {code2}: {json.dumps(body2, ensure_ascii=False)[:240]}")
            if code2 >= 300:
                raise RuntimeError(f"fallback createAndDeliver failed: HTTP {code2} {body2}")
            return 0
        if code >= 300:
            raise RuntimeError(f"updateCard failed: HTTP {code} {body}")
        return 0

    # Fallback mode: Webhook-only (anti-spam: only send ONE final ActionCard on finish)
    if not webhook:
        print("[notify-dingtalk-card] Neither Interactive Card nor Webhook secrets are configured; skipping.")
        return 0

    if args.phase != "finish":
        print(
            f"[notify-dingtalk-card] Card secrets unset; skipping intermediate '{args.phase}' "
            "webhook push so the group receives only 1 final ActionCard."
        )
        return 0

    payload = build_webhook_action_card(
        title=args.title,
        status=args.status,
        progress=args.progress,
        commit_sha=args.commit_sha,
        commit_msg=args.commit_msg,
        steps=steps,
        summary=args.summary,
        run_url=args.run_url,
        app_url=args.app_url,
        app_btn_title=args.app_btn_title,
    )
    code, body = send_webhook_action_card(webhook, webhook_secret, payload)
    print(f"[notify-dingtalk-card] webhook ActionCard HTTP {code}: {json.dumps(body, ensure_ascii=False)[:240]}")
    if code >= 300 or (isinstance(body, dict) and body.get("errcode") not in (None, 0)):
        raise RuntimeError(f"webhook ActionCard failed: HTTP {code} {body}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send or update a DingTalk deployment progress card.")
    parser.add_argument("--phase", choices=("start", "update", "finish"), required=True)
    parser.add_argument("--track-id", required=True, help="Unique outTrackId shared across all steps of a run")
    parser.add_argument("--title", required=True)
    parser.add_argument("--status", choices=("running", "success", "failed", "cancelled"), default="running")
    parser.add_argument("--progress", type=int, default=0)
    parser.add_argument("--commit-sha", default="")
    parser.add_argument("--commit-msg", default="")
    parser.add_argument("--actor", default="")
    parser.add_argument("--summary", default="")
    parser.add_argument("--run-url", default="")
    parser.add_argument("--app-url", default="")
    parser.add_argument("--app-btn-title", default="打开线上终端")
    parser.add_argument("--step", action="append", default=[], help="Repeatable 'label|state|note' entry")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero on API failure")
    args = parser.parse_args(argv)

    try:
        return _run(args)
    except Exception as exc:
        print(f"[notify-dingtalk-card] warning: {exc}", file=sys.stderr)
        return 1 if args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
