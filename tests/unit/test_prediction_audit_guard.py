import json

from trading_platform.learning import prediction_audit as pa


def _doc(tmp_path, n, r):
    p = tmp_path / "a.json"
    p.write_text(json.dumps({"features": [{"feature": "conviction_score", "n": n, "r": r}]}))
    return p


def test_antipredictive_needs_enough_data_and_negative_r(tmp_path):
    assert pa.feature_is_antipredictive("conviction_score", path=_doc(tmp_path, 58, -0.33), max_age_s=1e9)
    assert not pa.feature_is_antipredictive("conviction_score", path=_doc(tmp_path, 20, -0.33), max_age_s=1e9)
    assert not pa.feature_is_antipredictive("conviction_score", path=_doc(tmp_path, 58, 0.2), max_age_s=1e9)
    assert not pa.feature_is_antipredictive("conviction_score", path=tmp_path / "missing.json")


def test_pattern_features_read_all_patterns():
    a = {"chart_patterns": {"all_patterns": [{"confidence_pct": 70.0, "breakout_confirmed": True}]}}
    f = pa.snapshot_from_analysis(a, "LONG", "X", "R")["features"]
    assert f["top_pattern_conf"] == 70.0 and f["patterns_confirmed"] == 1.0
