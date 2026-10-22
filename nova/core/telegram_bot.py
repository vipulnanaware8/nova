"""Telegram bot: chat with Nova from anywhere (Hermes-style messaging gateway).

The owner makes a bot with @BotFather and pastes its token in Accounts. Nova long-polls the Telegram Bot API
(no public server or port needed) and answers ONLY the chat that sent the 6-digit pairing code shown in
Nova; everyone else gets "this Nova is private". Text, voice notes, photos and files work; risky actions
ask with Allow/Deny buttons in the chat. Scheduled jobs can deliver their results here.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from pathlib import Path
from typing import Callable

import requests

from nova import secrets
from nova.config import APP_DIR

log = logging.getLogger("nova.telegram_bot")

TOKEN_NAME = "telegram_bot_token"
API = "https://api.telegram.org"
MAX_MSG = 4000
FILES_DIR = APP_DIR / "telegram"
MAX_FILE = 20 * 1024 * 1024  # Bot API download limit


class TelegramError(Exception):
    pass


def get_token() -> str:
    return secrets.get(TOKEN_NAME) or ""


class TelegramBot:
    def __init__(self, settings, on_message: Callable[[int, str, list[str], bool], None],
                 on_status: Callable[[str], None] = lambda s: None, session=None):
        """on_message(chat_id, text, attachment_paths, is_voice) runs a command from the paired owner."""
        self.settings = settings
        self.on_message = on_message
        self.on_status = on_status
        self.http = session or requests.Session()
        self.token = ""
        self.username = ""
        self.pair_code = f"{random.SystemRandom().randrange(10**5, 10**6)}"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._offset = 0
        self._asks: dict[str, dict] = {}
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- API
    def call(self, method: str, http_timeout: float = 30, **params) -> dict | list | bool:
        if not self.token:
            raise TelegramError("no bot token")
        try:
            r = self.http.post(f"{API}/bot{self.token}/{method}", json=params, timeout=http_timeout)
        except requests.RequestException as e:
            raise TelegramError(f"network: {e}") from e
        try:
            data = r.json()
        except ValueError:
            raise TelegramError(f"HTTP {r.status_code}") from None
        if not data.get("ok"):
            raise TelegramError(data.get("description") or f"HTTP {r.status_code}")
        return data["result"]

    def check_token(self, token: str) -> str:
        """Validate a token; returns the bot's @username."""
        old, self.token = self.token, token.strip()
        try:
            me = self.call("getMe")
        except TelegramError:
            self.token = old
            raise
        return me.get("username", "")

    # ------------------------------------------------------------ lifecycle
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @property
    def paired(self) -> bool:
        return bool(self.settings.telegram_bot_chat_id)

    def start(self, token: str | None = None) -> bool:
        token = (token or get_token()).strip()
        if not token or self.running:
            return self.running
        self.token = token
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="telegram-bot", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()

    def status_text(self) -> str:
        if not self.token:
            return "Not connected"
        bot = f"@{self.username}" if self.username else "your bot"
        if self.paired:
            return f"Connected: {bot} answers {self.settings.telegram_bot_owner or 'you'} only"
        return f"{bot} is ready - send it the code {self.pair_code} in Telegram to link your chat"

    def _loop(self) -> None:
        backoff = 3
        try:
            self.username = self.call("getMe").get("username", "")
        except TelegramError as e:
            log.warning("telegram bot: %s", e)
        self.on_status(self.status_text())
        while not self._stop.is_set():
            try:
                updates = self.call("getUpdates", http_timeout=45, offset=self._offset, timeout=30,
                                    allowed_updates=["message", "callback_query"])
                backoff = 3
            except TelegramError as e:
                if "Unauthorized" in str(e) or "Not Found" in str(e):
                    self.on_status("Bot token was rejected by Telegram - paste a new one")
                    return
                log.info("telegram poll failed: %s", e)
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 60)
                continue
            for u in updates or []:
                self._offset = max(self._offset, u["update_id"] + 1)
                try:
                    self.handle_update(u)
                except Exception:
                    log.exception("telegram update failed")

    # -------------------------------------------------------------- updates
    def handle_update(self, u: dict) -> None:
        if "callback_query" in u:
            self._on_button(u["callback_query"])
            return
        m = u.get("message")
        if not m or m.get("chat", {}).get("type") != "private":
            return
        chat = m["chat"]["id"]
        text = (m.get("text") or m.get("caption") or "").strip()
        if chat != self.settings.telegram_bot_chat_id:
            self._stranger(chat, m, text)
            return
        if text in ("/start", "/help"):
            self.send(chat, f"Hi! I'm {self.settings.assistant_name}, running on your PC. Message me anything - "
                            "text, a voice note, a photo or a file. /stop stops the current task.")
            return
        if text == "/stop":
            self.on_message(chat, "/stop", [], False)
            return
        files, voice = [], False
        try:
            if m.get("voice") or m.get("audio"):
                files.append(self.download((m.get("voice") or m.get("audio"))["file_id"], ".ogg"))
                voice = True
            elif m.get("photo"):
                files.append(self.download(m["photo"][-1]["file_id"], ".jpg"))
            elif m.get("document"):
                d = m["document"]
                files.append(self.download(d["file_id"], Path(d.get("file_name") or "file").suffix, d.get("file_name")))
        except TelegramError as e:
            self.send(chat, f"I couldn't download that file ({e}).")
            return
        if not text and not files:
            return
        try:
            self.call("sendChatAction", chat_id=chat, action="typing")
        except TelegramError:
            pass
        self.on_message(chat, text, files, voice)

    def _stranger(self, chat: int, m: dict, text: str) -> None:
        code = text.removeprefix("/start").strip()
        if not self.paired and code == self.pair_code:
            who = m.get("from", {})
            name = " ".join(x for x in (who.get("first_name"), who.get("last_name")) if x) or who.get("username", "")
            self.settings.telegram_bot_chat_id = chat
            self.settings.telegram_bot_owner = name
            self.settings.save()
            self.send(chat, f"Linked! I'm {self.settings.assistant_name} on your PC. Ask me anything here.")
            self.on_status(self.status_text())
            log.info("telegram bot paired with chat %s", chat)
        elif self.paired:
            self.send(chat, "This Nova is private.")
        else:
            self.send(chat, "To link this chat, send the 6-digit code shown in Nova › Accounts › Telegram bot.")

    def download(self, file_id: str, suffix: str = "", name: str | None = None) -> str:
        info = self.call("getFile", file_id=file_id)
        if info.get("file_size", 0) > MAX_FILE:
            raise TelegramError("file is bigger than 20 MB")
        try:
            r = self.http.get(f"{API}/file/bot{self.token}/{info['file_path']}", timeout=120)
            r.raise_for_status()
        except requests.RequestException as e:
            raise TelegramError(f"download failed: {e}") from e
        FILES_DIR.mkdir(parents=True, exist_ok=True)
        safe = "".join(c for c in (name or "") if c.isalnum() or c in "._- ")[:80]
        path = FILES_DIR / (safe or f"{int(time.time() * 1000)}{suffix or Path(info['file_path']).suffix}")
        path.write_bytes(r.content)
        return str(path)

    # ------------------------------------------------------------ messages
    def send(self, chat: int, text: str) -> None:
        text = text.strip() or "…"
        for i in range(0, len(text), MAX_MSG):
            try:
                self.call("sendMessage", chat_id=chat, text=text[i:i + MAX_MSG], disable_web_page_preview=True)
            except TelegramError as e:
                log.warning("telegram send failed: %s", e)
                return

    def send_owner(self, text: str) -> bool:
        if not (self.token and self.paired):
            return False
        self.send(self.settings.telegram_bot_chat_id, text)
        return True

    def send_file(self, chat: int, path: str) -> None:
        try:
            with open(path, "rb") as f:
                kind = "photo" if Path(path).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else "document"
                self.http.post(f"{API}/bot{self.token}/send{kind.title()}", data={"chat_id": chat},
                               files={kind: f}, timeout=120)
        except (OSError, requests.RequestException) as e:
            log.warning("telegram file send failed: %s", e)

    def ask(self, chat: int, question: str, timeout: float = 120) -> bool:
        """Allow / Deny buttons in the chat; waits for the tap. No answer = deny."""
        key = f"{random.SystemRandom().randrange(10**9):x}"
        slot = {"event": threading.Event(), "answer": False}
        with self._lock:
            self._asks[key] = slot
        try:
            msg = self.call("sendMessage", chat_id=chat, text="🔐 " + question, reply_markup={"inline_keyboard": [[
                {"text": "✅ Allow", "callback_data": f"ok:{key}"}, {"text": "❌ Deny", "callback_data": f"no:{key}"}]]})
        except TelegramError as e:
            log.warning("telegram ask failed: %s", e)
            return False
        slot["event"].wait(timeout)
        with self._lock:
            self._asks.pop(key, None)
        try:
            self.call("editMessageText", chat_id=chat, message_id=msg["message_id"],
                      text=f"🔐 {question}\n→ {'Allowed' if slot['answer'] else 'Denied'}")
        except TelegramError:
            pass
        return bool(slot["answer"])

    def _on_button(self, q: dict) -> None:
        chat = q.get("message", {}).get("chat", {}).get("id")
        verdict, _, key = (q.get("data") or "").partition(":")
        with self._lock:
            slot = self._asks.get(key)
        if slot and chat == self.settings.telegram_bot_chat_id:
            slot["answer"] = verdict == "ok"
            slot["event"].set()
        try:
            self.call("answerCallbackQuery", callback_query_id=q["id"])
        except TelegramError:
            pass
