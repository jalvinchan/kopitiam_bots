"""Tests for kopitiam: commands. No network."""

import pytest
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.commands import DEBATE_HINT, parse_debate, ASK_HINT, ASK_WAIT_LINE, ASK_NOT_ALLOWED_LINE, ASK_CAP_LINE, ASK_BUSY_LINE, ASK_FAILED_LINE, parse_ask, ask_command, ask_env, NEWS_DOWN_LINE, parse_news, parse_feed, pick_headlines
from helpers import K, A, L, BOTS, USERNAMES, debate_relay, debate_update


# --- group debates ---


def test_parse_debate():
    assert parse_debate("/debate kopi vs teh", USERNAMES) == "kopi vs teh"
    assert parse_debate("/debate@Auntie_Bot  pineapple on pizza\n ok", USERNAMES) == "pineapple on pizza ok"
    assert parse_debate("/debate@other_bot kopi", USERNAMES) is None
    assert parse_debate("/debate", USERNAMES) == ""
    assert parse_debate("/debate@auntie_bot", USERNAMES) == ""
    assert parse_debate("/debate@other_bot", USERNAMES) is None
    assert parse_debate("let's /debate kopi", USERNAMES) is None
    assert parse_debate("/debatexyz kopi", USERNAMES) is None


def test_debate_runs_three_rounds_in_turn_then_who_won_poll(monkeypatch):
    K.polls = True
    relay, calls = debate_relay(monkeypatch)
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "my side"
    relay.debating.add(-1)
    relay.run_debate(-1, "kopi vs teh")
    speakers = [n for n, m, _ in calls if m == "sendMessage"]
    assert speakers == ["Kaypoh", "Auntie", "Ah Lian"] * 3
    assert relay.budget.calls[-1] == 9
    assert "round 1 of 3" in prompts[0] and "round 3 of 3" in prompts[-1] and "kopi vs teh" in prompts[0]
    assert prompts[-1].count("my side") >= 8  # sees the debate so far
    name, method, poll = calls[-1]
    assert (name, method) == ("Kaypoh", "sendPoll")
    assert poll["question"] == "Who won?" and [o["text"] for o in poll["options"]] == ["Kaypoh", "Auntie", "Ah Lian"]
    assert -1 not in relay.debating


def test_debate_command_starts_one_and_second_gets_wait_line(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    started = []
    monkeypatch.setattr(relay, "run_debate", lambda chat_id, topic: started.append(topic))  # stays "running"
    relay.handle_update(debate_update(1, "/debate kopi vs teh"), K)
    assert relay.debating == {-1} and calls == []
    relay.handle_update(debate_update(2, "/debate@auntie_bot teh vs kopi"), K)
    assert [(m, p["text"]) for _, m, p in calls] == [("sendMessage", "wait lah")]


def test_bare_debate_gets_one_fixed_hint_from_kaypoh(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    relay.complete = lambda *a: pytest.fail("no LLM call expected")
    relay.handle_update(debate_update(1, "/debate"), K)
    assert [(n, m, p["text"]) for n, m, p in calls] == [("Kaypoh", "sendMessage", DEBATE_HINT)]
    assert relay.debating == set()


def test_debate_refused_when_fewer_than_nine_calls_left(monkeypatch):
    relay, calls = debate_relay(monkeypatch)
    monkeypatch.setattr(relay, "run_debate", lambda chat_id, topic: None)
    relay.budget.calls[-1] = relay.budget.daily_cap - 8
    relay.handle_update(debate_update(1, "/debate kopi vs teh"), K)
    assert relay.debating == set()
    assert [p["text"] for _, _, p in calls] == ["too tired"]
    assert relay.budget.calls[-1] == relay.budget.daily_cap - 8  # the refusal costs no call
    relay.budget.calls[-1] = relay.budget.daily_cap - 9
    relay.handle_update(debate_update(2, "/debate teh"), K)
    assert relay.debating == {-1}


def test_debate_off_is_a_normal_message(monkeypatch):
    relay, calls = debate_relay(monkeypatch, debate=False)
    relay.handle_update(debate_update(1, "/debate kopi"), K)
    assert relay.debating == set()


def test_group_at_cap_gets_closed_line_other_group_still_replies(monkeypatch):
    relay, calls = debate_relay(monkeypatch, daily_call_cap=1)
    relay.generate = lambda bot, chat_id, instruction=None: "hi"
    K.closed_line = "closed lah"
    relay.reply(K, -1)
    relay.reply(K, -1)  # group -1 is at its cap: closed line
    relay.reply(K, -1)  # then silent
    relay.reply(K, -2)  # other group still works
    texts = [(p["chat_id"], p["text"]) for _, _, p in calls]
    assert texts == [(-1, "hi"), (-1, "closed lah"), (-2, "hi")]


# --- news ---

SAMPLE_RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>Sample</title>
<item><title>Old bus news</title><description>Buses &lt;b&gt;late&lt;/b&gt;</description><pubDate>Sat, 28 Nov 2026 08:00:00 +0800</pubDate></item>
<item><title>MRT line &amp; fares</title><description>&lt;p&gt;Fares &lt;a href="x"&gt;go up&lt;/a&gt; soon.&lt;/p&gt;</description><pubDate>Sat, 28 Nov 2026 22:00:00 +0800</pubDate></item>
<item><title>Hawker centre reopens</title><description>Hawker centre reopens</description><pubDate>Sat, 28 Nov 2026 20:00:00 +0800</pubDate></item>
<item><description>No title here</description></item>
</channel></rss>"""

NEWS_FEEDS = [{"name": "Sample", "url": "http://feed.invalid/rss"}]


def test_parse_news():
    assert parse_news("/news", USERNAMES) == ""
    assert parse_news("/news MRT", USERNAMES) == "MRT"
    assert parse_news("/news@Kaypoh_Bot  hawker\n centre", USERNAMES) == "hawker centre"
    assert parse_news("/news@other_bot", USERNAMES) is None
    assert parse_news("/newsletter", USERNAMES) is None
    assert parse_news("any /news?", USERNAMES) is None


def test_parse_feed_strips_html_and_skips_items_without_title():
    items = parse_feed(SAMPLE_RSS, "Sample")
    assert [i["title"] for i in items] == ["Old bus news", "MRT line & fares", "Hawker centre reopens"]
    assert items[0]["description"] == "Buses late"
    assert items[1]["description"] == "Fares go up soon."
    assert items[2]["description"] == ""  # same as the title
    assert items[0]["date"].year == 2026


def test_parse_feed_caps_length_and_rejects_bad_xml():
    long_rss = "<rss><channel><item><title>" + "a" * 500 + "</title></item></channel></rss>"
    assert len(parse_feed(long_rss, "S")[0]["title"]) == 150
    with pytest.raises(Exception):
        parse_feed("<html>not rss", "S")


def test_pick_headlines_topic_filter():
    items = parse_feed(SAMPLE_RSS, "Sample")
    assert len(pick_headlines(items, "", count=2)) == 2
    assert [i["title"] for i in pick_headlines(items, "mrt")] == ["MRT line & fares"]
    assert pick_headlines(items, "football") == []


def news_relay(monkeypatch, body=SAMPLE_RSS, **extra):
    relay, calls = debate_relay(monkeypatch, **{"news_feeds": NEWS_FEEDS, **extra})
    fetched = []

    def fake_get(url):
        fetched.append(url)
        if isinstance(body, Exception):
            raise body
        return SimpleNamespace(text=body, raise_for_status=lambda: None)

    relay.http = SimpleNamespace(get=fake_get)
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "wah so shiok"
    return relay, calls, prompts, fetched


def test_news_gives_kaypoh_newest_headlines_and_costs_one_call(monkeypatch):
    relay, calls, prompts, fetched = news_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/news"), K)
    assert fetched == ["http://feed.invalid/rss"]
    assert [(n, m, p["text"]) for n, m, p in calls] == [("Kaypoh", "sendMessage", "wah so shiok")]
    assert relay.budget.calls[-1] == 1
    prompt = prompts[0]
    assert "Headlines (from Sample, fetched " in prompt and "Do not invent facts" in prompt
    assert prompt.index("MRT line & fares") < prompt.index("Hawker centre reopens") < prompt.index("Old bus news")
    assert "Fares go up soon." in prompt and "<p>" not in prompt


def test_news_is_cached_for_30_minutes(monkeypatch):
    relay, calls, prompts, fetched = news_relay(monkeypatch)
    clock = [datetime(2026, 11, 29, 10, 0)]
    relay.clock = lambda tz=None: clock[0]
    relay.handle_update(debate_update(1, "/news"), K)
    clock[0] += timedelta(minutes=29)
    relay.handle_update(debate_update(2, "/news@kaypoh_bot"), K)
    assert len(fetched) == 1 and len(prompts) == 2
    clock[0] += timedelta(minutes=2)
    relay.handle_update(debate_update(3, "/news"), K)
    assert len(fetched) == 2


def test_news_topic_without_match_makes_kaypoh_say_so(monkeypatch):
    relay, calls, prompts, _ = news_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/news football"), K)
    assert "found no headline with it" in prompts[0] and "Hawker" not in prompts[0]
    assert relay.budget.calls[-1] == 1


def test_news_feed_down_gets_one_fixed_line_and_a_warning(monkeypatch, caplog):
    relay, calls, prompts, fetched = news_relay(monkeypatch, body=OSError("down"))
    relay.handle_update(debate_update(1, "/news"), K)
    assert [(n, p["text"]) for n, _, p in calls] == [("Kaypoh", NEWS_DOWN_LINE)]
    assert prompts == [] and relay.budget.calls.get(-1, 0) == 0
    assert "News feed Sample error" in caplog.text
    relay.handle_update(debate_update(2, "/news"), K)  # failure is not cached
    assert len(fetched) == 2


def test_news_bad_xml_is_handled_like_a_down_feed(monkeypatch):
    relay, calls, prompts, _ = news_relay(monkeypatch, body="<html>oops")
    relay.handle_update(debate_update(1, "/news"), K)
    assert [p["text"] for _, _, p in calls] == [NEWS_DOWN_LINE]


def test_news_without_feeds_in_config_is_a_normal_message(monkeypatch):
    relay, calls, prompts, fetched = news_relay(monkeypatch, news_feeds=[])
    relay.handle_update(debate_update(1, "/news"), K)
    assert fetched == []


# --- ask ---

OWNER = 7


def ask_relay(monkeypatch, output="Paris is the capital (Source: Wikipedia)", **extra):
    relay, calls = debate_relay(monkeypatch, **{"ask_allowed_user_ids": [OWNER], **extra})
    prompts = []
    relay.complete = lambda model, system, prompt: prompts.append(prompt) or "retold"
    runs = []

    def fake_run(command, timeout, shared_dir=False):
        runs.append((command, timeout, shared_dir))
        if isinstance(output, Exception):
            raise output
        return output

    relay.run_claude = fake_run
    threads = []
    monkeypatch.setattr("threading.Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: threads.append((target, args))))
    return relay, calls, prompts, runs, threads


def texts(calls):
    return [(n, p["text"]) for n, m, p in calls if m == "sendMessage"]


def test_parse_ask():
    assert parse_ask("/ask who is PM", BOTS) == (None, "who is PM")
    assert parse_ask("/ask", BOTS) == (None, "")
    assert parse_ask("/ask auntie weather today", BOTS) == (A, "weather today")
    assert parse_ask("/ask Ah Lian weather", BOTS) == (L, "weather")
    assert parse_ask("/ask@jal_bot who", BOTS) is None
    assert parse_ask("/ask@auntie_bot who is PM", BOTS) == (A, "who is PM")
    assert parse_ask("/ask@auntie_bot kaypoh who", BOTS) == (K, "who")  # first word wins
    assert parse_ask("/ask auntieman is who", BOTS) == (None, "auntieman is who")
    assert parse_ask("/asking", BOTS) is None and parse_ask("hi /ask x", BOTS) is None


def test_ask_command_is_search_and_fetch_only_and_has_no_shell():
    cmd = ask_command("/bin/claude", "q?", datetime(2026, 11, 29).date(), "claude-sonnet-5-5")
    assert cmd[:3] == ["/bin/claude", "-p", "q?"]
    for flag in ("--tools", "--allowedTools"):
        assert sorted(cmd[cmd.index(flag) + 1].split(",")) == ["WebFetch", "WebSearch"]
    assert cmd[cmd.index("--setting-sources") + 1] == "" and "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk" and cmd[cmd.index("--model") + 1] == "claude-sonnet-5-5"
    assert "2026" in cmd[cmd.index("--append-system-prompt") + 1]
    joined = " ".join(cmd)
    assert "Bash" not in joined
    assert ask_command("/bin/claude", "q", datetime(2026, 11, 29).date(), "m", "kopitiam-ask")[:5] == ["sudo", "-n", "-u", "kopitiam-ask", "-H"]


def test_ask_env_has_no_secrets(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN_KAYPOH", "x")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    assert set(ask_env()) <= {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR"}


def test_ask_owner_gets_wait_line_then_character_retells_facts(monkeypatch):
    relay, calls, prompts, runs, threads = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask auntie capital of France"), K)
    assert texts(calls) == [("Auntie", ASK_WAIT_LINE)] and relay.asking
    (target, args), = threads
    target(*args)
    assert texts(calls)[-1] == ("Auntie", "retold") and not relay.asking
    command, timeout, shared = runs[0]
    assert command[2] == "capital of France" and timeout == 90 and shared is False
    assert "Facts you just looked up (from web search):\nParis is the capital" in prompts[0]
    assert relay.budget.calls[-1] == 1 and relay.ask_counts.get("all") == 1


def test_ask_default_character_is_kaypoh_and_bot_tag_picks(monkeypatch):
    relay, calls, *_ = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask who"), A)
    relay.asking = False
    relay.handle_update(debate_update(2, "/ask@ahlian_bot who"), A)
    assert [n for n, _ in texts(calls)] == ["Kaypoh", "Ah Lian"]


def test_ask_other_user_is_refused_without_cli_or_llm(monkeypatch):
    relay, calls, prompts, runs, threads = ask_relay(monkeypatch)
    u = debate_update(1, "/ask who")
    u["message"]["from"]["id"] = 99
    relay.handle_update(u, K)
    assert texts(calls) == [("Kaypoh", ASK_NOT_ALLOWED_LINE)] and not threads and not runs and not prompts
    assert relay.ask_counts.get("all") == 0


def test_bare_ask_gets_hint(monkeypatch):
    relay, calls, _, _, threads = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask"), K)
    relay.handle_update(debate_update(2, "/ask auntie"), K)
    assert [t for _, t in texts(calls)] == [ASK_HINT, ASK_HINT] and not threads


def test_ask_busy_and_daily_cap(monkeypatch):
    relay, calls, _, _, threads = ask_relay(monkeypatch, ask_per_day=2)
    relay.handle_update(debate_update(1, "/ask one"), K)
    relay.handle_update(debate_update(2, "/ask two"), K)  # first still running
    assert texts(calls)[-1][1] == ASK_BUSY_LINE and relay.ask_counts.get("all") == 1
    threads[0][0](*threads[0][1])
    relay.handle_update(debate_update(3, "/ask two"), K)
    threads[1][0](*threads[1][1])
    relay.handle_update(debate_update(4, "/ask three"), K)
    assert texts(calls)[-1][1] == ASK_CAP_LINE and len(threads) == 2
    relay.clock = lambda tz=None: datetime(2099, 1, 1, 9, 0)  # next local day
    relay.handle_update(debate_update(5, "/ask three"), K)
    assert len(threads) == 3


def test_ask_cli_failure_gives_fixed_line_and_a_warning(monkeypatch, caplog):
    relay, calls, prompts, _, threads = ask_relay(monkeypatch, output=RuntimeError("boom"))
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert texts(calls)[-1] == ("Kaypoh", ASK_FAILED_LINE) and not prompts and not relay.asking
    assert "Ask error: RuntimeError" in caplog.text and "who" not in caplog.text.replace("whole", "")
    relay.handle_update(debate_update(2, "/ask who"), K)  # next one works
    assert len(threads) == 2


def test_ask_empty_answer_gives_fixed_line(monkeypatch):
    relay, calls, prompts, _, threads = ask_relay(monkeypatch, output="")
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert texts(calls)[-1][1] == ASK_FAILED_LINE and not prompts


def test_ask_run_as_is_passed_on(monkeypatch):
    relay, _, _, runs, threads = ask_relay(monkeypatch, ask_run_as="kopitiam-ask")
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    command, _, shared = runs[0]
    assert command[:5] == ["sudo", "-n", "-u", "kopitiam-ask", "-H"] and shared is True


def test_ask_uses_claude_path_from_config_else_which(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "/found/claude")
    relay, _, _, runs, threads = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert runs[0][0][0] == "/found/claude"
    relay, _, _, runs, threads = ask_relay(monkeypatch, ask_claude_path="/Users/kopitiam-ask/.local/bin/claude", ask_run_as="kopitiam-ask")
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert runs[0][0][:6] == ["sudo", "-n", "-u", "kopitiam-ask", "-H", "/Users/kopitiam-ask/.local/bin/claude"]


def test_ask_wait_line_comes_from_own_character_list(monkeypatch):
    import tomllib
    from kopitiam.config import HERE
    lines = {c["name"]: c["ask_wait_lines"] for c in tomllib.loads((HERE / "config.toml").read_text(encoding="utf-8"))["characters"]}
    assert set(lines) == {"Kaypoh", "Auntie", "Ah Lian"} and all(len(v) == 5 for v in lines.values())
    for bot, name in ((K, "Kaypoh"), (A, "Auntie"), (L, "Ah Lian")):
        monkeypatch.setattr(bot, "ask_wait_lines", tuple(lines[name]), raising=False)
        relay, calls, prompts, runs, threads = ask_relay(monkeypatch)
        relay.handle_update(debate_update(1, f"/ask {name.lower().replace(' ', '')} capital of France"), K)
        assert texts(calls)[0][1] in lines[name]


# --- Telegram "/" menu ---


def test_menu_commands_per_bot():
    from kopitiam.commands import menu_commands
    on = {"ask", "news", "debate"}
    names_of = lambda cmds: [c["command"] for c in cmds]
    assert names_of(menu_commands(True, on, owner=False)) == ["news", "debate"]
    assert names_of(menu_commands(True, on, owner=True)) == ["news", "debate", "ask"]
    assert names_of(menu_commands(False, on, owner=False)) == []
    assert names_of(menu_commands(False, on, owner=True)) == ["ask"]
    assert names_of(menu_commands(True, {"ask"}, owner=True)) == ["ask"]  # news and debate switched off
    assert all(set(c) == {"command", "description"} and c["description"] for c in menu_commands(True, on, True))


def test_every_parsed_command_is_in_the_menu():
    import re, kopitiam.commands as cmd
    from pathlib import Path
    parsed = set(re.findall(r're\.match\(r"/(\w+)\(', Path(cmd.__file__).read_text()))
    assert parsed == {c["command"] for c in cmd.MENU_COMMANDS}


def test_register_commands_scopes_owner_list_and_survives_failure(monkeypatch):
    from kopitiam.telegram import TelegramError
    relay, _ = debate_relay(monkeypatch, ask_allowed_user_ids=[42], allowed_chat_ids=[-1, -2],
                            news_feeds=[{"name": "N", "url": "u"}])
    calls = []

    def fake_call(bot, method, **p):
        calls.append((bot.name, p["scope"], [c["command"] for c in p["commands"]]))
        if bot is A:
            raise TelegramError("setMyCommands: Bad Request")

    relay.api = {b.id: SimpleNamespace(call=lambda method, _b=b, **p: fake_call(_b, method, **p)) for b in BOTS}
    relay.register_commands()  # Auntie's failures must not raise
    assert ("Kaypoh", {"type": "default"}, ["news", "debate"]) in calls
    assert ("Kaypoh", {"type": "chat_member", "chat_id": -2, "user_id": 42}, ["news", "debate", "ask"]) in calls
    assert ("Ah Lian", {"type": "default"}, []) in calls
    assert ("Ah Lian", {"type": "chat_member", "chat_id": -1, "user_id": 42}, ["ask"]) in calls
    assert len(calls) == 9  # 3 bots x (default + 2 chats x 1 owner)


def test_ask_llm_returns_empty_text_gives_fixed_line(monkeypatch):
    relay, calls, _, _, threads = ask_relay(monkeypatch)
    relay.generate = lambda bot, chat_id, instruction: ""
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert texts(calls)[-1][1] == ASK_FAILED_LINE and not relay.asking


def test_ask_failed_line_skipped_when_budget_closed(monkeypatch):
    monkeypatch.setattr(K, "closed_line", "we closed lah", raising=False)
    relay, calls, _, _, threads = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask who"), K)
    relay.budget.calls[-1] = relay.budget.daily_cap  # cap reached while the search ran
    threads[0][0](*threads[0][1])
    assert [t for _, t in texts(calls)][1:] == ["we closed lah"]  # closed line only, no failed line
