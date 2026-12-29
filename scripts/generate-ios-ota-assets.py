#!/usr/bin/env python3
"""Generate iOS OTA manifest.plist, Obsidian-themed install.html, and latest.json."""
from __future__ import annotations

import argparse
import html
import json
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path


def build_manifest_plist(
    *,
    ipa_url: str,
    icon_url: str,
    bundle_id: str,
    version: str,
    title: str,
) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>items</key>
  <array>
    <dict>
      <key>assets</key>
      <array>
        <dict>
          <key>kind</key>
          <string>software-package</string>
          <key>url</key>
          <string>{html.escape(ipa_url)}</string>
        </dict>
        <dict>
          <key>kind</key>
          <string>display-image</string>
          <key>url</key>
          <string>{html.escape(icon_url)}</string>
        </dict>
        <dict>
          <key>kind</key>
          <string>full-size-image</string>
          <key>url</key>
          <string>{html.escape(icon_url)}</string>
        </dict>
      </array>
      <key>metadata</key>
      <dict>
        <key>bundle-identifier</key>
        <string>{html.escape(bundle_id)}</string>
        <key>bundle-version</key>
        <string>{html.escape(version)}</string>
        <key>kind</key>
        <string>software</string>
        <key>title</key>
        <string>{html.escape(title)}</string>
      </dict>
    </dict>
  </array>
</dict>
</plist>
"""


def build_install_html(
    *,
    title: str,
    version: str,
    build_number: str,
    bundle_id: str,
    ipa_filename: str,
    ipa_url: str,
    manifest_url: str,
    icon_url: str,
    commit_sha: str,
    commit_msg: str,
    sha256: str,
    size_mb: str,
    built_at: str,
) -> str:
    encoded_manifest = urllib.parse.quote(manifest_url, safe="")
    itms_href = f"itms-services://?action=download-manifest&url={encoded_manifest}"
    safe_title = html.escape(title)
    safe_version = html.escape(version)
    safe_build = html.escape(build_number)
    safe_bundle = html.escape(bundle_id)
    safe_sha = html.escape(commit_sha[:8])
    safe_msg = html.escape(commit_msg or "AlphaLoop iOS Release")
    safe_hash = html.escape(sha256[:16])
    safe_size = html.escape(size_mb)
    safe_time = html.escape(built_at)
    safe_ipa_url = html.escape(ipa_url)
    safe_ipa_name = html.escape(ipa_filename)
    safe_icon = html.escape(icon_url)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <meta name="theme-color" content="#07090D" />
  <title>安装 {safe_title} iOS</title>
  <style>
    :root {{
      --bg: #07090D;
      --card: #0F1218;
      --surface: #141821;
      --border: rgba(255,255,255,0.09);
      --accent: #E5A93C;
      --on-accent: #08090C;
      --text: #EEF0F3;
      --sub: #949BA6;
      --muted: #6B7280;
      --bull: #14C878;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      background: radial-gradient(circle at 50% 0%, rgba(229,169,60,0.12), transparent 55%), var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", sans-serif;
      display: flex;
      justify-content: center;
      padding: 28px 18px 44px;
    }}
    .wrap {{ width: 100%; max-width: 420px; }}
    .hero {{
      display: flex;
      align-items: center;
      gap: 16px;
      margin-bottom: 22px;
    }}
    .icon {{
      width: 72px;
      height: 72px;
      border-radius: 18px;
      border: 1px solid var(--border);
      box-shadow: 0 12px 30px rgba(0,0,0,0.5);
    }}
    .badge {{
      display: inline-block;
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.08em;
      padding: 3px 9px;
      border-radius: 999px;
      color: var(--accent);
      background: rgba(229,169,60,0.14);
      border: 1px solid rgba(229,169,60,0.35);
      margin-bottom: 6px;
    }}
    h1 {{ margin: 0; font-size: 24px; letter-spacing: -0.02em; }}
    .sub {{ margin: 4px 0 0; font-size: 13px; color: var(--sub); }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px;
      margin-bottom: 14px;
    }}
    .cta {{
      display: block;
      width: 100%;
      text-align: center;
      text-decoration: none;
      background: var(--accent);
      color: var(--on-accent);
      font-weight: 800;
      font-size: 16px;
      padding: 15px 18px;
      border-radius: 13px;
      margin-bottom: 10px;
      box-shadow: 0 8px 24px rgba(229,169,60,0.28);
    }}
    .cta-sub {{
      display: block;
      width: 100%;
      text-align: center;
      text-decoration: none;
      background: var(--surface);
      color: var(--text);
      font-weight: 600;
      font-size: 13px;
      padding: 11px 16px;
      border-radius: 11px;
      border: 1px solid var(--border);
    }}
    .meta {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
      margin-top: 12px;
    }}
    .kv {{
      background: var(--surface);
      border-radius: 10px;
      padding: 10px 12px;
    }}
    .k {{ font-size: 10px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
    .v {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: var(--text); margin-top: 3px; word-break: break-all; }}
    .commit {{
      font-size: 13px;
      line-height: 1.5;
      color: var(--sub);
      margin: 0;
    }}
    .tip {{
      font-size: 12px;
      line-height: 1.6;
      color: var(--muted);
      margin: 0;
    }}
    .dot {{ color: var(--bull); }}
  </style>
</head>
<body>
  <main class="wrap">
    <section class="hero">
      <img class="icon" src="{safe_icon}" alt="{safe_title}" />
      <div>
        <span class="badge">OTA SIGNED · iOS 17+</span>
        <h1>{safe_title}</h1>
        <p class="sub">v{safe_version} (Build {safe_build}) · {safe_size}</p>
      </div>
    </section>

    <section class="card">
      <a class="cta" href="{itms_href}">一键安装到 iPhone</a>
      <a class="cta-sub" href="{safe_ipa_url}" download="{safe_ipa_name}">直接下载已签名 .ipa（备用）</a>
      <div class="meta">
        <div class="kv"><div class="k">Commit</div><div class="v">{safe_sha}</div></div>
        <div class="kv"><div class="k">Bundle ID</div><div class="v">{safe_bundle}</div></div>
        <div class="kv"><div class="k">SHA-256</div><div class="v">{safe_hash}…</div></div>
        <div class="kv"><div class="k">Built (UTC)</div><div class="v">{safe_time}</div></div>
      </div>
    </section>

    <section class="card">
      <div class="k" style="margin-bottom:6px;">本次更新</div>
      <p class="commit">{safe_msg}</p>
    </section>

    <section class="card">
      <p class="tip">
        <span class="dot">●</span> 请在 <strong>Safari</strong> 中点击「一键安装」，弹窗中选择「安装」后返回桌面等待下载。<br />
        <span class="dot">●</span> 若首次安装提示未受信任，前往「设置 → 通用 → VPN 与设备管理」信任对应证书即可打开。
      </p>
    </section>
  </main>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--base-url", required=True, help="e.g. https://api.novspaceai.xyz/ios-ota")
    parser.add_argument("--ipa-filename", required=True)
    parser.add_argument("--bundle-id", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--build-number", required=True)
    parser.add_argument("--title", default="AlphaLoop")
    parser.add_argument("--commit-sha", default="")
    parser.add_argument("--commit-msg", default="")
    parser.add_argument("--sha256", default="")
    parser.add_argument("--size-mb", default="")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = args.base_url.rstrip("/")
    ipa_url = f"{base}/{args.ipa_filename}"
    manifest_url = f"{base}/manifest.plist"
    icon_url = f"{base}/icon.png"
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")

    (out_dir / "manifest.plist").write_text(
        build_manifest_plist(
            ipa_url=ipa_url,
            icon_url=icon_url,
            bundle_id=args.bundle_id,
            version=args.version,
            title=args.title,
        ),
        encoding="utf-8",
    )
    (out_dir / "install.html").write_text(
        build_install_html(
            title=args.title,
            version=args.version,
            build_number=args.build_number,
            bundle_id=args.bundle_id,
            ipa_filename=args.ipa_filename,
            ipa_url=ipa_url,
            manifest_url=manifest_url,
            icon_url=icon_url,
            commit_sha=args.commit_sha,
            commit_msg=args.commit_msg,
            sha256=args.sha256,
            size_mb=args.size_mb,
            built_at=built_at,
        ),
        encoding="utf-8",
    )
    (out_dir / "latest.json").write_text(
        json.dumps(
            {
                "title": args.title,
                "version": args.version,
                "build_number": args.build_number,
                "bundle_id": args.bundle_id,
                "ipa_filename": args.ipa_filename,
                "ipa_url": ipa_url,
                "manifest_url": manifest_url,
                "install_url": f"{base}/install.html",
                "commit_sha": args.commit_sha,
                "commit_msg": args.commit_msg,
                "sha256": args.sha256,
                "size_mb": args.size_mb,
                "built_at_utc": built_at,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Generated OTA assets in {out_dir}: manifest.plist, install.html, latest.json")


if __name__ == "__main__":
    main()
