"""A picture that is sent to the bot gets a menu: Set thumbnail (for an auto or a manual format), Size and Resize.  What is done is shown,
and what is left to do stays on the buttons."""
import io
import time

import pytest
from PIL import Image

from bot import panels
from bot.app import RESIZE_MAX_SIDE
from bot.panels import Picture

from .appkit import (
    ADMIN_CFG, OWNER, STRANGER, click, data_of, ensure_auto, file_message, jpeg, only_the_picture_menu, queued, say, send, when_alone,
)
from .tgfakes import FakeEvent, FakeMessage, dispatch, flat_buttons

FULL_HD = (1920, 1080)
RESIZED = 3001  # the id that the fake client gives the first file the bot sends
MENU = "What should I do with this picture?"
SIZE_TEXT = "Dimension Of This Image Is\n<code>1920 x 1080</code>"


def picture(ctx, mid=50, data=None, uid=OWNER):
    """A photo that somebody sent: Telegram gives it whole."""
    ctx.client.media[mid] = data if data is not None else jpeg(FULL_HD)
    message = FakeMessage("", photo=True, mid=mid)
    message.sender_id = message.chat_id = uid
    ctx.client.messages[mid] = message
    return message


async def send_photo(ctx, mid=50, uid=OWNER, caption=""):
    message = picture(ctx, mid, uid=uid)
    message.raw_text = message.message = message.text = caption
    ev = FakeEvent(uid, message=message)
    await dispatch(ctx.client, ev)
    return ev


def the_resized_picture(ctx):
    """The photo the bot sent back, as it is in the chat: a message that a button can be on and that can be read again."""
    (_chat, file, kw), = ctx.client.files
    ctx.client.messages[RESIZED] = FakeMessage("", photo=True, mid=RESIZED)
    ctx.client.media[RESIZED] = file.getvalue()
    return Image.open(io.BytesIO(file.getvalue())), kw


# ---------------------------------------------------------------------------
# what was done with a picture rides in the buttons
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("picture_state, code", [
    (Picture(), "-"),
    (Picture(size=(1920, 1080)), "s1920x1080"),
    (Picture(thumb=7), "t7"),
    (Picture(resized=True), "r"),
    (Picture(size=(640, 480), thumb=12), "s640x480t12"),
    (Picture(thumb=12, resized=True), "t12r"),
    (Picture(size=(1, 1), thumb=3, resized=True), "s1x1t3r"),
    (Picture(thumb=123456), "t123456"),  # (the ids of formats go up: they are numbered for everybody)
    (Picture(size=(12000, 8000), thumb=45678, resized=True), "s12000x8000t45678r"),
])
def test_what_was_done_with_a_picture_is_written_in_a_short_code_and_read_back(picture_state, code):
    assert picture_state.code == code
    assert Picture.parse(code) == picture_state


@pytest.mark.parametrize("code", ["", "x", "s10", "s10x", "t", "tx", "rr", "r1", "t1s1x1", "1920x1080", "s1x1t1rx", "S1x1", "s-1x5"])
def test_a_code_that_is_not_one_means_nothing_was_done(code):
    assert Picture.parse(code) == Picture()


def test_the_menu_of_a_new_picture_has_set_thumbnail_size_and_resize():
    text, rows = panels.image_menu(50, Picture())
    assert MENU in text
    assert rows == [[("🖼 Set thumbnail", "im:50:t:-"), ("📐 Size", "im:50:s:-"), ("↔️ Resize", "im:50:r:-")], [("✖ Close", "x:close")]]


def test_after_size_the_other_two_options_are_left_and_the_size_is_shown():
    text, rows = panels.image_menu(50, Picture(size=(1920, 1080)))
    assert text == SIZE_TEXT
    assert [data for row in rows for _label, data in row] == ["im:50:t:s1920x1080", "im:50:r:s1920x1080", "x:close"]


def test_after_set_thumbnail_the_other_two_options_are_left_and_the_format_is_named():
    text, rows = panels.image_menu(50, Picture(thumb=7), "Movies & Co")
    assert text == "✅ Thumbnail saved for <b>Movies &amp; Co</b>."
    assert [data for row in rows for _label, data in row] == ["im:50:s:t7", "im:50:r:t7", "x:close"]
    assert panels.image_menu(50, Picture(thumb=7))[0] == "✅ Thumbnail saved."  # (the format has been deleted since)


def test_when_both_were_done_only_resize_is_left():
    text, rows = panels.image_menu(50, Picture(size=(1920, 1080), thumb=7), "Movies")
    assert text == SIZE_TEXT + "\n\n✅ Thumbnail saved for <b>Movies</b>."
    assert [data for row in rows for _label, data in row] == ["im:50:r:s1920x1080t7", "x:close"]


def test_a_picture_that_resize_made_has_only_set_thumbnail():
    text, rows = panels.image_menu(50, Picture(resized=True))
    assert [data for row in rows for _label, data in row] == ["im:50:t:r", "x:close"]
    assert [data for row in panels.resized_buttons() for _label, data in row] == ["im:0:t:r"]  # 0: the message the button is on
    assert [data for row in panels.image_menu(50, Picture(resized=True, thumb=7))[1] for _l, data in row] == ["x:close"]


def test_every_button_fits_telegrams_limit_even_with_the_biggest_numbers():
    big = Picture(size=(99999, 99999), thumb=999_999_999, resized=True)
    formats = [{"id": 999_999_999, "name": "x" * 60}]
    target = 10 ** 12
    every = [
        panels.image_menu(target, Picture(size=(99999, 99999), thumb=999_999_999))[1], panels.image_menu(target, big)[1],
        panels.thumb_kind_menu(target, big)[1], panels.thumb_format_menu(target, big, "manual", formats)[1],
        panels.resize_prompt(target, big, RESIZE_MAX_SIDE)[1], panels.file_menu("x" * 300, "1 GB", formats * 4, formats[0], target)[1],
        panels.manual_menu("x" * 300, "1 GB", formats * 4, target)[1],
    ]
    for rows in every:
        for row in rows:
            for _label, data in row:
                assert len(data.encode()) <= 64, data


def test_the_thumbnail_questions_have_a_way_back_except_on_a_picture_that_resize_made():
    _text, rows = panels.thumb_kind_menu(50, Picture(size=(10, 10)))
    assert [data for row in rows for _l, data in row] == ["im:50:k:s10x10:auto", "im:50:k:s10x10:manual", "im:50:b:s10x10", "x:close"]
    _text, rows = panels.thumb_kind_menu(3001, Picture(resized=True))
    assert [data for row in rows for _l, data in row] == ["im:3001:k:r:auto", "im:3001:k:r:manual", "x:close"]
    formats = [{"id": 4, "name": "One"}, {"id": 9, "name": "Two"}]
    text, rows = panels.thumb_format_menu(50, Picture(), "auto", formats, active_id=9)
    assert [(label, data) for row in rows for label, data in row] == [
        ("One", "im:50:f:-:4"), ("Two ✅", "im:50:f:-:9"), ("◀ Back", "im:50:t:-"), ("✖ Close", "x:close"),
    ]
    assert "marked ✅ is in use" in text
    text, rows = panels.thumb_format_menu(50, Picture(), "manual", [])
    assert "no manual formats yet" in text and [data for row in rows for _l, data in row] == ["im:50:t:-", "x:close"]


# ---------------------------------------------------------------------------
# a picture arrives
# ---------------------------------------------------------------------------


async def test_a_photo_gets_the_menu(ctx):
    ev = await send_photo(ctx)
    assert only_the_picture_menu(ev)
    text, buttons, kw = ev.out[0]
    assert kw["parse_mode"] == "html" and kw["link_preview"] is False
    assert [label for label, _data in flat_buttons(buttons)] == ["🖼 Set thumbnail", "📐 Size", "↔️ Resize", "✖ Close"]
    assert data_of(buttons) == ["im:50:t:-", "im:50:s:-", "im:50:r:-", "x:close"]
    assert ctx.client.downloads == [] and not ctx.app.queue.jobs  # nothing is read or renamed before a button is tapped


async def test_every_photo_gets_its_own_menu_at_once_even_in_a_burst(held):
    first = await send_photo(held, 50)
    second = await send_photo(held, 51)
    assert only_the_picture_menu(first) and only_the_picture_menu(second) and held.app._lone == {}
    assert "im:50:t:-" in data_of(first.out[0][1]) and "im:51:t:-" in data_of(second.out[0][1])


async def test_a_photo_with_a_command_as_its_caption_is_left_to_the_command(ctx):
    ev = await send_photo(ctx, caption="/size")
    assert len(ev.out) == 1 and MENU not in ev.texts[0] and "Reply to a picture" in ev.texts[0]


async def test_strangers_get_no_menu(ctx):
    ev = await send_photo(ctx, uid=STRANGER)
    assert ev.out == []


async def test_a_picture_sent_as_a_file_gets_the_picture_menu_when_it_is_alone(held):
    ev = await send(held, "poster.png", 10, size=300 * 1024, mime="image/png", video=False)
    assert ev.out == [] and not held.app.queue.jobs  # like any file it waits for a second one
    await when_alone(held)
    assert only_the_picture_menu(ev) and data_of(ev.out[0][1]) == ["im:10:t:-", "im:10:s:-", "im:10:r:-", "x:close"]
    assert not held.app.queue.jobs


async def test_pictures_sent_as_files_in_a_batch_are_renamed_like_the_rest(held):
    await send(held, "Show - 01.png", 10, size=300 * 1024, mime="image/png", video=False)
    await send(held, "Show - 02.png", 11, size=300 * 1024, mime="image/png", video=False)
    assert queued(held) == [10, 11] and held.app._lone == {}


async def test_a_picture_sent_as_a_file_is_renamed_at_once_when_there_is_no_wait(ctx):
    ev = await send(ctx, "poster.png", 10, size=300 * 1024, mime="image/png", video=False)
    assert queued(ctx) == [10] and "Queued" in ev.texts[0]


# ---------------------------------------------------------------------------
# Size
# ---------------------------------------------------------------------------


async def test_size_shows_the_dimensions_and_keeps_the_other_two_options(ctx):
    picture(ctx)
    cb = await click(ctx, OWNER, "im:50:s:-", msg_id=77)
    (text, buttons), = cb.edits
    assert text == SIZE_TEXT and cb.edit_kwargs[0]["parse_mode"] == "html"
    assert data_of(buttons) == ["im:50:t:s1920x1080", "im:50:r:s1920x1080", "x:close"]
    assert ctx.client.downloads == [(50, bytes, None)] and cb.answers == [(None, False)]


async def test_size_of_a_picture_sent_as_a_file_is_the_size_of_the_picture(ctx):
    ctx.client.media[10] = jpeg((800, 600))
    ctx.client.thumb_data[10] = jpeg((320, 180))
    file_message(ctx, "poster.jpg", 10, size=300 * 1024, mime="image/jpeg", video=False)
    cb = await click(ctx, OWNER, "im:10:s:-", msg_id=77)
    assert cb.edits[0][0] == "Dimension Of This Image Is\n<code>800 x 600</code>"


async def test_size_says_so_when_the_picture_cannot_be_read_and_the_menu_stays(ctx):
    picture(ctx, data=b"definitely not an image")
    cb = await click(ctx, OWNER, "im:50:s:-", msg_id=77)
    (text, buttons), = cb.edits
    assert text == f"❌ I couldn't read that image.\n\n🖼 <b>{MENU}</b>" and data_of(buttons) == ["im:50:t:-", "im:50:s:-", "im:50:r:-", "x:close"]


async def test_the_buttons_of_a_picture_that_is_gone_say_so_and_take_the_menu_away(ctx):
    for data in ("im:404:s:-", "im:404:f:-:1"):
        cb = await click(ctx, OWNER, data, msg_id=77)
        assert cb.alerts == ["I can't find that picture any more."] and cb.deleted, data


# ---------------------------------------------------------------------------
# Set thumbnail
# ---------------------------------------------------------------------------


async def test_set_thumbnail_asks_for_the_kind_of_format_then_shows_the_formats_of_that_kind(ctx):
    auto = await ensure_auto(ctx.db)
    other = await ctx.db.create_format(OWNER, "Spare", template="{title}", kind="auto")
    picture(ctx)
    cb = await click(ctx, OWNER, "im:50:t:-", msg_id=77)
    (text, buttons), = cb.edits
    assert "Which kind of format" in text
    assert data_of(buttons) == ["im:50:k:-:auto", "im:50:k:-:manual", "im:50:b:-", "x:close"]
    assert [label for label, _d in flat_buttons(buttons)][:2] == ["🤖 Autorename", "✋ Manual rename"]

    cb = await click(ctx, OWNER, "im:50:k:-:auto", msg_id=77)
    text, buttons = cb.edits[-1]
    assert "Autorename" in text and "marked ✅ is in use" in text
    assert flat_buttons(buttons)[:2] == [("Default ✅", f"im:50:f:-:{auto['id']}"), ("Spare", f"im:50:f:-:{other['id']}")]
    assert data_of(buttons)[2:] == ["im:50:t:-", "x:close"]


async def test_the_picture_becomes_the_thumbnail_of_the_auto_format_that_is_chosen(ctx):
    auto = await ensure_auto(ctx.db)
    other = await ctx.db.create_format(OWNER, "Spare", template="{title}", kind="auto")
    picture(ctx)
    cb = await click(ctx, OWNER, f"im:50:f:-:{other['id']}", msg_id=77)
    text, buttons = cb.edits[-1]
    assert text == "✅ Thumbnail saved for <b>Spare</b>."
    assert data_of(buttons) == [f"im:50:s:t{other['id']}", f"im:50:r:t{other['id']}", "x:close"]  # size and resize are still to be done
    thumb = await ctx.db.get_format_thumb(OWNER, other["id"])
    img = Image.open(io.BytesIO(thumb))
    assert img.format == "JPEG" and img.size == (320, 180)
    assert await ctx.db.get_format_thumb(OWNER, auto["id"]) is None  # the other format is untouched


async def test_the_picture_becomes_the_thumbnail_of_the_manual_format_that_is_chosen(ctx):
    movies = await ctx.db.create_format(OWNER, "Movies", template="{title}", kind="manual")
    anime = await ctx.db.create_format(OWNER, "Anime", template="{title}", kind="manual")
    picture(ctx)
    cb = await click(ctx, OWNER, "im:50:k:-:manual", msg_id=77)
    text, buttons = cb.edits[-1]
    assert "Manual rename" in text and "marked" not in text
    assert {data for _l, data in flat_buttons(buttons)[:2]} == {f"im:50:f:-:{movies['id']}", f"im:50:f:-:{anime['id']}"}
    cb = await click(ctx, OWNER, f"im:50:f:-:{anime['id']}", msg_id=77)
    assert cb.edits[-1][0] == "✅ Thumbnail saved for <b>Anime</b>."
    assert await ctx.db.get_format_thumb(OWNER, anime["id"]) and await ctx.db.get_format_thumb(OWNER, movies["id"]) is None


async def test_there_is_a_way_to_make_the_format_first_when_the_user_has_none_of_that_kind(ctx):
    picture(ctx)
    cb = await click(ctx, OWNER, "im:50:k:-:manual", msg_id=77)
    text, buttons = cb.edits[-1]
    assert "no manual formats yet" in text and "/formats" in text and data_of(buttons) == ["im:50:t:-", "x:close"]


async def test_back_goes_to_the_menu_and_keeps_what_was_done(ctx):
    picture(ctx)
    cb = await click(ctx, OWNER, "im:50:b:-", msg_id=77)
    assert MENU in cb.edits[0][0] and data_of(cb.edits[0][1]) == ["im:50:t:-", "im:50:s:-", "im:50:r:-", "x:close"]
    cb = await click(ctx, OWNER, "im:50:b:s1920x1080", msg_id=77)
    assert cb.edits[0][0] == SIZE_TEXT and data_of(cb.edits[0][1]) == ["im:50:t:s1920x1080", "im:50:r:s1920x1080", "x:close"]


async def test_what_was_done_is_kept_on_the_way_through_the_thumbnail_questions(ctx):
    fmt = await ensure_auto(ctx.db)
    picture(ctx)
    cb = await click(ctx, OWNER, "im:50:s:-", msg_id=77)
    cb = await click(ctx, OWNER, "im:50:t:s1920x1080", msg_id=77)
    assert data_of(cb.edits[0][1]) == ["im:50:k:s1920x1080:auto", "im:50:k:s1920x1080:manual", "im:50:b:s1920x1080", "x:close"]
    cb = await click(ctx, OWNER, "im:50:k:s1920x1080:auto", msg_id=77)
    assert data_of(cb.edits[0][1])[0] == f"im:50:f:s1920x1080:{fmt['id']}"
    cb = await click(ctx, OWNER, f"im:50:f:s1920x1080:{fmt['id']}", msg_id=77)
    text, buttons = cb.edits[0]
    assert text == SIZE_TEXT + "\n\n✅ Thumbnail saved for <b>Default</b>."  # both are shown ...
    assert data_of(buttons) == [f"im:50:r:s1920x1080t{fmt['id']}", "x:close"]  # ... and only Resize is left


async def test_size_after_set_thumbnail_leaves_only_resize(ctx):
    fmt = await ensure_auto(ctx.db)
    picture(ctx)
    cb = await click(ctx, OWNER, f"im:50:s:t{fmt['id']}", msg_id=77)
    text, buttons = cb.edits[0]
    assert text == SIZE_TEXT + "\n\n✅ Thumbnail saved for <b>Default</b>."
    assert data_of(buttons) == [f"im:50:r:s1920x1080t{fmt['id']}", "x:close"]


async def test_a_format_that_was_deleted_is_not_given_the_thumbnail(ctx):
    fmt = await ctx.db.create_format(OWNER, "Gone", template="{title}", kind="manual")
    await ctx.db.delete_format(OWNER, fmt["id"])
    picture(ctx)
    cb = await click(ctx, OWNER, f"im:50:f:-:{fmt['id']}", msg_id=77)
    assert cb.alerts == ["That format no longer exists."] and "Which kind of format" in cb.edits[-1][0]
    assert ctx.client.downloads == []  # (the picture was not even read)


async def test_the_format_of_another_user_is_not_there_for_you(ctx):
    theirs = await ctx.db.create_format(ADMIN_CFG, "Theirs", template="{title}", kind="manual")
    picture(ctx)
    cb = await click(ctx, OWNER, f"im:50:f:-:{theirs['id']}", msg_id=77)
    assert cb.alerts == ["That format no longer exists."]
    assert await ctx.db.get_format_thumb(ADMIN_CFG, theirs["id"]) is None


async def test_a_picture_that_cannot_be_read_gives_no_thumbnail_and_says_why(ctx):
    fmt = await ensure_auto(ctx.db)
    picture(ctx, data=b"definitely not an image")
    cb = await click(ctx, OWNER, f"im:50:f:-:{fmt['id']}", msg_id=77)
    text, buttons = cb.edits[-1]
    assert text == "❌ I couldn't read that image." and data_of(buttons) == ["im:50:t:-", "x:close"]
    assert await ctx.db.get_format_thumb(OWNER, fmt["id"]) is None


# ---------------------------------------------------------------------------
# Resize
# ---------------------------------------------------------------------------


async def start_resize(ctx, state="-", msg_id=77):
    picture(ctx)
    return await click(ctx, OWNER, f"im:50:r:{state}", msg_id=msg_id)


async def test_resize_asks_for_the_size_and_waits_for_it(ctx):
    cb = await start_resize(ctx, "s1920x1080")
    (text, buttons), = cb.edits
    assert "Send me the new width and height" in text and "720 1080" in text and f"1 to {RESIZE_MAX_SIDE}" in text
    assert data_of(buttons) == ["im:50:b:s1920x1080"]
    p = ctx.app.pending[OWNER]
    assert (p.kind, p.chat_id, p.msg_id, p.ref, p.state) == ("img:resize", OWNER, 77, 50, "s1920x1080")
    assert p.expires > time.time() + 200 and ctx.client.downloads == []


async def test_the_answer_to_the_question_sends_the_picture_back_with_a_set_thumbnail_button(ctx):
    await start_resize(ctx)
    typed = await say(ctx, OWNER, "720 1080", mid=90)
    assert typed.deleted and OWNER not in ctx.app.pending  # what was typed does not stay in the chat
    img, kw = the_resized_picture(ctx)
    assert img.format == "PNG" and img.size == (720, 1080)
    assert kw["reply_to"] == 50 and kw["force_document"] is False  # below the picture it was made from, as a photo
    assert flat_buttons(kw["buttons"]) == [("🖼 Set thumbnail", "im:0:t:r")]
    assert ctx.client.edited[0][1] == "⏳ Processing…"
    assert (OWNER, [77]) in ctx.client.deleted  # the question goes; the result stays
    assert typed.out == []


async def test_a_size_that_telegram_would_shrink_goes_as_a_file_so_it_stays_exact(ctx):
    await start_resize(ctx)
    await say(ctx, OWNER, "3000 100")
    img, kw = the_resized_picture(ctx)
    assert img.size == (3000, 100) and kw["force_document"] is True


@pytest.mark.parametrize("text", ["720 1080", "720x1080", "720 x 1080", "720X1080", "720×1080", "720*1080", "720,1080", "720, 1080", "  720   1080  "])
async def test_the_size_can_be_written_in_the_usual_ways(ctx, text):
    await start_resize(ctx)
    await say(ctx, OWNER, text)
    assert the_resized_picture(ctx)[0].size == (720, 1080)


@pytest.mark.parametrize("text", ["abc", "720", "720 1080 3", "-5 10", "7.5 10", "720 and 1080", "٧٢٠ ١٠٨٠"])
async def test_something_that_is_not_a_size_is_asked_for_again(ctx, text):
    await start_resize(ctx)
    ev = await say(ctx, OWNER, text)
    assert "Send the new width and height" in ev.texts[0] and "tap Back" in ev.texts[0]
    assert OWNER in ctx.app.pending and ctx.client.files == []  # it is still waiting


@pytest.mark.parametrize("text", ["0 100", "100 0", "4097 100", "100 4097", "99999 99999", "000 5"])
async def test_a_size_that_cannot_be_made_is_asked_for_again(ctx, text):
    await start_resize(ctx)
    ev = await say(ctx, OWNER, text)
    assert ev.texts == [f"❌ Each side can be 1 to {RESIZE_MAX_SIDE} pixels, like <code>720 1080</code>."]
    assert OWNER in ctx.app.pending and ctx.client.files == []


@pytest.mark.parametrize("wanted", [(RESIZE_MAX_SIDE, 1), (1, RESIZE_MAX_SIDE), (RESIZE_MAX_SIDE, RESIZE_MAX_SIDE)])
async def test_the_biggest_size_that_can_be_made_is_made(ctx, wanted):
    await start_resize(ctx)
    await say(ctx, OWNER, "{} {}".format(*wanted))
    assert the_resized_picture(ctx)[0].size == wanted


async def test_back_leaves_the_question_and_shows_the_menu_with_what_was_done(ctx):
    await start_resize(ctx, "s1920x1080")
    cb = await click(ctx, OWNER, "im:50:b:s1920x1080", msg_id=77)
    assert OWNER not in ctx.app.pending
    assert cb.edits[0][0] == SIZE_TEXT and data_of(cb.edits[0][1]) == ["im:50:t:s1920x1080", "im:50:r:s1920x1080", "x:close"]
    ev = await say(ctx, OWNER, "720 1080")  # nothing is waiting for it any more
    assert ctx.client.files == [] and "Send the new width" not in "".join(ev.texts)


async def test_tapping_something_else_abandons_the_question(ctx):
    await start_resize(ctx)
    await click(ctx, OWNER, "im:50:s:-", msg_id=77)
    assert OWNER not in ctx.app.pending
    await start_resize(ctx)
    await click(ctx, OWNER, "x:close", msg_id=77)
    assert OWNER not in ctx.app.pending


async def test_an_answer_that_comes_too_late_is_not_taken(ctx):
    await start_resize(ctx)
    ctx.app.pending[OWNER].expires = time.time() - 1
    ev = await say(ctx, OWNER, "720 1080")
    assert ctx.client.files == [] and OWNER not in ctx.app.pending and "Send the new width" not in "".join(ev.texts)


async def test_when_the_picture_cannot_be_read_the_menu_comes_back_with_the_reason(ctx):
    picture(ctx, data=b"definitely not an image")
    await click(ctx, OWNER, "im:50:r:s800x600", msg_id=77)
    await say(ctx, OWNER, "720 1080")
    assert ctx.client.files == [] and OWNER not in ctx.app.pending
    _entity, text, kw = ctx.client.edited[-1]
    assert text.startswith("❌ I couldn't read that image.\n\n") and kw["message"] == 77
    assert data_of(kw["buttons"])[0] == "im:50:t:s800x600"  # what was done before is still there
    assert (OWNER, [77]) not in ctx.client.deleted


async def test_when_telegram_does_not_take_the_result_the_menu_comes_back_with_the_reason(ctx):
    await start_resize(ctx)
    ctx.client.fail_send_file = True
    await say(ctx, OWNER, "720 1080")
    _entity, text, kw = ctx.client.edited[-1]
    assert text.startswith("❌ Telegram wouldn't take the resized picture.\n\n") and MENU in text and kw["message"] == 77
    assert data_of(kw["buttons"]) == ["im:50:t:-", "im:50:s:-", "im:50:r:-", "x:close"]
    assert (OWNER, [77]) not in ctx.client.deleted


async def test_when_the_picture_is_gone_the_question_says_so(ctx):
    await start_resize(ctx)
    del ctx.client.messages[50]
    await say(ctx, OWNER, "720 1080")
    assert ctx.client.edited[-1][1] == "❌ I can't find that picture any more." and ctx.client.files == []


# ---------------------------------------------------------------------------
# after Resize: the picture that came back has only Set thumbnail
# ---------------------------------------------------------------------------


async def test_the_resized_picture_can_be_made_the_thumbnail_of_an_auto_format(ctx):
    auto = await ensure_auto(ctx.db)
    await start_resize(ctx)
    await say(ctx, OWNER, "640 360")
    the_resized_picture(ctx)

    cb = await click(ctx, OWNER, "im:0:t:r", msg_id=RESIZED)
    assert cb.edits == []  # a picture has no text to change: the question comes as a message below it
    (_chat, text, kw), = ctx.client.sent
    assert "Which kind of format" in text and kw["reply_to"] == RESIZED and kw["parse_mode"] == "html"
    assert data_of(kw["buttons"]) == [f"im:{RESIZED}:k:r:auto", f"im:{RESIZED}:k:r:manual", "x:close"]

    asked = 2001  # the id of that message
    cb = await click(ctx, OWNER, f"im:{RESIZED}:k:r:auto", msg_id=asked)
    assert data_of(cb.edits[-1][1]) == [f"im:{RESIZED}:f:r:{auto['id']}", f"im:{RESIZED}:t:r", "x:close"]
    cb = await click(ctx, OWNER, f"im:{RESIZED}:f:r:{auto['id']}", msg_id=asked)
    text, buttons = cb.edits[-1]
    assert text == "✅ Thumbnail saved for <b>Default</b>." and data_of(buttons) == ["x:close"]  # nothing else is left to do
    img = Image.open(io.BytesIO(await ctx.db.get_format_thumb(OWNER, auto["id"])))
    assert img.size == (320, 180)  # the thumbnail is made from the resized picture, not from the first one (that was 1920 x 1080)


async def test_the_resized_picture_can_be_made_the_thumbnail_of_a_manual_format(ctx):
    movies = await ctx.db.create_format(OWNER, "Movies", template="{title}", kind="manual")
    await start_resize(ctx)
    await say(ctx, OWNER, "300 300")
    the_resized_picture(ctx)
    await click(ctx, OWNER, "im:0:t:r", msg_id=RESIZED)
    cb = await click(ctx, OWNER, f"im:{RESIZED}:k:r:manual", msg_id=2001)
    assert data_of(cb.edits[-1][1])[0] == f"im:{RESIZED}:f:r:{movies['id']}"
    cb = await click(ctx, OWNER, f"im:{RESIZED}:f:r:{movies['id']}", msg_id=2001)
    assert cb.edits[-1][0] == "✅ Thumbnail saved for <b>Movies</b>."
    assert Image.open(io.BytesIO(await ctx.db.get_format_thumb(OWNER, movies["id"]))).size == (300, 300)


async def test_size_and_resize_are_not_offered_on_the_resized_picture_and_do_nothing_if_forced(ctx):
    picture(ctx)
    for data in ("im:0:s:r", "im:0:r:r", "im:0:k:r:auto", "im:0:f:r:1", "im:0:b:r"):
        cb = await click(ctx, OWNER, data, msg_id=RESIZED)
        assert cb.answers == [(None, False)] and cb.edits == [] and not cb.deleted, data
    assert ctx.client.sent == [] and OWNER not in ctx.app.pending and ctx.client.downloads == []


# ---------------------------------------------------------------------------
# odd and foreign buttons
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("data", [
    "im", "im:", "im:50", "im:50:s", "im:x:t:-", "im:-1:t:-", "im:50:z:-", "im:50:k:-", "im:50:k:-:other", "im:50:f:-", "im:50:f:-:abc",
    "im:0:s:-", "im:0:r:r",
])
async def test_a_button_with_nonsense_data_does_nothing(ctx, data):
    picture(ctx)
    cb = await click(ctx, OWNER, data)
    assert cb.answers == [(None, False)] and cb.edits == [] and not cb.deleted
    assert ctx.client.sent == [] and ctx.client.files == [] and ctx.client.downloads == [] and OWNER not in ctx.app.pending


async def test_a_button_with_a_garbled_state_is_taken_as_nothing_done(ctx):
    picture(ctx)
    cb = await click(ctx, OWNER, "im:50:s:garbage", msg_id=77)
    assert cb.edits[0][0] == SIZE_TEXT and data_of(cb.edits[0][1]) == ["im:50:t:s1920x1080", "im:50:r:s1920x1080", "x:close"]


async def test_a_stranger_cannot_use_the_buttons(ctx):
    picture(ctx, uid=STRANGER)
    cb = await click(ctx, STRANGER, "im:50:s:-")
    assert cb.edits == [] and ctx.client.downloads == []
    cb = await click(ctx, STRANGER, "im:50:r:-")
    assert STRANGER not in ctx.app.pending
