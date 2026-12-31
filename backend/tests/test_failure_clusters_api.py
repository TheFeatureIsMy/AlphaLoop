import uuid
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_failure_clusters_accepts_strategy_uuid():
    u = uuid.uuid4()
    with patch("app.services.failure_clustering.load_clusters", return_value=[]):
        resp = client.get(f"/api/growth/failure-clusters?strategy_uuid={u}")
    assert resp.status_code == 200
    data = resp.json()
    assert "clusters" in data


def test_failure_clusters_strategy_uuid_passes_through():
    u = uuid.uuid4()
    captured = {}
    def fake_load(db, strategy_id=None, status="active", tenant_id=None):
        captured["strategy_id"] = strategy_id
        return []
    with patch("app.services.failure_clustering.load_clusters", side_effect=fake_load):
        client.get(f"/api/growth/failure-clusters?strategy_uuid={u}")
    assert str(captured["strategy_id"]) == str(u)


def test_save_precomputed_dict_clusters_and_regime_matrix():
    strat_id = str(uuid.uuid4())
    resp = client.post(
        "/api/growth/failure-clusters/save",
        json={
            "clusters": [
                {
                    "cluster_name": "stop_loss_hit_trend_reversal",
                    "label": "stop_loss_hit_trend_reversal",
                    "trade_count": 3,
                    "total_loss": -65.5,
                    "avg_loss_pct": -4.2,
                    "example_trade_ids": ["paper:1", "paper:2"],
                    "suggested_fix": "Tighten trend filter",
                    "strategy_id": strat_id,
                }
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "saved"
    assert body["clusters_saved"] == 1

    rm = client.get("/api/growth/regime-matrix")
    assert rm.status_code == 200
    assert "regime_matrix" in rm.json()
