"""Bar replay API: resampling is aligned and forward/back paging never overlaps."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from trading_platform.api import dashboard_api as da


@pytest.fixture()
def client(tmp_path, monkeypatch):
    t0 = 1_700_000_000_000 // 300_000 * 300_000
    n = 600
    px = 100 + np.cumsum(np.ones(n) * 0.1)
    pd.DataFrame({"t": t0 + np.arange(n) * 300_000, "o": px, "h": px + 1, "l": px - 1, "c": px + 0.05, "v": 1.0}).to_csv(tmp_path / "h.csv", index=False)
    monkeypatch.setattr(da, "_REPLAY_SRC", tmp_path / "h.csv")
    monkeypatch.setattr(da, "_replay_cache", {})
    from trading_platform.api.server import app
    return TestClient(app), t0


def test_paging_and_resample(client):
    c, t0 = client
    d = c.get("/api/v1/replay/bars?tf=5&start_ms=0&count=100").json()
    assert len(d["bars"]) == 100 and d["bars"][1][0] - d["bars"][0][0] == 300
    mid = (t0 + 300 * 300_000)
    back = c.get(f"/api/v1/replay/bars?tf=5&start_ms={mid}&count=50&direction=back").json()["bars"]
    fwd = c.get(f"/api/v1/replay/bars?tf=5&start_ms={mid}&count=50").json()["bars"]
    assert back[-1][0] < mid // 1000 <= fwd[0][0]
    h = c.get("/api/v1/replay/bars?tf=60&start_ms=0&count=1000").json()["bars"]
    assert all(b[0] % 3600 == 0 for b in h)
    assert h[-1][0] - h[0][0] >= 600 * 300 - 7200
    first = h[1]  # a complete hour: high is max of its twelve 5m highs
    assert first[2] >= first[3] and first[5] == pytest.approx(12.0)
    assert c.get("/api/v1/replay/bars?tf=7").status_code == 400
