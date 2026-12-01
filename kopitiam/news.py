"""/news: RSS headlines that Kaypoh gossips about."""

import html
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

log = logging.getLogger("kopitiam")


# -- news ------------------------------------------------------------------

NEWS_CACHE_MINUTES = 30
NEWS_COUNT = 5
NEWS_DOWN_LINE = "Aiyo, the news site cannot open leh. Nothing to kaypoh yet, try again later."
NEWS_NO_MATCH_LINE = 'Nothing about "{word}" in the news today leh. Try another word?'  # {word} = what the user typed


def parse_news(text, usernames):
    """Topic of a '/news [word]' message (also '/news@<one of our bots> [word]').

    Returns "" for a bare '/news', and None when the text is not a news command."""
    m = re.match(r"/news(?:@(\w+))?(?:\s+(\S.*))?$", text.strip(), re.IGNORECASE | re.DOTALL)
    if not m or (m.group(1) and m.group(1).lower() not in {u.lower() for u in usernames}):
        return None
    return " ".join((m.group(2) or "").split())[:50]


def clean_feed_text(text, limit):
    """Plain text from a feed field: no HTML tags, entities decoded, one line, capped."""
    text = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", text or "")).split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def parse_feed(xml_text, source):
    """Items of an RSS 2.0 feed as dicts: title, description, source, date (datetime or None).

    Raises ET.ParseError on text that is not XML."""
    items = []
    for item in ET.fromstring(xml_text).iter("item"):
        title = clean_feed_text(item.findtext("title"), 150)
        if not title:
            continue
        description = clean_feed_text(item.findtext("description"), 150)
        try:
            date = parsedate_to_datetime(item.findtext("pubDate"))
        except (TypeError, ValueError):
            date = None
        items.append({"title": title, "description": "" if description == title else description, "source": source, "date": date})
    return items


def newest_first(items):
    """Newest items first; items with no date go last."""
    oldest = datetime.min.replace(tzinfo=ZoneInfo("UTC"))
    return sorted(items, key=lambda i: i["date"] or oldest, reverse=True)


def pick_headlines(items, topic, count=NEWS_COUNT):
    """The newest `count` items; with a topic, only items whose title has that word (case-insensitive)."""
    if topic:
        items = [i for i in items if topic.lower() in i["title"].lower()]
    return items[:count]


def headline_line(headline):
    """The first line of a /news reply, written by the relay: '📰 <headline> (<source>)'."""
    return f"📰 {headline['title']} ({headline['source']})"


def headline_instruction(headline):
    """The instruction for Kaypoh: one gossip line about the headline the relay just posted."""
    detail = f" Detail: {headline['description']}." if headline["description"] else ""
    return (
        f"The relay just posted this headline: {headline['title']} ({headline['source']}).{detail} "
        "Add ONE short gossip line about it, in character. Do not repeat the headline. "
        "Do not invent facts beyond the headline. You do not know when it was published: "
        "never say how new or old it is (no \"this morning\", \"just now\", \"fresh\")."
    )


class NewsMixin:
    """Relay methods for /news."""

    def fetch_news(self):
        """(fetched at, items newest first), cached for NEWS_CACHE_MINUTES. No items if every feed failed."""
        now = self.now()
        if self.news_cache and now - self.news_cache[0] < timedelta(minutes=NEWS_CACHE_MINUTES):
            return self.news_cache
        items = []
        for feed in self.news_feeds:
            try:
                resp = self.http.get(feed["url"])
                resp.raise_for_status()
                items += parse_feed(resp.text, feed["name"])
            except Exception as e:
                log.warning("News feed %s error: %s", feed["name"], type(e).__name__)
        if not items:
            return now, []  # nothing cached: the next /news tries again
        self.news_cache = (now, newest_first(items))
        return self.news_cache

    def send_news(self, chat_id, topic):
        """Called with the lock held. The relay posts the headline; Kaypoh adds one gossip line (one LLM call)."""
        kaypoh = self.kaypoh
        if self.budget.is_closed(chat_id):
            self.say_fixed(kaypoh, chat_id, kaypoh.closed_line)
            return
        fetched_at, items = self.fetch_news()
        if not items:
            self.say_fixed(kaypoh, chat_id, NEWS_DOWN_LINE)
            return
        found = pick_headlines(items, topic, count=1)
        if not found:
            self.say_fixed(kaypoh, chat_id, NEWS_NO_MATCH_LINE.format(word=topic))
            return
        self.say_fixed(kaypoh, chat_id, headline_line(found[0]))
        self.reply(kaypoh, chat_id, headline_instruction(found[0]))
