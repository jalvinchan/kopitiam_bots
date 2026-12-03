"""Tests for kopitiam: state. No network."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from kopitiam.state import History, save_state, load_state, members_line, parse_notes, notes_line
from helpers import A, BOTS, make_relay, human_update


# --- history ---


def test_history_keeps_last_n_per_chat():
    h = History(size=3)
    for i in range(5):
        h.add(-1, "Sam", f"m{i}")
    h.add(-2, "Lee", "other chat")
    assert h.render(-1) == "Sam: m2\nSam: m3\nSam: m4"
    assert h.render(-2) == "Lee: other chat"
    assert h.render(-3) == ""


def test_history_truncates_long_lines():
    h = History(size=3, max_line=5)
    h.add(-1, "Sam", "abcdefghij")
    assert h.render(-1) == "Sam: abcde"


SUN = datetime(2026, 11, 29, 14, 5, tzinfo=ZoneInfo("Asia/Singapore"))


def test_history_line_with_time_renders_time_prefix():
    h = History()
    line = h.add(-1, "Sam", "going Atlantis", SUN)
    assert line == ["Sam", "going Atlantis", "Sun 29 Nov 2:05 pm"]
    line[0] = "Sam (replying to Lee)"  # callers change the label later
    assert h.render(-1) == "[Sun 29 Nov 2:05 pm] Sam (replying to Lee): going Atlantis"
    assert h.render_buffer(-1) == h.render(-1)


def test_history_day_has_no_leading_zero():
    h = History()
    h.add(-1, "Sam", "hi", SUN.replace(day=5, month=12, hour=9))
    assert h.render(-1) == "[Sat 5 Dec 9:05 am] Sam: hi"


def test_load_state_accepts_old_two_item_lines(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"history": {"-1": [["Sam", "old line"], ["Lee", "new line", "Sun 29 Nov 14:05"]]}, '
                    '"buffer": {"-1": [["Sam", "old line"]]}, "members": {}}')
    h = History()
    load_state(path, h, {})
    assert h.render(-1) == "Sam: old line\n[Sun 29 Nov 14:05] Lee: new line"  # a saved label stays as it was
    assert h.render_buffer(-1) == "Sam: old line"


def test_timed_lines_survive_save_and_load(tmp_path):
    h = History()
    h.add(-1, "Sam", "hello", SUN)
    save_state(tmp_path / "s.json", h, {})
    h2 = History()
    load_state(tmp_path / "s.json", h2, {})
    assert h2.render(-1) == "[Sun 29 Nov 2:05 pm] Sam: hello"


# --- members and saved state ---


def test_members_line():
    assert members_line({}) == ""
    line = members_line({"1": "Ali", "2": "Mei"})
    assert line.startswith("People in this group: Ali, Mei. ") and line.endswith("\n")
    assert "only by one of these names, or use no name" in line and "Never make up a name" in line


def test_rename_updates_member_and_prompt_lists_members(monkeypatch):
    relay, _ = make_relay(monkeypatch, {b.name: "ok" for b in BOTS})
    seen = []
    relay.complete = lambda model, system, prompt: seen.append((system, prompt)) or "hi"
    relay.members[-1] = {"7": "Ali"}
    relay.members[-1]["7"] = "Jacob"  # same user id, new name
    relay.members[-1]["8"] = "Mei"
    bot = SimpleNamespace(id="auntie", name="Auntie", model="m", persona="persona", text_emojis=())
    relay.generate(bot, -1)
    system, prompt = seen[0]
    assert "People in this group: Jacob, Mei. " in prompt and "Never make up a name.\nNow: " in prompt
    assert "Jacob" not in system and "Ali" not in prompt


def test_state_round_trip(tmp_path):
    path = tmp_path / "state.json"
    h, members = History(size=2), {-1: {"7": "Ali"}}
    for i in range(3):
        h.add(-1, "Ali", f"line {i}")
    save_state(path, h, members)
    h2, members2 = History(size=2), {}
    load_state(path, h2, members2)
    assert h2.render(-1) == "Ali: line 1\nAli: line 2"
    assert members2 == members
    assert not (tmp_path / "state.json.tmp").exists()


def test_missing_or_broken_state_starts_empty(tmp_path):
    for content in (None, "{not json", '{"history": 5, "members": {}}', '{"history": {}}'):
        path = tmp_path / "state.json"
        path.unlink(missing_ok=True)
        if content is not None:
            path.write_text(content)
        h, members = History(), {}
        load_state(path, h, members)
        assert h.chats == {} and members == {}


# --- long-term memory ---


def test_parse_notes_cleans_bullets_and_caps_lines():
    raw = "- Ali likes kopi\n* Mei has a dog\n3. Bob hates Mondays\n\n" + "\n".join(f"line {i}" for i in range(20))
    got = parse_notes(raw, 10)
    assert got[:3] == ["Ali likes kopi", "Mei has a dog", "Bob hates Mondays"]
    assert len(got) == 10
    assert len(parse_notes(raw, 30)) == 23  # 3 bullets + 20 lines, under the cap
    assert len(parse_notes("x" * 500, 10)[0]) == 200
    assert parse_notes("  \n ", 10) == []


def test_notes_line():
    assert notes_line([]) == ""
    assert notes_line(["a", "b"]) == "What you remember about people:\n- a\n- b\n"


def test_notes_and_counts_round_trip(tmp_path):
    path = tmp_path / "state.json"
    notes, counts = {-1: {"auntie": ["Ali likes kopi"]}}, {-1: 49}
    save_state(path, History(), {}, notes, counts)
    notes2, counts2 = {}, {}
    load_state(path, History(), {}, notes2, counts2)
    assert notes2 == notes and counts2 == counts
    path.write_text('{"history": {}, "members": {}}')  # state from before notes existed
    notes3, counts3 = {}, {}
    load_state(path, History(), {}, notes3, counts3)
    assert notes3 == {} and counts3 == {}


def test_notes_update_every_n_human_messages_and_reach_the_request(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None}, memory=True, memory_every=3)
    prompts = []
    relay.complete = lambda model, system, prompt, **kw: prompts.append(prompt) or "- Ali likes kopi\n- Ali has a cat"
    for i in range(1, 3):
        relay.handle_update(human_update(i))
    assert prompts == []
    relay.handle_update(human_update(3))
    assert len(prompts) == 3  # one call per character
    assert relay.budget.calls[-1] == 3  # counted in the daily cap
    assert "sensitive" in prompts[0] and "health" in prompts[0]
    assert relay.notes[-1]["auntie"] == ["Ali likes kopi", "Ali has a cat"]
    prompts.clear()
    relay.generate(A, -1)
    assert "What you remember about people:\n- Ali likes kopi\n- Ali has a cat\nNow: " in prompts[0]
    assert relay.counts[-1] == 3


def test_notes_cap_comes_from_config_and_is_named_in_the_prompt(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None}, memory=True, memory_max_lines=4)
    prompts = []
    relay.complete = lambda model, system, prompt, **kw: prompts.append(prompt) or "\n".join(f"- fact {i}" for i in range(9))
    relay.history.add(-1, "Ali", "hello")
    relay.update_notes(-1)
    assert "at most 4 short lines" in prompts[0] and "within 4 lines" in prompts[0]
    assert relay.notes[-1]["auntie"] == [f"fact {i}" for i in range(4)]
    relay2, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    assert relay2.memory_max_lines == 30  # default


def test_buffer_fills_with_human_and_bot_lines_and_feeds_notes(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None}, memory=True, memory_every=40)
    relay.history.add(-1, "Ali", "old line")
    relay.history.add(-1, "Auntie", "bot line")
    assert relay.history.render_buffer(-1) == "Ali: old line\nAuntie: bot line"
    prompts = []
    relay.complete = lambda model, system, prompt, **kw: prompts.append(prompt) or "- x"
    for i in range(35):  # more than history_size: the buffer still has every line
        relay.history.add(-1, "Ali", f"line {i}")
    relay.update_notes(-1)
    assert "Ali: old line\nAuntie: bot line\nAli: line 0" in prompts[0] and "Ali: line 34" in prompts[0]
    assert relay.history.render_buffer(-1) == ""  # cleared after all characters updated


def test_buffer_cap_drops_oldest():
    h = History(size=30, buffer_max=3)
    for i in range(5):
        h.add(-1, "Ali", f"line {i}")
    assert h.render_buffer(-1) == "Ali: line 2\nAli: line 3\nAli: line 4"


def test_buffer_kept_when_every_call_fails(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})

    def boom(*a, **kw):
        raise RuntimeError("down")

    relay.complete = boom
    relay.history.add(-1, "Ali", "hello")
    relay.update_notes(-1)
    assert relay.history.render_buffer(-1) == "Ali: hello"


def test_buffer_kept_when_cap_skips_a_character(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    relay.complete = lambda *a, **kw: "- x"
    relay.budget.calls[-1] = relay.budget.daily_cap - 1  # one call left, two characters skipped
    relay.history.add(-1, "Ali", "hello")
    relay.update_notes(-1)
    assert relay.history.render_buffer(-1) == "Ali: hello"


def test_buffer_state_round_trip_and_old_state_file(tmp_path):
    path = tmp_path / "state.json"
    h = History(size=2, buffer_max=5)
    for i in range(4):
        h.add(-1, "Ali", f"line {i}")
    save_state(path, h, {})
    h2 = History(size=2, buffer_max=5)
    load_state(path, h2, {})
    assert h2.render_buffer(-1) == h.render_buffer(-1) == "Ali: line 0\nAli: line 1\nAli: line 2\nAli: line 3"
    path.write_text('{"history": {}, "members": {}}')  # state from before the buffer existed
    h3 = History()
    load_state(path, h3, {})
    assert h3.buffers == {}


def test_notes_update_skipped_when_off_or_cap_short(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None}, memory=False, memory_every=1)
    relay.complete = lambda *a, **kw: "- x"
    relay.handle_update(human_update(1))
    assert relay.notes == {}
    relay.memory_on = True
    relay.budget.calls[-1] = relay.budget.daily_cap - 1  # only one call left
    relay.handle_update(human_update(2))
    assert list(relay.notes[-1]) == ["kaypoh"] and relay.budget.remaining(-1) == 0


def test_notes_update_asks_for_more_tokens_than_a_chat_reply(monkeypatch):
    relay, _ = make_relay(monkeypatch, {"Kaypoh": None, "Auntie": None, "Ah Lian": None})
    seen = []
    relay.complete = lambda model, system, prompt, max_tokens=None: seen.append(max_tokens) or "- x"
    relay.history.add(-1, "Ali", "hello")
    relay.update_notes(-1)
    assert seen and all(t is not None and t > relay.max_tokens for t in seen)


def test_notes_prompt_asks_for_dates_on_new_facts(monkeypatch):
    relay, _ = make_relay(monkeypatch, {})
    prompts = []
    relay.complete = lambda model, system, prompt, max_tokens=None: prompts.append(prompt) or "Sam going Atlantis (said 29 Nov)"
    relay.history.add(-1, "Sam", "going Atlantis", SUN)
    relay.update_notes(-1)
    assert "[Sun 29 Nov 2:05 pm] Sam: going Atlantis" in prompts[0]
    assert "like: FakeName going to Atlantis (said 1 Jan)." in prompts[0]  # the example is clearly made up
    assert "(said 1 Jan)" in prompts[0] and "Keep the dates" in prompts[0]
    assert "If a line has no time, write the fact without a date." in prompts[0]


def test_history_time_uses_the_same_12_hour_clock_as_now_line():
    from datetime import datetime
    from kopitiam.state import time_label

    assert time_label(datetime(2026, 11, 29, 22, 12)) == "Sun 29 Nov 10:12 pm"
    assert time_label(datetime(2026, 11, 29, 0, 5)) == "Sun 29 Nov 12:05 am"
    assert time_label(datetime(2026, 11, 29, 12, 0)) == "Sun 29 Nov 12:00 pm"
