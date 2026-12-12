"""Telling the channel's subscribers that an episode was replaced.  After a replacement - the link of the post, or the file swapped in place when a
post has the episode - a message of its own asks "Notify the channel's subscribers?".  Yes writes "Announce the replaced episode" in the communication
chat: the channel, and the title, the season and the episode of the renamed file.  The channel post bot finds the post by them and replies to it
with a notice.  No writes nothing after a replaced link (the channel post bot cleared the earlier notice itself); after a swap it writes the same
message with ``Notify: no``, so that the channel's earlier notice is deleted."""
import asyncio

import pytest

from bot import dbflow
from bot.dbflow import (
    Ask, announce_notice_text, classify, notified_text, notify_data, notify_failed_text, notify_down_text, notify_question_text,
    notify_silent_text, quiet_text, swapped_many_text, swapped_text,
)
from bot.errors import UserbotError

from .appkit import GUEST, OWNER, STRANGER, click
from .test_dbcheck_flow import POST, YES, missing_reply, says, shown, updated_reply
from .test_dbflow import COMM, DB, NAME, SHOW, make_guest, notices, ref_of, the_notice, wait_for
from .test_dbswap_flow import DB_LINK, SAME, SHORT, TWIN, TWIN_LINK, FakeUserbot, swapped_several, swapped_via_yes, swapped_without_a_post
from .tgfakes import FakeMessage, document_message, flat_buttons

COPY = 3001  # the episode's copy in the Database Channel after "replace the link": the first file this bot sends there
LINK_YES, LINK_NO = notify_data("y", COPY, SHOW, "l"), notify_data("n", COPY, SHOW, "l")
SWAP_YES, SWAP_NO = notify_data("y", SAME, SHOW, "s"), notify_data("n", SAME, SHOW, "s")
ACK_LINK = "📥 Message received - replacing the link…"
ACK_YES = "📥 Message received - posting the notice…"
ACK_NO = "📥 Message received - clearing the channel's earlier notice…"
NOTICE_LINK = "https://t.me/blackclover/60"
GONE = "The earlier notice of this channel was deleted."
QUESTION = (
    "🔔 <b>Notify the channel's subscribers?</b>\n"
    f"<code>{NAME}</code>\n"
    "🎞 Season 1, episode 05 was replaced.\n"
    "The channel post bot replies to its post in the channel with a short notice, so the subscribers know it is the new version and can download it again.\n"
    "ℹ️ The notice is deleted again when something new is posted in that channel or another episode of it is replaced."
)
NOT_FOUND = "I could not find episode 05 of season 1 in “Black Clover English”, so there is no post to reply to."


@pytest.fixture
def ub(chk):
    fake = FakeUserbot()
    fake.files[NAME] = SAME
    chk.flow.userbot = fake
    return fake


def sent_reply(ref, *notes):
    lines = ["📣 Notice sent successfully", "Channel: Black Clover English", f"Post: {POST}", "Message: 57", f"Notice: {NOTICE_LINK}", "Episode: 05"]
    return "\n".join([*lines, *[f"ℹ️ {n}" for n in notes], f"File: {NAME}", f"Ref: {ref}"])


def cleared_reply(ref, *notes):
    return "\n".join(["🧹 Notice cleared", "Channel: Black Clover English", *[f"ℹ️ {n}" for n in notes], f"File: {NAME}", f"Ref: {ref}"])


def refused_reply(ref, reason):
    return f"❌ Notice failed: {reason}\nFile: {NAME}\nRef: {ref}"


def asked(chk):
    """The questions "Notify the channel's subscribers?" that were sent to the user: ``[(message id, text, kwargs)]``."""
    return [(2000 + n, text, kw) for n, (entity, text, kw) in enumerate(chk.client.sent, 1) if entity == OWNER and text.startswith("🔔")]


def copy_of(chk, name=NAME, mid=COPY):
    """The file of the Database Channel that is the episode: the question reads its name."""
    chk.client.messages[mid] = document_message(name, 10 * 1024 * 1024, mid=mid)


async def link_replaced(chk):
    """Yes to "replace it?" (the link of the post): the channel post bot says the link is replaced, and the question comes under that result."""
    chk.client.messages[555] = document_message(NAME, 10 * 1024 * 1024, mid=555)
    await click(chk, OWNER, YES, msg_id=2001)
    nid, text, _kw = await the_notice(chk)
    ref = ref_of(text)
    await says(chk, nid, f"{ACK_LINK}\nRef: {ref}")
    await says(chk, nid, updated_reply(ref))
    await chk.flow.idle()
    copy_of(chk)


async def swapped(chk, ub):
    await swapped_via_yes(chk, ub)
    copy_of(chk, mid=SAME)  # (the message that was swapped: it has the episode now)


async def pressed(chk, data, msg_id, ack=None, reply=None):
    """A button of the question is pressed; ``ack`` and ``reply`` (a text, or a function of the Ref) are what the channel post bot answers."""
    nth = len(notices(chk)) + 1
    cb = await click(chk, OWNER, data, msg_id=msg_id)
    nid, text, kw = await the_notice(chk, nth)
    ref = ref_of(text)
    if ack:
        await says(chk, nid, f"{ack}\nRef: {ref}")
    if reply:
        await says(chk, nid, reply(ref) if callable(reply) else reply)
        await chk.flow.idle()
    return cb, nid, text, kw, ref


def last(chk):
    return shown(chk)


# ---------------------------------------------------------------------------
# the question
# ---------------------------------------------------------------------------


async def test_a_replaced_link_asks_whether_to_notify_the_subscribers(chk):
    await link_replaced(chk)
    (mid, text, kw), = asked(chk)
    assert mid == 2002 and text == QUESTION
    assert kw["reply_to"] == 2001 and kw["parse_mode"] == "html" and kw["link_preview"] is False  # a message of its own, under the result
    assert flat_buttons(kw["buttons"]) == [("✅ Yes, notify them", LINK_YES), ("❌ No", LINK_NO)]
    assert last(chk)[1].startswith("✅ <b>Link replaced</b>") and last(chk)[2] == []  # the result stays as it was
    assert len(notices(chk)) == 1  # (nothing for the channel post bot before Yes)
    assert chk.flow.flows == {} and chk.flow._busy == set()


async def test_a_swapped_file_asks_the_same_question(chk, ub):
    await swapped(chk, ub)
    (mid, text, kw), = asked(chk)
    assert text == QUESTION and kw["reply_to"] == 2001 and kw["parse_mode"] == "html" and kw["link_preview"] is False
    assert flat_buttons(kw["buttons"]) == [("✅ Yes, notify them", SWAP_YES), ("❌ No", SWAP_NO)]
    assert last(chk)[1] == swapped_text(NAME, SAME, DB_LINK) and last(chk)[2] == []
    assert len(notices(chk)) == 1  # (only the check: the swap does not reach the channel post bot)


async def test_a_swap_that_knows_no_post_asks_nothing(chk, ub):
    await swapped_without_a_post(chk, ub)
    assert last(chk)[1] == swapped_text(NAME, SAME, DB_LINK, post=False) and asked(chk) == []  # no post: nobody to tell


async def test_a_swapped_file_that_names_no_episode_asks_nothing(chk, ub):
    name = "Tokyo Revengers Movie.mkv"
    chk.client.messages[555] = document_message(name, 10 * 1024 * 1024, mid=555)
    await chk.flow._run_swap((OWNER, 2001), OWNER, 555, SAME, SHOW, 57)
    assert last(chk)[1] == swapped_text(name, SAME, DB_LINK) and asked(chk) == []


async def test_a_replaced_link_that_failed_asks_nothing(chk):
    chk.client.messages[555] = document_message(NAME, 10 * 1024 * 1024, mid=555)
    await click(chk, OWNER, YES, msg_id=2001)
    nid, text, _kw = await the_notice(chk)
    ref = ref_of(text)
    await says(chk, nid, f"{ACK_LINK}\nRef: {ref}")
    await says(chk, nid, f"❌ Replacement failed: the post is gone\nRef: {ref}")
    await chk.flow.idle()
    assert last(chk)[1].startswith("❌ <b>The link was not replaced</b>") and asked(chk) == []


async def test_a_swap_that_failed_asks_nothing_until_try_again_works(chk, ub):
    ub.swap_error = UserbotError("no")
    await swapped_via_yes(chk, ub)
    assert last(chk)[1].startswith("❌ <b>The file was not replaced</b>") and asked(chk) == []
    ub.swap_error = None
    await click(chk, OWNER, dbflow.swap_data(OWNER, 555, SAME, SHOW, 57), msg_id=2001)
    await chk.flow.idle()
    assert last(chk)[1] == swapped_text(NAME, SAME, DB_LINK) and len(asked(chk)) == 1


async def test_several_swapped_files_ask_one_question(chk, ub):
    await swapped_several(chk, ub)
    (_mid, text, kw), = asked(chk)
    assert text == QUESTION and kw["reply_to"] == 2001 and kw["parse_mode"] == "html" and kw["link_preview"] is False
    assert flat_buttons(kw["buttons"]) == [("✅ Yes, notify them", SWAP_YES), ("❌ No", SWAP_NO)]  # (the buttons name the newest of the files)
    assert last(chk)[1] == swapped_many_text(NAME, [(SAME, DB_LINK), (TWIN, TWIN_LINK)]) and last(chk)[2] == []
    assert len(notices(chk)) == 1  # (only the check: the swap does not reach the channel post bot)


async def test_several_swapped_files_without_a_post_ask_nothing(chk, ub):
    await swapped_several(chk, ub, data=SHORT, reply=missing_reply)
    assert last(chk)[1] == swapped_many_text(NAME, [(SAME, DB_LINK), (TWIN, TWIN_LINK)], post=False) and asked(chk) == []


async def test_files_swapped_only_in_part_ask_nothing_until_try_again_has_swapped_all(chk, ub):
    ub.swap_errors[TWIN] = UserbotError("no")
    await swapped_several(chk, ub)
    assert last(chk)[1].startswith("⚠️ <b>Not all the files were replaced</b>") and asked(chk) == []  # (one of them is the old file still)
    ub.swap_errors.clear()
    await click(chk, OWNER, dbflow.swap_data(OWNER, 555, SAME, SHOW, 57), msg_id=2001)
    await chk.flow.idle()
    assert last(chk)[1] == swapped_many_text(NAME, [(SAME, DB_LINK), (TWIN, TWIN_LINK)]) and len(asked(chk)) == 1


async def test_files_that_were_all_refused_ask_nothing(chk, ub):
    ub.swap_error = UserbotError("no")
    await swapped_several(chk, ub)
    assert last(chk)[1].startswith("❌ <b>The files were not replaced</b>") and asked(chk) == []


async def test_try_again_of_the_link_asks_too(chk):
    copy_of(chk)
    await click(chk, OWNER, f"dbu:rr:{COPY}:{SHOW}:57", msg_id=2001)
    nid, text, _kw = await the_notice(chk)
    ref = ref_of(text)
    await says(chk, nid, f"{ACK_LINK}\nRef: {ref}")
    await says(chk, nid, updated_reply(ref))
    await chk.flow.idle()
    (_mid, text, kw), = asked(chk)
    assert text == QUESTION and flat_buttons(kw["buttons"]) == [("✅ Yes, notify them", LINK_YES), ("❌ No", LINK_NO)]


async def test_a_question_that_cannot_be_sent_does_not_spoil_the_result(chk):
    chk.client.message_errors[OWNER] = RuntimeError("cannot send")  # (the result is an edit: only the question is a new message)
    await link_replaced(chk)
    assert last(chk)[1].startswith("✅ <b>Link replaced</b>") and asked(chk) == [] and chk.flow._busy == set()


@pytest.mark.parametrize(
    "name, message, channel",
    [
        ("Tokyo Revengers Movie.mkv", COPY, SHOW),  # no episode number: nothing to tell
        ("[S01E05].mkv", COPY, SHOW),  # no title
        (NAME, 0, SHOW),  # no file of the Database Channel
        (NAME, COPY, 0),  # no channel
        (NAME, COPY, -(10 ** 60)),  # the data of the buttons would not fit Telegram's limit
    ],
)
async def test_nothing_is_asked_when_the_buttons_could_not_say_what_it_is_about(chk, name, message, channel):
    await chk.flow._ask_notify(OWNER, 2001, name, message, channel, "l")
    assert chk.client.sent == []


# ---------------------------------------------------------------------------
# Yes
# ---------------------------------------------------------------------------


async def test_yes_gives_the_channel_post_bot_the_details_of_the_episode_and_shows_the_notice(chk):
    await link_replaced(chk)
    (qid, _text, _kw), = asked(chk)
    cb = await click(chk, OWNER, LINK_YES, msg_id=qid)
    assert cb.answers == [(None, False)] and cb.edits[0][0] == dbflow.processing_text("") and cb.edits[0][1] is None
    nid, text, kw = await the_notice(chk, 2)
    ref = ref_of(text)
    assert text.splitlines() == [
        "Announce the replaced episode", f"Channel: {SHOW}", "Title: Tokyo Revengers", "Season: 1", "Episode: 05", "Notify: yes", f"File: {NAME}", f"Ref: {ref}"
    ]
    assert kw["parse_mode"] is None and kw["link_preview"] is False and chk.flow.flows[ref].kind == "" and (DB, COPY) in chk.client.get_calls
    assert chk.client.edited[-1][1] == f"⏳ <b>Processing…</b>\n<code>{NAME}</code>\n⏳ Waiting for the channel post bot…"
    await says(chk, nid, f"{ACK_YES}\nRef: {ref}")
    await wait_for(lambda: "looking for the post" in chk.client.edited[-1][1])
    assert chk.client.edited[-1][1] == (
        f"⏳ <b>Processing…</b>\n<code>{NAME}</code>\n📥 The channel post bot got it and is looking for the post of the episode…"
    )
    await says(chk, nid, sent_reply(ref, GONE))
    await chk.flow.idle()
    entity, text, buttons, message = last(chk)
    assert (entity, message, buttons) == (OWNER, qid, [])
    assert text == "\n".join(
        [
            "✅ <b>The subscribers are notified</b>",
            f"<code>{NAME}</code>",
            "📣 Black Clover English",
            f'📎 <a href="{POST}">The post of the episode</a>',
            f'📎 <a href="{NOTICE_LINK}">The notice under it</a>',
            f"ℹ️ {GONE}",
        ]
    )
    assert chk.flow.flows == {} and chk.flow._busy == set()


async def test_yes_after_a_swap_gives_the_same_details(chk, ub):
    await swapped(chk, ub)
    (qid, _text, _kw), = asked(chk)
    cb, nid, text, kw, ref = await pressed(chk, SWAP_YES, qid, ACK_YES, sent_reply)
    assert cb.edits[0][0] == dbflow.processing_text("") and (DB, SAME) in chk.client.get_calls
    assert text.splitlines()[:7] == [
        "Announce the replaced episode", f"Channel: {SHOW}", "Title: Tokyo Revengers", "Season: 1", "Episode: 05", "Notify: yes", f"File: {NAME}"
    ]
    assert last(chk)[1].startswith("✅ <b>The subscribers are notified</b>") and last(chk)[3] == qid


async def test_yes_after_several_swapped_files_tells_the_channel_post_bot_once(chk, ub):
    await swapped_several(chk, ub)
    copy_of(chk, mid=SAME)  # (the newest of the files: the details are read from it)
    (qid, _text, _kw), = asked(chk)
    _cb, _nid, text, _kw, _ref = await pressed(chk, SWAP_YES, qid, ACK_YES, sent_reply)
    assert text.splitlines()[:7] == [
        "Announce the replaced episode", f"Channel: {SHOW}", "Title: Tokyo Revengers", "Season: 1", "Episode: 05", "Notify: yes", f"File: {NAME}"
    ]
    assert len(notices(chk)) == 2 and (DB, SAME) in chk.client.get_calls  # (the check, and one notice for the episode: it has several files)
    assert last(chk)[1].startswith("✅ <b>The subscribers are notified</b>") and last(chk)[3] == qid


@pytest.mark.parametrize(
    "name, title, season, episode",
    [
        ("[S02E08] Black Clover [1080p].mkv", "Black Clover", 2, "08"),
        ("Naruto - 12 [480p].mkv", "Naruto", 1, "12"),  # no season in the file: season 1
        ("One Piece 1147 [720p].mkv", "One Piece", 1, "1147"),
        ("[S10E01]   Dragon   Ball   Super.mkv", "Dragon Ball Super", 10, "01"),
    ],
)
async def test_the_details_are_those_of_the_file_that_is_the_episode_now(chk, name, title, season, episode):
    copy_of(chk, name)
    _cb, _nid, text, _kw, ref = await pressed(chk, LINK_YES, 2002)
    assert text.splitlines() == [
        "Announce the replaced episode", f"Channel: {SHOW}", f"Title: {title}", f"Season: {season}", f"Episode: {episode}", "Notify: yes", f"File: {name}", f"Ref: {ref}"
    ]


async def test_the_notes_and_the_links_of_the_answer_are_shown_as_they_are(chk):
    copy_of(chk)
    reply = (
        "📣 Notice sent successfully\nChannel: <b>Black</b> & Clover\nPost: javascript:alert(1)\nMessage: 57\nNotice: https://t.me/c/123/9\n"
        f"ℹ️ Episode 05 is in 2 posts of that season; the newest one is used.\nℹ️ {GONE}\nFile: {NAME}\nRef: ab12"
    )
    await pressed(chk, LINK_YES, 2002, ACK_YES, lambda r: reply.replace("Ref: ab12", f"Ref: {r}"))
    assert last(chk)[1] == "\n".join(
        [
            "✅ <b>The subscribers are notified</b>",
            f"<code>{NAME}</code>",
            "📣 &lt;b&gt;Black&lt;/b&gt; &amp; Clover",  # (the post is no web link: it is left out; the notice is one)
            '📎 <a href="https://t.me/c/123/9">The notice under it</a>',
            "ℹ️ Episode 05 is in 2 posts of that season; the newest one is used.",
            f"ℹ️ {GONE}",
        ]
    )


async def test_a_very_long_channel_name_in_the_answer_is_cut(chk):
    copy_of(chk)
    long = "Black Clover English " * 12
    await pressed(chk, LINK_YES, 2002, ACK_YES, lambda r: sent_reply(r).replace("Channel: Black Clover English", f"Channel: {long}"))
    line = last(chk)[1].splitlines()[2]
    assert line == f"📣 {dbflow.clip(long.strip(), 80)}" and len(line) == len("📣 ") + 80 and line.endswith("…")


# ---------------------------------------------------------------------------
# No
# ---------------------------------------------------------------------------


async def test_no_after_a_replaced_link_tells_nobody_and_writes_nothing(chk):
    await link_replaced(chk)
    (qid, _text, _kw), = asked(chk)
    calls, sent = len(chk.client.get_calls), len(chk.client.sent)
    cb = await click(chk, OWNER, LINK_NO, msg_id=qid)
    assert cb.answers == [(None, False)] and cb.edits == [("👍 <b>Okay, nobody is notified</b>", None)]
    assert len(chk.client.sent) == sent and len(chk.client.get_calls) == calls and len(notices(chk)) == 1  # (the channel post bot knows already)
    assert chk.flow._busy == set() and chk.flow.flows == {}


async def test_no_after_a_swap_has_the_channel_post_bot_delete_the_earlier_notice(chk, ub):
    await swapped(chk, ub)
    (qid, _text, _kw), = asked(chk)
    cb = await click(chk, OWNER, SWAP_NO, msg_id=qid)
    assert cb.edits[0][0] == dbflow.processing_text("")
    nid, text, kw = await the_notice(chk, 2)
    ref = ref_of(text)
    assert text.splitlines() == [
        "Announce the replaced episode", f"Channel: {SHOW}", "Title: Tokyo Revengers", "Season: 1", "Episode: 05", "Notify: no", f"File: {NAME}", f"Ref: {ref}"
    ]
    assert kw["parse_mode"] is None
    await says(chk, nid, f"{ACK_NO}\nRef: {ref}")
    await wait_for(lambda: "earlier notice" in chk.client.edited[-1][1])
    assert chk.client.edited[-1][1] == (
        f"⏳ <b>Processing…</b>\n<code>{NAME}</code>\n📥 The channel post bot got it and is deleting the channel's earlier notice…"
    )
    await says(chk, nid, cleared_reply(ref, GONE))
    await chk.flow.idle()
    entity, text, buttons, message = last(chk)
    assert (entity, message, buttons) == (OWNER, qid, []) and text == f"👍 <b>Okay, nobody is notified</b>\n<code>{NAME}</code>\nℹ️ {GONE}"
    assert chk.flow._busy == set() and chk.flow.flows == {}


async def test_no_after_a_swap_when_there_was_no_earlier_notice_says_just_that(chk, ub):
    await swapped(chk, ub)
    (qid, _text, _kw), = asked(chk)
    await pressed(chk, SWAP_NO, qid, ACK_NO, cleared_reply)
    assert last(chk)[1] == f"👍 <b>Okay, nobody is notified</b>\n<code>{NAME}</code>"


# ---------------------------------------------------------------------------
# when it does not work
# ---------------------------------------------------------------------------


async def test_a_refusal_is_said_and_can_be_tried_again(chk):
    copy_of(chk)
    again = [("🔁 Try again", LINK_YES), ("✖ Close", "x:close")]
    _cb, _nid, _text, _kw, ref = await pressed(chk, LINK_YES, 2002, ACK_YES, lambda r: refused_reply(r, NOT_FOUND))
    entity, text, buttons, message = last(chk)
    assert (entity, message) == (OWNER, 2002) and text == notify_failed_text(NAME, NOT_FOUND, True) and buttons == again
    assert text == (
        f"❌ <b>The subscribers were not notified</b>\n<code>{NAME}</code>\n{NOT_FOUND}\nThe episode itself is replaced; only the notice is missing."
    )
    assert chk.flow._busy == set() and chk.flow.flows == {}
    _cb, _nid, text, _kw, ref2 = await pressed(chk, LINK_YES, 2002, ACK_YES, sent_reply)  # Try again is the same button: a new message, a new Ref
    assert ref2 != ref and text.splitlines()[0] == "Announce the replaced episode" and len(notices(chk)) == 2
    assert last(chk)[1].startswith("✅ <b>The subscribers are notified</b>")


async def test_a_refusal_to_delete_the_earlier_notice_is_said_and_can_be_tried_again(chk, ub):
    await swapped(chk, ub)
    (qid, _text, _kw), = asked(chk)
    reason = "The earlier notice of this channel could not be deleted: Posts older than 48 hours need the userbot."
    await pressed(chk, SWAP_NO, qid, ACK_NO, lambda r: refused_reply(r, reason))
    entity, text, buttons, message = last(chk)
    assert text == notify_failed_text(NAME, reason, False) and buttons == [("🔁 Try again", SWAP_NO), ("✖ Close", "x:close")]
    assert text == (
        f"❌ <b>The channel's earlier notice was not deleted</b>\n<code>{NAME}</code>\n{reason}\n"
        "Nobody is notified. The earlier notice stays until something new is posted in that channel or another episode of it is replaced."
    )


async def test_a_failure_without_a_reason_says_so(chk):
    copy_of(chk)
    await pressed(chk, LINK_YES, 2002, ACK_YES, lambda r: f"❌ Notice failed:\nRef: {r}")
    assert last(chk)[1].splitlines()[2] == "No reason was given."


async def test_a_channel_post_bot_that_does_not_answer_is_reported(chk):
    copy_of(chk)
    chk.flow.ack_wait = 0.1
    await click(chk, OWNER, LINK_YES, msg_id=2002)
    await the_notice(chk)
    await wait_for(lambda: "down or not responding" in chk.client.edited[-1][1])
    await chk.flow.idle()
    entity, text, buttons, message = last(chk)
    assert text == notify_down_text(NAME, 0.1, True) and buttons == [("🔁 Try again", LINK_YES), ("✖ Close", "x:close")]
    assert text == (
        "⚠️ <b>The channel post bot is down or not responding</b>\n"
        f"<code>{NAME}</code>\n"
        "It did not answer in the communication chat within 0 seconds, so the subscribers are not notified. The episode itself is replaced."
    )
    assert chk.flow.flows == {} and chk.flow._busy == set()


async def test_an_acknowledged_message_that_is_never_answered_is_not_called_down(chk):
    copy_of(chk)
    chk.flow.announce_wait, chk.flow.result_wait = 0.2, 30.0  # (the notice has a wait of its own: the replacement's is not it)
    await pressed(chk, LINK_YES, 2002, ACK_YES)
    await wait_for(lambda: "No word" in chk.client.edited[-1][1])
    await chk.flow.idle()
    entity, text, buttons, message = last(chk)
    assert text == notify_silent_text(NAME, 0.2, True) and buttons == [("🔁 Try again", LINK_YES), ("✖ Close", "x:close")]
    assert text == (
        "⚠️ <b>No word from the channel post bot</b>\n"
        f"<code>{NAME}</code>\n"
        "It got the message but did not say whether the notice is posted in 0 minutes. Check the channel, then try again."
    )


async def test_a_no_that_is_acknowledged_but_never_answered_is_worded_for_the_deletion(chk, ub):
    await swapped(chk, ub)
    (qid, _text, _kw), = asked(chk)
    chk.flow.announce_wait = 0.2
    await pressed(chk, SWAP_NO, qid, ACK_NO)
    await wait_for(lambda: "No word" in chk.client.edited[-1][1])
    await chk.flow.idle()
    entity, text, buttons, message = last(chk)
    assert text == notify_silent_text(NAME, 0.2, False) and buttons == [("🔁 Try again", SWAP_NO), ("✖ Close", "x:close")]
    assert text.splitlines()[2] == (
        "It got the message but did not say whether the earlier notice is deleted in 0 minutes. Check the channel, then try again."
    )


async def test_an_answer_without_a_ref_that_replies_to_the_message_is_taken(chk):
    copy_of(chk)
    cb, nid, text, kw, ref = await pressed(chk, LINK_YES, 2002)
    await says(chk, nid, ACK_YES)  # (no Ref line: what tells it is whose message this is a reply to)
    await says(chk, nid, sent_reply(ref).rsplit("\nRef:", 1)[0])
    await chk.flow.idle()
    assert last(chk)[1].startswith("✅ <b>The subscribers are notified</b>") and chk.flow.flows == {}


async def test_the_notice_gets_more_time_than_the_channel_post_bots_longest_search(chk):
    # it waits for its turn behind a publication, then reads the channel for up to 80 seconds
    assert dbflow.ANNOUNCE_WAIT >= 180 and chk.flow.announce_wait == dbflow.ANNOUNCE_WAIT


async def test_the_waiting_texts_of_a_no_are_worded_for_the_deletion(chk, ub):
    await swapped(chk, ub)
    (qid, _text, _kw), = asked(chk)
    chk.flow.ack_wait = 0.1
    await click(chk, OWNER, SWAP_NO, msg_id=qid)
    await the_notice(chk, 2)
    await wait_for(lambda: "down or not responding" in chk.client.edited[-1][1])
    await chk.flow.idle()
    assert last(chk)[1].endswith("so the channel's earlier notice was not deleted. The episode itself is replaced.")
    assert notify_silent_text(NAME, 120, False).splitlines()[2] == (
        "It got the message but did not say whether the earlier notice is deleted in 2 minutes. Check the channel, then try again."
    )


async def test_a_notice_that_cannot_be_written_is_reported_and_can_be_tried_again(chk):
    copy_of(chk)
    chk.client.message_errors[COMM] = RuntimeError("not a member")
    await click(chk, OWNER, LINK_YES, msg_id=2002)
    await chk.flow.idle()
    entity, text, buttons, message = last(chk)
    assert text == (
        f"⚠️ <b>I could not write in the communication chat</b>\n<code>{NAME}</code>\n{dbflow._why(RuntimeError('not a member'))}\n"
        "Nobody was told. Is the bot a member of that chat?"
    )
    assert buttons == [("🔁 Try again", LINK_YES), ("✖ Close", "x:close")] and chk.flow.flows == {} and chk.flow._busy == set()


async def test_a_file_that_is_gone_from_the_database_channel_is_said(chk):
    await click(chk, OWNER, LINK_YES, msg_id=2002)  # (no such message)
    await chk.flow.idle()
    assert last(chk)[1] == (
        "❌ <b>That file is not in the Database Channel anymore</b>\nIt was deleted there, so I cannot tell which episode it is."
    )
    assert not notices(chk) and chk.flow._busy == set()
    chk.client.messages[COPY] = FakeMessage("only text is left", mid=COPY)  # a message without a file is no episode either
    await click(chk, OWNER, LINK_YES, msg_id=2002)
    await chk.flow.idle()
    assert last(chk)[1].startswith("❌ <b>That file is not in the Database Channel anymore</b>") and not notices(chk)


@pytest.mark.parametrize("name", ["Tokyo Revengers Movie.mkv", "[S01E05].mkv", ""])
async def test_a_file_name_that_names_no_episode_is_said(chk, name):
    copy_of(chk, name)
    await click(chk, OWNER, LINK_YES, msg_id=2002)
    await chk.flow.idle()
    shown_name = f"<code>{name}</code>\n" if name else ""
    assert last(chk)[1] == (
        f"⚠️ <b>The subscribers were not notified</b>\n{shown_name}I cannot tell the title and the episode number from the file name."
    )
    assert not notices(chk) and chk.flow._busy == set()


async def test_an_unexpected_error_is_shown_instead_of_leaving_processing_on_the_screen(chk):
    async def broken(*a, **k):
        raise RuntimeError("boom")

    chk.client.get_messages = broken
    await click(chk, OWNER, LINK_YES, msg_id=2002)
    await chk.flow.idle()
    assert last(chk)[1] == f"❌ <b>Something went wrong</b>\n{dbflow._why(RuntimeError('boom'))}"
    assert last(chk)[2] == [("🔁 Try again", LINK_YES), ("✖ Close", "x:close")] and chk.flow._busy == set()


async def test_a_second_tap_while_it_works_does_nothing(chk):
    copy_of(chk)
    await click(chk, OWNER, LINK_YES, msg_id=2002)
    again = await click(chk, OWNER, LINK_YES, msg_id=2002)
    assert again.answers == [("I'm already on it…", False)] and again.edits == []
    await the_notice(chk)
    assert len(notices(chk)) == 1


async def test_shutdown_stops_a_question_that_waits_for_the_channel_post_bot(chk):
    copy_of(chk)
    await click(chk, OWNER, LINK_YES, msg_id=2002)
    await the_notice(chk)
    await chk.flow.shutdown()
    assert chk.flow._tasks == set() and chk.flow.flows == {} and chk.flow._busy == set()


async def test_the_answers_of_another_flow_are_not_taken_for_the_notice(chk):
    copy_of(chk)
    await click(chk, OWNER, LINK_YES, msg_id=2002)
    nid, text, _kw = await the_notice(chk)
    ref = ref_of(text)
    await says(chk, nid, f"🔎 Episode check finished\nFound: no\nRef: {ref}")  # (what a check says is of no use to this)
    await asyncio.sleep(0.05)
    assert chk.flow.flows[ref].inbox.empty()
    await says(chk, nid, sent_reply(ref))
    await chk.flow.idle()
    assert last(chk)[1].startswith("✅ <b>The subscribers are notified</b>")


# ---------------------------------------------------------------------------
# who may press, broken buttons
# ---------------------------------------------------------------------------


async def test_strangers_cannot_press_the_notify_buttons(chk):
    copy_of(chk)
    for data in (LINK_YES, LINK_NO, SWAP_YES, SWAP_NO):
        cb = await click(chk, STRANGER, data, msg_id=2002)
        assert cb.edits == []
    assert not notices(chk) and chk.flow._busy == set()


async def test_a_guest_admin_cannot_use_the_notify_buttons_of_an_older_question(chk):
    await make_guest(chk)
    copy_of(chk)
    for data in (LINK_YES, LINK_NO, SWAP_YES, SWAP_NO):
        cb = await click(chk, GUEST, data, msg_id=2002)
        assert cb.answers == [("Guest admins can't upload to the Database Channel.", True)] and cb.edits == []
    assert not chk.client.sent


@pytest.mark.parametrize(
    "data",
    [
        "dbu:q", "dbu:q:y", f"dbu:q:y:{SAME}", f"dbu:q:y:{SAME}:{SHOW}",  # too short
        f"dbu:q:y:{SAME}:{SHOW}:s:9",  # too long
        f"dbu:q:z:{SAME}:{SHOW}:s", f"dbu:q:y:{SAME}:{SHOW}:x", f"dbu:q:Y:{SAME}:{SHOW}:s",  # not one of the words
        f"dbu:q:y:0:{SHOW}:s", f"dbu:q:y:-3:{SHOW}:s", f"dbu:q:y:{SAME}:0:s", "dbu:q:y:a:b:c", f"dbu:q:n:{SAME}:abc:l",
    ],
)
async def test_a_button_that_is_not_one_of_ours_does_nothing(chk, data):
    copy_of(chk, mid=SAME)
    cb = await click(chk, OWNER, data, msg_id=2002)
    assert cb.edits == [] and cb.answers == [(None, False)] and not chk.client.sent and chk.flow._busy == set()


def test_the_buttons_fit_telegrams_limit_even_for_the_biggest_ids():
    for kind in "ls":
        for answer in "yn":
            assert len(notify_data(answer, 2147483647, -1009999999999, kind).encode()) <= dbflow.CALLBACK_MAX
    assert notify_data("y", 7, -1004000000003, "l") == "dbu:q:y:7:-1004000000003:l"


# ---------------------------------------------------------------------------
# the words
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("📣 Notice sent successfully\nChannel: X\nRef: ab12", ("ok", "")),
        ("🧹 Notice cleared\nChannel: X\nRef: ab12", ("ok", "")),
        ("NOTICE SENT SUCCESSFULLY", ("ok", "")),
        ("📥 Message received - posting the notice…\nRef: ab12", ("ack", "")),
        ("📥 Message received - clearing the channel's earlier notice…\nRef: ab12", ("ack", "")),
        ("❌ Notice failed: I could not find episode 05\nFile: a.mkv\nRef: ab12", ("fail", "I could not find episode 05")),
        ("notice failed:   many   spaces  here", ("fail", "many spaces here")),
        ("❌ Notice failed: the notice cleared nothing", ("fail", "the notice cleared nothing")),  # a failure wins
        ("hello", ("other", "")),
    ],
)
def test_what_the_post_bot_says_about_a_notice_is_told_apart(text, expected):
    assert classify(text) == expected


def test_the_message_for_the_channel_post_bot_has_what_it_needs():
    assert announce_notice_text(channel=-1001, title="Black Clover", season=2, episode="08", notify=True, file="a.mkv", ref="r1").splitlines() == [
        "Announce the replaced episode", "Channel: -1001", "Title: Black Clover", "Season: 2", "Episode: 08", "Notify: yes", "File: a.mkv", "Ref: r1"
    ]
    assert announce_notice_text(channel=-1001, title="Black Clover", season=2, episode="08", notify=False, file="a.mkv", ref="r1").splitlines()[5] == "Notify: no"


def test_the_question_names_the_episode_and_escapes_the_file_name():
    text = notify_question_text("a & <b>.mkv", Ask(SHOW, "t", 2, "<8>"))
    assert text.splitlines()[1:3] == ["<code>a &amp; &lt;b&gt;.mkv</code>", "🎞 Season 2, episode &lt;8&gt; was replaced."]


def test_the_answers_are_shown_without_anything_that_could_be_taken_for_markup():
    reply = "📣 Notice sent successfully\nChannel: A <i>& B</i>\nPost: https://x.y/<b>\nNotice: https://t.me/a/1\nℹ️ <u>note</u>\nFile: f\nRef: r"
    assert notified_text("n & <m>.mkv", reply).splitlines() == [
        "✅ <b>The subscribers are notified</b>", "<code>n &amp; &lt;m&gt;.mkv</code>", "📣 A &lt;i&gt;&amp; B&lt;/i&gt;",
        '📎 <a href="https://t.me/a/1">The notice under it</a>', "ℹ️ &lt;u&gt;note&lt;/u&gt;",
    ]
    assert quiet_text() == "👍 <b>Okay, nobody is notified</b>"
    assert quiet_text("a.mkv", "🧹 Notice cleared\nℹ️ one\nℹ️ " + "x" * 400).splitlines() == [
        "👍 <b>Okay, nobody is notified</b>", "<code>a.mkv</code>", "ℹ️ one", dbflow.clip("ℹ️ " + "x" * 400, 200),
    ]
    assert len(notify_failed_text("a.mkv", "y" * 900, True).splitlines()[2]) <= 600
    assert notify_failed_text("a.mkv", "", False).splitlines()[2] == "No reason was given."
