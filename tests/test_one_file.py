"""A file that is sent alone gets a menu of what to do with it (a manual format, Autorename, tracks, check, ...).  Files that come
together, like a forwarded batch, are renamed with the auto format as always."""
import asyncio
import dataclasses
import time
from types import SimpleNamespace

import pytest

from bot import panels
from bot.app import FileEvent, Pending
from bot.config import ConfigError, load_config
from bot.queue import Job

from .appkit import (
    ADMIN_CFG, EPISODE, EPISODE_NEW, OWNER, STRANGER, WAIT, autofmt, click, data_of, edit_auto, ensure_auto, env_for, file_message, jpeg,
    only_the_picture_menu, queued, say, send, when_alone,
)
from .conftest import needs_ffmpeg
from .tgfakes import FakeMessage, button_rows

REAL_THUMB = [SimpleNamespace(type="m")]  # stands in for a PhotoSize
GONE = "I can't find that file any more."
BUSY = "Already working on it…"


# ---------------------------------------------------------------------------
# the setting
# ---------------------------------------------------------------------------


def config_with(tmp_path, **env):
    base = env_for(tmp_path)
    del base["SINGLE_FILE_WAIT"]  # (the tests have their own, or want the default)
    return load_config({**base, **env})


@pytest.mark.parametrize("value, seconds", [
    (None, 3.0), ("", 3.0), ("1.5", 1.5), ("5", 5.0), ("0", 0.0), ("off", 0.0), (" No ", 0.0), ("false", 0.0), ("-2", 0.0), ("600", 30.0),
])
def test_the_wait_for_a_second_file_is_three_seconds_unless_the_environment_says_otherwise(tmp_path, value, seconds):
    env = {} if value is None else {"SINGLE_FILE_WAIT": value}
    assert config_with(tmp_path, **env).single_file_wait == seconds


def test_a_wait_that_is_not_a_number_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="SINGLE_FILE_WAIT"):
        config_with(tmp_path, SINGLE_FILE_WAIT="soon")


# ---------------------------------------------------------------------------
# a file that comes alone, and files that come together
# ---------------------------------------------------------------------------


async def test_a_file_that_comes_alone_gets_a_menu_and_is_not_renamed(held):
    ev = await send(held)
    assert ev.out == [] and not held.app.queue.jobs and OWNER in held.app._lone  # a second file may still be on its way: it waits
    await when_alone(held)
    assert not held.app.queue.jobs and held.app._lone == {}
    (text, buttons, kw), = ev.out
    assert "What should I do with this file?" in text and f"<code>{EPISODE}</code> · 50.00 MB" in text
    assert kw["parse_mode"] == "html" and kw["link_preview"] is False
    assert data_of(buttons) == ["one:10:a", "one:10:t", "one:10:c", "one:10:i", "one:10:d", "one:10:e", "x:close"]
    assert all(len(data.encode()) <= 64 for data in data_of(buttons))  # Telegram's limit


async def test_the_menu_has_a_manual_rename_button_not_the_formats_and_names_the_auto_format(held):
    await held.db.create_format(OWNER, "Movies", template="{title}", kind="manual")
    await held.db.create_format(OWNER, "Anime", template="{title} - {episode}", kind="manual")
    await held.db.create_format(OWNER, "Extra", template="{title}", kind="auto")
    await ensure_auto(held.db)
    ev = await send(held)
    await when_alone(held)
    text, buttons, _kw = ev.out[0]
    assert "<b>Manual rename</b>: you choose one of your formats" in text and "renames it with <b>" in text
    assert button_rows(buttons) == [
        [("✋ Manual rename", "one:10:m"), ("🤖 Autorename", "one:10:a")],
        [("🎧 Tracks", "one:10:t"), ("🔎 Check", "one:10:c"), ("ℹ️ MediaInfo", "one:10:i")],
        [("📡 DC", "one:10:d"), ("🖼 Ethumb", "one:10:e")],
        [("✖ Close", "x:close")],
    ]
    assert not [data for data in data_of(buttons) if ":f:" in data] and all(len(data.encode()) <= 64 for data in data_of(buttons))


async def test_manual_rename_shows_the_formats_with_a_way_back_and_changes_nothing_else(held):
    movies = await held.db.create_format(OWNER, "Movies", template="{title}", kind="manual")
    anime = await held.db.create_format(OWNER, "Anime", template="{title} - {episode}", kind="manual")
    await held.db.create_format(OWNER, "Extra", template="{title}", kind="auto")
    ev = await send(held)
    await when_alone(held)
    cb = await click(held, OWNER, "one:10:m", msg_id=77)
    (text, buttons), = cb.edits
    assert "<b>Manual rename</b>" in text and f"<code>{EPISODE}</code> · 50.00 MB" in text and "Choose the format" in text
    assert button_rows(buttons) == [
        [("Movies", f"one:10:f:{movies['id']}"), ("Anime", f"one:10:f:{anime['id']}")],  # (the auto format is no manual one)
        [("◀ Back", "one:10:b"), ("✖ Close", "x:close")],
    ]
    assert cb.answers == [(None, False)] and not cb.deleted and not held.app.queue.jobs and held.client.sent == [] and len(ev.out) == 1


async def test_back_shows_the_menu_as_it_was(held):
    await held.db.create_format(OWNER, "Movies", template="{title}", kind="manual")
    await ensure_auto(held.db)
    ev = await send(held)
    await when_alone(held)
    await click(held, OWNER, "one:10:m", msg_id=77)
    cb = await click(held, OWNER, "one:10:b", msg_id=77)
    (text, buttons), = cb.edits
    assert (text, button_rows(buttons)) == (ev.out[0][0], button_rows(ev.out[0][1]))
    assert cb.answers == [(None, False)] and not cb.deleted and not held.app.queue.jobs


async def test_the_formats_can_be_opened_and_closed_again_and_again(ctx):
    await ctx.db.create_format(OWNER, "Movies", template="{title}", kind="manual")
    file_message(ctx)
    seen = []
    for data in ("one:10:m", "one:10:b", "one:10:m", "one:10:b"):
        cb = await click(ctx, OWNER, data, msg_id=77)
        seen.append("Choose the format" in cb.edits[-1][0])
    assert seen == [True, False, True, False] and not ctx.app.queue.jobs and ctx.app._doing == set()


async def test_the_menu_of_a_user_without_formats_has_no_manual_rename_button_and_opening_it_shows_the_menu_again(ctx):
    file_message(ctx)
    text, rows = await ctx.app._file_menu_panel(OWNER, ctx.client.messages[10])
    assert "no manual formats yet" in text and rows[0] == [("🤖 Autorename", "one:10:a")]
    cb = await click(ctx, OWNER, "one:10:m", msg_id=77)  # (an old menu, or the formats were all deleted since it was shown)
    shown, buttons = cb.edits[-1]
    assert (shown, button_rows(buttons)) == (text, rows) and cb.answers == [(None, False)] and not ctx.app.queue.jobs


def test_the_formats_are_two_in_a_row_with_back_and_close_below_and_the_names_are_safe():
    formats = [{"id": n, "name": f"F{n}"} for n in range(1, 6)]
    text, rows = panels.manual_menu("A <b>&</b> B.mkv", "1 MB", formats, 10)
    assert "<code>A &lt;b&gt;&amp;&lt;/b&gt; B.mkv</code> · 1 MB" in text
    assert [[data for _label, data in row] for row in rows] == [
        ["one:10:f:1", "one:10:f:2"], ["one:10:f:3", "one:10:f:4"], ["one:10:f:5"], ["one:10:b", "x:close"],
    ]


async def test_the_menu_is_not_shown_before_the_wait_is_over(held):
    held.app.cfg = dataclasses.replace(held.cfg, single_file_wait=0.4)
    ev = await send(held)
    await asyncio.sleep(0.1)  # a part of the wait: a second file could still come
    assert ev.out == [] and OWNER in held.app._lone and not held.app.queue.jobs
    await when_alone(held)
    assert len(ev.out) == 1 and "What should I do with this file?" in ev.texts[0]


async def test_a_second_file_that_comes_while_the_first_waits_makes_a_batch(held):
    held.app.cfg = dataclasses.replace(held.cfg, single_file_wait=0.4)
    first = await send(held, "A.mkv", 10)
    await asyncio.sleep(0.1)
    second = await send(held, "B.mkv", 11)
    assert queued(held) == [10, 11] and held.app._lone == {}
    await asyncio.sleep(0.5)  # (what was left of the first file's wait: no menu comes)
    assert len(first.out) == 1 and len(second.out) == 1 and "Queued" in first.texts[0]


async def test_the_menu_shows_the_names_safely(held):
    await held.db.create_format(OWNER, "Tom & <Jerry>", template="{title}", kind="auto")
    ev = await send(held, "A <b>&</b> B.mkv", 10)
    await when_alone(held)
    text = ev.out[0][0]
    assert "<code>A &lt;b&gt;&amp;&lt;/b&gt; B.mkv</code>" in text and "<b>Tom &amp; &lt;Jerry&gt;</b>" in text


async def test_the_menu_says_so_when_there_are_no_manual_formats(held):
    ev = await send(held)
    await when_alone(held)
    text, buttons, _kw = ev.out[0]
    assert "no manual formats yet" in text and "default template" in text
    assert not [data for data in data_of(buttons) if ":f:" in data]


async def test_two_files_that_come_together_are_renamed_at_once_without_a_menu(held):
    first = await send(held, "A - 01.mkv", 10)
    assert not held.app.queue.jobs  # the first waits to see whether more are coming
    second = await send(held, "B - 02.mkv", 11)
    assert queued(held) == [10, 11] and held.app._lone == {}
    assert "Queued" in first.texts[0] and "Queued" in second.texts[0]
    await asyncio.sleep(WAIT * 3)  # the first one's wait is long over: no menu comes after all
    assert len(first.out) == 1 and len(second.out) == 1 and queued(held) == [10, 11]
    assert [job.fmt for job in held.app.queue.jobs.values()] == [None, None]


async def test_a_forwarded_batch_is_renamed_in_full(held):
    for n in range(5):
        await send(held, f"Show - {n + 1:02d}.mkv", 10 + n)
    assert queued(held) == [10, 11, 12, 13, 14] and held.app._lone == {}
    await asyncio.sleep(WAIT * 3)
    assert queued(held) == [10, 11, 12, 13, 14]


async def test_files_that_arrive_at_the_same_moment_are_all_renamed_and_none_is_lost(held):
    await asyncio.gather(*(send(held, f"Show - {n + 1:02d}.mkv", 10 + n) for n in range(6)))
    assert queued(held) == [10, 11, 12, 13, 14, 15] and held.app._lone == {}
    await asyncio.sleep(WAIT * 3)
    assert queued(held) == [10, 11, 12, 13, 14, 15]
    assert [job.file_name for job in held.app.queue.for_user(OWNER)] == [f"Show - {n:02d}.mkv" for n in range(1, 7)]


async def test_a_batch_goes_on_while_its_files_come_less_than_the_wait_apart(held):
    held.app.cfg = dataclasses.replace(held.cfg, single_file_wait=0.6)
    await send(held, "A.mkv", 10)
    await send(held, "B.mkv", 11)  # that makes a batch ...
    await asyncio.sleep(0.15)
    await send(held, "C.mkv", 12)  # ... which goes on: each of these comes less than the wait after the one before
    await asyncio.sleep(0.15)
    await send(held, "D.mkv", 13)
    assert queued(held) == [10, 11, 12, 13] and held.app._lone == {}
    await asyncio.sleep(0.7)  # the batch is over now
    alone = await send(held, "E.mkv", 14)
    assert OWNER in held.app._lone and queued(held) == [10, 11, 12, 13]  # a file that comes after it is a lone file again
    await when_alone(held)
    assert "What should I do with this file?" in alone.texts[0]


async def test_the_files_of_an_album_are_renamed_at_once(held):
    first = await send(held, "A.mkv", 10, album=77)
    assert queued(held) == [10] and held.app._lone == {} and "Queued" in first.texts[0]
    await send(held, "B.mkv", 11, album=77)
    assert queued(held) == [10, 11]


async def test_each_lone_file_gets_its_own_menu(held):
    one = await send(held, "A.mkv", 10)
    await when_alone(held)
    two = await send(held, "B.mkv", 20)
    await when_alone(held)
    assert "one:10:a" in data_of(one.out[0][1]) and "one:20:a" in data_of(two.out[0][1])
    assert len(one.out) == len(two.out) == 1 and not held.app.queue.jobs


async def test_the_wait_is_kept_for_each_user(held):
    mine = await send(held, "A.mkv", 10, uid=OWNER)
    theirs = await send(held, "B.mkv", 11, uid=ADMIN_CFG)
    assert not held.app.queue.jobs  # two people who send a file each have not sent a batch
    await asyncio.gather(*(held.app._lone[uid][1] for uid in (OWNER, ADMIN_CFG)))  # (both waits run at the same time)
    assert "one:10:a" in data_of(mine.out[0][1]) and "one:11:a" in data_of(theirs.out[0][1]) and not held.app.queue.jobs


async def test_with_no_wait_every_file_is_renamed_at_once(ctx):
    ev = await send(ctx)
    assert queued(ctx) == [10] and ctx.app._lone == {} and "Queued" in ev.texts[0]


async def test_a_strangers_file_is_not_held(held):
    ev = await send(held, uid=STRANGER)
    assert ev.out == [] and held.app._lone == {} and not held.app.queue.jobs


async def test_when_the_first_file_of_a_batch_cannot_be_queued_the_user_is_told_and_the_second_goes_on(held, monkeypatch):
    real = held.app._auto_rename

    async def flaky(event):
        if event.id == 10:
            raise RuntimeError("boom")
        await real(event)

    monkeypatch.setattr(held.app, "_auto_rename", flaky)
    first = await send(held, "A.mkv", 10)
    second = await send(held, "B.mkv", 11)
    assert first.texts == ["⚠️ Something went wrong. Please try again."]
    assert queued(held) == [11] and "Queued" in second.texts[0]


async def test_when_the_menu_cannot_be_shown_the_user_is_told(held, monkeypatch):
    async def broken(event):
        raise RuntimeError("boom")

    monkeypatch.setattr(held.app, "_file_menu", broken)
    ev = await send(held)
    await when_alone(held)
    assert ev.texts == ["⚠️ Something went wrong. Please try again."] and held.app._lone == {}


# ---------------------------------------------------------------------------
# files that something else is waiting for are not lone files
# ---------------------------------------------------------------------------


async def test_a_file_that_a_rename_session_waits_for_is_renamed_at_once(held):
    fmt = await held.db.create_format(OWNER, "Movies", template="One Piece - E{episode}", kind="manual")
    await click(held, OWNER, f"rn:p:{fmt['id']}")
    await send(held, "1147 - One Piece.mkv", 10)
    (job,) = held.app.queue.jobs.values()
    assert job.fmt["id"] == fmt["id"] and job.new_name == "One Piece - E1147.mkv" and held.app._lone == {}


async def test_files_for_a_sequence_are_collected_not_held(held):
    await say(held, OWNER, "/sequence")
    await send(held, "A - 01.mkv", 10)
    assert held.app._lone == {} and not held.app.queue.jobs and len(held.app._mode(OWNER, "sequence").data.items) == 1


async def test_a_file_that_ethumb_waits_for_gets_its_thumbnail_not_a_menu(held):
    held.client.thumb_data[10] = jpeg((320, 180))
    await say(held, OWNER, "/ethumb")
    ev = await send(held, "Episode 01.mp4", 10, thumbs=REAL_THUMB)
    assert held.app._lone == {} and ev.texts == ["🖼 Extracting the thumbnail…"] and len(held.client.files) == 1


async def test_a_file_with_the_mediainfo_command_as_its_caption_is_for_mediainfo(held, monkeypatch):
    seen = []

    async def stub(event, target, own):
        seen.append((target.id, own))

    monkeypatch.setattr(held.app, "_show_mediainfo", stub)
    await send(held, caption="/mediainfo")
    assert seen == [(10, True)] and held.app._lone == {} and not held.app.queue.jobs


async def test_the_files_that_come_after_a_one_file_command_are_skipped_not_held(held):
    held.client.thumb_data[10] = jpeg((320, 180))
    await say(held, OWNER, "/ethumb")
    await send(held, "A.mp4", 10, thumbs=REAL_THUMB)
    second = await send(held, "B.mp4", 11)
    assert "handles one file at a time" in second.texts[0] and held.app._lone == {}
    third = await send(held, "C.mp4", 12)
    assert third.out == [] and held.app._lone == {} and not held.app.queue.jobs


# ---------------------------------------------------------------------------
# the buttons of the menu: rename
# ---------------------------------------------------------------------------


async def test_the_buttons_of_the_menu_that_was_shown_work(held):
    fmt = await held.db.create_format(OWNER, "Movies", template="{title} E{episode}", kind="manual")
    ev = await send(held)
    await when_alone(held)
    assert "one:10:m" in data_of(ev.out[0][1])  # the button of the formats, as it was shown
    shown = await click(held, OWNER, "one:10:m", msg_id=77)
    (rename,) = [data for data in data_of(shown.edits[-1][1]) if data.startswith("one:10:f:")]  # the button of the format, as it was shown
    cb = await click(held, OWNER, rename, msg_id=77)
    (job,) = held.app.queue.jobs.values()
    assert rename == f"one:10:f:{fmt['id']}" and job.fmt["id"] == fmt["id"] and job.msg_id == 10 and cb.deleted


async def test_autorename_renames_the_file_with_the_auto_format_and_takes_the_menu_away(ctx):
    await edit_auto(ctx, template="One Piece - E{episode}")
    auto = await autofmt(ctx)
    file_message(ctx, "1147 - One Piece [Dual] 720p.mkv", 10)
    cb = await click(ctx, OWNER, "one:10:a", msg_id=77)
    (job,) = ctx.app.queue.jobs.values()
    assert job.fmt["id"] == auto["id"] and job.new_name == "One Piece - E1147.mkv"
    assert (job.user_id, job.chat_id, job.msg_id, job.order) == (OWNER, OWNER, 10, 10)
    assert cb.toasts == ["Format: Default"] and cb.deleted
    (chat, text, kw), = ctx.client.sent  # the "Queued" message is a reply to the file, not to the menu
    assert chat == OWNER and "Queued" in text and "Auto format: <b>Default</b>" in text and kw["reply_to"] == 10
    assert job.status_msg.id == 2001


async def test_autorename_without_an_auto_format_uses_the_default_template(ctx):
    file_message(ctx, EPISODE, 10)
    cb = await click(ctx, OWNER, "one:10:a")
    (job,) = ctx.app.queue.jobs.values()
    assert job.fmt is None and job.new_name == EPISODE_NEW and cb.toasts == ["Autorename"] and cb.deleted


async def test_a_manual_format_button_renames_the_file_with_that_format(ctx):
    fmt = await ctx.db.create_format(OWNER, "Movies", template="One Piece - E{episode} [{quality}]", kind="manual")
    file_message(ctx, "1147 - One Piece [Dual] 720p.mkv", 10)
    cb = await click(ctx, OWNER, f"one:10:f:{fmt['id']}", msg_id=77)
    (job,) = ctx.app.queue.jobs.values()
    assert job.fmt["id"] == fmt["id"] and job.fmt["kind"] == "manual" and job.new_name == "One Piece - E1147 [720p].mkv"
    assert cb.toasts == ["Format: Movies"] and cb.deleted
    assert "Format: <b>Movies</b>" in ctx.client.sent[0][1] and ctx.client.sent[0][2]["reply_to"] == 10


async def test_a_button_of_a_format_that_was_deleted_shows_the_formats_again(ctx):
    kept = await ctx.db.create_format(OWNER, "Kept", template="{title}", kind="manual")
    gone = await ctx.db.create_format(OWNER, "Gone", template="{title}", kind="manual")
    file_message(ctx)
    await ctx.db.delete_format(OWNER, gone["id"])
    cb = await click(ctx, OWNER, f"one:10:f:{gone['id']}", msg_id=77)
    assert not ctx.app.queue.jobs and not cb.deleted and cb.alerts == ["That format no longer exists."]
    text, buttons = cb.edits[-1]
    assert "Choose the format" in text
    assert f"one:10:f:{kept['id']}" in data_of(buttons) and f"one:10:f:{gone['id']}" not in data_of(buttons) and "one:10:b" in data_of(buttons)


async def test_when_the_last_format_was_deleted_the_menu_comes_again_without_manual_rename(ctx):
    gone = await ctx.db.create_format(OWNER, "Gone", template="{title}", kind="manual")
    file_message(ctx)
    await ctx.db.delete_format(OWNER, gone["id"])
    cb = await click(ctx, OWNER, f"one:10:f:{gone['id']}", msg_id=77)
    text, buttons = cb.edits[-1]
    assert cb.alerts == ["That format no longer exists."] and not ctx.app.queue.jobs
    assert "What should I do with this file?" in text and "no manual formats yet" in text
    assert data_of(buttons)[0] == "one:10:a" and "one:10:m" not in data_of(buttons)


async def test_an_auto_format_is_not_a_manual_format(ctx):
    auto = await ensure_auto(ctx.db)
    file_message(ctx)
    cb = await click(ctx, OWNER, f"one:10:f:{auto['id']}")
    assert not ctx.app.queue.jobs and cb.alerts == ["That format no longer exists."]


async def test_someone_elses_format_is_not_there_for_you(ctx):
    theirs = await ctx.db.create_format(ADMIN_CFG, "Theirs", template="{title}", kind="manual")
    file_message(ctx)
    cb = await click(ctx, OWNER, f"one:10:f:{theirs['id']}")
    assert not ctx.app.queue.jobs and cb.alerts == ["That format no longer exists."]


async def test_buttons_of_a_file_that_is_gone_say_so_and_take_the_menu_away(ctx):
    ctx.client.messages[5] = FakeMessage("just words", mid=5)  # (a message that is no file)
    for data in ("one:404:a", "one:5:a", "one:404:c", "one:5:t", "one:404:m", "one:5:m", "one:404:b", "one:5:b"):
        cb = await click(ctx, OWNER, data, msg_id=77)
        assert cb.alerts == [GONE] and cb.deleted, data
    assert not ctx.app.queue.jobs and ctx.client.sent == []


@pytest.mark.parametrize("data", [
    "one", "one:", "one:abc:a", "one:10", "one:10:x", "one:10:f", "one:10:f:abc", "one:10:f:1:2", "one:-3:a", "one:10:A", "one:10:M",
    "one:10:B", "one:10:mm", "one:abc:m", "one:-3:b",
])
async def test_a_button_with_nonsense_data_does_nothing(ctx, data):
    file_message(ctx)
    cb = await click(ctx, OWNER, data)
    assert cb.answers == [(None, False)] and cb.edits == [] and not cb.deleted
    assert not ctx.app.queue.jobs and ctx.client.sent == [] and ctx.client.files == []


async def test_two_quick_taps_rename_the_file_once(ctx):
    one = await ctx.db.create_format(OWNER, "One", template="{title} one", kind="manual")
    two = await ctx.db.create_format(OWNER, "Two", template="{title} two", kind="manual")
    file_message(ctx)
    first, second = await asyncio.gather(
        click(ctx, OWNER, f"one:10:f:{one['id']}", msg_id=77), click(ctx, OWNER, f"one:10:f:{two['id']}", msg_id=77),
    )
    assert len(ctx.app.queue.jobs) == 1 and len(ctx.client.sent) == 1
    assert sorted(first.toasts + second.toasts) == sorted([BUSY, f"Format: {'One' if first.toasts != [BUSY] else 'Two'}"])
    assert ctx.app._doing == set()  # (the guard is let go of)


async def test_autorename_and_a_format_tapped_together_rename_the_file_once(ctx):
    fmt = await ctx.db.create_format(OWNER, "One", template="{title} one", kind="manual")
    file_message(ctx)
    first, second = await asyncio.gather(click(ctx, OWNER, "one:10:a", msg_id=77), click(ctx, OWNER, f"one:10:f:{fmt['id']}", msg_id=77))
    assert len(ctx.app.queue.jobs) == 1 and (first.toasts + second.toasts).count(BUSY) == 1


async def test_files_picked_from_their_menus_in_any_order_are_renamed_in_the_order_they_were_sent(ctx):
    file_message(ctx, "A - 01.mkv", 10)
    file_message(ctx, "B - 02.mkv", 20)
    await click(ctx, OWNER, "one:20:a")
    await click(ctx, OWNER, "one:10:a")
    assert [job.file_name for job in ctx.app.queue.for_user(OWNER)] == ["A - 01.mkv", "B - 02.mkv"]
    assert sorted(job.order for job in ctx.app.queue.jobs.values()) == [10, 20]


async def test_a_stranger_cannot_use_the_buttons(ctx):
    file_message(ctx, uid=STRANGER)
    for data in ("one:10:a", "one:10:m", "one:10:b"):
        cb = await click(ctx, STRANGER, data)
        assert not ctx.app.queue.jobs and cb.edits == [] and not cb.deleted and ctx.client.sent[-1][0] != STRANGER, data


@pytest.mark.parametrize("data", ["one:10:c", "one:10:m", "one:10:b"])
async def test_tapping_a_button_leaves_a_prompt_that_was_open(ctx, data):
    ctx.app.pending[OWNER] = Pending(kind="img:resize", chat_id=OWNER, msg_id=5, back="", is_photo=False, expires=time.time() + 100)
    file_message(ctx)
    await click(ctx, OWNER, data)
    assert OWNER not in ctx.app.pending


# ---------------------------------------------------------------------------
# the buttons of the menu: tracks, check, mediainfo, dc, ethumb (the menu stays, what comes back is a reply to the file)
# ---------------------------------------------------------------------------


async def test_what_the_bot_says_about_a_file_from_a_menu_is_a_reply_to_the_file(ctx):
    message = file_message(ctx, mid=10)
    event = FileEvent(ctx.client, message)
    await event.respond("one")
    await event.respond("two", reply_to=3)
    await event.reply("three")
    assert [kw["reply_to"] for _chat, _text, kw in ctx.client.sent] == [10, 3, 10]
    assert (event.id, event.chat_id, event.sender_id, event.is_private) == (10, OWNER, OWNER, True)


async def test_the_check_button_shows_what_is_read_from_the_file_and_the_menu_stays(ctx):
    file_message(ctx, "[S01 E02] Dragon Ball Super Beerus [1080p].mkv", 10)
    cb = await click(ctx, OWNER, "one:10:c", msg_id=77)
    assert not cb.deleted and cb.edits == [] and cb.answers == [(None, False)]  # (the button stops spinning)
    (chat, text, kw), = ctx.client.sent
    assert chat == OWNER and kw["reply_to"] == 10 and "Dragon Ball Super Beerus" in text and kw["parse_mode"] == "html"


async def test_the_dc_button_tells_where_the_file_is_stored(ctx):
    message = file_message(ctx, "Episode 05.mkv", 10)
    message.document.dc_id = 4
    cb = await click(ctx, OWNER, "one:10:d", msg_id=77)
    (chat, text, kw), = ctx.client.sent
    assert text == "<b>📡 Data center</b>\n◈ <b>File</b> ▸ DC 4 · Amsterdam\n◈ <b>Bot</b> ▸ DC 1 · Miami" and kw["reply_to"] == 10
    assert not cb.deleted


async def test_the_ethumb_button_sends_the_thumbnail_of_the_file(ctx):
    ctx.client.thumb_data[10] = jpeg((320, 180))
    file_message(ctx, "Episode 01.mp4", 10, thumbs=REAL_THUMB)
    cb = await click(ctx, OWNER, "one:10:e", msg_id=77)
    assert not cb.deleted
    (_chat, status, kw), = ctx.client.sent
    assert status == "🖼 Extracting the thumbnail…" and kw["reply_to"] == 10
    (entity, _file, file_kw), = ctx.client.files
    assert entity == OWNER and "Thumbnail of <b>Episode 01.mp4</b>" in file_kw["caption"]
    assert (OWNER, [2001]) in ctx.client.deleted  # the "Extracting…" message goes


@needs_ffmpeg
async def test_the_tracks_button_lists_the_tracks_of_the_file(ctx, media_dir):
    sample = media_dir / "sample.mkv"
    ctx.client.file_data[10] = sample.read_bytes()
    file_message(ctx, "Show.mkv", 10, size=sample.stat().st_size)
    cb = await click(ctx, OWNER, "one:10:t", msg_id=77)
    assert not cb.deleted
    (_chat, status, kw), = ctx.client.sent
    assert status == "🔎 Reading the tracks…" and kw["reply_to"] == 10
    (message, report, _kw), = ctx.client.edited
    assert message.id == 2001 and "Show.mkv" in report and "Audio" in report and "Subtitles" in report


async def test_the_mediainfo_button_gives_the_file_to_mediainfo(ctx, monkeypatch):
    seen = []

    async def stub(event, target, own):
        seen.append((type(event), event.id, target.id, own))

    monkeypatch.setattr(ctx.app, "_show_mediainfo", stub)
    file_message(ctx)
    cb = await click(ctx, OWNER, "one:10:i", msg_id=77)
    assert seen == [(FileEvent, 10, 10, False)] and not cb.deleted


async def test_a_tool_button_that_is_tapped_twice_runs_once_and_can_be_used_again_afterwards(ctx, monkeypatch):
    gate, runs = asyncio.Event(), []

    async def slow(event, reply):
        runs.append(reply.id)
        await gate.wait()

    monkeypatch.setattr(ctx.app, "_show_check", slow)
    file_message(ctx)
    first = asyncio.ensure_future(click(ctx, OWNER, "one:10:c"))
    await asyncio.sleep(0.02)
    second = await click(ctx, OWNER, "one:10:c")
    assert second.toasts == [BUSY] and runs == [10]
    gate.set()
    await first
    await click(ctx, OWNER, "one:10:c")  # it is done: it can be asked again
    assert runs == [10, 10]


# ---------------------------------------------------------------------------
# a single file that comes while one chosen for Autorename is still queued or being renamed: no menu, it joins it
# ---------------------------------------------------------------------------

THIS_FILE = "What should I do with this file?"


async def autorenamed(held, name="1147 - One Piece [Dual] 720p.mkv", mid=10):
    """A single file is sent, gets its menu, and the user taps Autorename."""
    await send(held, name, mid)
    await when_alone(held)
    await click(held, OWNER, f"one:{mid}:a", msg_id=77)


def job_of(held, mid):
    (job,) = [job for job in held.app.queue.jobs.values() if job.msg_id == mid]
    return job


async def test_a_single_file_that_comes_while_the_autorenamed_one_is_still_there_is_queued_at_once(held):
    await edit_auto(held, template="One Piece - E{episode}")
    auto = await autofmt(held)
    await autorenamed(held)
    assert queued(held) == [10] and job_of(held, 10).one_by_one
    second = await send(held, "1148 - One Piece [Dual] 720p.mkv", 11)
    assert held.app._lone == {} and queued(held) == [10, 11]  # at once: it does not wait to see whether more are coming, and gets no menu
    (text, _buttons, _kw), = second.out
    assert "Queued" in text and "Auto format: <b>Default</b>" in text
    job = job_of(held, 11)
    assert job.fmt["id"] == auto["id"] and job.new_name == "One Piece - E1148.mkv" and job.one_by_one and (job.user_id, job.chat_id) == (OWNER, OWNER)
    third = await send(held, "1149 - One Piece [Dual] 720p.mkv", 12)  # and so does the next one
    assert queued(held) == [10, 11, 12] and held.app._lone == {} and "Queued" in third.texts[0] and job_of(held, 12).one_by_one


async def test_it_goes_on_while_any_of_those_files_is_left(held):
    await autorenamed(held)
    await send(held, "B.mkv", 11)
    held.app.queue.jobs.pop(job_of(held, 10).id)  # the first is done, the second is not
    await asyncio.sleep(WAIT * 3)
    third = await send(held, "C.mkv", 12)
    assert queued(held) == [11, 12] and held.app._lone == {} and "Queued" in third.texts[0]


async def test_the_menu_is_back_when_they_are_all_done(held):
    await autorenamed(held)
    await send(held, "B.mkv", 11)
    held.app.queue.jobs.clear()  # both are done
    await asyncio.sleep(WAIT * 3)
    again = await send(held, "C.mkv", 12)
    assert OWNER in held.app._lone and queued(held) == [] and again.out == []  # it waits for a second file again
    await when_alone(held)
    assert THIS_FILE in again.texts[0] and queued(held) == []


def test_a_job_is_no_part_of_it_unless_it_is_marked():
    job = Job(id=1, user_id=OWNER, chat_id=OWNER, msg_id=10, file_name="a.mkv", size=1, new_name="a.mkv", fmt=None, status_msg=None)
    assert job.one_by_one is False


async def test_a_cancelled_autorename_ends_it(held):
    await autorenamed(held)
    assert held.app.queue.cancel(job_of(held, 10).id, OWNER)
    ev = await send(held, "B.mkv", 11)
    assert OWNER in held.app._lone and queued(held) == []
    await when_alone(held)
    assert THIS_FILE in ev.texts[0]


async def test_a_manual_rename_does_not_start_it(held):
    fmt = await held.db.create_format(OWNER, "Movies", template="{title} E{episode}", kind="manual")
    await send(held, "A.mkv", 10)
    await when_alone(held)
    await click(held, OWNER, f"one:10:f:{fmt['id']}", msg_id=77)
    assert queued(held) == [10] and not job_of(held, 10).one_by_one
    ev = await send(held, "B.mkv", 11)  # the next file may want another format: it gets its menu
    assert OWNER in held.app._lone and queued(held) == [10]
    await when_alone(held)
    assert THIS_FILE in ev.texts[0]


async def test_files_that_come_together_do_not_start_it_either(held):
    await send(held, "A.mkv", 10)
    await send(held, "B.mkv", 11)  # a batch: renamed with the auto format, as always
    assert queued(held) == [10, 11] and not any(job.one_by_one for job in held.app.queue.jobs.values())
    await asyncio.sleep(WAIT * 3)
    ev = await send(held, "C.mkv", 12)
    assert OWNER in held.app._lone and queued(held) == [10, 11]
    await when_alone(held)
    assert THIS_FILE in ev.texts[0]


async def test_a_picture_that_comes_during_it_still_gets_its_menu(held):
    await autorenamed(held)
    ev = await send(held, "poster.png", 11, size=300 * 1024, mime="image/png", video=False)
    assert OWNER in held.app._lone and queued(held) == [10]
    await when_alone(held)
    assert only_the_picture_menu(ev)


async def test_it_is_kept_for_each_user(held):
    await autorenamed(held)
    ev = await send(held, "B.mkv", 11, uid=ADMIN_CFG)
    assert ADMIN_CFG in held.app._lone and queued(held) == [10]  # the file of another user is no part of it
    await when_alone(held, ADMIN_CFG)
    assert THIS_FILE in ev.texts[0]


async def test_a_file_that_a_rename_session_waits_for_is_renamed_with_its_format(held):
    await autorenamed(held)
    fmt = await held.db.create_format(OWNER, "Movies", template="One Piece - E{episode}", kind="manual")
    await click(held, OWNER, f"rn:p:{fmt['id']}")
    await send(held, "1148 - One Piece [Dual] 720p.mkv", 11)
    job = job_of(held, 11)
    assert job.fmt["id"] == fmt["id"] and not job.one_by_one and queued(held) == [10, 11]


async def test_what_else_is_in_the_queue_does_not_matter(held):
    fmt = await held.db.create_format(OWNER, "Movies", template="{title} E{episode}", kind="manual")
    await send(held, "A.mkv", 10)
    await when_alone(held)
    await click(held, OWNER, f"one:10:f:{fmt['id']}", msg_id=77)  # a manual rename first, then a file for Autorename
    await autorenamed(held, "B.mkv", 11)
    assert queued(held) == [10, 11] and not job_of(held, 10).one_by_one and job_of(held, 11).one_by_one
    await asyncio.sleep(WAIT * 3)
    third = await send(held, "C.mkv", 12)
    assert queued(held) == [10, 11, 12] and held.app._lone == {} and "Queued" in third.texts[0] and job_of(held, 12).one_by_one
