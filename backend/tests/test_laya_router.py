import json

import pytest
from fastapi.testclient import TestClient

from gateway.config import Settings, TierConfig
from gateway.modules.m4_router.router import RoutingDecision
from gateway.modules.m5_gateway import main
from gateway.service import Gateway


@pytest.mark.parametrize(("mode", "score", "tier"), [
    ("shadow", .8, "cheap"),
    ("dry_run", .5, "cheap"),
    ("dry_run", .5001, "premium"),
    ("dry_run", None, "premium"),
])
def test_gateway_laya_routing(monkeypatch, mode, score, tier):
    settings = Settings(
        dry_run=True, log_requests=False, laya_mode=mode, use_certified_router=False,
        cheap=TierConfig(model="qwen3.6:35b", base_url="http://localhost:11434/v1"),
    )
    gw = Gateway(settings)
    monkeypatch.setattr(main, "_gateway", gw)
    monkeypatch.setattr(gw.router, "classify", lambda _: RoutingDecision(.1, .4, "cheap"))
    source = "title: Test\n\ndescription: Return the greatest common divisor."

    def predict(text):
        assert text == source
        if score is None:
            raise RuntimeError("missing checkpoint")
        return score

    monkeypatch.setattr(gw.laya, "score", predict)
    request = {"model": "cascade", "messages": [{"role": "user", "content": source}]}
    with TestClient(main.app) as client:
        standard = client.post("/v1/chat/completions", json=request)
        streamed = client.post("/v1/chat/completions", json={**request, "stream": True})
    assert standard.status_code == streamed.status_code == 200
    meta = standard.json()["x_gateway"]
    stream_meta = next(json.loads(line[6:])["x_gateway"] for line in streamed.text.splitlines()
                       if line.startswith("data: ") and '"x_gateway"' in line)
    assert meta["tier"] == stream_meta["tier"] == tier
    assert stream_meta["laya_routing"] == meta["laya_routing"]
    assert meta["laya_routing"]["score"] == score
    assert meta["laya_routing"]["certified"] is False
    assert (meta["error_bound"] is None) == (mode == "dry_run")
    if mode == "dry_run":
        assert meta["calibration_n"] == 0
    else:
        assert meta["laya_routing"]["suggested_tier"] == "premium"


def test_laya_cannot_override_live_routing():
    with pytest.raises(ValueError, match="requires GATEWAY_DRY_RUN=true"):
        Gateway(Settings(laya_mode="dry_run", dry_run=False))
