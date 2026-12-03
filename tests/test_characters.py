"""Tests for kopitiam: characters. No network."""

from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.routing import DailyCounter
from kopitiam.characters import pick_event, clean_reply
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
    bot = SimpleNamespace(id="auntie", name="Auntie", model="m", persona="persona", text_emojis=(), events=("kaya ran out",))
    relay.generate(bot, -1)
    system, prompt = seen[0]
    assert "today for you: kaya ran out\nNow: " in prompt
    assert "kaya" not in system
    relay.events_on = False
    relay.generate(bot, -1)
    assert "today for you" not in seen[1][1]


def test_event_files_have_about_twenty_lines():
    for name in ("kaypoh", "auntie", "ahlian"):
        lines = [l for l in (Path(__file__).parent.parent / "events" / f"{name}.txt").read_text().splitlines() if l.strip()]
        assert 15 <= len(lines) <= 25


# --- counters ---


def test_daily_counter_resets_next_day():
    day = [datetime(2026, 11, 28, 10)]
    c = DailyCounter(lambda: day[0])
    c.add("g")
    c.add("g")
    assert c.get("g") == 2 and c.get("other") == 0
    day[0] += timedelta(days=1)
    assert c.get("g") == 0


# --- persona files and character settings ---

ROOT = Path(__file__).resolve().parent.parent


def persona(name):
    return (ROOT / "personas" / f"{name}.md").read_text(encoding="utf-8")


def test_shared_rules_latest_message_names_not_handles_and_time_only_when_given():
    shared = persona("_shared")
    assert "latest message" in shared and "never use @handles" in shared and "@username" not in shared
    assert "Never guess the time" in shared


def test_shared_rules_no_repeated_push_or_tease():
    shared = persona("_shared")
    assert '"go sleep"' in shared and '"eat already"' in shared and "do not reuse a tease" in shared


def test_shared_rules_goodnight_only_once_and_only_when_someone_leaves():
    shared = persona("_shared")
    assert "only when a human says they are going to sleep or the chat is winding down" in shared
    assert "If anyone, you or another character, already said it in the chat above, nobody says it again" in shared
    assert "The late hour alone is never a reason" in shared
    assert "never tell off another character for not saying it" in shared
    assert "do not push it to tomorrow" in shared
    assert "the part of day is background, not a topic" in shared


def test_shared_rules_used_tease_is_used_up_for_every_character():
    shared = persona("_shared")
    assert "A tease, joke, question or remark that any character already made in the chat above" in shared
    assert "nobody uses it or a version of it again" in shared


def test_shared_rules_no_guessed_facts_about_people():
    shared = persona("_shared")
    assert "Do not guess facts about a person (school, job, age, plans, where they are)" in shared


def test_auntie_does_not_nag_about_sleep_on_her_own():
    auntie = persona("auntie")
    assert "so late still not sleeping" not in auntie
    assert "sleep early" not in auntie and "stay up late" not in auntie
    assert "Bedtime is not one of your nags" in auntie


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
    assert config["settings"]["max_tokens"] == 200  # an 80-word answer must not stop mid-sentence


def test_no_random_polls_left_in_settings_code_or_kaypohs_persona():
    import tomllib
    config = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
    settings, chars = config["settings"], config["characters"]
    for gone in ("polls", "polls_per_day", "host_character", "ask_default", "debate_rounds"):
        assert gone not in settings
    assert all("polls" not in c for c in chars)
    assert "poll" not in persona("kaypoh").lower()
    for module in ("characters", "relay"):
        assert "poll_allowed" not in (ROOT / "kopitiam" / f"{module}.py").read_text(encoding="utf-8")
        assert "parse_poll" not in (ROOT / "kopitiam" / f"{module}.py").read_text(encoding="utf-8")


def test_kaypoh_reply_with_a_poll_marker_is_not_turned_into_a_poll(monkeypatch):
    relay, _ = make_relay(monkeypatch, {})
    relay.reply = type(relay).reply.__get__(relay)
    calls = []
    relay.api = {b.id: SimpleNamespace(call=lambda method, _b=b, **p: calls.append(method)) for b in BOTS}
    relay.generate = lambda bot, chat_id, instruction=None: "which one? [poll: Q? | A | B]"
    relay.reply(K, -1)
    assert calls == ["sendMessage"]


def test_kaypoh_does_not_use_my_friends_friend_as_a_catchphrase():
    persona = (Path(__file__).parent.parent / "personas" / "kaypoh.md").read_text(encoding="utf-8")
    assert "my friend's friend" in persona and "rarely" in persona.split("my friend's friend")[0].splitlines()[-1]
    catchphrases = next(l for l in persona.splitlines() if l.startswith("- Catchphrases"))
    assert "friend's friend" not in catchphrases


def test_enforce_emoji_removes_foreign_emoji_and_keeps_at_most_one():
    from kopitiam.characters import enforce_emoji

    assert enforce_emoji("wah 😏 really", ["👀"]) == "wah really"
    assert enforce_emoji("wah 👀😱 really 👀", ["👀", "😱"]) == "wah 👀 really"
    assert enforce_emoji("no emoji here", ["👀"]) == "no emoji here"
    assert enforce_emoji("Aiyo 😂 eat more 💅", []) == "Aiyo eat more"
    assert enforce_emoji("love it ❤️", ["❤"]) == "love it ❤️"  # a variation selector does not matter


def test_generate_enforces_the_characters_own_emoji(monkeypatch):
    relay, _ = make_relay(monkeypatch, {})
    relay.complete = lambda model, system, prompt: "hmm 😏 ok 👀"
    assert relay.generate(K, -1) == "hmm ok 👀"
    assert relay.generate(A, -1) == "hmm ok"


def test_every_character_has_text_emojis_matching_its_persona():
    import tomllib
    config = tomllib.loads((Path(__file__).parent.parent / "config.toml").read_text(encoding="utf-8"))
    by_id = {c["id"]: c["text_emojis"] for c in config["characters"]}
    assert by_id == {"kaypoh": ["👀", "😱", "🤭"], "auntie": [], "ahlian": ["💅", "🙄", "😌", "✨"]}
