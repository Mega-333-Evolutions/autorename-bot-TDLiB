"""A manually renamed episode whose track report found English audio goes to the Database Channel with the default caption - its name in
bold - and not with the caption of its manual format.  The offer remembers the English audio in its buttons (``:e`` at the end of the data of
Yes, No and the Share URL question), so a restart or a late tap changes nothing.  Whatever the report did not find keeps its caption."""
from types import SimpleNamespace

import pytest

from bot.dbflow import DbFlow, default_caption

from .appkit import OWNER, STRANGER, click
from .test_dbcheck_flow import ACK, NO, USUAL_BUTTONS, YES, found_reply, missing_reply, says, shown
from .test_dbflow import DB, FILE_LINK, NAME, SHOW, manual_job, notices, ref_of, the_notice, wait_for, with_button
from .tgfakes import document_message, flat_buttons

FORMAT_CAPTION = "The caption of the manual format"
BOLD_NAME = "<b>[S01E05] Tokyo Revengers [1080p]</b>"
YES_E = f"dbu:y:{OWNER}:555:{SHOW}:e"
NO_E = f"{NO}:e"
LINK = f"dbu:l:{OWNER}:555"
LINK_E = f"{LINK}:e"
ASKED = [("✅ Yes", YES_E), ("❌ No", NO_E)]
COPY = 3001  # the id of the copy that the fake client makes with send_file (a forward would be 4001)


def episode(chk, name=NAME):
    chk.client.messages[555] = document_message(name, 10 * 1024 * 1024, mid=555, caption=FORMAT_CAPTION)
    return chk.client.messages[555]


async def offered(chk, *, english, check=False, channel=SHOW, name=NAME):
    """The offer after a manual rename: ``english`` is what the track report found; with ``check`` the check of the channel post bot comes first."""
    chk.flow.check_enabled = check
    episode(chk, name)
    await chk.flow.offer(manual_job(name=name, channel=channel), OWNER, SimpleNamespace(id=555), english=english)


async def checked_as(chk, reply, **kw):
    """The offer with the check, and the channel post bot answers it with ``reply`` (a function of the Ref)."""
    await offered(chk, check=True, **kw)
    nid, text, _kw = await the_notice(chk)
    ref = ref_of(text)
    await says(chk, nid, f"{ACK}\nRef: {ref}")
    await says(chk, nid, reply(ref))
    await chk.flow.idle()


async def pressed(chk, data):
    cb = await click(chk, OWNER, data, msg_id=77)
    await chk.flow.idle()
    return cb


# ---------------------------------------------------------------------------
# the buttons of the offer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("english, buttons", [(True, ASKED), (False, [("✅ Yes", f"dbu:y:{OWNER}:555:{SHOW}"), ("❌ No", NO)])])
async def test_the_offer_remembers_the_english_audio_in_its_buttons(chk, english, buttons):
    await offered(chk, english=english)
    (_entity, _text, kw), = chk.client.sent
    assert flat_buttons(kw["buttons"]) == buttons
    assert all(len(data.encode()) <= 64 for _label, data in buttons)  # Telegram's limit


async def test_the_offer_is_not_for_english_audio_unless_it_is_told_so(chk):
    chk.flow.check_enabled = False
    episode(chk)
    await chk.flow.offer(manual_job(), OWNER, SimpleNamespace(id=555))
    (_entity, _text, kw), = chk.client.sent
    assert flat_buttons(kw["buttons"]) == [("✅ Yes", f"dbu:y:{OWNER}:555:{SHOW}"), ("❌ No", NO)]


def test_the_buttons_with_english_audio_fit_telegrams_limit_even_for_the_biggest_ids():
    big = -1009999999999
    _text, rows = DbFlow._offer(NAME, big, 2147483647, big, english=True)
    data = [data for row in rows for _label, data in row]
    assert len(data) == 2 and all(len(one.encode()) <= 64 and one.endswith(":e") for one in data)


@pytest.mark.parametrize("english", [True, False])
async def test_the_offer_that_follows_a_check_remembers_the_english_audio_too(chk, english):
    await checked_as(chk, missing_reply, english=english)  # the episode is not posted: the usual offer
    _entity, _text, buttons, _message = shown(chk)
    assert buttons == (ASKED if english else USUAL_BUTTONS)


@pytest.mark.parametrize("english", [True, False])
async def test_the_no_of_the_replace_question_remembers_it_as_well(chk, english):
    await checked_as(chk, found_reply, english=english)  # the episode is posted: "replace it?"
    _entity, _text, buttons, _message = shown(chk)
    assert buttons == [("✅ Yes, replace it", YES), ("❌ No", NO_E if english else NO)]  # (Yes replaces the link: that copy has the default caption anyway)


# ---------------------------------------------------------------------------
# Yes: the copy has the name of the file in bold
# ---------------------------------------------------------------------------


async def test_yes_uploads_a_file_with_english_audio_with_its_name_in_bold(chk):
    message = episode(chk)
    await click(chk, OWNER, YES_E, msg_id=77)
    nid, text, _kw = await the_notice(chk)
    assert chk.client.forwarded == []  # (a forward keeps the caption of the format)
    (entity, file, kw), = chk.client.files
    assert entity == DB and file is message and kw == {"caption": BOLD_NAME, "parse_mode": "html"}  # the same file, sent again by its id
    assert chk.client.downloads == [] and f"Post: {COPY}" in text and f"File: {NAME}" in text and f"Channel: {SHOW}" in text


async def test_yes_without_the_mark_keeps_the_caption_of_the_format(chk):
    episode(chk)
    await click(chk, OWNER, f"dbu:y:{OWNER}:555:{SHOW}", msg_id=77)
    await the_notice(chk)
    assert chk.client.forwarded == [(DB, 555, OWNER, {"drop_author": True})] and chk.client.files == []


async def test_the_caption_is_the_default_one_whatever_the_name_holds(chk):
    name = "[S01E05] A&B <i>Tokyo</i> Revengers [1080p].mkv"
    episode(chk, name)
    await click(chk, OWNER, YES_E, msg_id=77)
    await the_notice(chk)
    (_entity, _file, kw), = chk.client.files
    assert kw["caption"] == default_caption(name) == "<b>[S01E05] A&amp;B &lt;i&gt;Tokyo&lt;/i&gt; Revengers [1080p]</b>"


@pytest.mark.parametrize("data", [YES_E, LINK_E])
async def test_a_file_without_a_name_is_forwarded_as_usual(chk, data):
    episode(chk, "")
    chk.flow.link_poll, chk.flow.link_wait, chk.flow.ack_wait = 0.01, 0.03, 0.1
    await pressed(chk, data)
    assert chk.client.forwarded == [(DB, 555, OWNER, {"drop_author": True})] and chk.client.files == []  # (no empty bold caption)


async def test_a_format_without_a_channel_uploads_a_file_with_english_audio_only(chk):
    episode(chk)
    await click(chk, OWNER, f"dbu:y:{OWNER}:555:0:e", msg_id=77)
    await chk.flow.idle()
    final = chk.client.edited[-1][1]
    assert final.startswith("✅ <b>Uploaded to the Database Channel</b>") and "has no Channel" in final
    (_entity, _file, kw), = chk.client.files
    assert kw["caption"] == BOLD_NAME and chk.client.forwarded == [] and not notices(chk)


async def test_a_failed_upload_of_a_file_with_english_audio_is_tried_again_the_same_way(chk):
    episode(chk)
    chk.client.fail_send_file = True
    await pressed(chk, YES_E)
    _entity, text, kw = chk.client.edited[-1]
    assert "The upload to the Database Channel failed" in text and "cannot send file" in text
    assert flat_buttons(kw["buttons"]) == [("🔁 Try again", YES_E), ("✖ Close", "x:close")]
    assert chk.client.forwarded == [] and not notices(chk) and chk.flow._busy == set()
    chk.client.fail_send_file = False
    await click(chk, OWNER, YES_E, msg_id=77)
    await the_notice(chk)
    assert len(chk.client.files) == 1 and chk.client.files[0][2]["caption"] == BOLD_NAME and chk.client.forwarded == []


async def test_a_failed_upload_of_any_other_file_is_tried_again_as_before(chk):
    episode(chk)
    chk.client.forward_errors.append(RuntimeError("no rights"))
    chk.client.fail_send_file = True
    await pressed(chk, f"dbu:y:{OWNER}:555:{SHOW}")
    assert flat_buttons(chk.client.edited[-1][2]["buttons"]) == [("🔁 Try again", f"dbu:y:{OWNER}:555:{SHOW}"), ("✖ Close", "x:close")]


# ---------------------------------------------------------------------------
# No: "upload it and get the Share URL?"
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("english", [True, False])
async def test_no_asks_about_the_share_url_and_the_yes_of_that_remembers_it(chk, english):
    cb = await click(chk, OWNER, NO_E if english else NO, msg_id=77)
    text, buttons = cb.edits[-1]
    assert "Share URL" in text and flat_buttons(buttons) == [("✅ Yes", LINK_E if english else LINK), ("❌ No", "dbu:z")]
    assert not chk.client.forwarded and not chk.client.files and not notices(chk)


async def test_the_share_url_upload_of_a_file_with_english_audio_has_its_name_in_bold(chk):
    message = episode(chk)
    chk.client.messages[COPY] = with_button()
    chk.flow.link_poll = 0.01
    await pressed(chk, LINK_E)
    (entity, file, kw), = chk.client.files
    assert entity == DB and file is message and kw == {"caption": BOLD_NAME, "parse_mode": "html"} and chk.client.forwarded == []
    assert not notices(chk) and chk.flow._busy == set()  # nothing for the channel post bot to publish
    assert f"<code>{FILE_LINK}</code>" in chk.client.edited[-1][1]


async def test_the_share_url_upload_without_the_mark_keeps_the_caption_of_the_format(chk):
    episode(chk)
    chk.client.messages[4001] = with_button()
    chk.flow.link_poll = 0.01
    await pressed(chk, LINK)
    assert chk.client.forwarded == [(DB, 555, OWNER, {"drop_author": True})] and chk.client.files == []


async def test_a_failed_share_url_upload_is_tried_again_the_same_way(chk):
    episode(chk)
    chk.client.fail_send_file = True
    await pressed(chk, LINK_E)
    _entity, text, kw = chk.client.edited[-1]
    assert "upload to the Database Channel failed" in text
    assert flat_buttons(kw["buttons"]) == [("🔁 Try again", LINK_E), ("✖ Close", "x:close")]
    chk.client.fail_send_file = False
    chk.client.messages[COPY] = with_button()
    chk.flow.link_poll = 0.01
    await pressed(chk, LINK_E)
    (_entity, _file, kw), = chk.client.files
    assert kw["caption"] == BOLD_NAME and chk.client.forwarded == []


async def test_the_whole_way_from_the_replace_question_through_no_to_the_url(chk):
    """The replace question of a file with English audio: No, then Yes to the Share URL, and the copy has its name in bold."""
    await checked_as(chk, found_reply, english=True)
    no = shown(chk)[2][1][1]
    chk.client.messages[COPY] = with_button()
    chk.flow.link_poll = 0.01
    cb = await click(chk, OWNER, no, msg_id=77)
    (_label, yes), _no = flat_buttons(cb.edits[-1][1])
    await pressed(chk, yes)
    (_entity, _file, kw), = chk.client.files
    assert kw["caption"] == BOLD_NAME and chk.client.forwarded == []


# ---------------------------------------------------------------------------
# what is not an upload with the mark is left alone
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("data", [
    f"dbu:y:{OWNER}:555:e",  # no channel
    f"dbu:y:{OWNER}:555:{SHOW}:x",  # not the mark
    f"dbu:y:{OWNER}:555:{SHOW}:e:e",
    f"dbu:y:{OWNER}:555:{SHOW}:1",
    f"dbu:l:{OWNER}:555:x",
    f"dbu:l:{OWNER}:e",
    f"dbu:l:{OWNER}:0:e",
    f"dbu:g:{COPY}:e",
    "dbu:l:e",
    "dbu:y:e",
])
async def test_buttons_with_a_wrong_ending_are_ignored(chk, data):
    episode(chk)
    cb = await click(chk, OWNER, data, msg_id=77)
    await chk.flow.idle()
    assert cb.answers and not chk.client.forwarded and not chk.client.files and not notices(chk) and chk.flow._busy == set()


async def test_a_stranger_cannot_use_the_buttons(chk):
    episode(chk)
    await click(chk, STRANGER, YES_E, msg_id=77)
    await chk.flow.idle()
    assert not chk.client.files and not chk.client.forwarded and not notices(chk)


async def test_a_second_tap_does_nothing(chk):
    episode(chk)
    chk.flow.ack_wait = 5.0  # (the channel post bot is waited for: the upload is still under way)
    await click(chk, OWNER, YES_E, msg_id=77)
    await wait_for(lambda: bool(chk.client.files))
    again = await click(chk, OWNER, YES_E, msg_id=77)
    assert again.toasts == ["I'm already on it…"] and len(chk.client.files) == 1
