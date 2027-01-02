"""A non-finite JSON literal is a client error: never stored, never reported as a 500.

Before: `json.loads` accepted bare `NaN`/`Infinity`, so a body carrying one either reached a
model as a non-finite float or broke the framework's 422 renderer and came back as a 500.
"""
from __future__ import annotations

import pytest


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_a_non_finite_literal_anywhere_in_the_body_is_refused(client, literal):
    # `note` is not a model field at all: the guard is about the body, not about one schema.
    body = '{"trade_id": 1, "signal_price": 100.0, "filled_price": 100.0, "note": %s}' % literal
    resp = client.post(
        "/attribution/slippage", content=body, headers={"content-type": "application/json"}
    )
    assert resp.status_code == 422, resp.text
    assert literal in resp.json()["detail"]


def test_a_finite_body_still_reaches_the_endpoint(client):
    resp = client.post(
        "/attribution/slippage",
        json={"trade_id": 2, "signal_price": 100.0, "filled_price": 100.1},
    )
    assert resp.status_code == 201, resp.text


def test_the_token_inside_a_string_is_not_a_literal(client):
    resp = client.post(
        "/attribution/slippage",
        json={
            "trade_id": 3,
            "signal_price": 100.0,
            "filled_price": 100.1,
            "note": "NaN and Infinity are words here",
        },
    )
    assert resp.status_code == 201, resp.text


def test_malformed_json_is_still_reported_by_the_router(client):
    resp = client.post(
        "/attribution/slippage",
        content='{"trade_id": 1,',
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 422, resp.text
    assert isinstance(resp.json()["detail"], list)


def test_a_non_json_body_is_not_buffered_by_the_guard(client):
    resp = client.post(
        "/attribution/slippage",
        content="signal_price=NaN",
        headers={"content-type": "text/plain"},
    )
    assert resp.status_code == 422, resp.text
    assert isinstance(resp.json()["detail"], list)


def _oversized_payload() -> dict:
    return {
        "trade_id": 4,
        "signal_price": 100.0,
        "filled_price": 100.1,
        "note": "x" * (3 * 1024 * 1024),
    }


def test_a_declared_oversized_body_is_forwarded_untouched(client):
    resp = client.post("/attribution/slippage", json=_oversized_payload())
    assert resp.status_code == 201, resp.text


def test_a_chunked_oversized_body_is_streamed_not_buffered(client):
    import json as _json

    payload = _json.dumps(_oversized_payload()).encode()
    chunks = [payload[i : i + 65536] for i in range(0, len(payload), 65536)]
    resp = client.post(
        "/attribution/slippage",
        content=iter(chunks),
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 201, resp.text
