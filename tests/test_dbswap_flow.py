"""The second check and the second way to replace an episode.  Whatever the channel post bot says about the episode, the userbot looks in the
Database Channel for a file with the very same name (as .mkv or as .mp4).  That file there: Yes swaps the file of that message for the episode
(the file goes to the chat of the userbot account, the userbot edits the message in place, default caption) and nobody has to change anything:
the question is the one of the post when a post has the episode, and "This file is already in the Database Channel" when none does.  Only the
first true (no such file, no userbot, or the userbot cannot look): Yes uploads the file and has the link of the post replaced.  Neither: the
usual upload offer."""
import asyncio
import sys
from types import SimpleNamespace

import pytest

from bot import dbflow
from bot.config import load_config
from bot.dbflow import (
    DbFlow, channel_link, default_caption, make_userbot, replace_question_text, swap_data, swap_failed_text, swap_some_text, swapped_many_text, swapped_text,
)
from bot.errors import UserbotError

from .appkit import OWNER, STRANGER, click, env_for
from .test_dbcheck_flow import (
    ACK, CAPTION, CHECKING, NO, POST, QUESTION, USUAL_BUTTONS, YES, answered, checked, delivered, found_reply, missing_reply, says, shown, updated_reply, usual,
)
from .test_dbflow import COMM, DB, NAME, SHOW, notices, the_notice, ref_of, wait_for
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
QUESTION_FILE = (  # no post has the episode, but the same file is in the Database Channel
    "♻️ <b>This file is already in the Database Channel</b>\n"
    f"<code>{NAME}</code>\n"
    "🎞 Season 1, episode 05\n"
    f'🗂 The same file is in the Database Channel: <a href="{DB_LINK}">message {SAME}</a>\n'
    "Do you want to replace it with this file? That file is swapped in place, so its link stays the same; nothing else changes."
)
BUTTONS_FILE = [("✅ Yes, replace it", SHORT), ("❌ No", NO)]
TWIN, OLDEST = 250, 100  # more files with the same name in the Database Channel, both older than SAME
TWIN_LINK, OLDEST_LINK = "https://t.me/c/2000000001/250", "https://t.me/c/2000000001/100"
BOTH = [(SAME, DB_LINK), (TWIN, TWIN_LINK)]  # (message id, link), newest first
ALL_THREE = [*BOTH, (OLDEST, OLDEST_LINK)]
QUESTION_TWO = (  # two files in the Database Channel have the name
    "♻️ <b>This episode is already uploaded in the channel</b>\n"
    f"<code>{NAME}</code>\n"
    "🎞 Season 1, episode 05 - in <b>Black Clover Season 2</b>\n"
    f'📎 <a href="{POST}">The post</a>\n'
    "🔘 Its button: <b>Download Episode 05</b>\n"
    f'🗂 The same file is in the Database Channel 2 times: <a href="{DB_LINK}">message {SAME}</a> and <a href="{TWIN_LINK}">message {TWIN}</a>\n'
    "Do you want to replace all 2 of them with this file? Each one is swapped in place, so the button keeps its link; nothing else changes."
)
LOOK_FAILED = "ℹ️ The userbot could not look for this file in the Database Channel, so I do not know whether it is there already: "


class FakeUserbot:
    """What ``DbFlow`` uses of the userbot (``bot.userbot.Userbot`` is tested in test_userbot)."""

    def __init__(self):
        self.enabled = True
        self.files = {}  # file name -> the message (or the list of messages) of the Database Channel that has a file with that name
        self.searches = []
        self.swaps = []
        self.closed = 0
        self.search_error = None
        self.account_error = None
        self.swap_error = None
        self.swap_errors = {}  # message id -> the error that swapping this message raises (the others are swapped)
        self.buttons_lost = False
        self.lost = set()  # messages whose buttons Telegram takes off with the edit
        self.gate = None  # an Event the swap waits for
        self.entered = asyncio.Event()

    async def find_same_name(self, channel, name):
        self.searches.append((channel, name))
        if self.search_error is not None:
            raise self.search_error
        found = self.files.get(name) or []
        return sorted(found if isinstance(found, (list, tuple)) else [found], reverse=True)  # (newest first, as the userbot gives them)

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
        if message_id in self.swap_errors:
            raise self.swap_errors[message_id]
        return self.buttons_lost or message_id in self.lost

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


async def only_the_file(chk, ub, reply=missing_reply, **kw):
    """No post has the episode (the first check is false), but the same file is in the Database Channel: the question that Yes swaps."""
    ub.files[NAME] = SAME
    await answered(chk, reply, **kw)


async def swapped_without_a_post(chk, ub, data=SHORT):
    await only_the_file(chk, ub)
    cb = await click(chk, OWNER, data, msg_id=2001)
    await chk.flow.idle()
    return cb


async def swapped_several(chk, ub, files=(SAME, TWIN), data=SWAP, reply=found_reply):
    """The Database Channel has more than one file with the name: the question names them all, and Yes swaps all of them."""
    ub.files[NAME] = list(files)
    await answered(chk, reply)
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


# ---------------------------------------------------------------------------
# the second check when no post has the episode
# ---------------------------------------------------------------------------


async def test_the_file_in_the_database_channel_is_enough_to_ask_the_replace_question(chk, ub):
    await only_the_file(chk, ub)
    entity, text, buttons, message = shown(chk)
    assert (entity, message) == (OWNER, 2001)
    assert text == QUESTION_FILE and buttons == BUTTONS_FILE  # (Yes swaps the file in place; no post to name)
    assert ub.searches == [(DB, NAME)]  # (the second check was made although the first said no)
    assert chk.client.edited[-1][2]["parse_mode"] == "html" and chk.client.edited[-1][2]["link_preview"] is False
    assert not chk.client.files and not chk.client.forwarded and chk.client.deleted == []  # nothing happens before Yes
    assert chk.flow._busy == set() and chk.flow.flows == {}


async def test_neither_check_true_gives_the_usual_offer(chk, ub):
    del ub.files[NAME]
    await answered(chk, missing_reply)
    assert ub.searches == [(DB, NAME)]  # (it was looked for)
    assert shown(chk)[1] == usual() and shown(chk)[2] == USUAL_BUTTONS


async def test_what_the_channel_post_bot_noted_is_shown_in_the_question_of_the_file_too(chk, ub):
    await only_the_file(chk, ub, lambda ref: missing_reply(ref, "No banner has this title."))
    lines = shown(chk)[1].splitlines()
    assert lines[-3:] == [f"🗂 The same file is in the Database Channel: <a href=\"{DB_LINK}\">message {SAME}</a>", "ℹ️ No banner has this title.", lines[-1]]
    assert lines[-1].startswith("Do you want to replace it with this file?")


async def test_a_first_check_that_failed_does_not_stop_the_second(chk, ub):
    ub.files[NAME] = SAME
    nid, ref = await checked(chk)
    await says(chk, nid, f"{ACK}\nRef: {ref}")
    await says(chk, nid, f"❌ Check failed: no\nRef: {ref}")
    await chk.flow.idle()
    text = shown(chk)[1]
    assert text.startswith("♻️ <b>This file is already in the Database Channel</b>") and "⚠️ I could not check whether this episode is already uploaded: no" in text
    assert text.endswith("nothing else changes.") and shown(chk)[2] == BUTTONS_FILE and ub.searches == [(DB, NAME)]


async def test_a_channel_post_bot_that_is_down_does_not_stop_the_second_check(chk, ub):
    ub.files[NAME] = SAME
    await checked(chk)  # (nobody answers)
    await wait_for(lambda: bool(chk.client.edited))
    await chk.flow.idle()
    text = shown(chk)[1]
    assert "did not answer within 1 seconds (down?)" in text and shown(chk)[2] == BUTTONS_FILE


async def test_idle_gives_the_loop_its_turn_when_a_task_has_finished_but_its_callback_has_not_run(chk, monkeypatch):
    done = asyncio.get_running_loop().create_future()
    done.set_result(None)
    chk.flow._tasks.add(done)
    done.add_done_callback(chk.flow._tasks.discard)  # (it runs on the loop's next turn: waiting for finished tasks gives the loop none)
    calls, real_gather = [], asyncio.gather

    def counting(*args, **kw):
        calls.append(1)
        assert len(calls) < 50, "idle() spins without giving the loop its turn"
        return real_gather(*args, **kw)

    monkeypatch.setattr(asyncio, "gather", counting)
    await chk.flow.idle()
    assert chk.flow._tasks == set() and len(calls) == 1


async def test_a_first_check_that_failed_and_no_file_gives_the_usual_offer_with_the_reason(chk, ub):
    del ub.files[NAME]
    nid, ref = await checked(chk)
    await says(chk, nid, f"{ACK}\nRef: {ref}")
    await says(chk, nid, f"❌ Check failed: no\nRef: {ref}")
    await chk.flow.idle()
    assert shown(chk)[1] == usual("⚠️ I could not check whether this episode is already uploaded: no") and shown(chk)[2] == USUAL_BUTTONS
    assert ub.searches == [(DB, NAME)]


@pytest.mark.parametrize(
    "error, said",
    [
        (UserbotError("The userbot account is not in the Database Channel."), "The userbot account is not in the Database Channel."),
        (UserbotError("<b>& co</b>"), "&lt;b&gt;&amp; co&lt;/b&gt;"),
        (RuntimeError("boom"), "RuntimeError: boom"),
    ],
)
async def test_a_userbot_that_cannot_look_is_said_when_no_post_has_the_episode_either(chk, ub, error, said):
    ub.search_error = error
    await answered(chk, missing_reply)
    assert shown(chk)[1] == usual(LOOK_FAILED + said) and shown(chk)[2] == USUAL_BUTTONS


async def test_a_button_that_does_not_fit_leaves_out_the_line_about_the_userbot_too(chk, ub):
    ub.search_error = UserbotError("no")
    channel = -(10 ** 60)  # (the data of the Yes button that replaces the link is too long for Telegram)
    await answered(chk, found_reply, channel=channel)
    assert shown(chk)[1] == usual("ℹ️ It is posted already, but its data does not fit a button, so it cannot be replaced from here.", channel=channel)
    assert shown(chk)[2][0][1].startswith("dbu:y:")


async def test_a_note_and_a_userbot_failure_are_both_said_in_the_usual_offer(chk, ub):
    ub.search_error = UserbotError("no")
    await answered(chk, lambda ref: missing_reply(ref, "No banner has this title."))
    assert shown(chk)[1] == usual(f"ℹ️ No banner has this title.\n{LOOK_FAILED}no")


async def test_a_userbot_that_takes_too_long_is_given_up_when_no_post_has_the_episode(chk, ub):
    chk.flow.userbot_wait = 0.1

    async def never(channel, name):
        await asyncio.sleep(30)

    ub.find_same_name = never
    await answered(chk, missing_reply)
    assert shown(chk)[1] == usual(LOOK_FAILED + "it did not answer within 0 seconds") and shown(chk)[2] == USUAL_BUTTONS


@pytest.mark.parametrize("name", [NAME, "Tokyo Revengers Movie.mkv", "[S01E05].mkv"])
async def test_a_format_without_a_channel_is_asked_about_the_file_too(chk, ub, name):
    ub.files[name] = SAME
    await delivered(chk, name=name, channel=None)
    (entity, text, kw), = chk.client.sent
    assert entity == OWNER and text == CHECKING.replace(NAME, name) and kw["reply_to"] == 555
    await chk.flow.idle()
    assert not notices(chk)  # (nothing for the channel post bot: there is no channel to look in)
    text = shown(chk)[1]
    assert text == replace_question_text(name, None, None, SAME, "", DB_LINK)  # (no channel: no season and episode to name)
    assert "🎞" not in text and shown(chk)[2] == BUTTONS_FILE and ub.searches == [(DB, name)]


async def test_a_file_without_an_episode_number_is_asked_about_too_in_a_channel_format(chk, ub):
    name = "Tokyo Revengers Movie.mkv"
    ub.files[name] = SAME
    await delivered(chk, name=name)  # (the format has a Channel, but there is no episode to look for in it)
    await chk.flow.idle()
    assert not notices(chk) and shown(chk)[1] == replace_question_text(name, None, None, SAME, "", DB_LINK) and shown(chk)[2] == BUTTONS_FILE


@pytest.mark.parametrize("name, channel", [(NAME, None), ("Tokyo Revengers Movie.mkv", SHOW)])
async def test_without_that_file_a_file_that_cannot_be_asked_about_gets_the_usual_offer(chk, ub, name, channel):
    ub.files.clear()  # (the file is not in the Database Channel)
    await delivered(chk, name=name, channel=channel)
    await chk.flow.idle()
    assert ub.searches == [(DB, name)]
    assert shown(chk)[1] == usual(name=name, channel=channel) and shown(chk)[2] == [("✅ Yes", f"dbu:y:{OWNER}:555:{channel or 0}"), ("❌ No", NO)]


async def test_a_userbot_that_cannot_look_is_said_for_a_file_that_cannot_be_asked_about_too(chk, ub):
    ub.search_error = UserbotError("no")
    await delivered(chk, channel=None)
    await chk.flow.idle()
    assert shown(chk)[1] == usual(LOOK_FAILED + "no", channel=None)


@pytest.mark.parametrize("none", [True, False])
async def test_without_a_userbot_a_file_that_cannot_be_asked_about_gets_the_offer_at_once(chk, none):
    chk.flow.userbot = None if none else SimpleNamespace(enabled=False, find_same_name=lambda *a: pytest.fail("looked"))
    await delivered(chk, channel=None)
    (_entity, text, kw), = chk.client.sent
    assert text == usual(channel=None) and "Checking" not in text and not notices(chk) and chk.flow.flows == {}


async def test_with_the_check_switched_off_nothing_is_looked_for(chk, ub):
    chk.flow.check_enabled = False
    await delivered(chk)
    await delivered(chk, channel=None, mid=556)
    assert [text for _entity, text, _kw in chk.client.sent] == [usual(), usual(channel=None)] and ub.searches == [] and not notices(chk)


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


def test_the_yes_button_of_a_swap_names_no_post_when_there_is_none():
    assert swap_data(OWNER, 555, SAME, 0, 0) == SHORT
    assert swap_data(OWNER, 555, SAME, SHOW, 0) == SHORT and swap_data(OWNER, 555, SAME, 0, 57) == SHORT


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


def test_the_question_for_a_file_that_is_in_the_database_channel_and_in_no_post():
    ask = dbflow.ask_about(NAME, SHOW)
    assert replace_question_text(NAME, ask, None, SAME, "", DB_LINK) == QUESTION_FILE
    assert replace_question_text(NAME, ask, None, SAME).splitlines()[3] == f"🗂 The same file is in the Database Channel: message {SAME}"
    assert replace_question_text("Movie.mkv", None, None, SAME, "ℹ️ x").splitlines() == [
        "♻️ <b>This file is already in the Database Channel</b>",
        "<code>Movie.mkv</code>",
        f"🗂 The same file is in the Database Channel: message {SAME}",
        "ℹ️ x",
        "Do you want to replace it with this file? That file is swapped in place, so its link stays the same; nothing else changes.",
    ]


def test_what_is_said_when_the_file_is_swapped_and_no_post_is_known():
    lines = swapped_text(NAME, SAME, DB_LINK, post=False).splitlines()
    assert lines[-1] == "Its link is the same as before, so whatever points to it keeps working." and len(lines) == 4
    assert "post" not in "\n".join(lines).lower().replace("database channel", "")
    assert swapped_text(NAME, SAME, DB_LINK, True, False).splitlines()[-1].startswith("⚠️ Telegram took the buttons")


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


def test_the_question_names_every_file_with_that_name():
    ask, found = dbflow.ask_about(NAME, SHOW), dbflow.read_check(found_reply("x"))[0]
    two = replace_question_text(NAME, ask, found, SAME, "", DB_LINK, [(TWIN, TWIN_LINK)])
    assert two == QUESTION_TWO
    three = replace_question_text(NAME, ask, found, SAME, "", DB_LINK, [(TWIN, TWIN_LINK), (OLDEST, OLDEST_LINK)]).splitlines()
    assert three[:-2] == QUESTION_TWO.splitlines()[:-2]  # (what is said of the post is the same)
    assert three[-2] == (
        f'🗂 The same file is in the Database Channel 3 times: <a href="{DB_LINK}">message {SAME}</a>, '
        f'<a href="{TWIN_LINK}">message {TWIN}</a> and <a href="{OLDEST_LINK}">message {OLDEST}</a>'
    )
    assert three[-1].startswith("Do you want to replace all 3 of them with this file?")
    assert replace_question_text(NAME, ask, found, SAME, "", DB_LINK, []) == replace_question_text(NAME, ask, found, SAME, "", DB_LINK)  # (one file: as it was)


def test_the_question_names_every_file_with_that_name_when_no_post_has_the_episode():
    ask = dbflow.ask_about(NAME, SHOW)
    assert replace_question_text(NAME, ask, None, SAME, "ℹ️ x", DB_LINK, [(TWIN, TWIN_LINK)]).splitlines() == [
        "♻️ <b>This file is already in the Database Channel</b>",
        f"<code>{NAME}</code>",
        "🎞 Season 1, episode 05",
        f'🗂 The same file is in the Database Channel 2 times: <a href="{DB_LINK}">message {SAME}</a> and <a href="{TWIN_LINK}">message {TWIN}</a>',
        "ℹ️ x",
        "Do you want to replace all 2 of them with this file? Each one is swapped in place, so their links stay the same; nothing else changes.",
    ]


def test_a_long_list_of_files_is_cut_in_the_texts():
    many = [(number, "") for number in range(100, 88, -1)]  # 12 messages
    shown_ones = ", ".join(f"message {number}" for number in range(100, 92, -1))  # the first 8
    assert swapped_many_text(NAME, many).splitlines()[2] == f"🗂 All 12 files of this name are this episode now (default caption): {shown_ones} and 4 more."
    assert f"12 times: {shown_ones} and 4 more\n" in replace_question_text(NAME, None, None, 100, "", "", many[1:]) + "\n"
    assert dbflow.SHOWN_MESSAGES == 8
    eight = [(number, "") for number in range(8, 0, -1)]
    assert swapped_many_text(NAME, eight).splitlines()[2].endswith("message 2 and message 1.")  # (exactly as many as are named: not cut)


def test_what_is_said_when_several_files_are_swapped():
    assert swapped_many_text(NAME, BOTH) == (
        "✅ <b>Replaced in the Database Channel</b>\n"
        f"<code>{NAME}</code>\n"
        f'🗂 All 2 files of this name are this episode now (default caption): <a href="{DB_LINK}">message {SAME}</a> and <a href="{TWIN_LINK}">message {TWIN}</a>.\n'
        "Their links are the same as before, so the post keeps working; the post was not touched."
    )
    assert swapped_many_text(NAME, BOTH, post=False).splitlines()[-1] == "Their links are the same as before, so whatever points to them keeps working."
    lost = swapped_many_text(NAME, ALL_THREE, [(SAME, DB_LINK), (OLDEST, OLDEST_LINK)])
    assert lost.splitlines()[-1] == (
        f'⚠️ Telegram took the buttons off <a href="{DB_LINK}">message {SAME}</a> and <a href="{OLDEST_LINK}">message {OLDEST}</a> with the edit '
        "(a user account cannot set buttons). The links still work."
    )
    assert "Telegram took the buttons" not in swapped_many_text(NAME, ALL_THREE)


def test_what_is_said_when_only_some_of_the_files_were_swapped():
    failed = [(TWIN, TWIN_LINK, "no"), (OLDEST, OLDEST_LINK, "no")]
    assert swap_some_text(NAME, [(SAME, DB_LINK)], failed).splitlines() == [
        "⚠️ <b>Not all the files were replaced</b>",
        f"<code>{NAME}</code>",
        f'🗂 Replaced (1 of 3): <a href="{DB_LINK}">message {SAME}</a>',
        f'❌ <a href="{TWIN_LINK}">message {TWIN}</a> and <a href="{OLDEST_LINK}">message {OLDEST}</a>: no',  # (one reason: one line)
        "The post was not touched. Try again goes through all of them once more; the ones that are done stay as they are.",
    ]
    lines = swap_some_text(NAME, [(SAME, DB_LINK)], [(TWIN, TWIN_LINK, "one"), (OLDEST, OLDEST_LINK, "two")], [(SAME, DB_LINK)]).splitlines()
    assert lines[3:5] == [f'❌ <a href="{TWIN_LINK}">message {TWIN}</a>: one', f'❌ <a href="{OLDEST_LINK}">message {OLDEST}</a>: two']
    assert lines[5].startswith(f'⚠️ Telegram took the buttons off <a href="{DB_LINK}">message {SAME}</a> with the edit') and len(lines) == 7


def test_what_is_said_when_none_of_the_files_was_swapped():
    assert swap_some_text(NAME, [], [(SAME, DB_LINK, "no"), (TWIN, TWIN_LINK, "no")]).splitlines() == [
        "❌ <b>The files were not replaced</b>",
        f"<code>{NAME}</code>",
        f'❌ <a href="{DB_LINK}">message {SAME}</a> and <a href="{TWIN_LINK}">message {TWIN}</a>: no',
        "The post was not touched.",
    ]


def test_the_reasons_a_file_was_not_swapped_are_clipped_escaped_and_few():
    lines = swap_some_text(NAME, [], [(1, "", "<x> & y"), (2, "", "z" * 900)]).splitlines()
    assert lines[2] == "❌ message 1: &lt;x&gt; &amp; y" and len(lines[3]) <= len("❌ message 2: ") + 300
    assert swap_some_text(NAME, [], [(1, "", "")]).splitlines()[2] == "❌ message 1: No reason was given."
    six = swap_some_text(NAME, [], [(number, "", f"reason {number}") for number in range(1, 7)]).splitlines()
    assert six[2:6] == [f"❌ message {number}: reason {number}" for number in range(1, 5)]
    assert six[6] == "❌ … and 2 more, for other reasons." and six[-1] == "The post was not touched." and len(six) == 8
    four = swap_some_text(NAME, [], [(number, "", f"reason {number}") for number in range(1, 5)]).splitlines()
    five = swap_some_text(NAME, [], [(number, "", f"reason {number}") for number in range(1, 6)]).splitlines()
    assert len(four) == 7 and "more" not in "\n".join(four)  # (four reasons are all said)
    assert five[6] == "❌ … and 1 more, for other reasons." and len(five) == 8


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
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK, post=False) and len(ub.swaps) == 1  # (no post is named: none is spoken of)


async def test_yes_swaps_the_file_in_place_when_no_post_has_the_episode(chk, ub):
    cb = await swapped_without_a_post(chk, ub)
    assert cb.answers == [(None, False)] and cb.edits[0][0] == dbflow.processing_text("") and cb.edits[0][1] is None
    (target, episode, kw), = chk.client.files  # the helper: the episode, sent to the chat of the userbot account
    assert target == USERBOT_ID and episode.id == 555 and episode.file.name == NAME
    assert ub.swaps == [{"channel": DB, "message": SAME, "name": NAME, "token": kw["caption"], "bot": "RenameBot", "caption": CAPTION}]
    entity, text, buttons, message = shown(chk)
    assert (entity, message, buttons) == (OWNER, 2001, []) and text == swapped_text(NAME, SAME, DB_LINK, post=False)
    assert chk.client.deleted == [(USERBOT_ID, [3001])] and not chk.client.forwarded  # nothing was uploaded to the Database Channel
    assert len(notices(chk)) == 1  # (the check, and nothing else: there is no post to change)
    assert chk.flow._busy == set() and chk.flow.flows == {}


async def test_the_message_of_a_swap_without_a_post_shows_how_far_it_is(chk, ub):
    await swapped_without_a_post(chk, ub)
    steps = [text for _entity, text, _kw in chk.client.edited[1:]]
    assert steps == [
        dbflow.processing_text(NAME, "⏳ Sending the file to the userbot's chat…"),
        dbflow.processing_text(NAME, "✅ The file is in the userbot's chat", "⏳ The userbot is replacing the file…"),
        swapped_text(NAME, SAME, DB_LINK, post=False),
    ]
    assert "post" not in steps[-1].replace("Database Channel", "").lower()


async def test_a_file_without_a_channel_is_swapped_the_same_way(chk, ub):
    ub.files[NAME] = SAME
    await delivered(chk, channel=None)
    await chk.flow.idle()
    await click(chk, OWNER, SHORT, msg_id=2001)
    await chk.flow.idle()
    assert ub.swaps and ub.swaps[0]["message"] == SAME and shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK, post=False)
    assert not notices(chk)  # (the channel post bot is told nothing)


async def test_no_asks_about_the_share_url_when_no_post_has_the_episode(chk, ub):
    await only_the_file(chk, ub)
    cb = await click(chk, OWNER, NO, msg_id=2001)
    assert cb.edits[0][0] == dbflow.link_question_text() and ub.swaps == [] and not chk.client.files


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


async def test_a_swap_that_fails_when_no_post_has_the_episode_offers_only_to_try_again(chk, ub):
    ub.swap_error = UserbotError("Telegram refused the userbot (ChatAdminRequiredError).")
    await swapped_without_a_post(chk, ub)
    entity, text, buttons, message = shown(chk)
    assert text == swap_failed_text(NAME, str(ub.swap_error)) and message == 2001 and buttons == [("🔁 Try again", SHORT), ("✖ Close", "x:close")]
    ub.swap_error = None
    await click(chk, OWNER, SHORT, msg_id=2001)
    await chk.flow.idle()
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK, post=False) and len(ub.swaps) == 2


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
# several files with the name: all of them are swapped
# ---------------------------------------------------------------------------


async def test_the_question_names_every_file_with_that_name_and_yes_swaps_them_all(chk, ub):
    ub.files[NAME] = [TWIN, SAME]
    await answered(chk, found_reply)
    entity, text, buttons, message = shown(chk)
    assert (entity, message) == (OWNER, 2001) and text == QUESTION_TWO
    assert buttons == BUTTONS_SWAP  # (the button names the newest: the others are looked for again when it is pressed)
    assert not chk.client.files and chk.client.deleted == [] and ub.swaps == [] and ub.searches == [(DB, NAME)]  # nothing happens before Yes


async def test_the_question_of_a_file_in_no_post_names_every_file_too(chk, ub):
    ub.files[NAME] = [SAME, TWIN]
    await answered(chk, missing_reply)
    assert shown(chk)[1] == (
        "♻️ <b>This file is already in the Database Channel</b>\n"
        f"<code>{NAME}</code>\n"
        "🎞 Season 1, episode 05\n"
        f'🗂 The same file is in the Database Channel 2 times: <a href="{DB_LINK}">message {SAME}</a> and <a href="{TWIN_LINK}">message {TWIN}</a>\n'
        "Do you want to replace all 2 of them with this file? Each one is swapped in place, so their links stay the same; nothing else changes."
    )
    assert shown(chk)[2] == BUTTONS_FILE


async def test_yes_swaps_every_file_with_that_name_newest_first(chk, ub):
    cb = await swapped_several(chk, ub, [OLDEST, SAME, TWIN])
    assert cb.answers == [(None, False)] and cb.edits[0][0] == dbflow.processing_text("")
    (target, episode, kw), = chk.client.files  # one helper for all of them
    assert target == USERBOT_ID and episode.id == 555 and episode.file.name == NAME
    token = kw["caption"]
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN, OLDEST]
    assert all(swap == {"channel": DB, "message": swap["message"], "name": NAME, "token": token, "bot": "RenameBot", "caption": CAPTION} for swap in ub.swaps)
    entity, text, buttons, message = shown(chk)
    assert (entity, message, buttons) == (OWNER, 2001, []) and text == swapped_many_text(NAME, ALL_THREE)
    assert chk.client.deleted == [(USERBOT_ID, [3001])] and not chk.client.forwarded  # (the helper is deleted once, nothing was uploaded)
    assert len(notices(chk)) == 1  # (the check, and nothing else: the post has no change to make)
    assert chk.flow._busy == set() and chk.flow.flows == {}


async def test_the_message_shows_which_of_the_files_it_is_at(chk, ub):
    await swapped_several(chk, ub)
    steps = [text for _entity, text, _kw in chk.client.edited[1:]]
    assert steps == [
        dbflow.processing_text(NAME, "⏳ Sending the file to the userbot's chat…"),
        dbflow.processing_text(NAME, "✅ The file is in the userbot's chat", "⏳ The userbot is replacing the files (1 of 2)…"),
        dbflow.processing_text(NAME, "✅ The file is in the userbot's chat", "⏳ The userbot is replacing the files (2 of 2)…"),
        swapped_many_text(NAME, BOTH),
    ]


async def test_several_files_are_swapped_when_no_post_has_the_episode_too(chk, ub):
    await swapped_several(chk, ub, [SAME, TWIN], SHORT, missing_reply)
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN]
    assert shown(chk)[1] == swapped_many_text(NAME, BOTH, post=False) and "post" not in shown(chk)[1].replace("Database Channel", "").lower()


async def test_the_files_are_looked_for_again_when_yes_is_pressed(chk, ub):
    ub.files[NAME] = [SAME]
    await answered(chk, found_reply)
    assert shown(chk)[1] == QUESTION_SWAP  # (the question names one file)
    ub.files[NAME] = [SAME, TWIN]  # (and then another one is uploaded)
    await click(chk, OWNER, SWAP, msg_id=2001)
    await chk.flow.idle()
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN] and shown(chk)[1] == swapped_many_text(NAME, BOTH)
    assert ub.searches == [(DB, NAME), (DB, NAME)]  # (when the question was asked, and when Yes was pressed)


async def test_a_file_that_is_gone_when_yes_is_pressed_is_not_swapped(chk, ub):
    ub.files[NAME] = [SAME, TWIN]
    await answered(chk, found_reply)
    ub.files[NAME] = [SAME]
    await click(chk, OWNER, SWAP, msg_id=2001)
    await chk.flow.idle()
    assert [swap["message"] for swap in ub.swaps] == [SAME] and shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK)  # (one file: said as one)


@pytest.mark.parametrize("now", [[TWIN], []])
async def test_the_file_the_button_names_is_tried_even_when_the_search_leaves_it_out_now(chk, ub, now):
    ub.files[NAME] = [SAME, TWIN]
    await answered(chk, found_reply)
    ub.files[NAME] = now  # (the swap itself finds out whether that message still has the file)
    await click(chk, OWNER, SWAP, msg_id=2001)
    await chk.flow.idle()
    assert [swap["message"] for swap in ub.swaps] == [SAME, *now]
    assert shown(chk)[1] == (swapped_many_text(NAME, BOTH) if now else swapped_text(NAME, SAME, DB_LINK))


async def test_a_search_that_fails_when_yes_is_pressed_is_said_and_nothing_is_sent(chk, ub):
    await both_true(chk, ub)
    ub.search_error = UserbotError("Telegram asks the userbot to wait 30 seconds.")
    await click(chk, OWNER, SWAP, msg_id=2001)
    await chk.flow.idle()
    assert shown(chk)[1] == swap_failed_text(NAME, "Telegram asks the userbot to wait 30 seconds.") and shown(chk)[2] == [*TRY_AGAIN, *OTHER_WAY]
    assert not chk.client.files and ub.swaps == [] and chk.client.deleted == [] and chk.flow._busy == set()  # (a part of the files must not be swapped)


async def test_a_file_that_cannot_be_swapped_does_not_stop_the_others(chk, ub):
    ub.swap_errors[TWIN] = UserbotError("Telegram refused the userbot (MessageIdInvalidError).")
    await swapped_several(chk, ub, [SAME, TWIN, OLDEST])
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN, OLDEST]  # (all three were tried)
    entity, text, buttons, message = shown(chk)
    assert message == 2001 and text == swap_some_text(NAME, [(SAME, DB_LINK), (OLDEST, OLDEST_LINK)], [(TWIN, TWIN_LINK, str(ub.swap_errors[TWIN]))])
    assert "Replaced (2 of 3)" in text and buttons == [*TRY_AGAIN, *OTHER_WAY]
    assert chk.client.deleted == [(USERBOT_ID, [3001])] and chk.flow._busy == set()


async def test_the_newest_file_failing_does_not_stop_the_older_ones(chk, ub):
    ub.swap_errors[SAME] = UserbotError("no")
    await swapped_several(chk, ub, [SAME, TWIN])
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN]
    assert shown(chk)[1] == swap_some_text(NAME, [(TWIN, TWIN_LINK)], [(SAME, DB_LINK, "no")])


async def test_the_reason_of_several_files_is_said_once(chk, ub):
    ub.swap_error = UserbotError("Telegram refused the userbot (ChatAdminRequiredError).")
    await swapped_several(chk, ub, [SAME, TWIN, OLDEST])
    text = shown(chk)[1]
    assert text == swap_some_text(NAME, [], [(number, link, str(ub.swap_error)) for number, link in ALL_THREE])
    assert text.count("ChatAdminRequiredError") == 1 and text.startswith("❌ <b>The files were not replaced</b>")
    assert shown(chk)[2] == [*TRY_AGAIN, *OTHER_WAY] and chk.client.deleted == [(USERBOT_ID, [3001])]


async def test_a_file_that_takes_too_long_is_told_and_the_next_one_is_tried(chk, ub):
    chk.flow.swap_wait = 0.1
    ub.gate = asyncio.Event()
    ub.files[NAME] = [SAME, TWIN]
    await answered(chk, found_reply)
    await click(chk, OWNER, SWAP, msg_id=2001)
    await wait_for(lambda: len(ub.swaps) == 2)  # (the first gave up, so the second one was started)
    ub.gate.set()
    await chk.flow.idle()
    assert shown(chk)[1] == swap_some_text(NAME, [(TWIN, TWIN_LINK)], [(SAME, DB_LINK, "The userbot did not finish within 0 seconds.")])
    assert chk.client.deleted == [(USERBOT_ID, [3001])] and chk.flow._busy == set()


async def test_an_unexpected_error_with_one_file_is_said_and_the_others_are_swapped(chk, ub, caplog):
    ub.swap_errors[TWIN] = RuntimeError("boom <x>")
    await swapped_several(chk, ub, [SAME, TWIN, OLDEST])
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN, OLDEST]
    assert shown(chk)[1] == swap_some_text(NAME, [(SAME, DB_LINK), (OLDEST, OLDEST_LINK)], [(TWIN, TWIN_LINK, "RuntimeError: boom <x>")])
    assert "&lt;x&gt;" in shown(chk)[1] and "swapping the file of message 250 went wrong" in caplog.text
    assert chk.client.deleted == [(USERBOT_ID, [3001])] and chk.flow._busy == set()


async def test_the_files_whose_buttons_telegram_took_off_are_named(chk, ub):
    ub.lost = {TWIN}
    await swapped_several(chk, ub, [SAME, TWIN, OLDEST])
    assert shown(chk)[1] == swapped_many_text(NAME, ALL_THREE, [(TWIN, TWIN_LINK)])
    assert shown(chk)[1].splitlines()[-1].startswith(f'⚠️ Telegram took the buttons off <a href="{TWIN_LINK}">message {TWIN}</a> with the edit')
    ub.buttons_lost = True  # (all of them)
    ub.swaps.clear()
    await chk.flow._run_swap((OWNER, 2001), OWNER, 555, SAME, SHOW, 57)
    assert shown(chk)[1] == swapped_many_text(NAME, ALL_THREE, ALL_THREE)


async def test_try_again_goes_through_all_the_files_once_more(chk, ub):
    ub.swap_errors[TWIN] = UserbotError("no")
    await swapped_several(chk, ub, [SAME, TWIN])
    ub.swap_errors.clear()
    await click(chk, OWNER, TRY_AGAIN[0][1], msg_id=2001)
    await chk.flow.idle()
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN, SAME, TWIN]  # (the one that was done is swapped again: it changes nothing)
    assert ub.swaps[0]["token"] != ub.swaps[2]["token"]  # (each try has its own file in the chat of the account)
    assert shown(chk)[1] == swapped_many_text(NAME, BOTH) and shown(chk)[2] == []
    assert chk.client.deleted == [(USERBOT_ID, [3001]), (USERBOT_ID, [3002])]


async def test_a_second_tap_while_several_files_are_swapped_does_nothing(chk, ub):
    ub.gate = asyncio.Event()
    ub.files[NAME] = [SAME, TWIN]
    await answered(chk, found_reply)
    await click(chk, OWNER, SWAP, msg_id=2001)
    await asyncio.wait_for(ub.entered.wait(), 3)
    again = await click(chk, OWNER, SWAP, msg_id=2001)
    assert again.answers == [("I'm already on it…", False)] and again.edits == []
    assert len(ub.swaps) == 1 and len(chk.client.files) == 1  # (the second tap started nothing)
    ub.gate.set()
    await chk.flow.idle()
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN] and len(chk.client.files) == 1 and chk.flow._busy == set()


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
