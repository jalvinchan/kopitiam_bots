"""Tests for kopitiam: polling. No network."""

import logging
from types import SimpleNamespace

import httpx

from helpers import K, make_relay
from kopitiam.polling import Outage, duration_text


def test_duration_text():
    assert [duration_text(s) for s in (0, 45.9, 60, 185, 7800)] == ["0 s", "45 s", "1 min 0 s", "3 min 5 s", "2 h 10 min"]


def test_outage_reports_only_its_start_and_its_end():
    outage = Outage()
    assert outage.recovered(1) is None
    assert outage.failed(10) and not outage.failed(15)
    assert outage.recovered(40) == 30 and outage.recovered(41) is None
    assert outage.failed(50)


def polling_relay(monkeypatch, results):
    """A relay whose getUpdates gives `results` in turn (an exception is raised)."""
    relay, _ = make_relay(monkeypatch, {})
    offsets = []

    def call(method, **params):
        offsets.append(params.get("offset"))
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    relay.api = {K.id: SimpleNamespace(call=call)}
    clock = [1000.0]
    monkeypatch.setattr("kopitiam.polling.time.time", lambda: clock[0])
    monkeypatch.setattr("kopitiam.polling.time.sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    return relay, offsets


def run(relay, times):
    offset, outage = None, Outage()
    for _ in range(times):
        offset = relay.poll_once(K, offset, outage)
    return offset


def test_a_long_outage_logs_one_warning_and_one_recovery_line(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="kopitiam")
    relay, _ = polling_relay(monkeypatch, [httpx.ConnectError("https://secret-url")] * 20 + [[], []])
    caplog.clear()
    run(relay, 22)
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", "Kaypoh polling fails, trying every 5 s: ConnectError "),
        ("INFO", "Kaypoh polling works again after 1 min 40 s"),
    ]
    assert "secret" not in caplog.text


def test_a_bad_update_does_not_stop_the_rest_of_the_batch(monkeypatch, caplog):
    relay, offsets = polling_relay(monkeypatch, [[{"update_id": 4}, {"update_id": 5}], []])
    handled = []

    def handle(update, poller):
        handled.append(update["update_id"])
        if update["update_id"] == 4:
            raise ValueError("bad")

    relay.handle_update = handle
    assert run(relay, 2) == 6
    assert handled == [4, 5] and offsets == [None, 6]
    assert "Kaypoh update error: ValueError" in caplog.text and "polling fails" not in caplog.text


def test_get_updates_asks_for_poll_answers(monkeypatch):
    relay, _ = make_relay(monkeypatch, {})
    asked = []
    relay.api = {K.id: SimpleNamespace(call=lambda method, **params: asked.append((method, params)) or [])}
    relay.poll_once(K, None, Outage())
    assert asked == [("getUpdates", {"timeout": 30, "allowed_updates": ["message", "callback_query", "poll_answer"]})]
