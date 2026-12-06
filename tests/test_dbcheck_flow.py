"""Is the episode posted in the channel of the format already?  After a manual rename the bot asks the channel post bot first
(``Check if the episode is already uploaded``); a post that has the episode turns the upload offer into "replace it?",
anything else is the offer as it always was.  Yes to "replace it?" uploads the file with the default caption and has the
channel post bot put its link on the post (``Replace the link of the published post``)."""
import asyncio
from types import SimpleNamespace

import pytest

from bot import dbflow
from bot.app import App
from bot.config import load_config
from bot.db import Database
from bot.dbflow import Ask, Found, ask_about, check_notice_text, classify, default_caption, read_check, replace_notice_text
from bot.tg import errors

from .appkit import GUEST, OWNER, click, env_for
from .test_dbflow import COMM, DB, NAME, SHOW, deliver, make_guest, manual_job, notices, post_bot_says, ref_of, the_notice, wait_for
from .tgfakes import FakeClient, document_message, flat_buttons

CHECKING = f"🔍 <b>Checking whether this episode is already uploaded…</b>\n<code>{NAME}</code>"
ACK = "📥 Message received - looking for the episode in the channel…"
POST = "https://t.me/blackclover/57"
OLD_LINK = "https://t.me/FileStoreBot?start=old"
NEW_LINK = "https://t.me/FileStoreBot?start=new"
YES = f"dbu:r:{OWNER}:555:{SHOW}:57"
NO = f"dbu:n:{OWNER}:555"
CAPTION = "<b>[S01E05] Tokyo Revengers [1080p]</b>"

QUESTION = (
    "♻️ <b>This episode is already uploaded in the channel</b>\n"
    f"<code>{NAME}</code>\n"
    "🎞 Season 1, episode 05 - in <b>Black Clover Season 2</b>\n"
    f'📎 <a href="{POST}">The post</a>\n'
    "🔘 Its button: <b>Download Episode 05</b>\n"
    "Do you want to replace it with this file? The link of that button becomes the link of this file; nothing else in the post changes."
)


@pytest.fixture
async def chk(tmp_path):
    """Like ``up`` of test_dbflow, with the check switched on (and short waits)."""
    cfg = load_config(env_for(tmp_path, DB_Channel=str(DB), Communication_chat=str(COMM), CHECK_UPLOADED="on"))
    db = Database(f"sqlite+aiosqlite:///{tmp_path}/app.db")
    await db.init()
    client = FakeClient()
    app = App(client, cfg, db)
    flow = app.dbflow
    flow.ack_wait, flow.result_wait, flow.delete_wait = 2.0, 4.0, 4.0
    flow.check_ack_wait, flow.check_wait = 1.0, 3.0
    flow.link_poll, flow.link_wait = 0.01, 0.05
    app._register()
    yield SimpleNamespace(app=app, client=client, db=db, cfg=cfg, tmp=tmp_path, flow=flow)
    await app.shutdown()
    await db.close()


def found_reply(ref, *, post=57, banner="Black Clover Season 2", link=POST, button="Download Episode 05", note="", name=NAME):
    lines = ["🔎 Episode check finished", "Found: yes", "Channel: Black Clover English", "Season: 1"]
    if banner is not None:
        lines.append(f"Banner: {banner}")
    lines += ["Episode: 05"]
    if post is not None:
        lines.append(f"Message: {post}")
    if link is not None:
        lines.append(f"Post: {link}")
    lines.append(f"Button: {button} → {OLD_LINK}")
    if note:
        lines.append(f"Note: {note}")
    return "\n".join([*lines, f"File: {name}", f"Ref: {ref}"])


def missing_reply(ref, note=""):
    lines = ["🔎 Episode check finished", "Found: no", "Channel: Black Clover English", "Season: 1", "Episode: 05"]
    if note:
        lines.append(f"Note: {note}")
    return "\n".join([*lines, f"File: {NAME}", f"Ref: {ref}"])


def updated_reply(ref, *notes):
    lines = ["🔄 Post updated successfully", "Channel: Black Clover English", f"Post: {POST}", "Message: 57", f"Button: Download Episode 05 → {NEW_LINK}", "Episode: 05"]
    return "\n".join([*lines, *[f"ℹ️ {n}" for n in notes], f"File: {NAME}", f"Ref: {ref}"])


async def delivered(chk, *, name=NAME, channel=SHOW, target=OWNER, mid=555):
    """The renamed episode is in the chat of the user, and the offer comes."""
    chk.client.messages[mid] = document_message(name, 10 * 1024 * 1024, mid=mid)
    await chk.app.dbflow.offer(manual_job(name=name, channel=channel), target, SimpleNamespace(id=mid))


async def checked(chk, **kw):
    """The offer is made and the check notice is in the communication chat: its message id and its Ref."""
    await delivered(chk, **kw)
    nid, text, _kw = await the_notice(chk)
    return nid, ref_of(text)


async def says(chk, nid, text):
    await post_bot_says(chk, text, reply_to=nid)


async def answered(chk, reply, **kw):
    """The channel post bot acknowledges the check and answers it; ``reply`` is its text with ``{ref}`` for the Ref."""
    nid, ref = await checked(chk, **kw)
    await says(chk, nid, f"{ACK}\nRef: {ref}")
    await says(chk, nid, reply(ref) if callable(reply) else reply.format(ref=ref))
    await chk.flow.idle()
    return nid, ref


def shown(chk):
    """The message the check ended in: its text, its buttons and the message it edited."""
    entity, text, kw = chk.client.edited[-1]
    return entity, text, flat_buttons(kw["buttons"]) if kw["buttons"] else [], kw["message"]


def usual(extra="", name=NAME, channel=SHOW):
    return dbflow.offer_text(name, dbflow.episode_of(name), channel, extra)


USUAL_BUTTONS = [("✅ Yes", f"dbu:y:{OWNER}:555:{SHOW}"), ("❌ No", NO)]


# ---------------------------------------------------------------------------
# what is asked
# ---------------------------------------------------------------------------


async def test_the_offer_first_checks_whether_the_episode_is_posted(chk):
    await delivered(chk)
    (entity, text, kw), = chk.client.sent
    assert (entity, kw["reply_to"], kw["parse_mode"], kw.get("buttons")) == (OWNER, 555, "html", None)  # nothing to press yet
    assert text == CHECKING
    nid, notice, nkw = await the_notice(chk)
    assert nid == 2002 and nkw["parse_mode"] is None  # plain text: nothing in a file name can be taken for formatting
    ref = ref_of(notice)
    assert notice.splitlines() == [
        "Check if the episode is already uploaded", f"Channel: {SHOW}", "Title: Tokyo Revengers", "Season: 1", "Episode: 05", f"File: {NAME}", f"Ref: {ref}"
    ]
    assert chk.flow.flows[ref].kind == "check" and chk.client.edited == [] and not chk.client.forwarded and not chk.client.files


@pytest.mark.parametrize(
    "name, title, season, episode",
    [
        ("[S01E05] Tokyo Revengers [1080p].mkv", "Tokyo Revengers", 1, "05"),
        ("[S02E08] Black Clover [1080p].mkv", "Black Clover", 2, "08"),
        ("Black Clover S03E22 [1080p].mkv", "Black Clover", 3, "22"),
        ("Naruto - 12 [480p].mkv", "Naruto", 1, "12"),  # no season in the file: season 1
        ("[S01E22] Naruto Shippuden [1080p x265].mkv", "Naruto Shippuden", 1, "22"),
        ("One Piece 1147 [720p].mkv", "One Piece", 1, "1147"),
        ("[S2-08] Black Clover - Season 2 [720p].mkv", "Black Clover - Season 2", 2, "08"),
        ("[S10E01]   Dragon   Ball   Super.mkv", "Dragon Ball Super", 10, "01"),
    ],
)
def test_the_title_the_season_and_the_episode_come_from_the_renamed_file(name, title, season, episode):
    assert ask_about(name, SHOW) == Ask(SHOW, title, season, episode)


@pytest.mark.parametrize(
    "name, channel",
    [
        (NAME, None),  # the format has no Channel: there is no channel to look in
        (NAME, 0),
        ("Tokyo Revengers Movie.mkv", SHOW),  # no episode number: nothing to look for
        ("[S01E05].mkv", SHOW),  # no title
        ("", SHOW),
    ],
)
def test_nothing_is_asked_without_a_channel_a_title_or_an_episode(name, channel):
    assert ask_about(name, channel) is None


@pytest.mark.parametrize("name, channel", [(NAME, None), ("Tokyo Revengers Movie.mkv", SHOW)])
async def test_a_file_that_cannot_be_asked_about_gets_the_usual_offer_at_once(chk, name, channel):
    await delivered(chk, name=name, channel=channel)
    (entity, text, kw), = chk.client.sent
    assert entity == OWNER and text == usual(name=name, channel=channel) and "Checking" not in text
    assert flat_buttons(kw["buttons"]) == [("✅ Yes", f"dbu:y:{OWNER}:555:{channel or 0}"), ("❌ No", NO)]
    assert not notices(chk) and chk.flow.flows == {}


async def test_with_the_check_switched_off_the_offer_comes_at_once(chk):
    chk.flow.check_enabled = False
    await delivered(chk)
    (_entity, text, kw), = chk.client.sent
    assert text == usual() and flat_buttons(kw["buttons"]) == USUAL_BUTTONS and not notices(chk)


@pytest.mark.parametrize("value, expected", [("", True), ("on", True), ("1", True), ("yes", True), ("off", False), ("0", False), ("false", False), ("no", False)])
def test_the_check_is_switched_with_check_uploaded(tmp_path, value, expected):
    extra = {"CHECK_UPLOADED": value}
    env = env_for(tmp_path, **extra)
    assert load_config(env).check_uploaded is expected
    assert load_config({k: v for k, v in env.items() if k != "CHECK_UPLOADED"}).check_uploaded is True  # on unless it is switched off


async def test_a_file_sent_to_a_channel_is_checked_and_asked_about_in_the_chat_of_the_user(chk):
    await delivered(chk, target=SHOW)
    (entity, _text, kw), = chk.client.sent
    assert entity == OWNER and kw["reply_to"] == 40  # the file the user sent, not the one in the channel
    nid, text, _ = await the_notice(chk)
    await says(chk, nid, f"{ACK}\nRef: {ref_of(text)}")
    await says(chk, nid, found_reply(ref_of(text)))
    await chk.flow.idle()
    assert (shown(chk)[2][0][1]) == f"dbu:r:{SHOW}:555:{SHOW}:57"  # Yes finds the file again where it is


# ---------------------------------------------------------------------------
# what the answer turns the message into
# ---------------------------------------------------------------------------


async def test_a_post_that_has_the_episode_turns_the_message_into_the_question(chk):
    await answered(chk, found_reply)
    entity, text, buttons, message = shown(chk)
    assert (entity, message) == (OWNER, 2001)  # the "Checking…" message itself
    assert text == QUESTION
    assert buttons == [("✅ Yes, replace it", YES), ("❌ No", NO)]
    kw = chk.client.edited[-1][2]
    assert kw["parse_mode"] == "html" and kw["link_preview"] is False
    assert len(chk.client.sent) == 2 and not chk.client.forwarded and not chk.client.files  # nothing is uploaded until Yes
    assert chk.flow.flows == {} and chk.flow._busy == set()


async def test_the_answer_of_another_banner_and_button_is_shown_as_it_is(chk):
    await answered(chk, lambda ref: found_reply(ref, banner="Naruto Shippuden season 2", button="Watch  ▶ 05"))
    text = shown(chk)[1]
    assert "🎞 Season 1, episode 05 - in <b>Naruto Shippuden season 2</b>" in text and "🔘 Its button: <b>Watch ▶ 05</b>" not in text
    assert "🔘 Its button: <b>Watch  ▶ 05</b>" in text


async def test_a_post_without_a_banner_or_a_link_or_a_button_name_is_asked_about_all_the_same(chk):
    def bare(ref):
        return "\n".join(["🔎 Episode check finished", "Found: yes", "Message: 57", f"Ref: {ref}"])

    await answered(chk, bare)
    assert shown(chk)[1] == (
        "♻️ <b>This episode is already uploaded in the channel</b>\n"
        f"<code>{NAME}</code>\n"
        "🎞 Season 1, episode 05\n"
        "Do you want to replace it with this file? The link of that button becomes the link of this file; nothing else in the post changes."
    )
    assert shown(chk)[2] == [("✅ Yes, replace it", YES), ("❌ No", NO)]


@pytest.mark.parametrize("link", ["javascript:alert(1)", 'https://t.me/x"onclick="y', "https://t.me/a b", "t.me/blackclover/57", "https://t.me/<b>"])
async def test_a_link_that_is_no_safe_web_link_is_not_made_a_link(chk, link):
    await answered(chk, lambda ref: found_reply(ref, link=link))
    text = shown(chk)[1]
    assert "<a href" not in text and "The post" not in text and "Do you want to replace it" in text


async def test_the_names_of_the_banner_and_the_button_are_escaped(chk):
    await answered(chk, lambda ref: found_reply(ref, banner="Fate <Zero> & Co", button="<b>Episode 05</b>"))
    text = shown(chk)[1]
    assert "<b>Fate &lt;Zero&gt; &amp; Co</b>" in text and "<b>&lt;b&gt;Episode 05&lt;/b&gt;</b>" in text
    assert "<Zero>" not in text


async def test_a_post_that_is_not_there_gets_the_usual_offer(chk):
    await answered(chk, missing_reply)
    entity, text, buttons, message = shown(chk)
    assert (entity, message) == (OWNER, 2001)
    assert text == (
        "📤 <b>Upload this episode to the Database Channel?</b>\n"
        f"<code>{NAME}</code>\n"
        "🎞 Episode: <b>05</b>\n"
        f"📣 Channel: <code>{SHOW}</code>: the channel post bot posts it there."
    )
    assert buttons == USUAL_BUTTONS  # exactly what the offer has always been


async def test_what_the_channel_post_bot_noted_is_shown_under_the_offer(chk):
    note = "Episode 05 is already posted (message 57) but its only link button names another episode, so I cannot replace its link automatically."
    await answered(chk, lambda ref: missing_reply(ref, note))
    assert shown(chk)[1] == usual(f"ℹ️ {note}") and shown(chk)[1].endswith(note)
    assert shown(chk)[2] == USUAL_BUTTONS


async def test_a_note_is_escaped_and_cut(chk):
    await answered(chk, lambda ref: missing_reply(ref, "Several <banners> match " + "x" * 700))
    text = shown(chk)[1]
    assert "&lt;banners&gt;" in text and "<banners>" not in text and len(text.splitlines()[-1]) <= 520


@pytest.mark.parametrize("post", [None, "0", "abc", "57 58", "-3", "1" * 13])
async def test_a_hit_without_a_usable_post_number_is_not_a_hit(chk, post):
    await answered(chk, lambda ref: found_reply(ref, post=post))
    assert shown(chk)[1] == usual() and shown(chk)[2] == USUAL_BUTTONS


async def test_found_has_to_say_yes(chk):
    await answered(chk, lambda ref: found_reply(ref).replace("Found: yes", "Found: maybe"))
    assert shown(chk)[1] == usual()


def test_the_answer_of_the_check_is_read():
    ref = "abc123"
    assert read_check(found_reply(ref)) == (Found(57, POST, "Black Clover Season 2", "Download Episode 05"), "")
    assert read_check(found_reply(ref, note="Episode 05 is in 2 posts of that season;  the newest one is used.")) == (
        Found(57, POST, "Black Clover Season 2", "Download Episode 05"), "Episode 05 is in 2 posts of that season; the newest one is used.",
    )
    assert read_check(missing_reply(ref)) == (None, "") and read_check(missing_reply(ref, "why")) == (None, "why")
    assert read_check("Found: YES\nMESSAGE: 9") == (Found(9), "")
    assert read_check("") == (None, "") and read_check(None) == (None, "")


# ---------------------------------------------------------------------------
# a check that gives no answer
# ---------------------------------------------------------------------------


async def test_a_failed_check_is_said_above_the_usual_offer(chk):
    reason = "Telegram would not let the bot read the channel: Telegram refused (ChannelPrivateError). The bot can't access that channel any more (removed or banned?)."
    nid, ref = await checked(chk)
    await says(chk, nid, f"{ACK}\nRef: {ref}")
    await says(chk, nid, f"❌ Check failed: {reason}\nFile: {NAME}\nRef: {ref}")
    await chk.flow.idle()
    assert shown(chk)[1] == usual(f"⚠️ I could not check whether this episode is already uploaded: {reason}")
    assert shown(chk)[2] == USUAL_BUTTONS and shown(chk)[3] == 2001


async def test_a_failure_without_a_reason_says_so(chk):
    nid, ref = await checked(chk)
    await says(chk, nid, f"❌ Check failed:\nRef: {ref}")
    await chk.flow.idle()
    assert shown(chk)[1] == usual("⚠️ I could not check whether this episode is already uploaded: No reason was given.")


async def test_a_channel_post_bot_that_is_down_does_not_hold_up_the_offer(chk):
    chk.flow.check_ack_wait = 0.05
    await delivered(chk)
    await chk.flow.idle()
    assert shown(chk)[1] == usual("⚠️ I could not check whether this episode is already uploaded: The channel post bot did not answer within 0 seconds (down?).")
    assert shown(chk)[2] == USUAL_BUTTONS and chk.flow.flows == {}


async def test_a_check_that_is_acknowledged_but_never_answered_gives_up_in_the_end(chk):
    chk.flow.check_wait = 0.1
    nid, ref = await checked(chk)
    await says(chk, nid, f"{ACK}\nRef: {ref}")
    await chk.flow.idle()
    assert shown(chk)[1] == usual("⚠️ I could not check whether this episode is already uploaded: The channel post bot did not say what it found in 0 seconds.")
    assert chk.flow.flows == {}


async def test_an_answer_that_comes_too_late_is_dropped(chk):
    chk.flow.check_wait = 0.05
    nid, ref = await checked(chk)
    await says(chk, nid, f"{ACK}\nRef: {ref}")
    await chk.flow.idle()
    edits = len(chk.client.edited)
    await says(chk, nid, found_reply(ref))  # the offer is there already: nothing changes
    await asyncio.sleep(0.05)
    assert len(chk.client.edited) == edits and "Upload this episode" in shown(chk)[1] and chk.flow.flows == {}


async def test_a_notice_that_cannot_be_written_gives_the_usual_offer(chk):
    chk.client.message_errors[COMM] = RuntimeError("chat not found")
    await delivered(chk)
    await chk.flow.idle()
    text = shown(chk)[1]
    assert text.startswith(usual().rstrip()) and "I could not write in the communication chat (RuntimeError: chat not found)" in text
    assert shown(chk)[2] == USUAL_BUTTONS and chk.flow.flows == {} and not chk.flow._check_lock.locked()


async def test_an_unexpected_error_still_ends_in_the_usual_offer(chk, monkeypatch):
    def broken(reply):
        raise RuntimeError("boom")

    monkeypatch.setattr(dbflow, "read_check", broken)
    await answered(chk, found_reply)
    assert shown(chk)[1] == usual("⚠️ I could not check whether this episode is already uploaded: RuntimeError: boom")
    assert shown(chk)[2] == USUAL_BUTTONS and chk.flow.flows == {}


async def test_a_message_that_was_deleted_meanwhile_does_not_break_anything(chk):
    async def refuse(*a, **k):
        raise errors.MessageIdInvalidError(request=None)

    chk.client.edit_message = refuse
    await answered(chk, found_reply)
    assert chk.flow.flows == {} and not chk.flow._check_lock.locked()


# ---------------------------------------------------------------------------
# checks wait for each other; answers go to their own question
# ---------------------------------------------------------------------------


async def test_checks_wait_for_each_other(chk):
    names = {555: NAME, 556: "[S01E06] Tokyo Revengers [1080p].mkv"}
    for mid, name in names.items():
        chk.client.messages[mid] = document_message(name, 10 * 1024 * 1024, mid=mid)
        await chk.app.dbflow.offer(manual_job(name=name), OWNER, SimpleNamespace(id=mid))
    first_id, first, _ = await the_notice(chk)
    await asyncio.sleep(0.05)
    assert len(notices(chk)) == 1 and "Episode: 05" in first  # the second one is not asked while the first is being looked at
    ref = ref_of(first)
    await says(chk, first_id, f"{ACK}\nRef: {ref}")
    await says(chk, first_id, found_reply(ref))
    second_id, second, _ = await the_notice(chk, 2)
    assert "Episode: 06" in second and ref_of(second) != ref
    ref2 = ref_of(second)
    await says(chk, second_id, f"{ACK}\nRef: {ref2}")
    await says(chk, second_id, missing_reply(ref2).replace("Episode: 05", "Episode: 06"))
    await chk.flow.idle()
    questions = {kw["message"]: (text, kw["buttons"]) for _e, text, kw in chk.client.edited}
    assert set(questions) == {2001, 2002} and "already uploaded in the channel" in questions[2001][0]
    assert "Upload this episode to the Database Channel?" in questions[2002][0]  # (message 2002: the second "Checking…" message was sent right after the first)


async def test_a_second_check_is_not_held_up_by_one_that_gave_up(chk):
    chk.flow.check_ack_wait = 0.05
    await chk.app.dbflow.offer(manual_job(), OWNER, SimpleNamespace(id=555))
    await chk.flow.idle()
    chk.flow.check_ack_wait = 1.0
    await chk.app.dbflow.offer(manual_job(), OWNER, SimpleNamespace(id=556))
    nid, text, _ = await the_notice(chk, 2)
    await says(chk, nid, found_reply(ref_of(text)))
    await chk.flow.idle()
    assert "already uploaded in the channel" in shown(chk)[1]


async def test_what_a_check_says_is_of_no_use_to_an_upload_and_the_other_way_round(chk):
    up_flow = dbflow.Flow(ref="u1")
    check_flow = dbflow.Flow(ref="c1", kind="check")
    chk.flow.flows.update({"u1": up_flow, "c1": check_flow})
    await post_bot_says(chk, found_reply("u1"))  # a check result that names the upload's Ref
    await post_bot_says(chk, "✅ Post published successfully\nRef: c1")  # a publication that names the check's Ref
    assert up_flow.inbox.empty() and check_flow.inbox.empty()
    await post_bot_says(chk, found_reply("c1"))
    await post_bot_says(chk, "✅ Post published successfully\nRef: u1")
    await post_bot_says(chk, "📥 Message received - x\nRef: u1")
    await post_bot_says(chk, "❌ Publication failed: no\nRef: c1")  # a failure and an acknowledgement go to whoever they name
    assert [k for k, _t in list(up_flow.inbox._queue)] == ["ok", "ack"] and [k for k, _t in list(check_flow.inbox._queue)] == ["ok", "fail"]


# ---------------------------------------------------------------------------
# No
# ---------------------------------------------------------------------------


async def test_no_asks_the_question_the_no_of_the_upload_offer_asks_and_uploads_nothing(chk):
    await answered(chk, found_reply)
    cb = await click(chk, OWNER, NO, msg_id=2001)
    text, buttons = cb.edits[-1]
    assert text == dbflow.link_question_text() and "Nothing is published" in text
    assert flat_buttons(buttons) == [("✅ Yes", f"dbu:l:{OWNER}:555"), ("❌ No", "dbu:z")]
    other = await click(chk, OWNER, NO, msg_id=77)  # the No of the upload offer itself: the same button, the same question
    assert other.edits[-1][0] == text and flat_buttons(other.edits[-1][1]) == flat_buttons(buttons)
    assert not chk.client.forwarded and not chk.client.files and len(notices(chk)) == 1  # (only the check itself was written)
    cb = await click(chk, OWNER, "dbu:z", msg_id=2001)
    assert "not uploaded" in cb.edits[-1][0] and not chk.client.forwarded and not chk.client.files


async def test_yes_to_the_link_question_after_no_is_the_usual_upload_without_a_replacement(chk):
    await answered(chk, found_reply)
    await click(chk, OWNER, NO, msg_id=2001)
    await click(chk, OWNER, f"dbu:l:{OWNER}:555", msg_id=2001)
    await chk.flow.idle()
    assert chk.client.forwarded == [(DB, 555, OWNER, {"drop_author": True})] and chk.client.files == []
    assert all("Replace the link" not in text for _n, text, _k in notices(chk))


# ---------------------------------------------------------------------------
# Yes: upload with the default caption, have the link replaced
# ---------------------------------------------------------------------------


async def test_yes_uploads_the_file_with_the_default_caption_and_asks_for_the_replacement(chk):
    chk.client.messages[555] = document_message(NAME, 10 * 1024 * 1024, mid=555, caption="<b>x</b> a caption of the format")
    cb = await click(chk, OWNER, YES, msg_id=2001)
    assert cb.edits[-1][0].startswith("⏳ <b>Processing…</b>") and cb.edits[-1][1] is None and cb.answers
    nid, text, kw = await the_notice(chk)
    (entity, file, fkw), = chk.client.files
    assert entity == DB and file is chk.client.messages[555] and fkw == {"caption": CAPTION, "parse_mode": "html"}
    assert chk.client.forwarded == [] and chk.client.downloads == []  # copied inside Telegram, with the caption of its name
    ref = ref_of(text)
    assert text.splitlines() == [
        "Replace the link of the published post", f"Channel: {SHOW}", "Message: 57", "Episode: 05", f"File: {NAME}", "Post: 3001", f"Ref: {ref}"
    ]
    assert kw["parse_mode"] is None and chk.flow.flows[ref].kind == ""
    await says(chk, nid, f"📥 Message received - replacing the link…\nRef: {ref}")
    await wait_for(lambda: "replacing the link" in chk.client.edited[-1][1])
    assert chk.client.edited[-1][1] == (
        f"⏳ <b>Processing…</b>\n<code>{NAME}</code>\n✅ Uploaded to the Database Channel\n📥 The channel post bot got it and is replacing the link…"
    )
    await says(chk, nid, updated_reply(ref, "The Share URL button was read through the userbot."))
    await chk.flow.idle()
    entity, text, buttons, message = (chk.client.edited[-1][0], chk.client.edited[-1][1], chk.client.edited[-1][2]["buttons"], chk.client.edited[-1][2]["message"])
    assert (entity, message) == (OWNER, 2001) and buttons is None  # no post was made: there is nothing to delete
    assert text == "\n".join([
        "✅ <b>Link replaced</b>", f"<code>{NAME}</code>", "📣 Black Clover English", POST, f"🔘 Download Episode 05 → {NEW_LINK}",
        "ℹ️ The Share URL button was read through the userbot.",
    ])
    assert chk.flow.flows == {} and chk.flow._busy == set()


async def test_the_replacement_uses_the_chat_the_file_is_in(chk):
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    await click(chk, OWNER, f"dbu:r:{SHOW}:555:{SHOW}:57", msg_id=2001)
    await the_notice(chk)
    assert chk.client.get_calls[0] == (SHOW, 555)
    assert chk.client.files[0][0] == DB


async def test_the_caption_is_the_name_in_bold_whatever_the_name_holds():
    assert default_caption("[S01E05] Tokyo Revengers [1080p].mkv") == "<b>[S01E05] Tokyo Revengers [1080p]</b>"
    assert default_caption("Fate <Zero> & Co S01E05.mkv") == "<b>Fate &lt;Zero&gt; &amp; Co S01E05</b>"
    assert len(default_caption("x" * 3000 + ".mkv")) == 1000


@pytest.mark.parametrize(
    "answer, shows, rows_text",
    [
        ("❌ Replacement failed: Message 57 of “Black Clover English” does not show episode 05 (any more), so I did not change it.\nFile: x\nRef: {ref}",
         "Message 57 of “Black Clover English” does not show episode 05 (any more), so I did not change it.", "retry"),
        ("❌ Replacement failed:\nRef: {ref}", "No reason was given.", "retry"),
    ],
)
async def test_a_replacement_that_failed_says_why_and_can_be_tried_again(chk, answer, shows, rows_text):
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    await click(chk, OWNER, YES, msg_id=2001)
    nid, text, _ = await the_notice(chk)
    ref = ref_of(text)
    await says(chk, nid, f"📥 Message received - replacing the link…\nRef: {ref}")
    await says(chk, nid, answer.format(ref=ref))
    await chk.flow.idle()
    final = chk.client.edited[-1]
    assert final[1] == "\n".join(
        ["❌ <b>The link was not replaced</b>", f"<code>{NAME}</code>", shows, "The file is in the Database Channel; the post was not changed."]
    )
    assert flat_buttons(final[2]["buttons"]) == [("🔁 Try again", f"dbu:rr:3001:{SHOW}:57"), ("✖ Close", "x:close")]
    assert chk.flow._busy == set() and chk.flow.flows == {}


async def test_try_again_asks_the_channel_post_bot_again_without_uploading_the_file_again(chk):
    chk.client.messages[3001] = document_message(NAME, 10, mid=3001)  # the copy in the Database Channel
    cb = await click(chk, OWNER, f"dbu:rr:3001:{SHOW}:57", msg_id=2001)
    assert cb.edits[-1][0].startswith("⏳ <b>Processing…</b>")
    nid, text, _ = await the_notice(chk)
    ref = ref_of(text)
    assert text.splitlines() == [
        "Replace the link of the published post", f"Channel: {SHOW}", "Message: 57", "Episode: 05", f"File: {NAME}", "Post: 3001", f"Ref: {ref}"
    ]
    assert chk.client.get_calls[0] == (DB, 3001) and chk.client.files == [] and chk.client.forwarded == []
    await says(chk, nid, updated_reply(ref))  # an answer without the acknowledgement counts too
    await chk.flow.idle()
    assert chk.client.edited[-1][1].startswith("✅ <b>Link replaced</b>")


async def test_try_again_for_a_file_that_is_gone_from_the_database_channel(chk):
    await click(chk, OWNER, f"dbu:rr:3001:{SHOW}:57", msg_id=2001)
    await chk.flow.idle()
    assert chk.client.edited[-1][1].startswith("❌ <b>That file is not in the Database Channel anymore</b>") and not notices(chk)
    assert chk.flow._busy == set()


async def test_a_channel_post_bot_that_does_not_answer_the_replacement_is_reported(chk):
    chk.flow.ack_wait = 0.05
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    await click(chk, OWNER, YES, msg_id=2001)
    await chk.flow.idle()
    text = chk.client.edited[-1][1]
    assert text == "\n".join([
        "⚠️ <b>The channel post bot is down or not responding</b>", f"<code>{NAME}</code>",
        "It did not answer in the communication chat within 0 seconds. The file is in the Database Channel, but the post was not changed.",
    ])
    assert flat_buttons(chk.client.edited[-1][2]["buttons"])[0] == ("🔁 Try again", f"dbu:rr:3001:{SHOW}:57")


async def test_an_acknowledged_replacement_that_is_never_answered_is_not_called_down(chk):
    chk.flow.result_wait = 0.1
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    await click(chk, OWNER, YES, msg_id=2001)
    nid, text, _ = await the_notice(chk)
    await says(chk, nid, f"📥 Message received - replacing the link…\nRef: {ref_of(text)}")
    await chk.flow.idle()
    final = chk.client.edited[-1][1]
    assert final.startswith("⚠️ <b>No word from the channel post bot</b>") and "did not say whether the link was replaced" in final
    assert flat_buttons(chk.client.edited[-1][2]["buttons"])[0][0] == "🔁 Try again"


async def test_an_episode_that_was_deleted_meanwhile_is_reported_and_nothing_is_uploaded(chk):
    await click(chk, OWNER, YES, msg_id=2001)
    await chk.flow.idle()
    assert chk.client.edited[-1][1] == "❌ <b>That episode is not there anymore</b>\nIt was deleted from the chat, so there is nothing to upload."
    assert chk.client.files == [] and not notices(chk) and chk.flow._busy == set()


async def test_an_upload_that_fails_can_be_tried_again(chk):
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    chk.client.fail_send_file = True
    await click(chk, OWNER, YES, msg_id=2001)
    await chk.flow.idle()
    text, buttons = chk.client.edited[-1][1], flat_buttons(chk.client.edited[-1][2]["buttons"])
    assert text.startswith("❌ <b>The upload to the Database Channel failed</b>") and "cannot send file" in text and not notices(chk)
    assert buttons == [("🔁 Try again", YES), ("✖ Close", "x:close")]
    chk.client.fail_send_file = False
    await click(chk, OWNER, YES, msg_id=2001)
    await the_notice(chk)


async def test_a_notice_that_cannot_be_written_is_reported_and_can_be_tried_again(chk):
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    chk.client.message_errors[COMM] = RuntimeError("chat not found")
    await click(chk, OWNER, YES, msg_id=2001)
    await chk.flow.idle()
    text, buttons = chk.client.edited[-1][1], flat_buttons(chk.client.edited[-1][2]["buttons"])
    assert text.startswith("⚠️ <b>Uploaded, but I could not write in the communication chat</b>") and "chat not found" in text and "The post was not changed" in text
    assert buttons[0] == ("🔁 Try again", f"dbu:rr:3001:{SHOW}:57") and chk.flow.flows == {}


async def test_a_file_without_an_episode_number_cannot_have_its_link_replaced(chk):
    chk.client.messages[3001] = document_message("Tokyo Revengers Movie.mkv", 10, mid=3001)
    await click(chk, OWNER, f"dbu:rr:3001:{SHOW}:57", msg_id=2001)
    await chk.flow.idle()
    assert chk.client.edited[-1][1].endswith("The file name has no episode number.") and not notices(chk)


async def test_an_unexpected_error_is_shown_instead_of_leaving_processing_on_the_screen(chk):
    async def broken(*a, **k):
        raise RuntimeError("boom")

    chk.client.get_messages = broken
    await click(chk, OWNER, YES, msg_id=2001)
    await chk.flow.idle()
    assert chk.client.edited[-1][1].startswith("❌ <b>Something went wrong</b>") and "RuntimeError: boom" in chk.client.edited[-1][1]
    assert chk.flow._busy == set()


async def test_a_second_tap_while_it_works_does_nothing(chk):
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    await click(chk, OWNER, YES, msg_id=2001)
    again = await click(chk, OWNER, YES, msg_id=2001)
    assert again.answers == [("I'm already on it…", False)] and again.edits == []
    await the_notice(chk)
    assert len(chk.client.files) == 1 and len(notices(chk)) == 1


@pytest.mark.parametrize(
    "data",
    [
        "dbu:r", "dbu:r:1:2:3", f"dbu:r:{OWNER}:555:{SHOW}", f"dbu:r:{OWNER}:555:{SHOW}:57:9", f"dbu:r:x:555:{SHOW}:57",
        f"dbu:r:{OWNER}:0:{SHOW}:57", f"dbu:r:{OWNER}:555:0:57", f"dbu:r:{OWNER}:555:{SHOW}:0", f"dbu:r:{OWNER}:555:{SHOW}:-5",
        "dbu:rr", "dbu:rr:1:2", f"dbu:rr:0:{SHOW}:57", "dbu:rr:3001:0:57", f"dbu:rr:3001:{SHOW}:0", f"dbu:rr:3001:{SHOW}:57:9", "dbu:rr:a:b:c",
    ],
)
async def test_a_broken_button_does_nothing(chk, data):
    cb = await click(chk, OWNER, data, msg_id=2001)
    assert cb.edits == [] and cb.answers == [(None, False)]
    assert not chk.client.sent and not chk.client.files and not chk.client.forwarded and chk.flow._busy == set()


async def test_strangers_cannot_press_the_replace_buttons(chk):
    from .appkit import STRANGER

    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    for data in (YES, f"dbu:rr:3001:{SHOW}:57"):
        cb = await click(chk, STRANGER, data, msg_id=2001)
        assert cb.edits == []
    assert not chk.client.files and not notices(chk) and chk.flow._busy == set()  # (the log chat hears of the stranger, nobody else)


def test_the_replace_buttons_fit_telegrams_limit_even_for_the_biggest_ids():
    assert len(f"dbu:r:{-1009999999999}:{2147483647}:{-1009999999999}:{2147483647}".encode()) <= dbflow.CALLBACK_MAX
    assert len(f"dbu:rr:{2147483647}:{-1009999999999}:{2147483647}".encode()) <= dbflow.CALLBACK_MAX


# ---------------------------------------------------------------------------
# guest admins, the pipeline
# ---------------------------------------------------------------------------


async def test_a_guest_admin_is_not_asked_and_not_checked(chk):
    await make_guest(chk)
    job = manual_job(chat=GUEST)
    job.user_id = GUEST
    await deliver(chk, job, chk.app.renamer.on_delivered)
    assert chk.client.sent == [] and not notices(chk) and chk.flow.flows == {}


async def test_a_guest_admin_cannot_use_the_replace_buttons_of_an_older_question(chk):
    await make_guest(chk)
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    for data in (f"dbu:r:{GUEST}:555:{SHOW}:57", f"dbu:rr:3001:{SHOW}:57"):
        cb = await click(chk, GUEST, data, msg_id=2001)
        assert cb.answers == [("Guest admins can't upload to the Database Channel.", True)] and cb.edits == []
    assert not chk.client.files and not chk.client.sent


async def test_after_a_manual_rename_the_file_comes_first_then_the_check(chk):
    log = []
    job = manual_job()
    await deliver(chk, job, chk.app.renamer.on_delivered, log=log)
    assert log == ["sent", "finished"] and job.state == "done"
    assert chk.client.sent[0][1] == CHECKING  # (the question about the Database Channel comes after the answer)
    nid, text, _ = await the_notice(chk)
    await says(chk, nid, missing_reply(ref_of(text)))
    await chk.flow.idle()
    assert chk.client.edited[-1][1].startswith("📤 <b>Upload this episode to the Database Channel?</b>")


async def test_an_error_in_the_check_does_not_spoil_the_rename(chk):
    async def broken(*a, **k):
        raise RuntimeError("cannot send")

    chk.client.send_message = broken
    job = manual_job()
    log = await deliver(chk, job, chk.app.renamer.on_delivered)
    assert log == ["sent", "finished"] and job.state == "done"


async def test_an_auto_rename_is_not_checked(chk):
    log = await deliver(chk, manual_job(kind="auto"), chk.app.renamer.on_delivered)
    assert log == ["sent", "finished"] and chk.client.sent == [] and not notices(chk)


async def test_shutdown_stops_a_check_that_is_waiting(chk):
    await checked(chk)
    await chk.app.dbflow.shutdown()
    assert chk.flow._tasks == set()


# ---------------------------------------------------------------------------
# the words
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("📥 Message received - looking for the episode in the channel…\nRef: ab12", ("ack", "")),
        ("📥 Message received - replacing the link…\nRef: ab12", ("ack", "")),
        ("🔎 Episode check finished\nFound: no\nRef: ab12", ("ok", "")),
        ("EPISODE CHECK FINISHED", ("ok", "")),
        ("🔄 Post updated successfully\nChannel: X", ("ok", "")),
        ("❌ Check failed: Telegram would not let the bot read the channel\nFile: a.mkv\nRef: ab12", ("fail", "Telegram would not let the bot read the channel")),
        ("❌ Replacement failed: the post is gone\nRef: ab12", ("fail", "the post is gone")),
        ("replacement failed:   many   spaces  here", ("fail", "many spaces here")),
        ("❌ Check failed: no post updated successfully", ("fail", "no post updated successfully")),  # a failure wins
        ("✅ Post published successfully", ("ok", "")), ("hello", ("other", "")),
    ],
)
def test_what_the_post_bot_says_about_a_check_and_a_replacement_is_told_apart(text, expected):
    assert classify(text) == expected


def test_the_notices_have_what_the_channel_post_bot_needs():
    assert check_notice_text(channel=-1001, title="Black Clover", season=2, episode="08", file="a.mkv", ref="r1").splitlines() == [
        "Check if the episode is already uploaded", "Channel: -1001", "Title: Black Clover", "Season: 2", "Episode: 08", "File: a.mkv", "Ref: r1"
    ]
    assert replace_notice_text(channel=-1001, message=57, episode="08", file="a.mkv", post_id=3001, ref="r2").splitlines() == [
        "Replace the link of the published post", "Channel: -1001", "Message: 57", "Episode: 08", "File: a.mkv", "Post: 3001", "Ref: r2"
    ]
