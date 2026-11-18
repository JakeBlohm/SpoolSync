from __future__ import annotations

import spoolsync.qr as qr


def test_app_link_encodes_url_and_token():
    link = qr.app_link("http://127.0.0.1:8000", "secret")
    assert link == "spoolsync://connect?url=http%3A%2F%2F127.0.0.1%3A8000&token=secret"


def test_qr_matrix_is_square_binary_with_valid_side():
    matrix = qr.qr_matrix("spoolsync://connect?url=http%3A%2F%2F127.0.0.1%3A8000&token=secret")
    assert matrix
    side = len(matrix)
    assert all(len(row) == side for row in matrix)
    assert side >= 29
    assert (side - 29) % 4 == 0
    assert all(cell in (0, 1) for row in matrix for cell in row)


def test_api_qr_requires_url(client):
    response = client.get("/api/qr")
    assert response.status_code == 400
    assert response.json()["detail"] == "url required"


def test_api_qr_returns_text_and_matrix(client):
    response = client.get("/api/qr", params={"url": "http://127.0.0.1:8000"})
    assert response.status_code == 200
    data = response.json()
    assert "url=http%3A%2F%2F" in data["text"]
    matrix = data["matrix"]
    assert matrix
    side = len(matrix)
    assert all(len(row) == side for row in matrix)
    assert all(cell in (0, 1) for row in matrix for cell in row)


def test_get_qr_direct():
    from unittest.mock import MagicMock

    from fastapi import HTTPException

    from spoolsync.api import get_qr

    request = MagicMock()
    request.app.state.cfg = {"api": {"token": "testtoken"}}

    try:
        get_qr(request, url="")
        assert False, "should have raised HTTPException"
    except HTTPException as e:
        assert e.status_code == 400
        assert e.detail == "url required"

    result = get_qr(request, url="http://127.0.0.1:8000")
    assert "text" in result
    assert "matrix" in result
    assert "url=http%3A%2F%2F" in result["text"]
    assert "token=testtoken" in result["text"]
    matrix = result["matrix"]
    assert matrix
    side = len(matrix)
    assert all(len(row) == side for row in matrix)
    assert all(cell in (0, 1) for row in matrix for cell in row)
