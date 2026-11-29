"""Tests for kopitiam: characters. No network."""

from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.routing import DailyCounter
from kopitiam.characters import pick_event, parse_poll, clean_reply
from helpers import K, A, BOTS, make_relay


# --- reply cleanup ---


def test_clean_reply_strips_name_prefix_and_caps_length():
    assert clean_reply("Auntie: eat already?", "Auntie") == "eat already?"
    assert clean_reply("  hello  ", "Auntie") == "hello"
    assert len(clean_reply("x" * 5000, "Auntie")) == 1000


# --- daily events ---


def test_pick_event_is_stable_per_day_and_name():
    from datetime import date

    events = [f"event {i}" for i in range(20)]
    day = date(2026, 11, 28)
    assert pick_event(events, day, "Auntie") == pick_event(events, day, "Auntie")
    assert pick_event(events, day, "Auntie") in events
    picks = {pick_event(events, date(2026, 11, d), "Auntie") for d in range(1, 29)}
    assert len(picks) > 1  # changes between days
    assert pick_event([], day, "Auntie") == ""


def test_event_line_goes_in_the_request_not_the_system_prompt(monkeypatch):
    relay, _ = make_relay(monkeypatch, {})
    seen = []
    relay.complete = lambda model, system, prompt: seen.append((system, prompt)) or "hi"
    bot = SimpleNamespace(id="auntie", name="Auntie", model="m", persona="persona", events=("kaya ran out",))
    relay.generate(bot, -1)
    system, prompt = seen[0]
    assert "today for you: kaya ran out\nCurrent time" in prompt
    assert "kaya" not in system
    relay.events_on = False
    relay.generate(bot, -1)
    assert "today for you" not in seen[1][1]


def test_event_files_have_about_twenty_lines():
    for name in ("kaypoh", "auntie", "ahlian"):
        lines = [l for l in (Path(__file__).parent.parent / "events" / f"{name}.txt").read_text().splitlines() if l.strip()]
        assert 15 <= len(lines) <= 25


# --- polls ---


def test_parse_poll_strips_marker_and_returns_poll():
    text, poll = parse_poll("Eh which one ah?\n[poll: Kopi or teh? | Kopi | Teh]")
    assert text == "Eh which one ah?"
    assert poll == ("Kopi or teh?", ["Kopi", "Teh"])


def test_parse_poll_bad_markers_are_only_stripped():
    for bad in ("[poll: Only question?]", "[poll: Q? | A]", "[poll: Q? | A | B | C | D | E]", "[poll: | A | B]", "[poll: Q? | A | | B]"):
        assert parse_poll(f"hi {bad}") == ("hi", None)
    assert parse_poll("no marker here") == ("no marker here", None)


def test_daily_counter_resets_next_day():
    day = [datetime(2026, 11, 28, 10)]
    c = DailyCounter(lambda: day[0])
    c.add("g")
    c.add("g")
    assert c.get("g") == 2 and c.get("other") == 0
    day[0] += timedelta(days=1)
    assert c.get("g") == 0


def poll_relay(monkeypatch, text, **extra):
    relay, _ = make_relay(monkeypatch, {}, **extra)
    relay.reply = type(relay).reply.__get__(relay)  # make_relay fakes reply; these tests need the real one
    calls = []
    relay.api = {b.id: SimpleNamespace(call=lambda method, _b=b, **p: calls.append((_b.name, method, p))) for b in BOTS}
    relay.generate = lambda bot, chat_id, instruction=None: text
    return relay, calls


def test_kaypoh_poll_is_posted_after_text_and_limited_per_day(monkeypatch):
    K.polls = True
    relay, calls = poll_relay(monkeypatch, "Wah who win ah?\n[poll: Who win? | Auntie | Ah Lian]", polls_per_day=2)
    for _ in range(3):
        assert relay.reply(K, -1) == "Wah who win ah?"
    methods = [m for _, m, _ in calls]
    assert methods == ["sendMessage", "sendPoll", "sendMessage", "sendPoll", "sendMessage"]  # third poll refused
    poll = calls[1][2]
    assert poll["question"] == "Who win?" and poll["options"] == [{"text": "Auntie"}, {"text": "Ah Lian"}] and poll["is_anonymous"] is False
    assert "[poll" not in relay.history.render(-1)


def test_poll_from_other_character_or_switched_off_is_only_stripped(monkeypatch):
    A.polls = False
    relay, calls = poll_relay(monkeypatch, "hmm [poll: Q? | A | B]")
    relay.reply(A, -1)
    assert [m for _, m, _ in calls] == ["sendMessage"]
    assert calls[0][2]["text"] == "hmm"
    K.polls = True
    relay, calls = poll_relay(monkeypatch, "hmm [poll: Q? | A | B]", polls=False)
    relay.reply(K, -1)
    assert [m for _, m, _ in calls] == ["sendMessage"]


# --- persona files and character settings ---

ROOT = Path(__file__).resolve().parent.parent


def persona(name):
    return (ROOT / "personas" / f"{name}.md").read_text(encoding="utf-8")


def test_shared_rules_latest_message_names_not_handles_and_time_only_when_given():
    shared = persona("_shared")
    assert "latest message" in shared and "never use @handles" in shared and "@username" not in shared
    assert "Never guess the time" in shared


def test_kaypoh_one_question_in_three_never_repeats_never_roasts():
    kaypoh = persona("kaypoh")
    assert "1 reply in 3" in kaypoh and "Never repeat a question" in kaypoh
    assert "never roast or rate" in kaypoh and "nitpick" not in kaypoh and "almost every message" not in kaypoh
    assert "Never 😏" in kaypoh


def test_ah_lian_gives_verdicts_and_does_not_start_fights():
    ahlian = persona("ahlian")
    assert "verdicts and ratings as statements" in ahlian and "Never 😏" in ahlian
    assert "starting small fights" not in ahlian


def test_auntie_has_no_emoji_rule():
    assert "No emoji, ever" in persona("auntie")


def test_reaction_emojis_are_not_shared_and_no_wink_smirk():
    import tomllib
    config = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
    by_id = {c["id"]: c["reaction_emojis"] for c in config["characters"]}
    assert by_id == {"kaypoh": ["👀", "😱", "🤩", "🤔"], "auntie": ["👍", "❤", "🙏", "🥱"], "ahlian": ["💅", "🤡", "😭", "🤣", "🔥"]}
    assert len({e for emojis in by_id.values() for e in emojis}) == sum(len(v) for v in by_id.values())
    assert config["settings"]["max_tokens"] == 120
