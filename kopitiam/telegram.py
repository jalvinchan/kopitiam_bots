"""Telegram Bot API client."""

import httpx


class TelegramError(Exception):
    pass


class Telegram:
    def __init__(self, token):
        # The token is in the URL, so never log URLs or httpx exception text.
        self.base = f"https://api.telegram.org/bot{token}/"
        self.http = httpx.Client(timeout=45)

    def call(self, method, **params):
        data = self.http.post(self.base + method, json=params).json()
        if not data.get("ok"):
            raise TelegramError(f"{method}: {data.get('description')}")
        return data["result"]
