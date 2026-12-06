"""The second check and the second way to replace an episode.  When the channel post bot says the episode is posted, the userbot looks in the
Database Channel for a file with the very same name.  Both true: Yes swaps the file of that message for the episode (the file goes to the
chat of the userbot account, the userbot edits the message in place, default caption) and nobody has to change the post.  Only the first
true (no such file, no userbot, or the userbot cannot look): Yes uploads the file and has the link of the post replaced."""
import asyncio
import sys
from types import SimpleNamespace

import pytest

from bot import dbflow
from bot.config import load_config
from bot.dbflow import DbFlow, channel_link, default_caption, make_userbot, replace_question_text, swap_data, swap_failed_text, swapped_text
from bot.errors import UserbotError

from .appkit import OWNER, STRANGER, click, env_for
from .test_dbcheck_flow import ACK, CAPTION, NO, POST, QUESTION, USUAL_BUTTONS, YES, answered, checked, found_reply, missing_reply, says, shown, updated_reply, usual
from .test_dbflow import COMM, DB, NAME, SHOW, notices, the_notice, ref_of
from .tgfakes import FakeMessage, document_message

USERBOT_ID = 880001
SAME = 321  # the file with the same name in the Database Channel
SWAP = f"dbu:m:{OWNER}:555:{SAME}:{SHOW}:57"
SHORT = f"dbu:m:{OWNER}:555:{SAME}"
DB_LINK = "https://t.me/c/2000000001/321"
QUESTION_SWAP = (
    "♻️ <b>This episode is already uploaded in the channel</b>\n"
    f"<code>{NAME}</code>\n"
    "🎞 Season 1, episode 05 - in <b>Black Clover Season 2</b>\n"
    f'📎 <a href="{POST}">The post</a>\n'
    "🔘 Its button: <b>Download Episode 05</b>\n"
    f'🗂 The same file is in the Database Channel: <a href="{DB_LINK}">message {SAME}</a>\n'
    "Do you want to replace it with this file? That file is swapped in place, so the button keeps its link; nothing else changes."
)
BUTTONS_SWAP = [("✅ Yes, replace it", SWAP), ("❌ No", NO)]


class FakeUserbot:
    """What ``DbFlow`` uses of the userbot (``bot.userbot.Userbot`` is tested in test_userbot)."""

    def __init__(self):
        self.enabled = True
        self.files = {}  # file name -> message of the Database Channel that has a file with that name
        self.searches = []
        self.swaps = []
        self.closed = 0
        self.search_error = None
        self.account_error = None
        self.swap_error = None
        self.buttons_lost = False
        self.gate = None  # an Event the swap waits for
        self.entered = asyncio.Event()

    async def find_same_name(self, channel, name):
        self.searches.append((channel, name))
        if self.search_error is not None:
            raise self.search_error
        return self.files.get(name)

    async def account_id(self):
        if self.account_error is not None:
            raise self.account_error
        return USERBOT_ID

    async def swap(self, channel, message_id, *, name, token, bot, caption):
        self.swaps.append({"channel": channel, "message": message_id, "name": name, "token": token, "bot": bot, "caption": caption})
        self.entered.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.swap_error is not None:
            raise self.swap_error
        return self.buttons_lost

    async def close(self):
        self.closed += 1


@pytest.fixture
def ub(chk):
    fake = FakeUserbot()
    fake.files[NAME] = SAME
    chk.flow.userbot = fake
    return fake


async def both_true(chk, ub, **kw):
    """The episode is posted, and the same file is in the Database Channel: the question that Yes swaps."""
    ub.files[NAME] = SAME
    await answered(chk, lambda ref: found_reply(ref, **kw))


async def swapped_via_yes(chk, ub, data=SWAP):
    await both_true(chk, ub)
    cb = await click(chk, OWNER, data, msg_id=2001)
    await chk.flow.idle()
    return cb


# ---------------------------------------------------------------------------
# the second check
# ---------------------------------------------------------------------------


async def test_both_checks_true_ask_the_question_with_the_file_that_is_swapped(chk, ub):
    await both_true(chk, ub)
    entity, text, buttons, message = shown(chk)
    assert (entity, message) == (OWNER, 2001)
    assert text == QUESTION_SWAP
    assert buttons == BUTTONS_SWAP
    assert chk.client.edited[-1][2]["parse_mode"] == "html" and chk.client.edited[-1][2]["link_preview"] is False
    assert not chk.client.files and not chk.client.forwarded and chk.client.deleted == []  # nothing happens before Yes
    assert chk.flow._busy == set() and chk.flow.flows == {}


async def test_the_second_check_looks_for_the_name_of_the_renamed_episode_in_the_database_channel(chk, ub):
    await both_true(chk, ub)
    assert ub.searches == [(DB, NAME)]


async def test_only_the_first_check_true_asks_the_question_of_the_link(chk, ub):
    del ub.files[NAME]
    await answered(chk, found_reply)
    assert ub.searches == [(DB, NAME)]  # (it was looked for)
    assert shown(chk)[1] == QUESTION and shown(chk)[2] == [("✅ Yes, replace it", YES), ("❌ No", NO)]  # as without the userbot


@pytest.mark.parametrize("none", [True, False])
async def test_without_a_userbot_there_is_no_second_check(chk, none):
    chk.flow.userbot = None if none else SimpleNamespace(enabled=False, find_same_name=lambda *a: pytest.fail("looked"))
    await answered(chk, found_reply)
    assert shown(chk)[1] == QUESTION and shown(chk)[2] == [("✅ Yes, replace it", YES), ("❌ No", NO)]


async def test_the_second_check_is_not_made_when_the_first_is_false(chk, ub):
    await answered(chk, missing_reply)
    assert shown(chk)[1] == usual() and shown(chk)[2] == USUAL_BUTTONS  # (the file is there, but the episode is not posted: no "replace it")
    assert ub.searches == []


async def test_the_second_check_is_not_made_when_the_first_failed(chk, ub):
    nid, ref = await checked(chk)
    await says(chk, nid, f"{ACK}\nRef: {ref}")
    await says(chk, nid, f"❌ Check failed: no\nRef: {ref}")
    await chk.flow.idle()
    assert "Upload this episode to the Database Channel?" in shown(chk)[1] and ub.searches == []


@pytest.mark.parametrize(
    "error, said",
    [
        (UserbotError("The userbot account is not in the Database Channel."), "The userbot account is not in the Database Channel."),
        (UserbotError("<b>& co</b>"), "&lt;b&gt;&amp; co&lt;/b&gt;"),
        (RuntimeError("boom"), "RuntimeError: boom"),
        (UserbotError("x" * 700), "x" * 299 + "…"),
    ],
)
async def test_a_userbot_that_cannot_look_says_why_and_the_link_is_replaced_instead(chk, ub, error, said):
    ub.search_error = error
    await answered(chk, found_reply)
    text = shown(chk)[1]
    assert text == replace_question_text(
        NAME, dbflow.ask_about(NAME, SHOW), dbflow.read_check(found_reply("x"))[0], None,
        f"ℹ️ The userbot could not look for this file in the Database Channel, so the link is replaced instead: {said}",
    )
    assert "swapped in place" not in text and text.endswith("nothing else in the post changes.")
    assert shown(chk)[2] == [("✅ Yes, replace it", YES), ("❌ No", NO)]  # Yes replaces the link


async def test_a_userbot_that_takes_too_long_is_given_up(chk, ub):
    chk.flow.userbot_wait = 0.1

    async def never(channel, name):
        await asyncio.sleep(30)

    ub.find_same_name = never
    await answered(chk, found_reply)
    assert "it did not answer within 0 seconds" in shown(chk)[1] and shown(chk)[2][0][1] == YES


async def test_what_the_channel_post_bot_noted_is_shown_in_the_question(chk, ub):
    note = "Episode 05 is in 2 posts of that season; the newest one is used."
    await answered(chk, lambda ref: found_reply(ref, note=note))
    lines = shown(chk)[1].splitlines()
    assert lines[-3:] == [f"🗂 The same file is in the Database Channel: <a href=\"{DB_LINK}\">message {SAME}</a>", f"ℹ️ {note}", lines[-1]]
    assert lines[-1].startswith("Do you want to replace it with this file?")


async def test_what_the_channel_post_bot_noted_is_shown_in_the_question_of_the_link_too(chk, ub):
    note = "Episode 05 is in 2 posts of that season; the newest one is used."
    del ub.files[NAME]
    await answered(chk, lambda ref: found_reply(ref, note=note))
    assert shown(chk)[1] == QUESTION.replace("Do you want", f"ℹ️ {note}\nDo you want")


async def test_a_userbot_failure_and_a_note_are_both_said(chk, ub):
    ub.search_error = UserbotError("no")
    note = "Several banners match."
    await answered(chk, lambda ref: found_reply(ref, note=note))
    lines = shown(chk)[1].splitlines()
    assert lines[-3].startswith("ℹ️ Several banners") and lines[-2].startswith("ℹ️ The userbot could not look") and lines[-1].startswith("Do you want")


async def test_the_data_of_a_button_that_does_not_fit_leaves_the_usual_offer(chk, ub, monkeypatch):
    monkeypatch.setattr(dbflow, "swap_data", lambda *a: "x" * 80)
    await answered(chk, found_reply)
    assert "its data does not fit a button" in shown(chk)[1] and shown(chk)[2] == USUAL_BUTTONS


# ---------------------------------------------------------------------------
# small things
# ---------------------------------------------------------------------------


def test_the_yes_button_that_swaps_names_the_post_too_when_that_fits():
    assert swap_data(OWNER, 555, SAME, SHOW, 57) == SWAP
    assert swap_data(-1009999999999, 2147483647, 2147483647, -1009999999999, 2147483647) == "dbu:m:-1009999999999:2147483647:2147483647"
    assert len(SWAP.encode()) <= 64 and len(swap_data(-1009999999999, 2147483647, 2147483647, -1009999999999, 2147483647).encode()) <= 64
    assert len(swap_data(-1009999999999, 21474836, 21474836, -1009999999999, 2147).encode()) <= 64  # whichever form, it fits


def test_data_that_is_exactly_as_long_as_a_button_allows_is_kept_whole():
    whole = swap_data(OWNER, 555, SAME, DB, int("9" * 27))
    assert len(whole.encode()) == dbflow.CALLBACK_MAX and whole.count(":") == 6  # the post is named
    one_more = swap_data(OWNER, 555, SAME, DB, int("9" * 28))
    assert one_more == SHORT  # a byte too many: the post is left out


def test_the_link_of_a_message_of_a_channel():
    assert channel_link(DB, 321) == DB_LINK
    assert channel_link(-1001234567890, 5) == "https://t.me/c/1234567890/5"
    assert channel_link(-12345, 5) == "" and channel_link(12345, 5) == "" and channel_link(DB, 0) == "" and channel_link(DB, -3) == ""


def test_the_question_names_the_message_without_a_link_when_there_is_none():
    ask, found = dbflow.ask_about(NAME, SHOW), dbflow.read_check(found_reply("x"))[0]
    text = replace_question_text(NAME, ask, found, 7)
    assert "🗂 The same file is in the Database Channel: message 7\n" in text and "<a href" in text  # (the post is a link, the message is not)
    assert text.count("<a href") == 1
    assert replace_question_text(NAME, ask, found, None) == QUESTION and replace_question_text(NAME, ask, found) == QUESTION


def test_what_is_said_when_the_file_is_swapped():
    assert swapped_text(NAME, SAME, DB_LINK) == (
        "✅ <b>Replaced in the Database Channel</b>\n"
        f"<code>{NAME}</code>\n"
        f'🗂 The file of <a href="{DB_LINK}">message {SAME}</a> is this episode now (default caption).\n'
        "Its link is the same as before, so the post keeps working; the post was not touched."
    )
    assert swapped_text(NAME, SAME).splitlines()[2] == f"🗂 The file of message {SAME} is this episode now (default caption)."
    assert swapped_text(NAME, SAME, DB_LINK, True).splitlines()[-1] == (
        "⚠️ Telegram took the buttons off that message with the edit (a user account cannot set buttons). The link still works."
    )
    assert "Telegram took the buttons" not in swapped_text(NAME, SAME, DB_LINK, False)


def test_what_is_said_when_the_swap_failed():
    assert swap_failed_text("a & b.mkv", "<why>").splitlines() == [
        "❌ <b>The file was not replaced</b>", "<code>a &amp; b.mkv</code>", "&lt;why&gt;", "The post was not touched.",
    ]
    assert swap_failed_text(NAME, "").splitlines()[2] == "No reason was given."
    assert len(swap_failed_text(NAME, "y" * 900).splitlines()[2]) <= 600


# ---------------------------------------------------------------------------
# Yes: the file is swapped
# ---------------------------------------------------------------------------


async def test_yes_swaps_the_file_in_place_by_way_of_the_userbot_account(chk, ub):
    cb = await swapped_via_yes(chk, ub)
    assert cb.answers == [(None, False)] and cb.edits[0][0] == dbflow.processing_text("") and cb.edits[0][1] is None
    (target, episode, kw), = chk.client.files  # the helper: the episode, sent to the chat of the userbot account
    assert target == USERBOT_ID and episode.id == 555 and episode.file.name == NAME
    token = kw["caption"]
    assert token.startswith("dbu-") and len(token) == 12 and kw["parse_mode"] is None and kw["silent"] is True
    assert ub.swaps == [{"channel": DB, "message": SAME, "name": NAME, "token": token, "bot": "RenameBot", "caption": CAPTION}]
    entity, text, buttons, message = shown(chk)
    assert (entity, message, buttons) == (OWNER, 2001, []) and text == swapped_text(NAME, SAME, DB_LINK)
    assert chk.client.deleted == [(USERBOT_ID, [3001])]  # (the helper message is gone again)
    assert not chk.client.forwarded and len(chk.client.files) == 1  # nothing was uploaded to the Database Channel
    assert len(notices(chk)) == 1  # (the check, and nothing else: the post has no change to make)
    assert chk.flow._busy == set() and chk.flow.flows == {}


async def test_the_message_shows_how_far_it_is(chk, ub):
    await swapped_via_yes(chk, ub)
    steps = [text for _entity, text, _kw in chk.client.edited[1:]]
    assert steps == [
        dbflow.processing_text(NAME, "⏳ Sending the file to the userbot's chat…"),
        dbflow.processing_text(NAME, "✅ The file is in the userbot's chat", "⏳ The userbot is replacing the file…"),
        swapped_text(NAME, SAME, DB_LINK),
    ]


async def test_the_default_caption_is_used_and_not_the_one_of_the_format(chk, ub):
    name = "[S01E05] Fate & <Zero> [1080p].mkv"
    chk.client.messages[555] = document_message(name, 10 * 1024 * 1024, mid=555)
    await chk.flow._run_swap((OWNER, 2001), OWNER, 555, SAME, SHOW, 57)
    assert ub.swaps[0]["caption"] == default_caption(name) == "<b>[S01E05] Fate &amp; &lt;Zero&gt; [1080p]</b>"
    assert ub.swaps[0]["name"] == name


async def test_the_userbot_says_when_telegram_took_the_buttons_off(chk, ub):
    ub.buttons_lost = True
    await swapped_via_yes(chk, ub)
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK, True)


async def test_a_swap_that_is_started_with_the_short_button_works_the_same(chk, ub):
    await swapped_via_yes(chk, ub, SHORT)
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK) and len(ub.swaps) == 1


async def test_a_file_in_a_channel_is_swapped_from_where_it_is(chk, ub):
    chk.client.messages[555] = document_message(NAME, 10 * 1024 * 1024, mid=555)
    await chk.flow._run_swap((OWNER, 2001), SHOW, 555, SAME, 0, 0)
    (target, episode, _kw), = chk.client.files
    assert target == USERBOT_ID and episode.id == 555 and ub.swaps


async def test_no_keeps_working_as_the_no_of_the_upload_offer(chk, ub):
    await both_true(chk, ub)
    cb = await click(chk, OWNER, NO, msg_id=2001)
    assert cb.edits[0][0] == dbflow.link_question_text() and ub.swaps == [] and not chk.client.files


# ---------------------------------------------------------------------------
# when the swap does not work
# ---------------------------------------------------------------------------

TRY_AGAIN = [("🔁 Try again", SWAP), ("✖ Close", "x:close")]
OTHER_WAY = [("📎 Replace the link instead", YES)]


async def test_a_swap_that_fails_says_why_and_offers_two_ways_on(chk, ub):
    ub.swap_error = UserbotError("Telegram refused the userbot (ChatAdminRequiredError). The userbot needs the “Edit messages of others” admin right.")
    await swapped_via_yes(chk, ub)
    entity, text, buttons, message = shown(chk)
    assert text == swap_failed_text(NAME, str(ub.swap_error)) and message == 2001
    assert buttons == [*TRY_AGAIN, *OTHER_WAY]
    assert chk.client.deleted == [(USERBOT_ID, [3001])]  # (the helper does not stay in the chat of the account)
    assert chk.flow._busy == set()


async def test_try_again_swaps_once_more(chk, ub):
    ub.swap_error = UserbotError("no")
    await swapped_via_yes(chk, ub)
    ub.swap_error = None
    await click(chk, OWNER, TRY_AGAIN[0][1], msg_id=2001)
    await chk.flow.idle()
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK) and len(ub.swaps) == 2
    assert ub.swaps[0]["token"] != ub.swaps[1]["token"]  # (each try has its own file in the chat of the account)
    assert chk.client.deleted == [(USERBOT_ID, [3001]), (USERBOT_ID, [3002])]


async def test_the_other_way_uploads_the_file_and_has_the_link_replaced(chk, ub):
    ub.swap_error = UserbotError("no")
    await swapped_via_yes(chk, ub)
    cb = await click(chk, OWNER, OTHER_WAY[0][1], msg_id=2001)
    assert cb.edits[0][0] == dbflow.processing_text("")
    nid, notice, _kw = await the_notice(chk, 2)
    assert notice.splitlines()[0] == "Replace the link of the published post" and "Message: 57" in notice
    ref = ref_of(notice)
    await says(chk, nid, f"{ACK}\nRef: {ref}")
    await says(chk, nid, updated_reply(ref))
    await chk.flow.idle()
    upload = chk.client.files[-1]  # (the second file: the first was the helper)
    assert upload[0] == chk.cfg.db_channel
    assert upload[2]["caption"] == CAPTION and shown(chk)[1].startswith("✅ <b>Link replaced</b>")


async def test_a_swap_that_came_with_the_short_button_offers_no_other_way(chk, ub):
    ub.swap_error = UserbotError("no")
    await swapped_via_yes(chk, ub, SHORT)
    assert shown(chk)[2] == [("🔁 Try again", SHORT), ("✖ Close", "x:close")]


async def test_ids_so_big_that_the_retry_button_needs_its_short_form_still_work(chk, ub):
    ub.swap_error = UserbotError("no")
    chk.client.messages[2147483647] = document_message(NAME, 10, mid=2147483647)
    await chk.flow._run_swap((OWNER, 2001), -1009999999999, 2147483647, 2147483647, -1009999999999, 2147483647)
    assert shown(chk)[2] == [
        ("🔁 Try again", "dbu:m:-1009999999999:2147483647:2147483647"),  # (the form with the post does not fit)
        ("✖ Close", "x:close"),
    ] + [("📎 Replace the link instead", "dbu:r:-1009999999999:2147483647:-1009999999999:2147483647")]  # (this one does)


async def test_a_userbot_that_cannot_log_in_is_said_and_nothing_is_sent(chk, ub):
    ub.account_error = UserbotError("The userbot session is not logged in any more.")
    await swapped_via_yes(chk, ub)
    assert shown(chk)[1] == swap_failed_text(NAME, "The userbot session is not logged in any more.")
    assert not chk.client.files and ub.swaps == [] and chk.client.deleted == []


async def test_an_account_the_bot_cannot_write_to_is_said(chk, ub):
    chk.client.fail_send_file = True
    await swapped_via_yes(chk, ub)
    assert shown(chk)[1] == swap_failed_text(
        NAME, "The bot could not send the file to the userbot account (RuntimeError: cannot send file). That account has to start this bot (/start) first."
    )
    assert ub.swaps == [] and chk.client.deleted == [] and shown(chk)[2] == [*TRY_AGAIN, *OTHER_WAY]


async def test_a_bot_without_a_username_is_said(chk, ub):
    chk.client.username = None
    await swapped_via_yes(chk, ub)
    assert "has no username" in shown(chk)[1] and not chk.client.files and ub.swaps == []


async def test_an_episode_that_is_gone_is_said(chk, ub):
    await both_true(chk, ub)
    del chk.client.messages[555]
    await click(chk, OWNER, SWAP, msg_id=2001)
    await chk.flow.idle()
    assert shown(chk)[1] == "❌ <b>That episode is not there anymore</b>\nIt was deleted from the chat, so there is nothing to swap in."
    assert not chk.client.files and ub.swaps == [] and chk.flow._busy == set()


async def test_a_message_that_holds_no_file_any_more_is_said_too(chk, ub):
    await both_true(chk, ub)
    chk.client.messages[555] = FakeMessage("only text is left", mid=555)
    await click(chk, OWNER, SWAP, msg_id=2001)
    await chk.flow.idle()
    assert shown(chk)[1] == "❌ <b>That episode is not there anymore</b>\nIt was deleted from the chat, so there is nothing to swap in."
    assert not chk.client.files and ub.swaps == [] and chk.flow._busy == set()


async def test_a_userbot_that_is_not_set_up_any_more_is_said(chk, ub):
    await both_true(chk, ub)
    chk.flow.userbot = None
    await click(chk, OWNER, SWAP, msg_id=2001)
    await chk.flow.idle()
    assert shown(chk)[1] == swap_failed_text(NAME, "The userbot is not set up (USERBOT_SESSION is empty).")
    ub.enabled = False
    chk.flow.userbot = ub
    await click(chk, OWNER, SWAP, msg_id=2001)
    await chk.flow.idle()
    assert "not set up" in shown(chk)[1] and not chk.client.files


async def test_a_swap_that_takes_too_long_is_given_up(chk, ub):
    chk.flow.swap_wait = 0.1
    ub.gate = asyncio.Event()  # (never opened)
    await swapped_via_yes(chk, ub)
    assert shown(chk)[1] == swap_failed_text(NAME, "The userbot did not finish within 0 seconds.") and shown(chk)[2] == [*TRY_AGAIN, *OTHER_WAY]
    assert chk.client.deleted == [(USERBOT_ID, [3001])] and chk.flow._busy == set()


async def test_an_unexpected_error_is_said_with_the_ways_on(chk, ub):
    ub.swap_error = RuntimeError("boom")
    await swapped_via_yes(chk, ub)
    assert shown(chk)[1] == f"❌ <b>Something went wrong</b>\n<code>{NAME}</code>\n{dbflow._why(RuntimeError('boom'))}"
    assert shown(chk)[2] == [*TRY_AGAIN, *OTHER_WAY] and chk.client.deleted == [(USERBOT_ID, [3001])]


async def test_a_helper_message_that_cannot_be_deleted_is_no_trouble(chk, ub):
    chk.client.delete_errors = [RuntimeError("gone already")]
    await swapped_via_yes(chk, ub)
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK)


async def test_the_bot_going_down_in_the_middle_leaves_nothing_behind(chk, ub):
    ub.gate = asyncio.Event()
    await both_true(chk, ub)
    await click(chk, OWNER, SWAP, msg_id=2001)
    await asyncio.wait_for(ub.entered.wait(), 3)
    await chk.flow.shutdown()
    assert chk.client.deleted == [(USERBOT_ID, [3001])] and chk.flow._busy == set() and ub.closed == 1


async def test_a_second_tap_while_it_works_does_nothing(chk, ub):
    ub.gate = asyncio.Event()
    await both_true(chk, ub)
    await click(chk, OWNER, SWAP, msg_id=2001)
    await asyncio.wait_for(ub.entered.wait(), 3)
    again = await click(chk, OWNER, SWAP, msg_id=2001)
    assert again.answers == [("I'm already on it…", False)] and again.edits == []
    ub.gate.set()
    await chk.flow.idle()
    assert len(ub.swaps) == 1 and len(chk.client.files) == 1


async def test_strangers_cannot_press_the_swap_buttons(chk, ub):
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    for data in (SWAP, SHORT):
        cb = await click(chk, STRANGER, data, msg_id=2001)
        assert cb.edits == []
    assert not chk.client.files and ub.swaps == [] and not notices(chk)


@pytest.mark.parametrize(
    "data",
    [
        f"dbu:m:{OWNER}:555",  # no file of the channel
        f"dbu:m:{OWNER}:555:{SAME}:{SHOW}",  # a channel without a post
        f"dbu:m:{OWNER}:555:{SAME}:{SHOW}:57:9",
        f"dbu:m:{OWNER}:abc:{SAME}",
        f"dbu:m:{OWNER}:0:{SAME}",
        f"dbu:m:{OWNER}:-5:{SAME}",
        f"dbu:m:{OWNER}:555:0",
        f"dbu:m:{OWNER}:555:-4",
        f"dbu:m:{OWNER}:555:{SAME}:0:57",
        f"dbu:m:{OWNER}:555:{SAME}:{SHOW}:0",
        f"dbu:m:{OWNER}:555:{SAME}:{SHOW}:x",
    ],
)
async def test_a_button_that_is_not_one_of_ours_does_nothing(chk, ub, data):
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    cb = await click(chk, OWNER, data, msg_id=2001)
    assert cb.answers == [(None, False)] and cb.edits == [] and ub.swaps == [] and not chk.client.files and chk.flow._busy == set()


# ---------------------------------------------------------------------------
# the userbot of the settings
# ---------------------------------------------------------------------------


def config_with(tmp_path, **extra):
    return load_config(env_for(tmp_path, DB_Channel=str(DB), Communication_chat=str(COMM), **extra))


@pytest.mark.parametrize("name", ["USERBOT_SESSION", "Userbot_Session", "userbot_session"])
def test_the_userbot_session_is_read_from_the_environment(tmp_path, name):
    assert config_with(tmp_path, **{name: "  1BVtsOKwBu7\n"}).userbot_session == "1BVtsOKwBu7"
    assert config_with(tmp_path).userbot_session == ""


def test_no_session_no_userbot(tmp_path):
    assert make_userbot(config_with(tmp_path)) is None
    assert DbFlow(SimpleNamespace(), config_with(tmp_path)).userbot is None


def test_a_session_makes_the_userbot_and_it_does_not_log_in_until_it_is_needed(tmp_path):
    from bot.userbot import Userbot

    cfg = config_with(tmp_path, USERBOT_SESSION="1BVtsOKwBu7")
    userbot = make_userbot(cfg)
    assert isinstance(userbot, Userbot) and userbot.enabled and not userbot.ready and userbot.cfg is cfg
    assert DbFlow(SimpleNamespace(), cfg).userbot.enabled


def test_the_flow_takes_the_userbot_it_is_given(tmp_path):
    fake = FakeUserbot()
    assert DbFlow(SimpleNamespace(), config_with(tmp_path, USERBOT_SESSION="x"), userbot=fake).userbot is fake


def test_without_telethon_the_bot_runs_on_without_a_userbot(tmp_path, monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "bot.userbot", None)  # (importing it fails, as it does when Telethon is not installed)
    with caplog.at_level("ERROR"):
        assert make_userbot(config_with(tmp_path, USERBOT_SESSION="x")) is None
    assert "Telethon is not installed" in caplog.text
