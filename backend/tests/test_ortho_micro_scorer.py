"""Unit tests for orthogonal microstructure EV scorer (`dna_v6` & `cta_v2`)."""
from __future__ import annotations

import math

import httpx
import numpy as np
import pytest

from app.services.ortho_micro_scorer import (
    CORE20_NAMES,
    fetch_live_core20_features_sync,
    load_micro_scorer_artifact,
    score_feature_vector,
    score_live_candidate_sync,
)


def test_model_artifacts_load_and_score_deterministically():
    for mid in ("dna_v6", "cta_v2"):
        art = load_micro_scorer_artifact(mid)
        assert art["model_id"] == mid
        assert len(art["trees"]) == 200
        assert len(art["keep_idx"]) == len(CORE20_NAMES)
        assert len(art["ecdf_sorted"]) >= 100

        # Score median vector -> should succeed with finite score & percentile in [0, 1]
        med_vec = list(art["med"])
        dec = score_feature_vector(mid, med_vec)
        assert dec.status == "ok"
        assert dec.n_present == 20
        assert math.isfinite(dec.score)
        assert 0.0 <= dec.percentile <= 1.0


def test_dna_v6_skips_trap_and_accepts_high_ev_setup():
    art = load_micro_scorer_artifact("dna_v6")
    # Construct extreme trap vector (high perp premium, negative OI growth, negative 5% book support)
    trap_vec = list(art["med"])
    trap_vec[2] = -0.65   # bd_imb_5 strongly against us
    trap_vec[8] = -25.0   # oi_chg_4h heavy unwind
    trap_vec[17] = 180.0  # prem_bps strongly overheated premium
    trap_vec[10] = -1.2   # top_pos_ls against us
    dec_trap = score_feature_vector("dna_v6", trap_vec)
    assert dec_trap.status == "ok"
    assert dec_trap.skip is True
    assert dec_trap.size_mult == 0.0

    # Construct strong favorable setup (deep perp discount, rising OI, 5% book support, whales aligned)
    good_vec = list(art["med"])
    good_vec[2] = 0.55    # bd_imb_5 strong support
    good_vec[8] = 35.0    # oi_chg_4h fresh inflows
    good_vec[17] = -160.0 # prem_bps deep discount / squeeze fuel
    good_vec[10] = 0.9    # top_pos_ls aligned
    good_vec[19] = 280.0  # prem_range_1h active basis expansion
    dec_good = score_feature_vector("dna_v6", good_vec)
    assert dec_good.status == "ok"
    assert dec_good.skip is False
    assert dec_good.size_mult == 1.0
    assert dec_good.score > dec_trap.score


def test_cta_v2_never_skips_and_bounds_multiplier():
    art = load_micro_scorer_artifact("cta_v2")
    lo_vec = list(art["lo"])
    hi_vec = list(art["hi"])
    for vec in (lo_vec, list(art["med"]), hi_vec):
        dec = score_feature_vector("cta_v2", vec)
        assert dec.status == "ok"
        assert dec.skip is False
        assert 0.60 <= dec.size_mult <= 1.48


def test_insufficient_features_fail_open():
    sparse = [float("nan")] * 20
    sparse[0] = 0.1
    for mid in ("dna_v6", "cta_v2"):
        dec = score_feature_vector(mid, sparse)
        assert dec.skip is False
        assert dec.size_mult == 1.0
        assert "failopen" in dec.status


def test_fetch_live_core20_parses_mocked_binance_endpoints():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/fapi/v1/depth"):
            return httpx.Response(200, json={
                "bids": [["100.0", "100"], ["99.2", "200"], ["98.5", "300"], ["96.0", "500"]],
                "asks": [["100.2", "50"], ["100.8", "100"], ["101.5", "150"], ["104.0", "200"]],
            })
        if "openInterestHist" in path:
            return httpx.Response(200, json=[{"sumOpenInterestValue": str(1e8 + i * 2e5)} for i in range(50)])
        if "topLongShortPositionRatio" in path:
            return httpx.Response(200, json=[{"longShortRatio": str(1.2 + i * 0.005)} for i in range(50)])
        if "topLongShortAccountRatio" in path:
            return httpx.Response(200, json=[{"longShortRatio": "1.15"}])
        if "globalLongShortAccountRatio" in path:
            return httpx.Response(200, json=[{"longShortRatio": "0.95"}])
        if "takerlongshortRatio" in path:
            return httpx.Response(200, json=[{"buySellRatio": "1.12"} for _ in range(50)])
        if "premiumIndexKlines" in path:
            return httpx.Response(200, json=[
                [1000 + i * 3600000, "-0.0010", "0.0005", "-0.0020", str(-0.0010 - i * 0.0002)]
                for i in range(6)
            ])
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        vec = fetch_live_core20_features_sync("TESTUSDT", side=1, client=client)

    assert len(vec) == 20
    # Book imbalance (+1% bid > ask -> positive for long)
    assert vec[0] > 0.0
    assert vec[2] > 0.0
    # OI positive growth
    assert vec[7] > 0.0 and vec[8] > 0.0
    # Whale minus retail positive (1.445 > 0.95)
    assert vec[14] > 0.0
    # Premium index negative for long (discount)
    assert vec[17] < 0.0
    dec = score_feature_vector("dna_v6", vec)
    assert dec.status == "ok"


def test_score_live_candidate_fail_open_on_exception(monkeypatch: pytest.MonkeyPatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr("app.services.ortho_micro_scorer.fetch_live_core20_features_sync", _boom)
    dec = score_live_candidate_sync("dna_v6", "BTCUSDT", 1)
    assert dec.skip is False
    assert dec.size_mult == 1.0
    assert dec.status.startswith("error_failopen:")
