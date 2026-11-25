from trading_platform.agents import position_advisor as pa


def D(action, ns=None, conf=0.9):
    return pa.Decision(action, ns, conf, "t")


def v(dec, direction="LONG", price=100.0, stop=95.0, held=600.0, allow_close=True):
    return pa.validate_decision(dec, direction=direction, price=price, stop_loss=stop, entry_price=98.0,
                                allow_close=allow_close, held_s=held)


def test_parse_handles_fenced_json():
    d = pa.parse_decision('```json\n{"action":"set_stop","new_stop":"99.1","confidence":0.8,"reason":"trail"}\n```')
    assert (d.action, d.new_stop, d.confidence) == ("SET_STOP", 99.1, 0.8)


def test_stop_may_tighten_never_widen():
    assert v(D("SET_STOP", 99.0))[0] == "SET_STOP"          # long: raise stop
    assert v(D("SET_STOP", 90.0))[0] == "HOLD"              # widening refused
    assert v(D("SET_STOP", 96.0), direction="SHORT", stop=105.0, price=100.0)[0] == "HOLD"  # short stop below price
    assert v(D("SET_STOP", 103.0), direction="SHORT", stop=105.0, price=100.0)[0] == "SET_STOP"


def test_stop_must_not_sit_on_price():
    assert v(D("SET_STOP", 99.99))[0] == "HOLD"
    assert v(D("SET_STOP", 101.0))[0] == "HOLD"


def test_close_needs_confidence_age_and_lane():
    assert v(D("CLOSE"))[0] == "CLOSE"
    assert v(D("CLOSE", conf=0.5))[0] == "HOLD"
    assert v(D("CLOSE"), held=10)[0] == "HOLD"
    assert v(D("CLOSE"), allow_close=False)[0] == "HOLD"


def test_garbage_degrades_to_hold():
    assert pa.parse_decision('{"action":"NUKE"}').action == "HOLD"
