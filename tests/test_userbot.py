"""The userbot: a normal account (Telethon, USERBOT_SESSION) that looks for a file by its name in the Database Channel and swaps the file of a
message for another one.  The account is faked: it keeps the messages of its chats and answers the few calls the userbot makes."""
import asyncio
import copy
import datetime
import logging
import re
from types import SimpleNamespace

import pytest
from telethon import errors, functions, types
from telethon.sessions import StringSession

from bot import userbot as ub
from bot.errors import MessageGone, UserbotError
from bot.userbot import Userbot, explain, file_name_of, media_key, same_file, same_name, search_queries

DB = -1002000000001  # the Database Channel (as the bot numbers it)
REAL = 2000000001  # ... and as the account numbers it
NAME = "[S01E05] Tokyo Revengers [1080p].mkv"
BOT = "RenameBot"
TOKEN = "dbu-abc123"
CAPTION = "<b>[S01E05] Tokyo Revengers [1080p]</b>"


def document(doc_id, name):
    return types.Document(
        id=doc_id, access_hash=doc_id * 3, file_reference=b"ref%d" % doc_id, date=datetime.datetime(2026, 1, 1),
        mime_type="video/x-matroska", size=1000, dc_id=2, attributes=[types.DocumentAttributeFilename(name)],
    )


def post(mid, name, doc_id, caption="", buttons=False):
    """A message of a chat that holds a file."""
    return SimpleNamespace(
        id=mid, message=caption, media=types.MessageMediaDocument(document=document(doc_id, name)), file=SimpleNamespace(name=name),
        reply_markup=object() if buttons else None, entities=[],
    )


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


class Account:
    """What the userbot sees of Telegram: ``TelegramClient`` as far as it is used."""

    def __init__(self, *, me_id=777):
        self.me = SimpleNamespace(id=me_id, bot=False, username="owner", first_name="Owner")
        self.authorized = True
        self.connect_error = None
        self.connect_delay = 0
        self.connects = 0
        self.disconnects = 0
        self.known = {REAL}  # channels the account can address without looking through its chats
        self.dialogs = []  # channels in its list of chats: ``types.Channel``
        self.channels = {REAL: []}  # channel id -> messages (oldest first)
        self.dm = []  # its chat with the bot, newest first
        self.dm_empty_polls = 0  # reads of that chat that show nothing yet
        self.docs = {}  # document id -> document (what the account can edit a message with)
        self.bots = {BOT: SimpleNamespace(user_id=555, access_hash=9)}
        self.requests = []
        self.request_errors = []
        self.search_error = None
        self.read_errors = []  # raised by get_messages() of a channel, one per call
        self.dm_error = None
        self.applies_edit = True  # False: Telegram says yes and changes nothing
        self.edit_drops_buttons = False
        self.searches = []
        self.dialog_walks = 0
        self.busy = 0
        self.most_busy = 0
        self.edit_delay = 0

    # ---- connection
    async def connect(self):
        self.connects += 1
        if self.connect_delay:
            await asyncio.sleep(self.connect_delay)
        if self.connect_error is not None:
            raise self.connect_error

    async def disconnect(self):
        self.disconnects += 1

    async def is_user_authorized(self):
        return self.authorized

    async def get_me(self):
        return self.me

    # ---- addressing
    async def get_input_entity(self, what):
        if isinstance(what, types.PeerChannel):
            if what.channel_id in self.known:
                return types.InputPeerChannel(what.channel_id, 5)
            raise ValueError(f"Could not find the input entity for {what!r}")
        if what in self.bots:
            return self.bots[what]
        raise ValueError(f"No user has {what!r} as username")

    async def iter_dialogs(self):
        self.dialog_walks += 1
        for entity in self.dialogs:
            yield SimpleNamespace(entity=entity)

    # ---- reading
    async def iter_messages(self, peer, search=None, limit=None):
        self.searches.append((peer.channel_id, search, limit))
        if self.search_error is not None:
            raise self.search_error
        wanted = words(search or "")
        hits = 0
        for message in reversed(self.channels[peer.channel_id]):  # newest first
            seen = words(f"{message.message} {message.file.name}")
            if all(any(w.startswith(q) for w in seen) for q in wanted):
                yield copy.copy(message)  # (Telegram gives a new object every time: the one read before an edit does not change with it)
                hits += 1
                if limit and hits >= limit:
                    return

    async def get_messages(self, peer, ids=None, limit=None):
        if isinstance(peer, types.InputPeerChannel):
            if self.read_errors:
                raise self.read_errors.pop(0)
            found = next((m for m in self.channels[peer.channel_id] if m.id == ids), None)
            return copy.copy(found) if found is not None else None
        if self.dm_error is not None:
            raise self.dm_error
        if self.dm_empty_polls:
            self.dm_empty_polls -= 1
            return []
        return self.dm[:limit]

    # ---- editing
    async def __call__(self, request):
        self.requests.append(request)
        self.busy += 1
        self.most_busy = max(self.most_busy, self.busy)
        try:
            if self.edit_delay:
                await asyncio.sleep(self.edit_delay)
            if self.request_errors:
                raise self.request_errors.pop(0)
            assert isinstance(request, functions.messages.EditMessageRequest)
            message = next(m for m in self.channels[request.peer.channel_id] if m.id == request.id)
            if self.applies_edit:
                if request.media is not None:  # (an edit of the caption alone has no file)
                    new = self.docs[request.media.id.id]
                    message.media = types.MessageMediaDocument(document=new)
                    message.file = SimpleNamespace(name=file_name_of_document(new))
                message.message = request.message
                message.entities = request.entities
                if self.edit_drops_buttons:
                    message.reply_markup = None
        finally:
            self.busy -= 1

    # ---- helpers of the tests
    def in_channel(self, mid, name, doc_id, **kw):
        self.channels[REAL].append(post(mid, name, doc_id, **kw))
        return self.channels[REAL][-1]

    def handed(self, name, doc_id, caption=TOKEN):
        """The bot sent a file to the chat of the account."""
        message = post(900 + len(self.dm), name, doc_id, caption=caption)
        self.docs[doc_id] = message.media.document
        self.dm.insert(0, message)
        return message


def file_name_of_document(doc):
    return next(a.file_name for a in doc.attributes if isinstance(a, types.DocumentAttributeFilename))


@pytest.fixture
def account():
    return Account()


@pytest.fixture
def bot(account):
    cfg = SimpleNamespace(userbot_session="session", api_id=1, api_hash="h")
    userbot = Userbot(cfg, client_factory=lambda _cfg: account)
    userbot.dm_wait = 0.0
    return userbot


# ---------------------------------------------------------------------------
# small things
# ---------------------------------------------------------------------------


def test_the_key_of_a_media_is_its_kind_and_id():
    assert media_key(types.MessageMediaDocument(document=document(11, "a.mkv"))) == ("doc", 11)
    photo = types.Photo(id=5, access_hash=1, file_reference=b"", date=datetime.datetime(2026, 1, 1), sizes=[], dc_id=2)
    assert media_key(types.MessageMediaPhoto(photo=photo)) == ("photo", 5)
    assert media_key(types.MessageMediaDocument(document=None)) is None and media_key(types.MessageMediaEmpty()) is None
    assert media_key(None) is None and media_key("x") is None


def test_the_name_of_the_file_of_a_message():
    assert file_name_of(post(1, "a.mkv", 1)) == "a.mkv"
    assert file_name_of(SimpleNamespace(file=None)) == "" and file_name_of(SimpleNamespace(file=SimpleNamespace(name=None))) == ""
    assert file_name_of(SimpleNamespace()) == ""


def test_names_are_the_same_when_they_are_made_of_the_same_letters_and_digits():
    assert same_name("a.mkv", "a.mkv")
    assert same_name("Caf\u00e9.mkv", "Cafe\u0301.mkv")  # an accent written in one piece or in two
    assert same_name("a.mkv", "A.mkv") and same_name("a b.mkv", " a   b .MKV")  # the capitals and the blanks do not count
    assert same_name("Dragon Ball Super: Beerus - E02.mkv", "Dragon Ball Super Beerus - E02.mkv")  # nor does what the apps of Telegram do not show
    assert same_name('Re:Zero? - 02 "x" <1>|*.mkv', "ReZero - 02 x 1.mkv")
    assert same_name("\uff24ragon \uff10\uff12.mkv", "Dragon 02.mkv")  # (full-width letters and digits are the normal ones)
    assert not same_name("a.mkv", "a.mp4") and not same_name("a.mkv", "b.mkv") and not same_name("E02.mkv", "E20.mkv")
    assert not same_name("a.mkv", "a1.mkv") and not same_name("Dragon Ball", "Dragon Ball Z")
    assert not same_name("", "") and not same_name("", "a.mkv") and not same_name("a.mkv", "")
    assert not same_name("...", "...") and not same_name(":.:", "") and not same_name("--", "!!")  # (no letter or digit is left of them)


@pytest.mark.parametrize(
    "found, name, same",
    [
        ("a.mkv", "a.mkv", True),
        ("a.mp4", "a.mkv", True),  # a .mkv and a .mp4 of one name are one file, whichever is looked for
        ("a.mkv", "a.mp4", True),
        ("a.MKV", "a.mp4", True),  # ... whatever the capitals of the extension
        ("a.mp4", "a.MKV", True),
        ("Café.mp4", "Café.mkv", True),  # ... and the accent written in one piece or in two
        ("a.avi", "a.avi", True),  # (any file is its own twin)
        ("a", "a", True),
        ("a.mkv", "A.mkv", True),  # the capitals, the blanks and the punctuation of a name do not count: its letters and digits do
        ("A.mp4", "a.mkv", True),
        ("Dragon Ball Super: Beerus - E02.mp4", "Dragon Ball Super Beerus - E02.mkv", True),  # (the app of a phone does not show the colon)
        ("a b.mp4", "a.mkv", False),
        ("--.mp4", "!!.mkv", False),  # (no letter or digit is left of either name)
        ("a [Dual].mp4", "a.mkv", False),
        ("a.avi", "a.mkv", False),  # only these two are one another's twins
        ("a.mkv", "a.avi", False),
        ("a.mp3", "a.mp4", False),
        ("a", "a.mkv", False),
        ("", "a.mkv", False),
        ("a.mkv", "", False),
        ("", "", False),
        (".mp4", ".mkv", False),  # (nothing is left of the name)
    ],
)
def test_a_mkv_and_a_mp4_of_one_name_are_the_same_file(found, name, same):
    assert same_file(found, name) is same


@pytest.mark.parametrize(
    "name, queries",
    [
        ("One piece - 0002.mkv", ["One piece - 0002.mkv", "One piece - 0002.mp4", "One piece - 0002"]),
        ("One piece - 0002.mp4", ["One piece - 0002.mp4", "One piece - 0002.mkv", "One piece - 0002"]),
        ("One piece - 0002.MKV", ["One piece - 0002.MKV", "One piece - 0002.mp4", "One piece - 0002"]),
        ("One   piece  -  0002.mkv", ["One piece - 0002.mkv", "One piece - 0002.mp4", "One piece - 0002"]),  # (blanks in a row are one)
        ("Song.mp3", ["Song.mp3", "Song"]),  # only a .mkv and a .mp4 have a twin
        ("Movie", ["Movie"]),
        ("", []),
        ("   ", []),
        (None, []),
    ],
)
def test_what_the_channel_is_searched_for(name, queries):
    assert search_queries(name) == queries


def test_what_went_wrong_is_said_in_words():
    assert explain(UserbotError("so and so")) == "so and so"
    assert explain(asyncio.TimeoutError()) == "Telegram did not answer within 30 seconds."
    assert "two places at once" in explain(errors.AuthKeyDuplicatedError(request=None))
    assert explain(RuntimeError("x" * 500)) == "RuntimeError: " + "x" * 200


def test_the_default_client_logs_in_with_the_string_session_and_hears_no_updates():
    session = StringSession()
    session.set_dc(2, "149.154.167.51", 443)
    session.auth_key = __import__("telethon.crypto", fromlist=["AuthKey"]).AuthKey(b"\x01" * 256)
    client = ub._default_factory(SimpleNamespace(userbot_session=session.save(), api_id=12, api_hash="abc"))
    assert client.api_id == 12 and client.api_hash == "abc" and client._no_updates is True
    assert client.session.dc_id == 2


# ---------------------------------------------------------------------------
# logging in
# ---------------------------------------------------------------------------


async def test_without_a_session_there_is_no_userbot():
    userbot = Userbot(SimpleNamespace(userbot_session="", api_id=1, api_hash="h"), client_factory=lambda _cfg: pytest.fail("no client"))
    assert not userbot.enabled and not userbot.ready
    assert await userbot.connect() is False and userbot.last_error == "USERBOT_SESSION is not set."
    with pytest.raises(UserbotError, match="USERBOT_SESSION is not set"):
        await userbot.account_id()
    with pytest.raises(UserbotError, match="USERBOT_SESSION is not set"):
        await userbot.find_same_name(DB, NAME)
    await userbot.close()  # (nothing to close)


async def test_the_userbot_logs_in_once(bot, account):
    assert bot.enabled and not bot.ready
    assert await bot.connect() is True and bot.ready and bot.last_error is None
    assert await bot.connect() is True and account.connects == 1
    assert await bot.account_id() == 777


@pytest.mark.parametrize(
    "setup, text",
    [
        (lambda a: setattr(a, "authorized", False), "not logged in any more"),
        (lambda a: setattr(a.me, "bot", True), "belongs to a bot"),
        (lambda a: setattr(a, "connect_error", ConnectionError("no route")), "ConnectionError: no route"),
        (lambda a: setattr(a, "connect_error", errors.AuthKeyDuplicatedError(request=None)), "two places at once"),
    ],
)
async def test_a_userbot_that_cannot_log_in_says_why(bot, account, setup, text):
    setup(account)
    assert await bot.connect() is False and not bot.ready and text in bot.last_error
    assert account.disconnects == 1  # (the half-open connection is let go)
    with pytest.raises(UserbotError, match=re.escape(text)):
        await bot.account_id()


async def test_a_login_that_takes_for_ever_is_given_up(bot, account, monkeypatch):
    monkeypatch.setattr(ub, "CONNECT_WAIT", 0.05)
    account.connect_delay = 5
    assert await bot.connect() is False and "did not answer" in bot.last_error and account.disconnects == 1


async def test_a_userbot_that_could_not_log_in_tries_again_the_next_time(bot, account):
    account.connect_error = ConnectionError("down")
    assert await bot.connect() is False
    account.connect_error = None
    assert await bot.connect() is True and account.connects == 2


async def test_closing_lets_go_of_the_account(bot, account):
    await bot.connect()
    await bot.close()
    assert account.disconnects == 1 and not bot.ready
    await bot.close()
    assert account.disconnects == 1
    assert await bot.connect() is True and account.connects == 2  # it logs in again when it is needed


async def test_an_account_that_does_not_close_cleanly_is_no_trouble(bot, account):
    async def broken():
        raise RuntimeError("socket")

    await bot.connect()
    account.disconnect = broken
    await bot.close()
    assert not bot.ready


# ---------------------------------------------------------------------------
# is this file in the channel?
# ---------------------------------------------------------------------------


async def test_the_file_with_that_name_is_found(bot, account):
    account.in_channel(10, "[S01E04] Tokyo Revengers [1080p].mkv", 1)
    account.in_channel(11, NAME, 2)
    account.in_channel(12, "[S01E06] Tokyo Revengers [1080p].mkv", 3)
    assert await bot.find_same_name(DB, NAME) == [11]


STEM = "[S01E05] Tokyo Revengers [1080p]"
NAME_MP4 = STEM + ".mp4"


def asked(account):
    """What the account was searched for, in order."""
    return [query for _channel, query, _limit in account.searches]


async def test_the_search_is_for_the_name_with_each_extension_and_then_without_one(bot, account):
    await bot.find_same_name(DB, NAME)  # (nothing is there: all of them are tried)
    assert account.searches == [(REAL, NAME, ub.SEARCH_LIMIT), (REAL, NAME_MP4, ub.SEARCH_LIMIT), (REAL, STEM, ub.SEARCH_LIMIT)]
    account.searches.clear()
    await bot.find_same_name(DB, NAME_MP4)
    assert asked(account) == [NAME_MP4, NAME, STEM]
    account.searches.clear()
    await bot.find_same_name(DB, "[S01E05]   Tokyo   Revengers [1080p].mkv")
    assert asked(account) == [NAME, NAME_MP4, STEM]


async def test_every_query_is_made_even_when_the_first_finds_the_file(bot, account):
    account.in_channel(11, NAME, 2)
    assert await bot.find_same_name(DB, NAME) == [11]
    assert asked(account) == [NAME, NAME_MP4, STEM]  # (another file of the name may be found by another one)


async def test_the_same_name_with_the_other_video_extension_is_the_file(bot, account):
    account.in_channel(10, NAME_MP4, 1)  # an old upload: it was an .mp4
    assert await bot.find_same_name(DB, NAME) == [10]
    assert asked(account) == [NAME, NAME_MP4, STEM]  # (found by the second search)


async def test_an_mp4_is_found_by_the_name_of_its_mkv_and_the_other_way_round(bot, account):
    account.in_channel(10, NAME, 1)
    assert await bot.find_same_name(DB, NAME_MP4) == [10]
    account.in_channel(11, "[S01E06] Tokyo Revengers [1080p].mp4", 2)
    assert await bot.find_same_name(DB, "[S01E06] Tokyo Revengers [1080p].mkv") == [11]


async def test_the_capitals_of_the_extension_do_not_matter(bot, account):
    account.in_channel(10, STEM + ".MP4", 1)
    assert await bot.find_same_name(DB, NAME) == [10]


async def test_the_mkv_and_the_mp4_of_a_name_are_both_found_newest_first(bot, account):
    account.in_channel(10, NAME, 1)
    account.in_channel(11, NAME_MP4, 2)  # newer, and it has the other extension (the search of the name as it is does not find it)
    assert await bot.find_same_name(DB, NAME) == [11, 10]
    assert await bot.find_same_name(DB, NAME_MP4) == [11, 10]


async def test_all_the_files_of_a_query_are_found_newest_first(bot, account):
    account.in_channel(10, NAME_MP4, 1)
    account.in_channel(11, NAME_MP4, 2)
    assert await bot.find_same_name(DB, NAME) == [11, 10]


async def test_the_bare_name_is_looked_for_last(bot, account):
    account.in_channel(10, NAME, 1)
    search = account.iter_messages

    async def only_the_bare_name(peer, search=None, limit=None):  # (as if Telegram did not take the extension for a word of the name)
        if search == STEM:
            async for message in original(peer, search=search, limit=limit):
                yield message
        else:
            account.searches.append((peer.channel_id, search, limit))

    original, account.iter_messages = search, only_the_bare_name
    assert await bot.find_same_name(DB, NAME) == [10]
    assert asked(account) == [NAME, NAME_MP4, STEM]


async def test_a_search_that_fails_after_a_search_without_a_hit_is_said(bot, account):
    account.in_channel(10, NAME_MP4, 1)
    first = account.iter_messages

    async def second_fails(peer, search=None, limit=None):
        if search == NAME_MP4:
            raise errors.FloodWaitError(request=None, capture=7)
        async for message in first(peer, search=search, limit=limit):
            yield message

    account.iter_messages = second_fails
    with pytest.raises(UserbotError, match="wait 7 seconds"):
        await bot.find_same_name(DB, NAME)


async def test_only_a_file_with_that_name_counts(bot, account):
    account.in_channel(10, "[S01E05] Tokyo Revengers [1080p].avi", 1)  # another kind of file
    account.in_channel(11, "[S01E05] Tokyo Revengers [1080p] [Dual].mkv", 2)  # the search finds it, the name differs
    account.in_channel(13, "chat", 4, caption=NAME)  # the name is in the caption of a file with another name
    account.in_channel(14, "[S01E05] Tokyo Revengers [1080p].mp3", 5)  # (an audio file of the name is not its twin)
    assert await bot.find_same_name(DB, NAME) == []


async def test_a_file_that_differs_by_a_letter_or_a_digit_is_not_the_file(bot, account):
    account.in_channel(10, "[S01E05] Tokyo Revengers [1080p] 2.mkv", 1)  # a digit more
    account.in_channel(11, "[S01E050] Tokyo Revengers [1080p].mkv", 2)  # (the search takes a word for the start of another one)
    account.in_channel(12, "[S01E05] Tokyo Revengers2 [1080p].mkv", 3)
    assert await bot.find_same_name(DB, NAME) == []


async def test_the_capitals_and_blanks_of_a_file_name_do_not_matter(bot, account):
    account.in_channel(10, "[s01e05]  TOKYO revengers [1080p] .mkv", 1)
    assert await bot.find_same_name(DB, NAME) == [10]


async def test_a_file_whose_name_has_a_character_the_apps_do_not_show_is_found(bot, account):
    """The app of a phone shows a file called *Dragon Ball Super: Beerus - E02.mkv* as *Dragon Ball Super Beerus - E02.mkv*: the name a person
    reads is not always the name the file has, and a file of that name from long ago is the one that has to be found."""
    account.in_channel(9, "Dragon Ball Super: Beerus - E02.mkv", 1, buttons=True)  # an old upload
    account.in_channel(10, "Dragon Ball Super: Beerus - E03.mkv", 2)
    assert await bot.find_same_name(DB, "Dragon Ball Super Beerus - E02.mkv") == [9]
    assert await bot.find_same_name(DB, "Dragon Ball Super: Beerus - E02.mkv") == [9]
    assert await bot.find_same_name(DB, "Dragon Ball Super Beerus - E04.mkv") == []


async def test_the_file_that_was_found_is_logged(bot, account, caplog):
    account.in_channel(10, NAME, 1)
    account.in_channel(11, "Dragon Ball Super: Beerus - E02.mkv", 2)
    with caplog.at_level(logging.INFO, logger="bot.userbot"):
        assert await bot.find_same_name(DB, NAME) == [10]
        assert await bot.find_same_name(DB, "Dragon Ball Super Beerus - E02.mkv") == [11]
    lines = [r.getMessage() for r in caplog.records if r.name == "bot.userbot" and " is message " in r.getMessage()]
    assert len(lines) == 2
    assert "message 10 of channel" in lines[0] and "where the file is called" not in lines[0]
    assert "message 11 of channel" in lines[1] and "where the file is called 'Dragon Ball Super: Beerus - E02.mkv'" in lines[1]


async def test_what_the_search_found_is_logged_when_none_of_it_is_the_file(bot, account, caplog):
    for number in range(1, 6):
        account.in_channel(10 + number, f"[S01E05] Tokyo Revengers [1080p] {number}.mkv", number)  # (found by the search, another name)
    with caplog.at_level(logging.INFO, logger="bot.userbot"):
        assert await bot.find_same_name(DB, NAME) == []
    text = caplog.text
    assert "no file like" in text and "hits [5, 0, 5]" in text  # (the other extension has no hit)
    assert "[1080p] 5.mkv" in text and "[1080p] 4.mkv" in text and "[1080p] 3.mkv" in text  # the first three, newest first
    assert "[1080p] 2.mkv" not in text and "[1080p] 1.mkv" not in text


async def test_a_hit_that_several_queries_find_is_named_once_in_the_log(bot, account, caplog):
    account.in_channel(10, "[S01E05] Tokyo Revengers [1080p] 2.mkv", 1)  # (the name and the bare name both find it)
    with caplog.at_level(logging.INFO, logger="bot.userbot"):
        assert await bot.find_same_name(DB, NAME) == []
    assert "hits [1, 0, 1]" in caplog.text and caplog.text.count("[1080p] 2.mkv") == 1


async def test_a_search_without_any_hit_is_logged_as_that(bot, account, caplog):
    with caplog.at_level(logging.INFO, logger="bot.userbot"):
        assert await bot.find_same_name(DB, NAME) == []
    assert "no file like" in caplog.text and "hits [0, 0, 0]" in caplog.text and "file names of the first hits []" in caplog.text


async def test_every_one_of_several_files_with_that_name_is_found_newest_first(bot, account):
    account.in_channel(10, NAME, 1)
    account.in_channel(11, NAME, 2)
    account.in_channel(12, "[S01E06] Tokyo Revengers [1080p].mkv", 3)
    account.in_channel(13, NAME, 4)
    assert await bot.find_same_name(DB, NAME) == [13, 11, 10]


async def test_a_file_that_several_queries_find_is_given_once(bot, account):
    account.in_channel(10, NAME, 1)
    account.in_channel(11, NAME_MP4, 2)
    account.in_channel(12, NAME, 3)
    found = await bot.find_same_name(DB, NAME)  # (the name as it is finds 12 and 10, the mp4 finds 11, the bare name finds all of them)
    assert found == [12, 11, 10] and len(set(found)) == len(found)


async def test_the_files_that_only_the_bare_name_finds_are_found_too(bot, account):
    account.in_channel(10, NAME, 1)
    account.in_channel(11, NAME_MP4, 2)
    search = account.iter_messages

    async def only_the_bare_name(peer, search=None, limit=None):  # (as if Telegram did not take the extension for a word of the name)
        if search == STEM:
            async for message in original(peer, search=search, limit=limit):
                yield message
        else:
            account.searches.append((peer.channel_id, search, limit))

    original, account.iter_messages = search, only_the_bare_name
    assert await bot.find_same_name(DB, NAME) == [11, 10]


async def test_every_file_that_was_found_is_logged_once(bot, account, caplog):
    account.in_channel(10, NAME, 1)
    account.in_channel(11, NAME, 2)
    account.in_channel(12, NAME_MP4, 3)
    with caplog.at_level(logging.INFO, logger="bot.userbot"):
        assert await bot.find_same_name(DB, NAME) == [12, 11, 10]
    lines = [r.getMessage() for r in caplog.records if r.name == "bot.userbot" and " is message " in r.getMessage()]
    assert len(lines) == 3  # (a file that two searches find is one line)
    assert all(f"message {number} of channel" in " ".join(lines) for number in (10, 11, 12))
    assert "no file like" not in caplog.text


async def test_a_search_that_fails_after_files_were_found_gives_none_of_them(bot, account):
    account.in_channel(10, NAME, 1)
    first = account.iter_messages

    async def second_fails(peer, search=None, limit=None):
        if search == NAME_MP4:
            raise errors.FloodWaitError(request=None, capture=7)
        async for message in first(peer, search=search, limit=limit):
            yield message

    account.iter_messages = second_fails
    with pytest.raises(UserbotError, match="wait 7 seconds"):  # (a part of the files would be a swap of a part of them)
        await bot.find_same_name(DB, NAME)


async def test_nothing_is_found_when_the_channel_has_no_such_file(bot, account):
    account.in_channel(10, "[S01E06] Tokyo Revengers [1080p].mkv", 1)
    assert await bot.find_same_name(DB, NAME) == []


@pytest.mark.parametrize("name", ["", "   ", None])
async def test_a_name_with_nothing_to_search_for_is_not_searched(bot, account, name):
    assert await bot.find_same_name(DB, name) == []
    assert account.searches == [] and account.connects == 0  # (the userbot does not even log in)


async def test_a_channel_the_account_does_not_know_yet_is_found_among_its_chats(bot, account):
    account.known = set()
    account.dialogs = [
        types.Channel(id=1, title="other", photo=types.ChatPhotoEmpty(), date=datetime.datetime(2026, 1, 1), access_hash=1),
        types.Channel(id=REAL, title="DB", photo=types.ChatPhotoEmpty(), date=datetime.datetime(2026, 1, 1), access_hash=5),
    ]
    account.in_channel(11, NAME, 2)
    assert await bot.find_same_name(DB, NAME) == [11]
    assert await bot.find_same_name(DB, NAME) == [11]
    assert account.dialog_walks == 1  # (once: after that it knows the channel)
    await bot.close()
    await bot.find_same_name(DB, NAME)
    assert account.dialog_walks == 2


async def test_an_account_that_is_not_in_the_channel_says_so(bot, account):
    account.known = set()
    account.dialogs = [types.Channel(id=99, title="other", photo=types.ChatPhotoEmpty(), date=datetime.datetime(2026, 1, 1), access_hash=1)]
    with pytest.raises(UserbotError, match="not in the Database Channel"):
        await bot.find_same_name(DB, NAME)
    with pytest.raises(UserbotError, match="not in the Database Channel"):
        await bot.swap(DB, 11, name=NAME, token=TOKEN, bot=BOT, caption=CAPTION)


async def test_a_chat_that_is_no_channel_is_not_the_database_channel(bot, account):
    account.known = set()
    account.dialogs = [types.Chat(id=REAL, title="group", photo=types.ChatPhotoEmpty(), participants_count=2, date=datetime.datetime(2026, 1, 1), version=1)]
    with pytest.raises(UserbotError, match="not in the Database Channel"):
        await bot.find_same_name(DB, NAME)


async def test_a_list_of_chats_that_cannot_be_read_is_said(bot, account):
    account.known = set()

    async def broken():
        raise errors.RPCError(request=None, message="x", code=400)
        yield

    account.iter_dialogs = broken
    with pytest.raises(UserbotError, match="could not read its list of chats"):
        await bot.find_same_name(DB, NAME)


async def test_a_search_telegram_refuses_is_said(bot, account):
    account.search_error = errors.ChannelPrivateError(request=None)
    with pytest.raises(UserbotError, match=r"refused the search.*ChannelPrivateError"):
        await bot.find_same_name(DB, NAME)


async def test_a_search_that_has_to_wait_is_said(bot, account):
    account.search_error = errors.FloodWaitError(request=None, capture=42)
    with pytest.raises(UserbotError, match="wait 42 seconds"):
        await bot.find_same_name(DB, NAME)


async def test_a_userbot_that_is_not_logged_in_cannot_search(bot, account):
    account.authorized = False
    with pytest.raises(UserbotError, match="not logged in any more"):
        await bot.find_same_name(DB, NAME)
    assert account.searches == []


# ---------------------------------------------------------------------------
# the swap
# ---------------------------------------------------------------------------


async def swapped(userbot, account, **kw):
    kw = {"name": NAME, "token": TOKEN, "bot": BOT, "caption": CAPTION, **kw}
    return await userbot.swap(DB, 11, **kw)


def old_file(account, buttons=False):
    return account.in_channel(11, NAME, 2, caption="<old>", buttons=buttons)


async def test_the_message_is_edited_to_hold_the_new_file_with_the_default_caption(bot, account):
    message = old_file(account)
    account.handed(NAME, 50)
    assert await swapped(bot, account) is False
    request, = account.requests
    assert isinstance(request, functions.messages.EditMessageRequest)
    assert (request.peer.channel_id, request.id) == (REAL, 11)
    assert request.media.id.id == 50 and request.media.id.access_hash == 150  # the file as the userbot account holds it
    assert request.message == "[S01E05] Tokyo Revengers [1080p]" and len(request.entities) == 1
    assert isinstance(request.entities[0], types.MessageEntityBold) and (request.entities[0].offset, request.entities[0].length) == (0, 32)
    assert request.reply_markup is None
    assert message.media.document.id == 50 and message.message == request.message and message.id == 11  # (the same message)


async def test_a_caption_with_special_characters_is_written_as_it_is(bot, account):
    name = "[S01E05] Fate & <Zero> [1080p].mkv"
    message = account.in_channel(11, name, 2)
    account.handed(name, 50)
    await bot.swap(DB, 11, name=name, token=TOKEN, bot=BOT, caption="<b>[S01E05] Fate &amp; &lt;Zero&gt; [1080p]</b>")
    assert message.message == "[S01E05] Fate & <Zero> [1080p]" and message.media.document.id == 50


async def test_the_chat_with_the_bot_is_found_by_the_username_of_the_bot(bot, account):
    old_file(account)
    account.handed(NAME, 50)
    await swapped(bot, account, bot="@RenameBot")
    assert account.requests


async def test_a_bot_the_account_cannot_find_is_said(bot, account):
    old_file(account)
    account.handed(NAME, 50)
    with pytest.raises(UserbotError, match="could not find the bot by its username"):
        await swapped(bot, account, bot="OtherBot")
    assert account.requests == []


async def test_the_file_is_the_one_with_the_token_among_the_messages_of_the_chat(bot, account):
    message = old_file(account)
    account.handed(NAME, 51, caption="dbu-other")  # the file of another swap
    account.handed(NAME, 50)
    account.handed(NAME, 52, caption="no token here")
    account.dm.insert(0, SimpleNamespace(id=1, message=TOKEN, media=None))  # the token without a file
    account.dm.insert(0, SimpleNamespace(id=2, message="hello", media=None))
    await swapped(bot, account)
    assert message.media.document.id == 50


async def test_the_userbot_waits_for_the_file_to_reach_its_chat(bot, account):
    message = old_file(account)
    account.handed(NAME, 50)
    account.dm_empty_polls = 4
    await swapped(bot, account)
    assert message.media.document.id == 50


async def test_a_file_that_never_reaches_the_chat_is_said(bot, account):
    old_file(account)
    bot.dm_polls = 3
    account.handed(NAME, 50, caption="dbu-other")
    with pytest.raises(UserbotError, match=r"did not show up.*started the bot"):
        await swapped(bot, account)
    assert account.requests == []


async def test_a_chat_that_cannot_be_read_is_said(bot, account):
    old_file(account)
    account.dm_error = errors.RPCError(request=None, message="x", code=400)
    with pytest.raises(UserbotError, match="could not read its chat with the bot"):
        await swapped(bot, account)


async def test_a_message_with_another_file_name_is_left_alone(bot, account):
    message = account.in_channel(11, "[S01E06] Tokyo Revengers [1080p].mkv", 2)  # it was replaced by another file meanwhile
    account.handed(NAME, 50)
    with pytest.raises(UserbotError, match="does not hold a file with this name any more"):
        await swapped(bot, account)
    assert account.requests == [] and message.media.document.id == 2


async def test_a_message_whose_file_name_has_a_character_the_apps_do_not_show_is_swapped(bot, account):
    message = account.in_channel(11, "Dragon Ball Super: Beerus - E02.mkv", 2, buttons=True)  # (the name as the app shows it has no colon)
    name = "Dragon Ball Super Beerus - E02.mkv"
    account.handed(name, 50)
    await swapped(bot, account, name=name)
    assert message.media.document.id == 50 and message.id == 11 and message.file.name == name


async def test_a_message_with_the_other_video_extension_of_the_name_is_swapped_too(bot, account):
    message = account.in_channel(11, NAME_MP4, 2, caption="<old>")  # (what the search found for the .mkv)
    account.handed(NAME, 50)
    await swapped(bot, account)
    assert message.media.document.id == 50 and message.id == 11 and message.file.name == NAME


async def test_a_message_that_has_another_kind_of_file_of_the_name_is_left_alone(bot, account):
    message = account.in_channel(11, STEM + ".avi", 2)
    account.handed(NAME, 50)
    with pytest.raises(UserbotError, match="does not hold a file with this name any more"):
        await swapped(bot, account)
    assert account.requests == [] and message.media.document.id == 2


async def test_a_message_that_is_gone_is_said(bot, account):
    account.handed(NAME, 50)
    with pytest.raises(UserbotError, match="not in the Database Channel any more"):
        await swapped(bot, account)
    assert account.requests == []


async def test_a_message_that_cannot_be_read_is_said(bot, account):
    old_file(account)
    account.read_errors = [errors.RPCError(request=None, message="x", code=400)]
    with pytest.raises(UserbotError, match="could not read the message"):
        await swapped(bot, account)


@pytest.mark.parametrize(
    "error, said",
    [
        (errors.ChatAdminRequiredError(request=None), "ChatAdminRequiredError). The userbot needs the “Edit messages of others” admin right"),
        (errors.MessageAuthorRequiredError(request=None), "“Edit messages of others” admin right"),
        (errors.MessageIdInvalidError(request=None), "may be gone, or Telegram does not let anyone edit it"),
        (errors.InlineBotRequiredError(request=None), "another bot's inline mode"),
        (errors.MessageEditTimeExpiredError(request=None), "no longer allows editing"),
        (errors.MediaInvalidError(request=None), "MediaInvalidError"),
    ],
)
async def test_an_edit_telegram_refuses_is_said_with_what_to_do(bot, account, error, said):
    old_file(account)
    account.handed(NAME, 50)
    account.request_errors = [error]
    with pytest.raises(UserbotError, match=r"^Telegram refused the userbot \(") as raised:
        await swapped(bot, account)
    assert said in str(raised.value)


async def test_an_edit_that_changes_nothing_is_no_failure(bot, account):
    message = old_file(account)
    account.handed(NAME, 50)
    message.media = types.MessageMediaDocument(document=account.docs[50])  # it holds the file already
    message.file = SimpleNamespace(name=NAME)
    account.request_errors = [errors.MessageNotModifiedError(request=None)]
    assert await swapped(bot, account) is False


async def test_an_edit_that_has_to_wait_is_said(bot, account):
    old_file(account)
    account.handed(NAME, 50)
    account.request_errors = [errors.FloodWaitError(request=None, capture=7)]
    with pytest.raises(UserbotError, match="wait 7 seconds"):
        await swapped(bot, account)


async def test_an_edit_that_changed_nothing_in_truth_is_caught_by_looking_again(bot, account):
    message = old_file(account)
    account.handed(NAME, 50)
    account.applies_edit = False  # Telegram says yes, the message stays as it was
    with pytest.raises(UserbotError, match="does not hold the new file"):
        await swapped(bot, account)
    assert message.media.document.id == 2


async def test_a_message_that_cannot_be_read_again_is_not_a_failure(bot, account):
    message = old_file(account, buttons=True)
    account.handed(NAME, 50)
    account.edit_drops_buttons = True

    reads = []
    real_read = account.get_messages

    async def second_read_fails(peer, ids=None, limit=None):
        if isinstance(peer, types.InputPeerChannel):
            reads.append(ids)
            if len(reads) == 2:
                raise errors.RPCError(request=None, message="x", code=400)
        return await real_read(peer, ids=ids, limit=limit)

    account.get_messages = second_read_fails
    assert await swapped(bot, account) is False  # (it cannot tell whether the buttons are there: it does not say they are gone)
    assert message.media.document.id == 50 and len(reads) == 2


@pytest.mark.parametrize(
    "had, drops, lost",
    [(True, True, True), (True, False, False), (False, True, False), (False, False, False)],
)
async def test_the_userbot_tells_when_telegram_took_the_buttons_off(bot, account, had, drops, lost):
    old_file(account, buttons=had)
    account.handed(NAME, 50)
    account.edit_drops_buttons = drops
    assert await swapped(bot, account) is lost


async def test_swaps_and_searches_are_made_one_at_a_time(bot, account):
    old_file(account)
    account.handed(NAME, 50)
    account.edit_delay = 0.05
    await asyncio.gather(swapped(bot, account), swapped(bot, account), bot.find_same_name(DB, NAME))
    assert account.most_busy == 1 and len(account.requests) == 2


async def test_a_userbot_that_is_not_logged_in_cannot_swap(bot, account):
    account.authorized = False
    with pytest.raises(UserbotError, match="not logged in any more"):
        await swapped(bot, account)


# ---------------------------------------------------------------------------
# a caption changed back: the file stays
# ---------------------------------------------------------------------------

MARK = "available in English dub"
NOTED = "[S01E05] Tokyo Revengers [1080p]\n\nOnly 5 episodes are available in English dub as of now."


def plain(name):
    return "<b>" + name.rsplit(".", 1)[0] + "</b>"


async def restored(userbot, message_id=11, **kw):
    kw = {"caption_for": plain, "marker": MARK, **kw}
    return await userbot.restore_caption(DB, message_id, **kw)


def noted_file(account, buttons=False, caption=NOTED):
    return account.in_channel(11, NAME, 2, caption=caption, buttons=buttons)


async def test_a_caption_with_the_marker_is_changed_and_the_file_stays(bot, account):
    message = noted_file(account)
    assert await restored(bot) == (True, False)
    request, = account.requests
    assert isinstance(request, functions.messages.EditMessageRequest) and request.media is None  # the caption only
    assert (request.peer.channel_id, request.id) == (REAL, 11)
    assert request.message == "[S01E05] Tokyo Revengers [1080p]" and len(request.entities) == 1
    assert isinstance(request.entities[0], types.MessageEntityBold) and (request.entities[0].offset, request.entities[0].length) == (0, 32)
    assert request.reply_markup is None
    assert message.message == request.message and message.media.document.id == 2 and message.id == 11  # (the same file, the same message)


async def test_the_caption_is_made_for_the_name_of_the_file_of_the_message(bot, account):
    noted_file(account)
    names = []

    def caption_for(name):
        names.append(name)
        return plain(name)

    await restored(bot, caption_for=caption_for)
    assert names == [NAME]


async def test_a_message_without_the_marker_is_left_alone(bot, account):
    message = account.in_channel(11, NAME, 2, caption="<b>[S01E05] Tokyo Revengers [1080p]</b>")
    assert await restored(bot) == (False, False)
    assert account.requests == [] and message.message == "<b>[S01E05] Tokyo Revengers [1080p]</b>"


async def test_the_marker_has_to_be_there_as_written(bot, account):
    account.in_channel(11, NAME, 2, caption=NOTED.replace("English", "english"))
    assert await restored(bot) == (False, False)
    assert account.requests == []


async def test_a_message_with_no_caption_at_all_is_left_alone(bot, account):
    account.in_channel(11, NAME, 2, caption=None)
    assert await restored(bot) == (False, False)
    assert account.requests == []


async def test_a_message_without_a_file_name_is_left_alone(bot, account):
    message = noted_file(account)
    message.file = None
    assert await restored(bot) == (False, False)
    assert account.requests == []


async def test_a_message_that_is_gone_is_said_so(bot, account):
    with pytest.raises(MessageGone, match="not in the Database Channel any more"):
        await restored(bot, message_id=99)
    assert account.requests == []


def test_a_message_that_is_gone_is_a_userbot_failure_too():
    assert issubclass(MessageGone, UserbotError)


async def test_a_message_that_cannot_be_read_is_a_plain_failure(bot, account):
    noted_file(account)
    account.read_errors = [errors.RPCError(request=None, message="x", code=400)]
    with pytest.raises(UserbotError, match="could not read the message") as raised:
        await restored(bot)
    assert not isinstance(raised.value, MessageGone)


@pytest.mark.parametrize(
    "had, drops, lost",
    [(True, True, True), (True, False, False), (False, True, False), (False, False, False)],
)
async def test_the_userbot_tells_when_telegram_took_the_buttons_off_the_caption_edit(bot, account, had, drops, lost):
    noted_file(account, buttons=had)
    account.edit_drops_buttons = drops
    assert await restored(bot) == (True, lost)


async def test_a_message_that_cannot_be_read_again_is_not_a_failure_for_the_caption(bot, account):
    message = noted_file(account, buttons=True)
    account.edit_drops_buttons = True
    reads = []
    real_read = account.get_messages

    async def second_read_fails(peer, ids=None, limit=None):
        if isinstance(peer, types.InputPeerChannel):
            reads.append(ids)
            if len(reads) == 2:
                raise errors.RPCError(request=None, message="x", code=400)
        return await real_read(peer, ids=ids, limit=limit)

    account.get_messages = second_read_fails
    assert await restored(bot) == (True, False)  # (the caption is changed; whether the buttons are gone cannot be told)
    assert message.message == "[S01E05] Tokyo Revengers [1080p]" and len(reads) == 2


@pytest.mark.parametrize(
    "error, said",
    [
        (errors.ChatAdminRequiredError(request=None), "The userbot needs the “Edit messages of others” admin right"),
        (errors.MessageIdInvalidError(request=None), "may be gone, or Telegram does not let anyone edit it"),
        (errors.MessageEditTimeExpiredError(request=None), "no longer allows editing"),
    ],
)
async def test_a_caption_edit_telegram_refuses_is_said_with_what_to_do(bot, account, error, said):
    message = noted_file(account)
    account.request_errors = [error]
    with pytest.raises(UserbotError, match=r"^Telegram refused the userbot \(") as raised:
        await restored(bot)
    assert said in str(raised.value) and message.message == NOTED


async def test_a_caption_edit_that_has_to_wait_is_said(bot, account):
    noted_file(account)
    account.request_errors = [errors.FloodWaitError(request=None, capture=7)]
    with pytest.raises(UserbotError, match="wait 7 seconds"):
        await restored(bot)


async def test_a_caption_that_is_the_caption_already_is_no_failure(bot, account):
    noted_file(account)
    account.request_errors = [errors.MessageNotModifiedError(request=None)]
    assert await restored(bot) == (True, False)


async def test_caption_edits_are_made_one_at_a_time(bot, account):
    noted_file(account)
    account.in_channel(12, NAME, 3, caption=NOTED)
    account.edit_delay = 0.05
    await asyncio.gather(restored(bot, message_id=11), restored(bot, message_id=12), swapped_alone(bot, account))
    assert account.most_busy == 1 and len(account.requests) == 3


async def swapped_alone(userbot, account):
    account.in_channel(13, NAME, 4, caption="<old>")
    account.handed(NAME, 50)
    return await userbot.swap(DB, 13, name=NAME, token=TOKEN, bot=BOT, caption=CAPTION)


async def test_a_userbot_that_is_not_logged_in_cannot_restore_a_caption(bot, account):
    noted_file(account)
    account.authorized = False
    with pytest.raises(UserbotError, match="not logged in any more"):
        await restored(bot)


async def test_a_channel_the_account_is_not_in_is_said_for_a_caption_too(bot, account):
    account.known = set()
    with pytest.raises(UserbotError):
        await restored(bot)
    assert account.requests == []
