"""The English-dub note: its words, the caption that has it, and where it is kept (for each channel of the channel post bot)."""
import json

import pytest

from bot import dubnote
from bot.db import DEFAULT_CAPTION, Database
from bot.dbflow import default_caption
from bot.dubnote import DUB_NOTE, KEY, NOTE_MARKER, Holder, Notes, decode, encode, episode_number, note_caption, note_html

NAME = "[S01E05] Tokyo Revengers [1080p].mkv"
TEXT = (
    "Only 1155 episodes are available in English dub as of now. When new English-dubbed episodes come out, they will be uploaded.\n\n"
    "The below 👇 episodes are Japanese with English sub"
)


@pytest.fixture
async def db(tmp_path):
    database = Database(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    await database.init()
    yield database
    await database.close()


# ---------------------------------------------------------------------------------------------------- the words
def test_the_note_says_how_many_episodes_are_dubbed():
    assert DUB_NOTE.format(episode=1155) == TEXT


def test_the_note_is_all_in_bold():
    assert note_html(1155) == f"<b>{TEXT}</b>"


def test_the_words_of_the_note_are_escaped_whatever_they_are(monkeypatch):
    monkeypatch.setattr(dubnote, "DUB_NOTE", "Only {episode} <episodes> & co")  # (the owner may change the words: a "<" or an "&" must not break the caption)
    assert note_html(5) == "<b>Only 5 &lt;episodes&gt; &amp; co</b>"


def test_telegram_reads_the_caption_as_the_name_in_bold_and_the_note_in_bold():
    html = pytest.importorskip("telethon.extensions.html")  # (what the userbot sends the caption through)
    text, entities = html.parse(note_caption(default_caption(NAME), 5))
    name, note = "[S01E05] Tokyo Revengers [1080p]", DUB_NOTE.format(episode=5)
    assert text == f"{name}\n\n{note}" and NOTE_MARKER in text  # (the marker is found in the text of the message, which is what the userbot looks at)

    def units(string):  # (Telegram counts in UTF-16 units: the emoji of the note is two)
        return len(string.encode("utf-16-le")) // 2

    assert [(type(e).__name__, e.offset, e.length) for e in entities] == [("MessageEntityBold", 0, units(name)), ("MessageEntityBold", units(name) + 2, units(note))]


def test_the_caption_of_a_file_with_a_long_name_fits_telegrams_limit():
    text = pytest.importorskip("telethon.extensions.html").parse(note_caption(default_caption("x" * 250 + ".mkv"), 1155))[0]
    assert len(text.encode("utf-16-le")) // 2 < 1024


def test_the_episode_is_written_as_a_plain_number():
    assert note_html(8).startswith("<b>Only 8 episodes are available") and "Only 0" not in note_html(8)


def test_the_caption_is_the_name_and_then_the_note_after_a_blank_line():
    assert note_caption("<b>Name</b>", 1155) == f"<b>Name</b>\n\n<b>{TEXT}</b>"


def test_the_caption_of_a_file_is_its_default_caption_and_the_note():
    default = default_caption(NAME)
    assert default == "<b>[S01E05] Tokyo Revengers [1080p]</b>" and DEFAULT_CAPTION == "<b>{filename}</b>"
    assert note_caption(default, 5).startswith(default + "\n\n<b>Only 5 episodes") and note_caption(default, 5).endswith("Japanese with English sub</b>")


def test_the_marker_is_what_every_caption_that_has_the_note_says():
    assert NOTE_MARKER == "episodes are available in English dub as of now"
    for episode in (1, 8, 1155, 99999):
        assert NOTE_MARKER in DUB_NOTE.format(episode=episode)


def test_a_default_caption_does_not_have_the_marker():
    assert NOTE_MARKER not in default_caption(NAME) and NOTE_MARKER not in default_caption("Only 5 episodes.mkv")


# ---------------------------------------------------------------------------------------------------- the number
@pytest.mark.parametrize(
    "text,want",
    [("08", 8), ("8", 8), ("1155", 1155), ("0", 0), ("007", 7), ("٣", 3), ("12.5", None), ("5-6", None), ("", None), (None, None), ("abc", None), ("²", None), (" 5", None)],
)
def test_the_number_of_an_episode(text, want):
    assert episode_number(text) == want


# ---------------------------------------------------------------------------------------------------- where it is
def test_the_place_of_the_note_is_told_by_season_and_episode():
    assert Holder(1, 1155).key == (1, 1155) and Holder(2, 1).key > Holder(1, 1155).key and Holder(1, 1156).key > Holder(1, 1155).key


def test_the_place_has_no_messages_to_start_with():
    holder = Holder(1, 5)
    assert holder.messages == [] and holder.stale == [] and holder == Holder(1, 5, [], [])
    assert Holder(1, 5).messages is not Holder(1, 5).messages  # (not one list for all of them)


def test_a_place_is_written_and_read_back():
    holder = Holder(2, 1155, [300, 250], [90])
    assert json.loads(encode(holder)) == {"season": 2, "episode": 1155, "messages": [300, 250], "stale": [90]}
    assert decode(encode(holder)) == holder


@pytest.mark.parametrize(
    "raw",
    [None, "", "not json", "[]", "5", '"x"', "null", '{"season": 1}', '{"episode": 5}', '{"season": "x", "episode": 2}', '{"season": 1, "episode": null}',
     '{"season": 1, "episode": 2, "messages": 5}', '{"season": 1, "episode": 2, "messages": ["a"]}', '{"season": 1, "episode": 2, "stale": 5}',
     '{"season": 1, "episode": 2, "stale": ["b"]}'],
)
def test_a_row_that_makes_no_sense_is_no_place(raw):
    assert decode(raw) is None


def test_a_place_without_messages_has_none():
    assert decode('{"season": 1, "episode": 2}') == Holder(1, 2, [], [])
    assert decode('{"season": 1, "episode": 2, "messages": null, "stale": null}') == Holder(1, 2, [], [])


def test_the_messages_of_a_place_are_numbers():
    assert decode('{"season": 1, "episode": 2, "messages": ["7", 8], "stale": ["9"]}') == Holder(1, 2, [7, 8], [9])


# ---------------------------------------------------------------------------------------------------- kept in memory
async def test_a_channel_with_no_note_has_no_place():
    assert await Notes().get(-1001) is None


async def test_the_place_is_kept_for_the_channel_it_was_put_for():
    notes = Notes()
    await notes.put(-1001, Holder(1, 1155, [300]))
    await notes.put(-1002, Holder(1, 20, [40, 30], [5]))
    assert await notes.get(-1001) == Holder(1, 1155, [300]) and await notes.get(-1002) == Holder(1, 20, [40, 30], [5])
    assert await notes.get(-1003) is None


async def test_a_new_place_replaces_the_old_one():
    notes = Notes()
    await notes.put(-1001, Holder(1, 1155, [300]))
    await notes.put(-1001, Holder(1, 1160, [305], [300]))
    assert await notes.get(-1001) == Holder(1, 1160, [305], [300])


async def test_what_is_read_is_not_what_was_put():
    notes = Notes()
    holder = Holder(1, 5, [9])
    await notes.put(-1001, holder)
    holder.messages.append(10)  # (changing it afterwards does not change what is kept)
    assert (await notes.get(-1001)).messages == [9]


async def test_two_notes_do_not_share_their_memory():
    first, second = Notes(), Notes()
    await first.put(-1001, Holder(1, 5))
    assert await second.get(-1001) is None


# ---------------------------------------------------------------------------------------------------- kept in the database
async def test_the_place_is_kept_in_the_database_under_the_key_of_the_channel(db):
    notes = Notes(db)
    await notes.put(-1001, Holder(1, 1155, [300], [90]))
    assert await db.kv_get(f"{KEY}-1001") == encode(Holder(1, 1155, [300], [90])) and KEY == "dubnote:"
    assert await notes.get(-1001) == Holder(1, 1155, [300], [90])


async def test_the_place_is_still_there_for_a_new_start_of_the_bot(db):
    await Notes(db).put(-1001, Holder(2, 7, [44]))
    other = Database(db.url)
    assert await Notes(other).get(-1001) == Holder(2, 7, [44])
    await other.close()


async def test_every_channel_has_its_own_row(db):
    notes = Notes(db)
    await notes.put(-1001, Holder(1, 1))
    await notes.put(-1002, Holder(1, 2))
    assert await notes.get(-1001) == Holder(1, 1) and await notes.get(-1002) == Holder(1, 2) and await notes.get(-1003) is None
    assert await db.kv_get("dubnote:-1001") is not None and await db.kv_get("dubnote:-1002") is not None


async def test_a_new_place_in_the_database_replaces_the_old_one(db):
    notes = Notes(db)
    await notes.put(-1001, Holder(1, 1155, [300]))
    await notes.put(-1001, Holder(1, 1160, [305]))
    assert await notes.get(-1001) == Holder(1, 1160, [305])


async def test_a_row_of_the_database_that_makes_no_sense_is_no_place(db):
    await db.kv_set("dubnote:-1001", "garbage")
    assert await Notes(db).get(-1001) is None


async def test_the_memory_is_not_used_when_there_is_a_database(db):
    notes = Notes(db)
    await notes.put(-1001, Holder(1, 5))
    assert notes._memory == {}
