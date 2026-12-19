"""A userbot - a normal Telegram account, logged in with a Telethon string session (USERBOT_SESSION) - for what a bot may not do in the
Database Channel:

* look for the files of a name (a bot is not allowed to search a channel), all of them when the channel has several: Telegram does the searching
  on its servers, nothing is indexed, so the whole channel is covered however many messages it has - an old file as much as one of yesterday; a
  ``.mkv`` and a ``.mp4`` of one name count as the same file, and a name is its letters and digits (capitals, blanks and punctuation do not
  count: the apps of Telegram do not show every character of a file name, so the name a person reads on a file is not always the name it has);
* swap the file of a message for another one (the flow does it for every message that has the file).  A bot cannot edit a message that belongs
  to another bot (the file store bot puts its "Share URL" button on every file of the channel), a member with the "Edit messages of others"
  right can;
* give a message another caption (the file stays) - the flow takes the English-dub note off a file that had it (``restore_caption``).

The new file reaches the userbot by way of the userbot's own chat with this bot: the bot sends the renamed episode there (Telegram points
to the file it already has, nothing is uploaded again) with a one-time token as its caption, the userbot finds that message, edits the
message of the channel with that file by reference and the bot deletes the helper message again.  The access data of a file belongs to one
account, so the bot's own reference would be of no use to the userbot: this is how the userbot gets its own.

Needs: the account is in the Database Channel with the right to edit messages of others (the creator has it), and it has started this
bot once (/start), or the bot may not write to it.  Nothing here makes a session: use a session string of the channel post bot's
generator, a separate one for this bot - Telegram revokes a session that two programs use at the same time.
Telethon is only needed when USERBOT_SESSION is set (it is imported here, and ``dbflow`` imports this module only then).
"""
from __future__ import annotations

import asyncio
import logging
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Tuple

from telethon import TelegramClient, errors, functions, types, utils
from telethon.extensions import html as tl_html
from telethon.sessions import StringSession

from .errors import MessageGone, UserbotError
from .parser import split_ext

log = logging.getLogger(__name__)

SEARCH_LIMIT = 100  # hits of the search that are read (newest first)
VIDEO_EXTENSIONS = (".mkv", ".mp4")  # the bot sends every .mp4 as .mkv, but an older upload in the channel may still be .mp4: one file, either way
DM_POLLS = 10  # how often, and how long apart, the userbot looks in its chat with the bot for the file it was sent
DM_WAIT = 0.5
CONNECT_WAIT = 30.0  # seconds Telegram has to answer when the userbot logs in

# What Telegram answers when the userbot may not edit a message, and what the owner can do about it
_EDIT_HINTS = {
    "ChatAdminRequiredError": "The userbot needs the “Edit messages of others” admin right in the Database Channel.",
    "MessageAuthorRequiredError": "The userbot needs the “Edit messages of others” admin right in the Database Channel.",
    "MessageIdInvalidError": "The message may be gone, or Telegram does not let anyone edit it.",
    "InlineBotRequiredError": "That message was sent through another bot's inline mode, so only that bot can edit it.",
    "MessageEditTimeExpiredError": "Telegram no longer allows editing that message.",
}


def media_key(media: Any) -> Optional[tuple]:
    """``("photo" | "doc", id)`` of the photo / file in a message's media; the id is the same on every account."""
    if isinstance(media, types.MessageMediaPhoto) and getattr(media, "photo", None):
        return "photo", media.photo.id
    if isinstance(media, types.MessageMediaDocument) and getattr(media, "document", None):
        return "doc", media.document.id
    return None


def file_name_of(message: Any) -> str:
    """The name of the file of a message (empty when it has none)."""
    return getattr(getattr(message, "file", None), "name", None) or ""


def name_key(name: str) -> str:
    """A file name as what it is made of: its letters and digits, in lower case (accents composed one way, full-width letters as normal ones).
    Blanks and punctuation are left out, as are the characters the apps of Telegram hide when they show a file name (a colon, a question mark,
    a quote, a slash ... - the app of a phone shows *Dragon Ball Super: Beerus - E02.mkv* as *Dragon Ball Super Beerus - E02.mkv*)."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", name or "").casefold() if ch.isalnum())


def same_name(a: str, b: str) -> bool:
    """Two file names are one name: they are made of the same letters and digits (``name_key``), whatever the capitals, blanks and punctuation."""
    key = name_key(a)
    return bool(key) and key == name_key(b)


def same_file(found: str, name: str) -> bool:
    """``found`` is the file called ``name`` (``same_name``) - or the same name with the other video extension: ``X.mkv`` and ``X.mp4`` are one file."""
    if same_name(found, name):
        return True
    found_stem, found_ext = split_ext(found or "")
    stem, ext = split_ext(name or "")
    return found_ext.lower() in VIDEO_EXTENSIONS and ext.lower() in VIDEO_EXTENSIONS and same_name(found_stem, stem)


def search_queries(name: str) -> List[str]:
    """What the channel is searched for, in this order: the name as it is, the same name with the other video extension (``X.mkv`` and
    ``X.mp4``; only for those two) and the name without an extension.  Any hit of any of them can be the file: ``same_file`` decides."""
    stem, ext = split_ext(name or "")
    names = [name or ""]
    if ext.lower() in VIDEO_EXTENSIONS:
        names += [stem + other for other in VIDEO_EXTENSIONS if other != ext.lower()]
    queries: List[str] = []
    for text in [*names, stem]:
        query = " ".join(text.split())
        if query and query not in queries:
            queries.append(query)
    return queries


def _default_factory(cfg: Any) -> TelegramClient:
    return TelegramClient(StringSession(cfg.userbot_session), cfg.api_id, cfg.api_hash, receive_updates=False)


def explain(exc: BaseException) -> str:
    """What went wrong, for the owner."""
    if isinstance(exc, UserbotError):
        return str(exc)
    if isinstance(exc, asyncio.TimeoutError):
        return f"Telegram did not answer within {int(CONNECT_WAIT)} seconds."
    if isinstance(exc, errors.AuthKeyDuplicatedError):
        return (
            "Telegram revoked the session because it was used from two places at once. Make a new session string for this bot: "
            "one session for each program."
        )
    return f"{type(exc).__name__}: {str(exc)[:200]}"


class Userbot:
    def __init__(self, cfg: Any, client_factory: Optional[Callable[[Any], Any]] = None):
        self.cfg = cfg
        self._factory = client_factory or _default_factory
        self.client: Any = None
        self.me: Any = None
        self.last_error: Optional[str] = None
        self.dm_polls = DM_POLLS
        self.dm_wait = DM_WAIT
        self._lock = asyncio.Lock()  # one job at a time
        self._peers: Dict[int, Any] = {}  # channel -> the channel as the userbot account addresses it

    @property
    def enabled(self) -> bool:
        return bool(getattr(self.cfg, "userbot_session", ""))

    @property
    def ready(self) -> bool:
        return self.client is not None

    async def connect(self) -> bool:
        """Log the userbot in.  True when it is usable; otherwise the reason is in ``last_error``."""
        if not self.enabled:
            self.last_error = "USERBOT_SESSION is not set."
            return False
        if self.client is not None:
            return True
        client = None
        try:
            client = self._factory(self.cfg)
            await asyncio.wait_for(client.connect(), CONNECT_WAIT)
            if not await client.is_user_authorized():
                raise UserbotError(
                    "The userbot session is not logged in any more (it was revoked, or it is not a complete session string). Make a new one."
                )
            me = await client.get_me()
            if getattr(me, "bot", False):
                raise UserbotError("USERBOT_SESSION belongs to a bot. The userbot has to be a normal user account.")
        except Exception as exc:  # noqa: BLE001 - whatever it is, the userbot is not available and the reason is shown
            self.last_error = explain(exc)
            log.warning("the userbot is not available: %s", self.last_error)
            if client is not None:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    pass
            return False
        self.client, self.me, self.last_error = client, me, None
        log.info("userbot logged in as %s (id %s)", getattr(me, "username", None) or getattr(me, "first_name", ""), me.id)
        return True

    async def close(self) -> None:
        client, self.client = self.client, None
        self._peers.clear()
        if client is not None:
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001
                pass

    async def _ready(self) -> None:
        if not await self.connect():
            raise UserbotError(self.last_error or "The userbot is not available.")

    async def account_id(self) -> int:
        """The id of the userbot account: where the bot sends the file for it."""
        await self._ready()
        return int(self.me.id)

    async def _peer(self, channel: int) -> Any:
        """The channel as the userbot account addresses it (found among its chats the first time)."""
        if channel in self._peers:
            return self._peers[channel]
        real, kind = utils.resolve_id(channel)
        client = self.client
        peer = None
        try:
            peer = await client.get_input_entity(kind(real))
        except (ValueError, errors.RPCError):
            pass  # not known to the account yet: look through its chats
        if peer is None:
            try:
                async for dialog in client.iter_dialogs():
                    if getattr(dialog.entity, "id", None) == real and isinstance(dialog.entity, types.Channel):
                        peer = utils.get_input_peer(dialog.entity)
                        break
            except errors.RPCError as exc:
                raise UserbotError(f"The userbot could not read its list of chats ({type(exc).__name__}).") from exc
        if peer is None:
            raise UserbotError(
                "The userbot account is not in the Database Channel. It has to be there, with the “Edit messages of others” admin right."
            )
        self._peers[channel] = peer
        return peer

    # ------------------------------------------------------------------ is this file in the channel?
    async def find_same_name(self, channel: int, name: str) -> List[int]:
        """Every message of ``channel`` (its id, newest first) that has a file called ``name`` (``same_name``: the same letters and digits) or, for
        a .mkv / .mp4, the same name with the other extension; ``[]`` when there is none.  Telegram searches its own servers (the channel is not
        read through or indexed, and a message of any age is found): every one of ``search_queries`` is made and what they find is put together
        (a message that several of them find counts once).  What was found is logged, so that a file that was not recognised can be told from one
        that was not found."""
        queries = search_queries(name)
        if not queries:
            return []
        found: set = set()  # the messages that have the file
        hits: List[int] = []  # the number of hits of each query that was made
        seen: List[str] = []  # the names of the first few hits that are not the file, for the log when none of them is
        async with self._lock:
            await self._ready()
            peer = await self._peer(channel)
            try:
                for query in queries:
                    hits.append(0)
                    async for message in self.client.iter_messages(peer, search=query, limit=SEARCH_LIMIT):  # newest first
                        hits[-1] += 1
                        file = file_name_of(message)
                        if not same_file(file, name):
                            if len(seen) < 3 and file not in seen:  # (a message that several queries find is named once)
                                seen.append(file)
                        elif int(message.id) not in found:
                            found.add(int(message.id))
                            log.info(
                                "userbot: %r is message %s of channel %s%s (search %r)", name, message.id, channel,
                                "" if file == name else f", where the file is called {file!r}", query,
                            )
            except errors.FloodWaitError as exc:
                raise UserbotError(f"Telegram asks the userbot to wait {getattr(exc, 'seconds', '?')} seconds.") from exc
            except errors.RPCError as exc:
                raise UserbotError(f"Telegram refused the search in the Database Channel ({type(exc).__name__}).") from exc
        if not found:
            log.info("userbot: no file like %r in channel %s: searched %r, hits %s, file names of the first hits %r", name, channel, queries, hits, seen)
        return sorted(found, reverse=True)

    # ------------------------------------------------------------------ the swap
    async def swap(self, channel: int, message_id: int, *, name: str, token: str, bot: str, caption: str) -> bool:
        """Make message ``message_id`` of ``channel`` hold the file that was sent to the userbot's chat with ``bot`` (its username) under
        ``token``, with ``caption`` (HTML) as its caption.  The message keeps its id, so every link to it keeps working.  Only a message that
        still holds a file called ``name`` (or the same name with the other video extension, see ``same_file``) is touched.  True when Telegram
        took the buttons off the message with the edit."""
        async with self._lock:
            await self._ready()
            peer = await self._peer(channel)
            before = await self._read(peer, message_id)
            if not same_file(file_name_of(before), name):
                raise UserbotError("That message of the Database Channel does not hold a file with this name any more, so it is left alone.")
            helper = await self._helper(bot, token)
            await self._edit(peer, message_id, caption, utils.get_input_media(helper.media))
            got = await self._verify(peer, message_id, helper)
            return got is not None and bool(getattr(before, "reply_markup", None)) and not getattr(got, "reply_markup", None)

    async def restore_caption(self, channel: int, message_id: int, *, caption_for: Callable[[str], str], marker: str) -> Tuple[bool, bool]:
        """Give message ``message_id`` of ``channel`` the caption ``caption_for(the name of its file)`` (HTML) - the caption only, the file stays and
        the message keeps its id - when its caption still has ``marker``; a message that has no such text any more (somebody changed it) is left
        alone.  ``(changed, buttons lost)``: whether the caption was changed, and whether Telegram took the buttons off the message with the edit.
        ``MessageGone`` when the message is not in the channel any more."""
        async with self._lock:
            await self._ready()
            peer = await self._peer(channel)
            before = await self._read(peer, message_id)
            name = file_name_of(before)
            if not name or marker not in (getattr(before, "message", "") or ""):
                return False, False
            await self._edit(peer, message_id, caption_for(name))
            try:
                got = await self.client.get_messages(peer, ids=message_id)
            except errors.RPCError as exc:
                log.info("could not read the message again after the caption was changed: %s", type(exc).__name__)
                got = None
            return True, got is not None and bool(getattr(before, "reply_markup", None)) and not getattr(got, "reply_markup", None)

    async def _edit(self, peer: Any, message_id: int, caption: str, media: Any = None) -> None:
        """Edit message ``message_id``: its caption (HTML) and, when ``media`` is given, its file too.  What Telegram refuses is a ``UserbotError``
        that says what the owner can do about it."""
        text, entities = tl_html.parse(caption)
        extra = {} if media is None else {"media": media}
        try:
            await self.client(functions.messages.EditMessageRequest(peer=peer, id=message_id, message=text, entities=entities, **extra))
        except errors.MessageNotModifiedError:
            pass  # it holds this file with this caption already
        except errors.FloodWaitError as exc:
            raise UserbotError(f"Telegram asks the userbot to wait {getattr(exc, 'seconds', '?')} seconds.") from exc
        except errors.RPCError as exc:
            kind = type(exc).__name__
            raise UserbotError(f"Telegram refused the userbot ({kind}). {_EDIT_HINTS.get(kind) or str(exc)[:200]}") from exc

    async def _read(self, peer: Any, message_id: int) -> Any:
        try:
            message = await self.client.get_messages(peer, ids=message_id)
        except errors.RPCError as exc:
            raise UserbotError(f"The userbot could not read the message ({type(exc).__name__}).") from exc
        if message is None:
            raise MessageGone("That message is not in the Database Channel any more.")
        return message

    async def _helper(self, bot: str, token: str) -> Any:
        """The message the bot sent to the userbot's chat with it: the one that has ``token`` in its caption."""
        client = self.client
        try:
            bot_peer = await client.get_input_entity((bot or "").lstrip("@"))
        except (errors.RPCError, ValueError) as exc:
            raise UserbotError("The userbot could not find the bot by its username.") from exc
        for attempt in range(self.dm_polls):  # the message has to reach the userbot's side first
            if attempt:
                await asyncio.sleep(self.dm_wait)
            try:
                messages = await client.get_messages(bot_peer, limit=10)
            except errors.RPCError as exc:
                raise UserbotError(f"The userbot could not read its chat with the bot ({type(exc).__name__}).") from exc
            for message in messages:  # newest first
                if media_key(getattr(message, "media", None)) is not None and token in (getattr(message, "message", "") or ""):
                    return message
        raise UserbotError("The file did not show up in the userbot's chat with the bot. Has that account started the bot (/start)?")

    async def _verify(self, peer: Any, message_id: int, helper: Any) -> Any:
        """Look at the message again: it has to hold the new file now (the message; ``None`` when it could not be read, which is no failure)."""
        try:
            got = await self.client.get_messages(peer, ids=message_id)
        except errors.RPCError as exc:
            log.info("could not read the message again after the swap: %s", type(exc).__name__)
            return None
        if got is None or media_key(getattr(got, "media", None)) != media_key(helper.media):
            raise UserbotError("Telegram accepted the edit, but the message does not hold the new file. Look at it in the Database Channel.")
        return got
