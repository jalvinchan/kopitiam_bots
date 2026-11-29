"""Tests for kopitiam: ask. No network."""

import pytest
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.ask import ASK_HINT, ASK_NOT_ALLOWED_LINE, ASK_CAP_LINE, ASK_BUSY_LINE, ASK_FAILED_LINE, parse_ask, ask_command, ask_env
from helpers import K, A, L, BOTS, USERNAMES, debate_relay, debate_update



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
    monkeypatch.setattr("shutil.which", lambda name: "/fake/bin/claude")  # tests must not depend on claude being installed
    threads = []
    monkeypatch.setattr("threading.Thread", lambda target, args, daemon: SimpleNamespace(start=lambda: threads.append((target, args))))
    return relay, calls, prompts, runs, threads


def texts(calls):
    return [(n, p["text"]) for n, m, p in calls if m == "sendMessage"]


def test_parse_ask():
    assert parse_ask("/ask who is PM", BOTS) == "who is PM"
    assert parse_ask("/ask", BOTS) == ""
    assert parse_ask("/ask@jal_bot who", BOTS) is None
    assert parse_ask("/ask@auntie_bot who is PM", BOTS) == "who is PM"  # any of our bots' handles works
    assert parse_ask("/ask auntie weather today", BOTS) == "auntie weather today"  # a name is part of the question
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
    relay.handle_update(debate_update(1, "/ask capital of France"), K)
    assert texts(calls) == [("Kaypoh", "kaypoh wait")] and relay.asking
    (target, args), = threads
    target(*args)
    assert texts(calls)[-1] == ("Kaypoh", "retold") and not relay.asking
    command, timeout, shared = runs[0]
    assert command[2] == "capital of France" and timeout == 90 and shared is False
    assert "Facts you just looked up (from web search):\nParis is the capital" in prompts[0]
    assert relay.budget.calls[-1] == 1 and relay.ask_counts.get("all") == 1


def test_only_kaypoh_answers_ask_whatever_name_or_handle_is_typed(monkeypatch):
    relay, calls, prompts, runs, threads = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask who"), A)
    relay.asking = False
    relay.handle_update(debate_update(2, "/ask@ahlian_bot auntie who"), A)
    assert [n for n, _ in texts(calls)] == ["Kaypoh", "Kaypoh"]
    assert runs == [] and len(threads) == 2
    target, args = threads[1]
    target(*args)
    assert texts(calls)[-1] == ("Kaypoh", "retold") and runs[0][0][2] == "auntie who"


def test_ask_other_user_is_refused_without_cli_or_llm(monkeypatch):
    relay, calls, prompts, runs, threads = ask_relay(monkeypatch)
    u = debate_update(1, "/ask who")
    u["message"]["from"]["id"] = 99
    relay.handle_update(u, K)
    assert texts(calls) == [("Kaypoh", "Wah, /ask only boss can use leh. Ask boss to ask for you lah.")]  # lookup failed: fallback
    assert not threads and not runs and not prompts
    assert relay.ask_counts.get("all") == 0


def test_bare_ask_gets_hint(monkeypatch):
    relay, calls, _, _, threads = ask_relay(monkeypatch)
    relay.handle_update(debate_update(1, "/ask"), K)
    relay.handle_update(debate_update(2, "/ask@kaypoh_bot"), K)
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
    relay, _, _, runs, threads = ask_relay(monkeypatch)
    monkeypatch.setattr("shutil.which", lambda name: "/found/claude")
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert runs[0][0][0] == "/found/claude"
    relay, _, _, runs, threads = ask_relay(monkeypatch, ask_claude_path="/Users/kopitiam-ask/.local/bin/claude", ask_run_as="kopitiam-ask")
    relay.handle_update(debate_update(1, "/ask who"), K)
    threads[0][0](*threads[0][1])
    assert runs[0][0][:6] == ["sudo", "-n", "-u", "kopitiam-ask", "-H", "/Users/kopitiam-ask/.local/bin/claude"]


def test_ask_wait_lines_and_fixed_lines_are_kaypohs_only():
    import tomllib
    from kopitiam.config import HERE
    config = tomllib.loads((HERE / "config.toml").read_text(encoding="utf-8"))
    chars = {c["id"]: c for c in config["characters"]}
    assert len(chars["kaypoh"]["ask_wait_lines"]) == 5
    assert "ask_wait_lines" not in chars["auntie"] and "ask_wait_lines" not in chars["ahlian"]
    assert all("busy_line" not in chars[k] and "refuse_line" not in chars[k] for k in ("kaypoh", "ahlian"))
    assert chars["auntie"]["busy_line"] and chars["auntie"]["refuse_line"]
    assert "boss_name" not in config["settings"]


def test_fixed_lines_use_spec_text():
    from kopitiam.news import NEWS_DOWN_LINE, NEWS_NO_MATCH_LINE
    assert ASK_HINT == "Ask what? Type like this: /ask who won the football last night"
    assert ASK_BUSY_LINE == "Wait ah, still digging the last one. One by one."
    assert ASK_CAP_LINE == "Today already ask 5 times, my sources all tired. Tomorrow ah."
    assert ASK_FAILED_LINE == "Aiyo, I dig until nothing leh. Try again later ah."
    assert NEWS_DOWN_LINE == "Aiyo, the news site cannot open leh. Nothing to kaypoh yet, try again later."
    assert NEWS_NO_MATCH_LINE.format(word="x") == 'Nothing about "x" in the news today leh. Try another word?'


def refused(relay, i=1):
    u = debate_update(i, "/ask who")
    u["message"]["from"]["id"] = 99
    relay.handle_update(u, K)


def test_not_allowed_line_names_the_boss_from_get_chat_member_and_caches_it(monkeypatch):
    relay, *_ = ask_relay(monkeypatch, ask_allowed_user_ids=[5])
    log = []

    def call(method, **p):
        log.append((method, p.get("text")))
        return {"user": {"id": 5, "first_name": "Alex", "username": "alex_handle"}}

    relay.api["kaypoh"] = SimpleNamespace(call=call)
    refused(relay, 1)
    refused(relay, 2)
    line = "Wah, /ask only Alex can use leh. Ask Alex to ask for you lah."
    assert log == [("getChatMember", None), ("sendMessage", line), ("sendMessage", line)]  # one lookup only


def test_boss_first_name_is_learned_from_the_boss_own_message(monkeypatch):
    relay, calls, *_ = ask_relay(monkeypatch, ask_allowed_user_ids=[5])
    relay.api["kaypoh"] = SimpleNamespace(call=lambda *a, **k: pytest.fail("no lookup needed"))
    boss = debate_update(1, "hello")
    boss["message"]["from"] = {"id": 5, "is_bot": False, "first_name": "Alex", "username": "alex_handle"}
    relay.handle_update(boss, K)
    assert relay.boss_name(-1) == "Alex"


def test_boss_name_falls_back_to_boss_when_unknown(monkeypatch):
    relay, *_ = ask_relay(monkeypatch, ask_allowed_user_ids=[5])
    relay.api["kaypoh"] = SimpleNamespace(call=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no")))
    assert relay.boss_name(-1) == "boss"
    relay.api["kaypoh"] = SimpleNamespace(call=lambda *a, **k: {"user": {"id": 5}})  # no first name
    assert relay.boss_name(-1) == "boss"


def test_bare_ask_from_a_non_boss_gets_the_not_allowed_line(monkeypatch):
    relay, calls, *_ = ask_relay(monkeypatch)
    u = debate_update(1, "/ask")
    u["message"]["from"]["id"] = 99
    relay.handle_update(u, K)
    assert texts(calls) == [("Kaypoh", ASK_NOT_ALLOWED_LINE.format(boss="boss"))]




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



def test_ask_instruction_tells_the_character_to_say_so_briefly_when_facts_have_no_answer():
    from kopitiam.ask import ask_instruction

    text = ask_instruction("some facts")
    assert "do not answer the question, say so in one short line, in character" in text
    assert "no errors, status codes, pages or sites" in text
