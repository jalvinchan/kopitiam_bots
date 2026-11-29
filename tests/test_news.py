"""Tests for kopitiam: news. No network."""

import pytest
from types import SimpleNamespace
from datetime import datetime, timedelta
from kopitiam.news import NEWS_DOWN_LINE, parse_news, parse_feed, pick_headlines
from helpers import K, A, L, BOTS, USERNAMES, debate_relay, debate_update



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


