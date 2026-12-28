"""Tests for Research Report fast bundle loading, summary list projection, and KB HTML/Markdown export."""
from __future__ import annotations

from datetime import date, datetime, timezone

from app.models.research import AIResearchRun
from app.models.research_v2 import ResearchReport, SignalCandidate


def _seed_completed_research_run(session):
    run = AIResearchRun(
        symbol="300750.SZ",
        asset_type="a_share",
        analysis_date=date(2026, 12, 28),
        provider="tradingagents",
        status="completed",
        rating="Buy",
        confidence=0.82,
        final_decision="宁德时代盈利韧性突出，储能放量带动估值修复。",
        market_report="Heavy legacy market report blob " * 50,
        runtime_config={
            "user_prompt": "分析 300750.SZ 宁德时代近期波段与中长线配置机会",
            "research_mode": "target_trading",
            "research_horizon": "medium",
            "timeframe": "1d",
            "llm_model": "gpt-6-astra",
            "orchestration_trace": {
                "market_profile": "A 股",
                "structured_report": {
                    "verdict_headline": "储能高增对冲动力增速放缓，估值处于历史中低分位",
                    "asset_overview": "全球动力与储能电池绝对龙头，单 Wh 盈利显著领先二线厂商 [E1]。",
                    "earnings_forecast": {
                        "next_quarter_label": "2027Q1",
                        "beat_miss_bias": "小幅超预期",
                        "revenue_outlook": "储能出货同比 +40% 支撑营收稳健增长 [E1]。",
                        "margin_outlook": "碳酸锂低位与产能利用率回升稳住毛利率。",
                        "profit_outlook": "归母净利维持双位数增长。",
                    },
                    "trade_plan": {
                        "bias": "逢低分批配置",
                        "current_price": 245.0,
                        "entry_zone": "232 - 242 元",
                        "stop_loss": "218 元",
                        "stop_loss_num": 218.0,
                        "take_profit_1": "275 元",
                        "take_profit_1_num": 275.0,
                        "take_profit_2": "305 元",
                        "take_profit_2_num": 305.0,
                        "risk_reward": "1 : 2.4",
                        "position_pct": "15%",
                        "invalidation_rule": "放量跌破 218 元周线支撑则止损离场。",
                    },
                    "scenarios": [
                        {"type": "bull", "label": "乐观情景", "probability_pct": 35, "trigger": "海外储能订单超预期", "target_range": "290-310元"},
                        {"type": "base", "label": "基准情景", "probability_pct": 45, "trigger": "出货与毛利符合预期", "target_range": "260-275元"},
                    ],
                },
                "debate_transcript": [
                    {"round": 1, "speaker": "bull", "label": "多头研究员", "content": "海外储能毛利率高且市占率领先 [E1]。"},
                    {"round": 1, "speaker": "bear", "label": "空头质证官", "content": "需警惕 <script>alert(1)</script> 价格战与地缘关税扰动。"},
                ],
                "tool_calls": [
                    {"evidence_id": "E1", "tool": "get_price_and_technicals", "summary": "现价 245.0，PE=18.2，ROE=23.1%", "latency_ms": 120},
                ],
            },
        },
        created_at=datetime.now(timezone.utc),
    )
    session.add(run)
    session.flush()

    report = ResearchReport(
        run_id=run.id,
        symbol="300750.SZ",
        market="a_share",
        timeframe="1d",
        rating="Buy",
        direction="long",
        confidence=0.82,
        risk_level="medium",
        agent_opinions={
            "quant": {"stance": "bullish", "confidence": 0.8, "reasoning": "日线站上 20 日均线且量能温和放大 [E1]。"},
            "radar_risk": {"stance": "cautious", "confidence": 0.6, "reasoning": "未见明显庄家派发痕迹，遵循 A 股 T+1 纪律。"},
        },
        summary="宁德时代盈利韧性突出，储能放量带动估值修复 [E1]。",
        evidence=["[E1] 实时估值 PE=18.2, ROE=23.1%"],
        uncertainty=0.22,
        facts=["最新价 245.0 元，处于 20 日均线上方 [E1]"],
        trading_implication="建议在 232-242 元区间分批建仓，跌破 218 元止损。",
        risk_warning="注意海外关税政策与锂价剧烈波动风险。",
    )
    session.add(report)
    session.flush()

    cand = SignalCandidate(
        report_id=report.id,
        symbol="300750.SZ",
        direction="long",
        confidence=0.82,
        risk_level="medium",
        reasoning="储能放量与均线多头共振",
        entry_logic="回踩 EMA20 缩量企稳介入",
        exit_logic="目标 275 元分批止盈或跌破 218 元止损",
        suggested_indicators=["ema", "rsi"],
        time_horizon="1d",
    )
    session.add(cand)
    session.commit()
    return run, report, cand


def test_list_runs_summary_strips_heavy_blobs(client, session):
    run, _, _ = _seed_completed_research_run(session)

    full_resp = client.get("/api/ai-research/runs")
    assert full_resp.status_code == 200
    full_item = next(r for r in full_resp.json() if r["id"] == run.id)
    assert "orchestration_trace" in full_item["runtime_config"]
    assert full_item["market_report"] is not None

    slim_resp = client.get("/api/ai-research/runs?summary=true&limit=20")
    assert slim_resp.status_code == 200
    slim_item = next(r for r in slim_resp.json() if r["id"] == run.id)
    assert "orchestration_trace" not in slim_item["runtime_config"]
    assert slim_item["runtime_config"]["user_prompt"] == "分析 300750.SZ 宁德时代近期波段与中长线配置机会"
    assert slim_item["market_report"] is None


def test_research_run_bundle_returns_run_report_and_candidates_in_one_call(client, session):
    run, report, cand = _seed_completed_research_run(session)

    resp = client.get(f"/api/ai-research/v2/runs/{run.id}/bundle")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["run"]["id"] == run.id
    assert "orchestration_trace" in body["run"]["runtime_config"]
    assert body["report"]["id"] == str(report.id)
    assert body["report"]["symbol"] == "300750.SZ"
    assert len(body["candidates"]) == 1
    assert body["candidates"][0]["id"] == str(cand.id)


def test_save_to_rag_supports_page_matched_html_and_markdown_preview_and_export(client, session):
    run, _, _ = _seed_completed_research_run(session)

    save_resp = client.post(f"/api/ai-research/v2/runs/{run.id}/save-to-rag")
    assert save_resp.status_code == 201, save_resp.text
    saved = save_resp.json()
    assert saved["saved"] is True
    assert saved["formats"] == ["html", "markdown"]
    doc_id = saved["doc_id"]

    # Fetch Knowledge Base detail -> must return both Markdown and page-matched HTML
    detail_resp = client.get(f"/api/rag/knowledge/{doc_id}?theme=dark")
    assert detail_resp.status_code == 200, detail_resp.text
    detail = detail_resp.json()
    assert detail["is_research_report"] is True
    assert detail["source_run_id"] == run.id
    assert detail["formats"] == ["html", "markdown"]

    md = detail["markdown_content"]
    assert "储能高增对冲动力增速放缓" in md
    assert "下一季度财报前瞻与业绩推演" in md
    assert "可执行交易计划与价位标尺" in md
    assert "情景推演矩阵" in md

    html_doc = detail["html_content"]
    assert "<!DOCTYPE html>" in html_doc
    assert "ruler-track" in html_doc  # visual price ruler from ResearchReportShowcase
    assert "下一季度财报前瞻与业绩推演" in html_doc
    assert "cite-pill" in html_doc
    # Strict XSS escaping for untrusted text in debate transcript
    assert "<script>alert(1)</script>" not in html_doc
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_doc

    # Export endpoints (both KB doc and direct research run)
    kb_html = client.get(f"/api/rag/knowledge/{doc_id}/export?format=html&theme=light")
    assert kb_html.status_code == 200
    assert "text/html" in kb_html.headers["content-type"]
    assert "#f8fafc" in kb_html.text  # light theme token

    kb_md = client.get(f"/api/rag/knowledge/{doc_id}/export?format=md")
    assert kb_md.status_code == 200
    assert "text/markdown" in kb_md.headers["content-type"]
    assert "300750.SZ" in kb_md.text

    run_html = client.get(f"/api/ai-research/v2/runs/{run.id}/export?format=html&download=true")
    assert run_html.status_code == 200
    assert "attachment;" in run_html.headers.get("content-disposition", "")
    assert "300750.SZ" in run_html.text
