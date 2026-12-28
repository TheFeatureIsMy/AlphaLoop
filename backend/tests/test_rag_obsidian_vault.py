"""Tests for Obsidian-style Knowledge Vault APIs (edit, wikilinks, backlinks, outline, graph, ZIP export)."""
from __future__ import annotations

import io
import zipfile


def test_rag_obsidian_vault_edit_wikilinks_backlinks_graph_and_zip(client):
    # 1. Create two notes where note B links to note A via [[wikilink]]
    r1 = client.post(
        "/api/rag/notes",
        json={
            "title": "A股放量回踩纪律",
            "category": "playbook",
            "content": "## 入场铁律\n仅在日线站上 20 日均线且缩量回踩时介入 300750.SZ。\n\n## 止损边界\n跌破前低 -6% 无条件离场。",
        },
    )
    assert r1.status_code == 200, r1.text
    doc_a_id = r1.json()["doc_id"]

    r2 = client.post(
        "/api/rag/notes",
        json={
            "title": "宁德时代复盘",
            "category": "postmortem",
            "content": "## 复盘总结\n本次 300750.SZ 操作严格遵守了 [[A股放量回踩纪律]]，回避了尾盘追高。",
        },
    )
    assert r2.status_code == 200, r2.text
    doc_b_id = r2.json()["doc_id"]

    # 2. List documents includes inferred folder
    list_resp = client.get("/api/rag/knowledge")
    assert list_resp.status_code == 200
    docs_by_id = {d["id"]: d for d in list_resp.json()["documents"]}
    assert docs_by_id[doc_a_id]["folder"] == "playbook"
    assert docs_by_id[doc_b_id]["folder"] == "postmortem"

    # 3. Detail of doc B resolves outgoing [[wikilink]] to doc A + outline
    detail_b = client.get(f"/api/rag/knowledge/{doc_b_id}").json()
    assert detail_b["folder"] == "postmortem"
    assert any(w["target"] == "A股放量回踩纪律" and w["doc_id"] == doc_a_id for w in detail_b["wikilinks"])
    assert any(h["text"] == "复盘总结" for h in detail_b["outline"])

    # 4. Detail of doc A detects incoming backlink from doc B
    detail_a = client.get(f"/api/rag/knowledge/{doc_a_id}").json()
    assert any(bl["id"] == doc_b_id for bl in detail_a["backlinks"])
    assert len(detail_a["outline"]) >= 2

    # 5. Graph contains explicit doc -> doc wikilink edge and folder metadata
    graph = client.get("/api/rag/graph").json()
    assert any(
        e["source"] == f"doc:{doc_b_id}"
        and e["target"] == f"doc:{doc_a_id}"
        and e["relation"] == "双向链接"
        for e in graph["edges"]
    )
    node_a = next(n for n in graph["nodes"] if n["id"] == f"doc:{doc_a_id}")
    assert node_a["folder"] == "playbook"

    # 6. PUT edit updates title/content and rebuilds chunks + outline
    upd = client.put(
        f"/api/rag/knowledge/{doc_a_id}",
        json={
            "title": "A股放量回踩纪律v2",
            "folder": "playbook",
            "content": "# A股放量回踩纪律v2\n\n## 新增风控条款\n严禁在 14:45 后追高，防止 T+1 隔夜回撤。",
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["updated"] is True
    detail_a_after = client.get(f"/api/rag/knowledge/{doc_a_id}").json()
    assert "新增风控条款" in detail_a_after["markdown_content"]
    assert any(h["text"] == "新增风控条款" for h in detail_a_after["outline"])

    # 7. Export entire Obsidian Vault as ZIP
    zip_resp = client.get("/api/rag/export-vault?theme=dark")
    assert zip_resp.status_code == 200, zip_resp.text
    assert "application/zip" in zip_resp.headers["content-type"]
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
        names = zf.namelist()
        assert "README.md" in names
        assert any(n.startswith("02-交易纪律/") and n.endswith(".md") for n in names)
        assert any(n.startswith("05-交易复盘/") and n.endswith(".md") for n in names)
