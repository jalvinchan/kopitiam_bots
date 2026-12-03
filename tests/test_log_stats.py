"""Tests for tools/log_stats.py, on a made-up log. No network, no real log."""

from tools.log_stats import collect, main, report

CHAT = "Chat -1000000000001"


def log_line(clock, body, day="2026-12-01"):
    return f"{day} {clock},000 {body}"


FAKE_LOG = [
    log_line("09:00:00", f"{CHAT} | Kaypoh starts a chat"),
    log_line("09:00:02", f"{CHAT} | Kaypoh: 'morning all'"),
    log_line("09:20:00", f"{CHAT} | Zed: 'secret plan'"),  # answers the first opener
    log_line("09:21:00", "Reply decision: Auntie replies (name)"),
    log_line("13:00:00", f"{CHAT} | Auntie starts a chat"),
    log_line("13:45:00", f"{CHAT} | Quin: '/news'"),  # too late to answer it
    log_line("17:00:00", f"{CHAT} | Ah Lian starts a chat with a poll"),
    log_line("17:00:01", f"{CHAT} | Ah Lian poll: 'Who is more likely to be late?' ['Zed', 'Quin']"),
    log_line("17:05:00", f"{CHAT} | opener poll voted"),
    log_line("17:05:00", f"{CHAT} | opener answered"),
    log_line("21:00:00", f"{CHAT} | Kaypoh starts a chat with a poll"),
    log_line("22:00:00", f"{CHAT} | Kaypoh starts a chat"),
    log_line("22:10:00", f"{CHAT} | opener answered"),  # a photo: no message line
    log_line("22:20:00", f"{CHAT} | Zed: 'she reacts so fast, /news@kaypoh_bot'"),
    log_line("22:21:00", f"{CHAT} | Zed: '/news@kaypoh_bot durian'"),
    log_line("22:22:00", f"{CHAT} | Zed: '/newsletter'"),
    log_line("22:30:00", f"{CHAT} | debate starts: 'kopi vs teh'"),
    log_line("22:31:00", f"{CHAT} | debate finished"),
    log_line("22:40:00", f"{CHAT} | debate starts: 'cats vs dogs'"),
    log_line("23:00:00", "Chat -1000000000002 | Rae: 'hello'"),
    "a line that is not from the log",
]


def test_openers_polls_news_and_debates_are_counted():
    first, second = collect(FAKE_LOG).groups.values()
    assert (first.openers, first.openers_answered) == (5, 3)
    assert (first.events["poll opener"], first.events["poll opener voted"]) == (2, 1)
    assert first.news == 2
    assert (first.events["debate"], first.events["debate finished"]) == (2, 1)
    assert (first.human, len(first.humans), first.bot) == (5, 2, 1)
    assert first.events["reaction"] == 0  # a message that says "reacts" is a message
    assert (second.human, second.openers) == (1, 0)


def test_report_has_counts_and_no_names_ids_or_text():
    text = report(collect(FAKE_LOG))
    assert "- Openers: 5, answered within 30 min: 3" in text
    assert "- Poll openers: 2, voted: 1" in text
    assert "- /news uses: 2" in text
    assert "- Debates: 2 started, 1 finished" in text
    for private in ("Zed", "Quin", "Rae", "1000000000001", "secret", "durian", "late?", "kopi"):
        assert private not in text


def test_lines_from_several_files_are_read_in_time_order(tmp_path, capsys):
    newer, older = tmp_path / "kopitiam.log", tmp_path / "kopitiam.log.1"
    newer.write_text(log_line("09:10:00", f"{CHAT} | Zed: 'hi'") + "\n", encoding="utf-8")
    older.write_text(log_line("09:00:00", f"{CHAT} | Kaypoh starts a chat") + "\n", encoding="utf-8")
    main([str(newer), str(older)])
    assert "answered within 30 min: 1" in capsys.readouterr().out


def test_an_empty_log_gives_a_report():
    assert "No chat lines." in report(collect([]))


def test_a_line_separator_in_a_name_cannot_forge_a_log_line(tmp_path, capsys):
    name = "Zed\u2028" + log_line("09:00:00", "Reply decision:(WORD)")
    path = tmp_path / "kopitiam.log"
    path.write_text(log_line("09:00:00", f"{CHAT} | {name}: 'hi'") + "\n", encoding="utf-8")
    main([str(path)])
    assert "WORD" not in capsys.readouterr().out
