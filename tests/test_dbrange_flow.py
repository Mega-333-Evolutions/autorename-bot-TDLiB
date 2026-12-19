"""An episode that sits in a post of a range of episodes ("Episodes 361 to 380", one button for the range).  The channel post bot answers the
check with a ``Range:`` line.  The link of such a post is the link of the whole range, so it is never replaced: the question is the same
"replace it?" as always, but Yes swaps the file of the Database Channel in place (``dbu:w:``) - and gives it the English-dub note: its name in bold
and under it the note, in bold.  The note is on the newest replaced episode only: the file that had it gets its default caption back.  Without a
file of this name in the Database Channel the usual upload offer comes, with a line that says why nothing is swapped."""
import asyncio
from types import SimpleNamespace

import pytest

from bot import dbflow
from bot.dbflow import (
    Ask, Found, _holder_text, default_caption, range_alone_text, range_question_text, read_check, swap_data, swap_failed_text, swap_some_text,
    swapped_many_text, swapped_text,
)
from bot.dubnote import DUB_NOTE, KEY, NOTE_MARKER, Holder, Notes, note_caption
from bot.errors import MessageGone, UserbotError

from .appkit import OWNER, STRANGER, click
from .test_dbcheck_flow import ACK, NO, OLD_LINK, POST, USUAL_BUTTONS, delivered, found_reply, says, shown, usual
from .test_dbflow import DB, NAME, SHOW, notices, ref_of, the_notice, wait_for
from .test_dbnotify_flow import ACK_YES, copy_of, pressed, sent_reply
from .test_dbswap_flow import DB_LINK, SAME, TWIN, TWIN_LINK, USERBOT_ID, FakeUserbot
from .tgfakes import document_message, flat_buttons

SPAN = "1 to 20"  # the Range: line of the channel post bot: the numbers as numbers
BUTTON = "Download Episodes 01 to 20"
W = f"dbu:w:{OWNER}:555:{SAME}:{SHOW}"  # Yes: swap the file of message SAME in place, with the note
BUTTONS_RANGE = [("✅ Yes, replace it", W), ("❌ No", NO)]
OTHER = -1004000000099  # another channel of the channel post bot
IN_DB = "https://t.me/c/2000000001/"  # the link of a message of the Database Channel, without its number
WHY_NOT = "The English-dub note is on the newest episode only: it moves to this file unless the file that has it is for a newer episode."
QUESTION = (
    "♻️ <b>This episode is in a post of a range of episodes</b>\n"
    f"<code>{NAME}</code>\n"
    "🎞 Season 1, episode 05 - in <b>Black Clover Season 2</b>\n"
    f'📎 <a href="{POST}">The post</a>: episodes {SPAN}\n'
    f"🔘 Its button: <b>{BUTTON}</b>\n"
    f'🗂 The same file is in the Database Channel: <a href="{DB_LINK}">message {SAME}</a>\n'
    f"Do you want to replace it with this file? That file is swapped in place, so the link of the range stays the same and the post is not touched. {WHY_NOT}"
)
NO_FILE = "The Database Channel has no file with this name to swap in place."
NO_USERBOT = "The userbot is not set up (USERBOT_SESSION is empty), so a file cannot be swapped in place."
LOOK_FAILED = "ℹ️ The userbot could not look for this file in the Database Channel, so I do not know whether it is there already: "
HOW = "file name and English-dub note"
FIRST = "📝 This episode has the English-dub note now."
STAYS = "📝 The English-dub note stays on this episode."
TRY_AGAIN = [("🔁 Try again", W), ("✖ Close", "x:close")]  # (no "Replace the link instead": the link of a range is never replaced)


def piece(n, season=1):
    """The name of an episode file of a series whose posts hold ranges of episodes."""
    return f"[S{season:02d}E{n}] One Piece [1080p].mkv"


def link(n):
    return f"{IN_DB}{n}"


def ref(n):
    return f'<a href="{link(n)}">message {n}</a>'


def moved_from(episode, *messages, season=None):
    """The line that says where the note came from."""
    where = f"season {season}, episode {episode}" if season else f"episode {episode}"
    return f"📝 The English-dub note moved here from {where} ({_refs(messages)})."


def stays_on(episode, *messages, season=None):
    where = f"season {season}, episode {episode}" if season else f"episode {episode}"
    return f"📝 The English-dub note stays on {where} ({_refs(messages)}): this episode is older, so its file has the default caption."


def _refs(messages):
    refs = [ref(n) for n in messages]
    return f"{', '.join(refs[:-1])} and {refs[-1]}" if len(refs) > 1 else refs[0]


def range_reply(ref_, *, name=NAME, span=SPAN, banner="Black Clover Season 2", post=57, link_=POST, button=BUTTON, note=""):
    """The answer of the channel post bot: a post of a range of episodes has the episode of ``name``."""
    ask = dbflow.ask_about(name, SHOW)
    lines = ["🔎 Episode check finished", "Found: yes", "Channel: Black Clover English", f"Season: {ask.season}"]
    if banner is not None:
        lines.append(f"Banner: {banner}")
    lines.append(f"Episode: {ask.episode}")
    if post is not None:
        lines.append(f"Message: {post}")
    if link_ is not None:
        lines.append(f"Post: {link_}")
    if span is not None:
        lines.append(f"Range: {span}")
    if button is not None:
        lines.append(f"Button: {button} → {OLD_LINK}")
    if note:
        lines.append(f"Note: {note}")
    return "\n".join([*lines, f"File: {name}", f"Ref: {ref_}"])


class NoteUserbot(FakeUserbot):
    """The fake userbot, and what ``DbFlow`` uses to take the note off the file that had it (``Userbot.restore_caption``: see test_userbot)."""

    def __init__(self):
        super().__init__()
        self.names = {}  # message id -> the file name of that message (the default caption it gets back is made from it)
        self.restores = []  # (channel, message id, caption_for, marker), in the order they were asked
        self.restore_errors = {}  # message id -> the error that cleaning this message raises
        self.restore_results = {}  # message id -> (changed, buttons lost) of the cleaning; the others: (True, False)
        self.captions = {}  # message id -> the caption the cleaned message has now
        self.restore_gate = None  # an Event the cleaning waits for

    async def swap(self, channel, message_id, *, name, token, bot, caption):
        lost = await super().swap(channel, message_id, name=name, token=token, bot=bot, caption=caption)
        self.names[message_id] = name
        self.captions[message_id] = caption
        return lost

    async def restore_caption(self, channel, message_id, *, caption_for, marker):
        self.restores.append((channel, message_id, caption_for, marker))
        if self.restore_gate is not None:
            await self.restore_gate.wait()
        if message_id in self.restore_errors:
            raise self.restore_errors[message_id]
        changed, lost = self.restore_results.get(message_id, (True, False))
        if changed:
            self.captions[message_id] = caption_for(self.names[message_id])
        return changed, lost

    @property
    def cleaned(self):
        """The messages whose note was taken off (asked for), in order."""
        return [message for _channel, message, _caption_for, _marker in self.restores]


@pytest.fixture
def ub(chk):
    fake = NoteUserbot()
    chk.flow.userbot = fake
    return fake


async def asked(chk, ub, name=NAME, same=SAME, *, mid=555, files=None, channel=SHOW, reply=None):
    """The owner renames ``name`` (the file is message ``mid`` of their chat); the Database Channel has the file of message ``same`` with that name
    (``files``: or these ones); the channel post bot answers the check (``reply``: a function of the Ref; by default a post of a range has the
    episode).  Returns the message that asks, and its buttons."""
    ub.files[name] = same if files is None else files
    nth = len(notices(chk)) + 1
    await delivered(chk, name=name, mid=mid, channel=channel)
    nid, text, _kw = await the_notice(chk, nth)
    ref_ = ref_of(text)
    await says(chk, nid, f"{ACK}\nRef: {ref_}")
    await says(chk, nid, (reply or (lambda r: range_reply(r, name=name)))(ref_))
    await chk.flow.idle()
    _entity, _text, buttons, message = shown(chk)
    return message, buttons


async def replaced(chk, ub, name=NAME, same=SAME, **kw):
    """Yes to the question of ``name`` (see ``asked``): the file of message ``same`` is swapped.  Returns the callback and the message that asked."""
    message, buttons = await asked(chk, ub, name, same, **kw)
    cb = await click(chk, OWNER, buttons[0][1], msg_id=message)
    await chk.flow.idle()
    return cb, message


async def held(chk, channel=SHOW):
    """Where the note is, read from the database as a restarted bot would."""
    return await Notes(chk.db).get(channel)


def questions(chk):
    """The questions "Notify the channel's subscribers?" that were sent to the owner: ``[(message id, text, kwargs)]``."""
    return [(2000 + n, text, kw) for n, (entity, text, kw) in enumerate(chk.client.sent, 1) if entity == OWNER and text.startswith("🔔")]


async def holds_note(chk, ub, episode, same, *, stale=(), season=1, messages=None):
    """The note is on episode ``episode`` (message ``same`` has it) before the test starts, as an earlier replacement left it."""
    for number in messages or [same]:
        ub.names[number] = piece(episode, season)
    await Notes(chk.db).put(SHOW, Holder(season, episode, sorted(messages or [same], reverse=True), sorted(stale, reverse=True)))


# ---------------------------------------------------------------------------
# reading the answer of the channel post bot
# ---------------------------------------------------------------------------


def answer(*lines, found="yes"):
    return "\n".join(["🔎 Episode check finished", f"Found: {found}", "Channel: X", "Season: 1", "Episode: 05", "Message: 57", "Post: https://t.me/x/57", *lines, "File: a.mkv", "Ref: abc"])


@pytest.mark.parametrize(
    "line, span",
    [
        ("Range: 1 to 20", "1 to 20"),
        ("Range: 361 to 380", "361 to 380"),
        ("Range: 12345 to 12346", "12345 to 12346"),  # (five digits: what the channel post bot can say at most)
        ("range: 01 to 20", "01 to 20"),
        ("RANGE: 5 TO 9", "5 to 9"),
        ("Range: 5   to   9", "5 to 9"),
        ("Range: 1\tto\t20", "1 to 20"),
        ("  Range: 1 to 20  ", "1 to 20"),
    ],
)
def test_the_range_line_of_the_answer_is_read(line, span):
    found, _note = read_check(answer(line, "Button: B → https://t.me/f?start=1"))
    assert found == Found(57, "https://t.me/x/57", "", "B", span)


@pytest.mark.parametrize(
    "lines",
    [
        [],  # (no range: a post of one episode)
        ["Range:"],
        ["Range: soon"],
        ["Range: 1 to"],
        ["Range: to 20"],
        ["Range: 1 - 20"],
        ["Range: 1-20"],
        ["Range: 100000 to 200000"],  # (six digits)
        ["Range: 1 to 20 to 30"],
        ["Range: 1 to 20, 30 to 40"],
        ["Range 1 to 20"],  # (no colon)
        ["Range: -1 to 20"],
    ],
)
def test_a_range_line_that_makes_no_sense_is_no_range(lines):
    found, _note = read_check(answer(*lines))
    assert found is not None and found.span == "" and found.post == 57


def test_the_range_is_only_read_for_a_post_that_has_the_episode():
    assert read_check(answer("Range: 1 to 20", found="no")) == (None, "")
    assert read_check(answer("Range: 1 to 20").replace("Message: 57\n", ""))[0] is None
    assert read_check(answer("Range: 1 to 20").replace("Message: 57", "Message: 0"))[0] is None


def test_the_note_and_the_range_of_an_answer_are_both_read():
    found, note = read_check(answer("Range: 1 to 20", "Note: Episode 05 is in 2 ranged posts of that season; the newest one (message 57) is used."))
    assert found.span == "1 to 20" and note == "Episode 05 is in 2 ranged posts of that season; the newest one (message 57) is used."


# ---------------------------------------------------------------------------
# the texts
# ---------------------------------------------------------------------------


def test_the_yes_button_of_a_range_names_the_channel_and_no_post():
    assert swap_data(OWNER, 555, SAME, SHOW, 57, True) == W
    assert swap_data(OWNER, 555, SAME, SHOW, 0, True) == W  # (whether a post is known makes no difference: the link of a range is never replaced)
    assert swap_data(OWNER, 555, SAME, SHOW, 57) == f"dbu:m:{OWNER}:555:{SAME}:{SHOW}:57"  # (the other form is as it was)
    biggest = swap_data(-1009999999999, 2147483647, 2147483647, -1009999999999, 0, True)
    assert biggest == "dbu:w:-1009999999999:2147483647:2147483647:-1009999999999" and len(biggest.encode()) == 57 <= dbflow.CALLBACK_MAX


def test_the_question_of_a_range():
    ask, found = dbflow.ask_about(NAME, SHOW), read_check(range_reply("x"))[0]
    assert range_question_text(NAME, ask, found, SAME, "", DB_LINK) == QUESTION
    assert range_question_text(NAME, ask, found, SAME).splitlines()[5] == f"🗂 The same file is in the Database Channel: message {SAME}"  # (no link: none)
    assert range_question_text(NAME, ask, found, SAME, "ℹ️ x", DB_LINK).splitlines()[-2:] == ["ℹ️ x", QUESTION.splitlines()[-1]]


def test_the_question_of_a_range_leaves_out_what_is_not_known():
    found = Found(57, "", "", "", "361 to 380")
    assert range_question_text(NAME, None, found, SAME).splitlines() == [
        "♻️ <b>This episode is in a post of a range of episodes</b>",
        f"<code>{NAME}</code>",
        "🎞 This episode",
        "📎 The post: episodes 361 to 380",  # (no link, no banner, no button)
        f"🗂 The same file is in the Database Channel: message {SAME}",
        QUESTION.splitlines()[-1],
    ]
    assert "<a href=" not in range_question_text(NAME, dbflow.ask_about(NAME, SHOW), Found(57, "javascript:alert(1)", "B", "b", "1 to 2"), SAME)


def test_what_the_question_of_a_range_says_is_escaped():
    found = Found(57, 'https://t.me/x/57"><b>', "<i>Black</i> & Clover", "<u>Download</u>", "1 to 20")
    text = range_question_text("a & <b>.mkv", Ask(SHOW, "t", 1, "<5>"), found, SAME)
    assert "<code>a &amp; &lt;b&gt;.mkv</code>" in text and "episode &lt;5&gt; - in <b>&lt;i&gt;Black&lt;/i&gt; &amp; Clover</b>" in text
    assert "<b>&lt;u&gt;Download&lt;/u&gt;</b>" in text and "<a href=" not in text  # (a link with a quote in it is not one)


def test_the_question_of_a_range_names_every_file_with_that_name():
    ask, found = dbflow.ask_about(NAME, SHOW), read_check(range_reply("x"))[0]
    text = range_question_text(NAME, ask, found, SAME, "", DB_LINK, [(TWIN, TWIN_LINK)])
    lines = text.splitlines()
    assert lines[:5] == QUESTION.splitlines()[:5]
    assert lines[5] == f'🗂 The same file is in the Database Channel 2 times: <a href="{DB_LINK}">message {SAME}</a> and <a href="{TWIN_LINK}">message {TWIN}</a>'
    assert lines[6] == (
        "Do you want to replace all 2 of them with this file? Each one is swapped in place, so the link of the range stays the same and the post is not "
        "touched. The English-dub note is on the newest episode only: it moves to these files unless the file that has it is for a newer episode."
    )
    assert len(lines) == 7


def test_why_the_usual_offer_comes_for_a_range():
    found = Found(57, POST, "B", "b", "361 to 380")
    assert range_alone_text(found) == "ℹ️ This episode is in a post of a range of episodes (361 to 380), whose link is never replaced."
    assert range_alone_text(found, NO_FILE) == f"ℹ️ This episode is in a post of a range of episodes (361 to 380), whose link is never replaced. {NO_FILE}"
    assert "&lt;" in range_alone_text(Found(1, span="<1> to 2"))


def test_what_is_said_when_a_file_is_swapped_and_gets_the_note():
    assert swapped_text(NAME, SAME, DB_LINK, caption=HOW, extra=[FIRST]) == (
        "✅ <b>Replaced in the Database Channel</b>\n"
        f"<code>{NAME}</code>\n"
        f'🗂 The file of <a href="{DB_LINK}">message {SAME}</a> is this episode now ({HOW}).\n'
        "Its link is the same as before, so the post keeps working; the post was not touched.\n"
        f"{FIRST}"
    )
    lines = swapped_text(NAME, SAME, DB_LINK, True, True, HOW, ["a", "b"]).splitlines()
    assert lines[-3].startswith("⚠️ Telegram took the buttons off") and lines[-2:] == ["a", "b"]  # (the lines for the end come after the warning)
    assert swapped_text(NAME, SAME, DB_LINK, extra=[]) == swapped_text(NAME, SAME, DB_LINK)  # (as it was)


def test_what_is_said_when_several_files_are_swapped_and_get_the_note():
    lines = swapped_many_text(NAME, [(SAME, DB_LINK), (TWIN, TWIN_LINK)], [(TWIN, TWIN_LINK)], True, HOW, [FIRST]).splitlines()
    assert lines[2] == f'🗂 All 2 files of this name are this episode now ({HOW}): <a href="{DB_LINK}">message {SAME}</a> and <a href="{TWIN_LINK}">message {TWIN}</a>.'
    assert lines[-2].startswith("⚠️ Telegram took the buttons off") and lines[-1] == FIRST and len(lines) == 6


def test_the_lines_about_the_note_come_before_the_last_line_when_only_some_files_were_swapped():
    lines = swap_some_text(NAME, [(SAME, DB_LINK)], [(TWIN, TWIN_LINK, "no")], extra=[FIRST, "x"]).splitlines()
    assert lines[-3:] == [FIRST, "x", "The post was not touched. Try again goes through all of them once more; the ones that are done stay as they are."]
    assert swap_some_text(NAME, [], [(TWIN, TWIN_LINK, "no")], extra=[]) == swap_some_text(NAME, [], [(TWIN, TWIN_LINK, "no")])


def test_where_the_note_is_said_in_a_line():
    here = dbflow.Ask(SHOW, "One Piece", 1, "1156")
    assert _holder_text(Holder(1, 1155, [300]), here, DB) == f"episode 1155 ({ref(300)})"
    assert _holder_text(Holder(2, 3, [310, 300]), here, DB) == f"season 2, episode 3 ({ref(310)} and {ref(300)})"  # (the season is named when it is another one)
    assert _holder_text(Holder(1, 7, []), here, DB) == "episode 7"
    assert _holder_text(Holder(1, 7, [300]), here, 0) == "episode 7 (message 300)"  # (a chat that is not a channel has no links)


# ---------------------------------------------------------------------------
# the question
# ---------------------------------------------------------------------------


async def test_a_post_of_a_range_and_the_same_file_ask_the_question_of_the_range(chk, ub):
    message, buttons = await asked(chk, ub)
    entity, text, shown_buttons, edited = shown(chk)
    assert (entity, edited, message) == (OWNER, 2001, 2001)
    assert text == QUESTION and buttons == BUTTONS_RANGE == shown_buttons
    assert chk.client.edited[-1][2]["parse_mode"] == "html" and chk.client.edited[-1][2]["link_preview"] is False
    assert ub.searches == [(DB, NAME)]  # (the second check was made as always)
    assert not chk.client.files and not chk.client.forwarded and chk.client.deleted == [] and ub.swaps == [] and ub.restores == []  # nothing happens before Yes
    assert chk.flow._busy == set() and chk.flow.flows == {} and len(notices(chk)) == 1
    assert await held(chk) is None


async def test_the_link_of_a_range_is_never_offered_to_be_replaced(chk, ub):
    _message, buttons = await asked(chk, ub)
    assert all(not data.startswith("dbu:r:") and not data.startswith("dbu:rr:") for _label, data in buttons)  # (Yes swaps; there is no other button)
    assert [label for label, _data in buttons] == ["✅ Yes, replace it", "❌ No"]


async def test_no_asks_about_the_share_url_as_it_always_did(chk, ub):
    message, _buttons = await asked(chk, ub)
    cb = await click(chk, OWNER, NO, msg_id=message)
    assert cb.edits[0][0] == dbflow.link_question_text() and ub.swaps == [] and not chk.client.files and await held(chk) is None


async def test_a_post_of_one_episode_asks_the_question_it_always_did(chk, ub):
    ub.files[NAME] = SAME
    nth = len(notices(chk)) + 1
    await delivered(chk)
    nid, text, _kw = await the_notice(chk, nth)
    await says(chk, nid, f"{ACK}\nRef: {ref_of(text)}")
    await says(chk, nid, found_reply(ref_of(text)))  # (no Range: line)
    await chk.flow.idle()
    assert shown(chk)[1].startswith("♻️ <b>This episode is already uploaded in the channel</b>") and shown(chk)[2][0][1].startswith("dbu:m:")


async def test_several_files_with_the_name_are_all_named_and_the_button_names_the_newest(chk, ub):
    message, buttons = await asked(chk, ub, files=[TWIN, SAME])
    assert shown(chk)[1] == range_question_text(
        NAME, dbflow.ask_about(NAME, SHOW), read_check(range_reply("x"))[0], SAME, "", DB_LINK, [(TWIN, TWIN_LINK)]
    )
    assert buttons == BUTTONS_RANGE and ub.swaps == []


async def test_what_the_channel_post_bot_noted_is_shown_in_the_question(chk, ub):
    note = "Episode 05 is in 2 ranged posts of that season; the newest one (message 57) is used."
    await asked(chk, ub, reply=lambda r: range_reply(r, note=note))
    lines = shown(chk)[1].splitlines()
    assert lines[-3:] == [f'🗂 The same file is in the Database Channel: <a href="{DB_LINK}">message {SAME}</a>', f"ℹ️ {note}", QUESTION.splitlines()[-1]]


async def test_a_range_post_without_a_link_or_a_button_is_still_asked_about(chk, ub):
    await asked(chk, ub, reply=lambda r: range_reply(r, link_=None, button=None, banner=None))
    lines = shown(chk)[1].splitlines()
    assert lines[2] == "🎞 Season 1, episode 05" and lines[3] == f"📎 The post: episodes {SPAN}" and lines[4].startswith("🗂 The same file")
    assert shown(chk)[2] == BUTTONS_RANGE


async def test_the_data_of_a_button_that_does_not_fit_leaves_the_usual_offer(chk, ub):
    channel = -(10 ** 60)  # (the data of the Yes button is too long for Telegram)
    await asked(chk, ub, channel=channel)
    assert shown(chk)[1] == usual("ℹ️ It is posted already, but its data does not fit a button, so it cannot be replaced from here.", channel=channel)
    assert shown(chk)[2][0][1].startswith("dbu:y:")


# ---------------------------------------------------------------------------
# a range, but no file to swap
# ---------------------------------------------------------------------------


async def test_without_a_file_of_that_name_the_usual_offer_comes_with_the_reason(chk, ub):
    ub.files.clear()
    await asked(chk, ub, files=[])
    assert ub.searches == [(DB, NAME)]  # (it was looked for)
    assert shown(chk)[1] == usual(range_alone_text(Found(57, span=SPAN), NO_FILE)) and shown(chk)[2] == USUAL_BUTTONS
    assert shown(chk)[1].endswith(f"whose link is never replaced. {NO_FILE}")  # (the offer to upload it as a new file, as for any episode)
    assert not chk.client.files and ub.swaps == []


@pytest.mark.parametrize("none", [True, False])
async def test_without_a_userbot_the_usual_offer_says_that_no_file_can_be_swapped(chk, none):
    chk.flow.userbot = None if none else SimpleNamespace(enabled=False, find_same_name=lambda *a: pytest.fail("looked"))
    nth = len(notices(chk)) + 1
    await delivered(chk)
    nid, text, _kw = await the_notice(chk, nth)
    await says(chk, nid, f"{ACK}\nRef: {ref_of(text)}")
    await says(chk, nid, range_reply(ref_of(text)))
    await chk.flow.idle()
    assert shown(chk)[1] == usual(range_alone_text(Found(57, span=SPAN), NO_USERBOT)) and shown(chk)[2] == USUAL_BUTTONS


@pytest.mark.parametrize(
    "error, said",
    [
        (UserbotError("The userbot account is not in the Database Channel."), "The userbot account is not in the Database Channel."),
        (RuntimeError("boom"), "RuntimeError: boom"),
    ],
)
async def test_a_userbot_that_cannot_look_is_said_and_the_link_is_not_replaced_instead(chk, ub, error, said):
    ub.search_error = error
    await asked(chk, ub)
    text = shown(chk)[1]
    assert text == usual(f"{range_alone_text(Found(57, span=SPAN))}\n{LOOK_FAILED}{said}") and shown(chk)[2] == USUAL_BUTTONS
    assert "the link is replaced instead" not in text  # (for a post of one episode it would be; the link of a range never is)


async def test_a_userbot_that_takes_too_long_is_given_up_for_a_range_too(chk, ub):
    chk.flow.userbot_wait = 0.1

    async def never(channel, name):
        await asyncio.sleep(30)

    ub.find_same_name = never
    await asked(chk, ub)
    assert shown(chk)[1] == usual(f"{range_alone_text(Found(57, span=SPAN))}\n{LOOK_FAILED}it did not answer within 0 seconds")


async def test_the_note_of_the_channel_post_bot_comes_first_in_the_usual_offer(chk, ub):
    note = "Episode 05 is in 2 ranged posts of that season; the newest one (message 57) is used."
    await asked(chk, ub, files=[], reply=lambda r: range_reply(r, note=note))
    assert shown(chk)[1] == usual(f"ℹ️ {note}\n{range_alone_text(Found(57, span=SPAN), NO_FILE)}")


# ---------------------------------------------------------------------------
# Yes: the file is swapped and gets the note
# ---------------------------------------------------------------------------

CAPTION = (  # the name in bold, a blank line, and the note in bold
    "<b>[S01E05] Tokyo Revengers [1080p]</b>\n\n"
    "<b>Only 5 episodes are available in English dub as of now. When new English-dubbed episodes come out, they will be uploaded.\n\n"
    "The below 👇 episodes are Japanese with English sub</b>"
)


async def test_yes_swaps_the_file_in_place_with_its_name_and_the_note_in_bold(chk, ub):
    cb, message = await replaced(chk, ub)
    assert cb.answers == [(None, False)] and cb.edits[0][0] == dbflow.processing_text("") and cb.edits[0][1] is None
    (target, episode, kw), = chk.client.files  # the helper: the episode, sent to the chat of the userbot account
    assert target == USERBOT_ID and episode.id == 555 and episode.file.name == NAME
    token = kw["caption"]
    assert token.startswith("dbu-") and len(token) == 12 and kw["parse_mode"] is None and kw["silent"] is True
    assert ub.swaps == [{"channel": DB, "message": SAME, "name": NAME, "token": token, "bot": "RenameBot", "caption": CAPTION}]
    assert CAPTION == note_caption(default_caption(NAME), 5) and ub.restores == []  # (nobody had the note: nothing to take off)
    entity, text, buttons, edited = shown(chk)
    assert (entity, edited, buttons) == (OWNER, message, []) and text == (
        "✅ <b>Replaced in the Database Channel</b>\n"
        f"<code>{NAME}</code>\n"
        f'🗂 The file of <a href="{DB_LINK}">message {SAME}</a> is this episode now (file name and English-dub note).\n'
        "Its link is the same as before, so the post keeps working; the post was not touched.\n"
        "📝 This episode has the English-dub note now."
    )
    assert chk.client.deleted == [(USERBOT_ID, [3001])]  # (the helper message is gone again)
    assert not chk.client.forwarded and len(chk.client.files) == 1  # nothing was uploaded to the Database Channel
    assert len(notices(chk)) == 1  # (the check, and nothing else: the post has no change to make)
    assert chk.flow._busy == set() and chk.flow.flows == {} and not chk.flow._note_lock.locked()


async def test_the_message_shows_how_far_it_is(chk, ub):
    await replaced(chk, ub)
    steps = [text for _entity, text, _kw in chk.client.edited[1:]]
    assert steps == [
        dbflow.processing_text(NAME, "⏳ Sending the file to the userbot's chat…"),
        dbflow.processing_text(NAME, "✅ The file is in the userbot's chat", "⏳ The userbot is replacing the file…"),
        swapped_text(NAME, SAME, DB_LINK, False, True, HOW, [FIRST]),
    ]


@pytest.mark.parametrize(
    "name, number",
    [(piece(1155), "1155"), ("[S01E08] Tokyo Revengers [1080p].mkv", "8"), ("Naruto - 12 [480p].mkv", "12"), ("[S01E100] One Piece [1080p].mkv", "100")],
)
async def test_the_note_names_the_number_of_the_episode_as_a_number(chk, ub, name, number):
    await replaced(chk, ub, name, 300)  # (no zero in front of it: "Only 8 episodes")
    caption = ub.swaps[0]["caption"]
    assert caption == note_caption(default_caption(name), int(number)) and f"<b>Only {number} episodes are available in English dub as of now." in caption


async def test_where_the_note_is_is_kept_in_the_database(chk, ub):
    await replaced(chk, ub)
    assert await held(chk) == Holder(1, 5, [SAME], [])
    assert await chk.db.kv_get(f"{KEY}{SHOW}") == '{"season": 1, "episode": 5, "messages": [%d], "stale": []}' % SAME
    assert await Notes(chk.db).get(OTHER) is None  # (another channel has none)


async def test_the_question_about_the_subscribers_is_asked_as_after_any_swap(chk, ub):
    await replaced(chk, ub)
    (mid, text, kw), = questions(chk)
    assert text == dbflow.notify_question_text(NAME, Ask(SHOW, "Tokyo Revengers", 1, "05")) and mid == 2003
    assert kw["reply_to"] == 2001 and kw["parse_mode"] == "html" and kw["link_preview"] is False
    assert flat_buttons(kw["buttons"]) == [
        ("✅ Yes, notify them", dbflow.notify_data("y", SAME, SHOW, "s")), ("❌ No", dbflow.notify_data("n", SAME, SHOW, "s"))
    ]
    assert len(notices(chk)) == 1  # (nothing for the channel post bot before Yes)


async def test_yes_to_that_question_has_the_channel_post_bot_reply_to_the_post(chk, ub):
    await replaced(chk, ub)
    copy_of(chk, mid=SAME)  # (the file of the message that was swapped: the details are read from it)
    (qid, _text, _kw), = questions(chk)
    _cb, _nid, text, _kw, _ref = await pressed(chk, dbflow.notify_data("y", SAME, SHOW, "s"), qid, ACK_YES, sent_reply)
    assert text.splitlines()[:7] == [
        "Announce the replaced episode", f"Channel: {SHOW}", "Title: Tokyo Revengers", "Season: 1", "Episode: 05", "Notify: yes", f"File: {NAME}"
    ]
    assert shown(chk)[1].startswith("✅ <b>The subscribers are notified</b>") and shown(chk)[3] == qid


async def test_every_file_with_the_name_gets_the_note(chk, ub):
    await replaced(chk, ub, files=[SAME, TWIN])
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN]
    assert {swap["caption"] for swap in ub.swaps} == {CAPTION} and len(chk.client.files) == 1  # (one helper for all of them)
    assert shown(chk)[1] == swapped_many_text(NAME, [(SAME, DB_LINK), (TWIN, TWIN_LINK)], (), True, HOW, [FIRST])
    assert await held(chk) == Holder(1, 5, [SAME, TWIN], [])  # (the note is on both of them)
    assert chk.client.deleted == [(USERBOT_ID, [3001])] and len(questions(chk)) == 1  # (and the subscribers are asked about once)


async def test_the_files_of_the_episode_that_had_the_note_are_all_cleaned(chk, ub):
    await replaced(chk, ub, piece(1155), 300, files=[300, 290])
    await replaced(chk, ub, piece(1156), 310, mid=556)
    assert ub.cleaned == [300, 290] and ub.captions[290] == default_caption(piece(1155))
    assert shown(chk)[1].splitlines()[-1] == moved_from(1155, 300, 290)
    assert await held(chk) == Holder(1, 1156, [310], [])


async def test_telegram_taking_the_buttons_off_is_said_before_the_lines_about_the_note(chk, ub):
    ub.buttons_lost = True
    await replaced(chk, ub)
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK, True, True, HOW, [FIRST])
    lines = shown(chk)[1].splitlines()
    assert lines[-2].startswith("⚠️ Telegram took the buttons off") and lines[-1] == FIRST


async def test_a_file_that_is_swapped_for_a_post_of_one_episode_has_no_note(chk, ub):
    await holds_note(chk, ub, 1160, 330)
    await replaced(chk, ub, reply=found_reply)  # (no Range: line)
    assert ub.swaps[0]["caption"] == default_caption(NAME) and ub.swaps[0]["message"] == SAME
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK)  # (as it always was: the default caption, and no word about a note)
    assert ub.restores == [] and await held(chk) == Holder(1, 1160, [330], [])  # (and the note stays where it was)


async def test_a_file_that_is_swapped_when_no_post_has_the_episode_has_no_note(chk, ub):
    await holds_note(chk, ub, 1160, 330)
    await replaced(chk, ub, reply=lambda r: "\n".join(["🔎 Episode check finished", "Found: no", "Channel: X", "Season: 1", "Episode: 05", f"File: {NAME}", f"Ref: {r}"]))
    assert ub.swaps[0]["caption"] == default_caption(NAME) and shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK, post=False)
    assert ub.restores == [] and await held(chk) == Holder(1, 1160, [330], [])


# ---------------------------------------------------------------------------
# the note moves to the newest replaced episode
# ---------------------------------------------------------------------------


async def test_the_note_moves_from_one_replaced_episode_to_the_next(chk, ub):
    """The owner replaces 1155, then 1156, then 1160: each time the note is on the file just replaced, and the one that had it is its name again."""
    await replaced(chk, ub, piece(1155), 300)
    assert ub.swaps[-1]["caption"] == note_caption("<b>[S01E1155] One Piece [1080p]</b>", 1155) and ub.restores == []
    assert shown(chk)[1] == swapped_text(piece(1155), 300, link(300), False, True, HOW, [FIRST])
    assert await held(chk) == Holder(1, 1155, [300], [])

    await replaced(chk, ub, piece(1156), 310, mid=556)
    assert ub.swaps[-1]["caption"] == note_caption("<b>[S01E1156] One Piece [1080p]</b>", 1156)
    assert ub.restores == [(DB, 300, default_caption, NOTE_MARKER)]  # (the file that had the note: its caption is its name in bold again)
    assert ub.captions[300] == "<b>[S01E1155] One Piece [1080p]</b>" and ub.captions[310].endswith("Japanese with English sub</b>")
    assert shown(chk)[1] == swapped_text(piece(1156), 310, link(310), False, True, HOW, [moved_from(1155, 300)])
    assert await held(chk) == Holder(1, 1156, [310], [])

    await replaced(chk, ub, piece(1160), 330, mid=557)
    assert ub.swaps[-1]["caption"] == note_caption("<b>[S01E1160] One Piece [1080p]</b>", 1160)
    assert ub.cleaned == [300, 310]  # (1155 was not touched again)
    assert ub.captions[310] == "<b>[S01E1156] One Piece [1080p]</b>" and ub.captions[330].startswith("<b>[S01E1160] One Piece [1080p]</b>\n\n<b>Only 1160 episodes")
    assert shown(chk)[1] == swapped_text(piece(1160), 330, link(330), False, True, HOW, [moved_from(1156, 310)])
    assert await held(chk) == Holder(1, 1160, [330], [])
    assert len(questions(chk)) == 3 and chk.flow._busy == set() and not chk.flow._note_lock.locked()


async def test_the_note_is_taken_off_with_the_default_caption_and_the_marker_of_the_note(chk, ub):
    await holds_note(chk, ub, 1155, 300)
    await replaced(chk, ub, piece(1156), 310)
    (channel, message, caption_for, marker), = ub.restores
    assert (channel, message) == (DB, 300) and caption_for is default_caption and marker == NOTE_MARKER
    assert marker == "episodes are available in English dub as of now" and marker in DUB_NOTE.format(episode=1155)  # (what the cleaned caption has to say)


async def test_an_older_episode_gets_the_default_caption_and_the_note_stays_where_it_is(chk, ub):
    await holds_note(chk, ub, 1160, 330)
    await replaced(chk, ub, piece(1155), 300)
    assert ub.swaps[-1]["caption"] == default_caption(piece(1155)) and ub.restores == []
    assert shown(chk)[1] == swapped_text(piece(1155), 300, link(300), False, True, "default caption", [stays_on(1160, 330)])
    assert await held(chk) == Holder(1, 1160, [330], [])
    assert len(questions(chk)) == 1  # (the subscribers are asked about it all the same)


async def test_the_same_episode_again_keeps_the_note(chk, ub):
    await replaced(chk, ub, piece(1155), 300)
    await replaced(chk, ub, piece(1155), 300, mid=556)  # (a better release of the same episode)
    assert ub.swaps[-1]["caption"] == note_caption(default_caption(piece(1155)), 1155) and ub.restores == []
    assert shown(chk)[1] == swapped_text(piece(1155), 300, link(300), False, True, HOW, [STAYS])
    assert await held(chk) == Holder(1, 1155, [300], [])


async def test_a_file_of_the_same_episode_that_is_not_swapped_keeps_the_note_too(chk, ub):
    await holds_note(chk, ub, 1155, 300, messages=[300, 250])  # (two messages have this episode with the note)
    await replaced(chk, ub, piece(1155), 300)  # (only message 300 has a file of this name now)
    assert ub.restores == [] and shown(chk)[1].splitlines()[-1] == STAYS
    assert await held(chk) == Holder(1, 1155, [300, 250], [])  # (message 250 still has the note, and is remembered)


@pytest.mark.parametrize(
    "held_at, now, gets",
    [
        ((1, 50), (2, 3), True),  # season 2 is newer than season 1, whatever the numbers of the episodes
        ((2, 3), (1, 50), False),
        ((1, 50), (1, 51), True),
        ((1, 50), (1, 49), False),
        ((1, 50), (1, 50), True),
        ((3, 1), (3, 2), True),
        ((3, 2), (2, 99), False),
    ],
)
async def test_the_seasons_are_compared_before_the_episodes(chk, ub, held_at, now, gets):
    await holds_note(chk, ub, held_at[1], 330, season=held_at[0])
    await replaced(chk, ub, piece(now[1], now[0]), 300)
    other = {"season": held_at[0]} if held_at[0] != now[0] else {}
    if not gets:
        line = stays_on(held_at[1], 330, **other)
    elif held_at == now:
        line = STAYS
    else:
        line = moved_from(held_at[1], 330, **other)
    assert shown(chk)[1].splitlines()[-1] == line
    caption = ub.swaps[-1]["caption"]
    assert (caption == note_caption(default_caption(piece(now[1], now[0])), now[1])) is gets and (caption == default_caption(piece(now[1], now[0]))) is not gets
    assert ub.cleaned == ([330] if gets and held_at != now else [])
    if not gets:
        assert await held(chk) == Holder(held_at[0], held_at[1], [330], [])  # (the note stays where it was)
    elif held_at == now:
        assert await held(chk) == Holder(now[0], now[1], [330, 300], [])  # (another file of the same episode: both have the note)
    else:
        assert await held(chk) == Holder(now[0], now[1], [300], [])


async def test_each_channel_has_its_own_note(chk, ub):
    await Notes(chk.db).put(OTHER, Holder(1, 1155, [400], []))  # (the note of another channel is on message 400)
    ub.names[400] = piece(1155)
    await replaced(chk, ub, piece(1156), 310)
    assert shown(chk)[1].splitlines()[-1] == FIRST and ub.restores == []  # (this channel had no note: the other one is not touched)
    assert await held(chk, OTHER) == Holder(1, 1155, [400], []) and await held(chk) == Holder(1, 1156, [310], [])
    await replaced(chk, ub, piece(1157), 410, mid=556, channel=OTHER)  # (and the other channel moves its own)
    assert ub.cleaned == [400] and shown(chk)[1].splitlines()[-1] == moved_from(1155, 400)
    assert await held(chk, OTHER) == Holder(1, 1157, [410], []) and await held(chk) == Holder(1, 1156, [310], [])


async def test_the_data_of_the_button_tells_the_channel_of_the_note(chk, ub):
    message, buttons = await asked(chk, ub, channel=OTHER)
    assert buttons[0] == ("✅ Yes, replace it", f"dbu:w:{OWNER}:555:{SAME}:{OTHER}")
    await click(chk, OWNER, buttons[0][1], msg_id=message)
    await chk.flow.idle()
    assert await held(chk, OTHER) == Holder(1, 5, [SAME], []) and await held(chk) is None


async def test_a_note_that_somebody_wrote_by_hand_in_the_database_is_ignored(chk, ub):
    await chk.db.kv_set(f"{KEY}{SHOW}", "not json")
    await replaced(chk, ub)
    assert shown(chk)[1].splitlines()[-1] == FIRST and ub.restores == [] and await held(chk) == Holder(1, 5, [SAME], [])


# ---------------------------------------------------------------------------
# when the note cannot be taken off the file that had it
# ---------------------------------------------------------------------------


def problem(number, why):
    return f"⚠️ The English-dub note could not be taken off {ref(number)}: {why}"


async def test_a_note_that_cannot_be_taken_off_is_said_and_tried_again_the_next_time(chk, ub):
    ub.restore_errors[300] = UserbotError("Telegram refused the userbot (MessageIdInvalidError).")
    await holds_note(chk, ub, 1155, 300)
    await replaced(chk, ub, piece(1156), 310)
    text = shown(chk)[1]
    assert text == swapped_text(
        piece(1156), 310, link(310), False, True, HOW, [moved_from(1155, 300), problem(300, "Telegram refused the userbot (MessageIdInvalidError).")]
    )
    assert text.startswith("✅ <b>Replaced in the Database Channel</b>") and shown(chk)[2] == []  # (the file is replaced all the same)
    assert await held(chk) == Holder(1, 1156, [310], [300]) and len(questions(chk)) == 1  # (message 300 is remembered)
    del ub.restore_errors[300]
    await replaced(chk, ub, piece(1157), 320, mid=556)  # (the next one: message 300 is cleaned this time, and so is the one that has the note)
    assert ub.cleaned == [300, 310, 300] and ub.captions[300] == default_caption(piece(1155))
    assert shown(chk)[1] == swapped_text(piece(1157), 320, link(320), False, True, HOW, [moved_from(1156, 310)])  # (no word of the problem any more)
    assert await held(chk) == Holder(1, 1157, [320], [])


async def test_a_message_that_is_gone_needs_no_cleaning(chk, ub):
    ub.restore_errors[300] = MessageGone("That message is not in the Database Channel any more.")
    await holds_note(chk, ub, 1155, 300)
    await replaced(chk, ub, piece(1156), 310)
    assert shown(chk)[1] == swapped_text(piece(1156), 310, link(310), False, True, HOW, [moved_from(1155, 300)])  # (nothing to say about it)
    assert await held(chk) == Holder(1, 1156, [310], [])  # (and nothing to try again)


async def test_a_stale_message_that_is_gone_is_forgotten(chk, ub):
    ub.restore_errors[290] = MessageGone("gone")
    await holds_note(chk, ub, 1155, 300, stale=[290])
    await replaced(chk, ub, piece(1156), 310)
    assert ub.cleaned == [300, 290] and await held(chk) == Holder(1, 1156, [310], [])


async def test_a_message_that_has_no_note_any_more_is_left_as_it_is(chk, ub):
    ub.restore_results[300] = (False, False)  # (somebody changed its caption: the userbot leaves it alone)
    await holds_note(chk, ub, 1155, 300)
    await replaced(chk, ub, piece(1156), 310)
    assert shown(chk)[1] == swapped_text(
        piece(1156), 310, link(310), False, True, HOW, [moved_from(1155, 300), f"ℹ️ {ref(300)} had no English-dub note any more, so the caption was left as it is."]
    )
    assert await held(chk) == Holder(1, 1156, [310], []) and 300 not in ub.captions


async def test_telegram_taking_the_buttons_off_the_cleaned_message_is_said(chk, ub):
    ub.restore_results[300] = (True, True)
    await holds_note(chk, ub, 1155, 300)
    await replaced(chk, ub, piece(1156), 310)
    assert shown(chk)[1].splitlines()[-2:] == [
        moved_from(1155, 300),
        f"⚠️ Telegram took the buttons off {ref(300)} with the edit (a user account cannot set buttons). The links still work.",
    ]


async def test_what_is_said_about_the_cleaned_messages_is_about_each_of_them(chk, ub):
    ub.restore_results.update({300: (False, False), 290: (True, True), 280: (True, False)})
    await holds_note(chk, ub, 1155, 300, messages=[300, 290, 280])
    await replaced(chk, ub, piece(1156), 310)
    assert shown(chk)[1] == swapped_text(
        piece(1156), 310, link(310), False, True, HOW,
        [
            moved_from(1155, 300, 290, 280),
            f"ℹ️ {ref(300)} had no English-dub note any more, so the caption was left as it is.",
            f"⚠️ Telegram took the buttons off {ref(290)} with the edit (a user account cannot set buttons). The links still work.",
        ],
    )
    assert await held(chk) == Holder(1, 1156, [310], [])


async def test_an_error_nobody_expected_is_said_with_its_name(chk, ub):
    ub.restore_errors[300] = RuntimeError("boom")
    await holds_note(chk, ub, 1155, 300)
    await replaced(chk, ub, piece(1156), 310)
    assert shown(chk)[1].splitlines()[-1] == problem(300, "RuntimeError: boom") and await held(chk) == Holder(1, 1156, [310], [300])


async def test_what_is_said_about_a_note_that_cannot_be_taken_off_is_escaped_and_clipped(chk, ub):
    ub.restore_errors[300] = UserbotError("<b>& " + "x" * 400)
    await holds_note(chk, ub, 1155, 300)
    await replaced(chk, ub, piece(1156), 310)
    why = shown(chk)[1].splitlines()[-1].split(": ", 1)[1]
    assert why.startswith("&lt;b&gt;&amp; xxx") and len(why) <= 250 + len("&lt;b&gt;&amp; ") and "<b>&" not in why


async def test_a_userbot_that_takes_too_long_to_clean_is_given_up(chk, ub):
    chk.flow.swap_wait = 0.1
    ub.restore_gate = asyncio.Event()  # (never opened)
    await holds_note(chk, ub, 1155, 300)
    await replaced(chk, ub, piece(1156), 310)
    assert shown(chk)[1].splitlines()[-1] == problem(300, "the userbot did not finish within 0 seconds")
    assert await held(chk) == Holder(1, 1156, [310], [300]) and not chk.flow._note_lock.locked() and chk.flow._busy == set()


@pytest.mark.parametrize("count, more", [(1, ""), (3, ""), (4, "⚠️ … and 1 more message could not be cleaned up."), (5, "⚠️ … and 2 more messages could not be cleaned up.")])
async def test_only_the_first_three_messages_that_could_not_be_cleaned_are_said(chk, ub, count, more):
    messages = [300, 290, 280, 270, 260]
    failing = messages[:count]  # (the others are cleaned)
    ub.restore_errors.update({number: UserbotError(f"no {number}") for number in failing})
    await holds_note(chk, ub, 1155, 300, messages=messages)
    await replaced(chk, ub, piece(1156), 310)
    expected = [moved_from(1155, *messages), *[problem(number, f"no {number}") for number in failing[:3]], *([more] if more else [])]
    lines = shown(chk)[1].splitlines()
    assert lines[4:] == expected and ub.cleaned == messages  # (all of them were tried)
    assert await held(chk) == Holder(1, 1156, [310], sorted(failing, reverse=True))


async def test_a_message_that_could_not_be_cleaned_before_is_cleaned_with_the_same_episode_too(chk, ub):
    await holds_note(chk, ub, 1155, 300, stale=[290])
    ub.names[290] = piece(1150)
    await replaced(chk, ub, piece(1155), 300)
    assert ub.cleaned == [290] and ub.captions[290] == default_caption(piece(1150))
    assert shown(chk)[1].splitlines()[-1] == STAYS and await held(chk) == Holder(1, 1155, [300], [])


async def test_a_message_that_is_swapped_now_is_not_cleaned_even_when_it_is_remembered_as_one_to_clean(chk, ub):
    """Message 300 had episode 1150's file, and the note could not be taken off it.  Now episode 1155 is swapped into message 300: it gets the note."""
    await holds_note(chk, ub, 1150, 290, stale=[300])
    ub.names[300] = piece(1155)
    await replaced(chk, ub, piece(1155), 300)
    assert [message for message in ub.cleaned] == [290]  # (300 is the new file: taking the note off it would undo the swap)
    assert ub.captions[300] == note_caption(default_caption(piece(1155)), 1155) and ub.captions[290] == default_caption(piece(1150))
    assert await held(chk) == Holder(1, 1155, [300], [])


async def test_a_note_that_cannot_be_saved_is_said_last(chk, ub, monkeypatch):
    async def broken(channel, holder):
        raise RuntimeError("db down")

    monkeypatch.setattr(chk.flow.notes, "put", broken)
    ub.restore_errors[300] = UserbotError("no")
    await holds_note(chk, ub, 1155, 300)  # (written by another Notes: the broken one is the flow's)
    await replaced(chk, ub, piece(1156), 310)
    lines = shown(chk)[1].splitlines()
    assert lines[-2:] == [
        problem(300, "no"),
        f"⚠️ I could not save where the English-dub note is ({dbflow._why(RuntimeError('db down'))}): the next replacement may not find the file that has it.",
    ]
    assert lines[0] == "✅ <b>Replaced in the Database Channel</b>" and len(questions(chk)) == 1  # (the replacement is done, and shown as that)
    assert await held(chk) == Holder(1, 1155, [300], [])  # (what was saved before is still there)


async def test_a_note_that_cannot_be_read_stops_the_swap_before_anything_is_sent(chk, ub, monkeypatch):
    async def broken(channel):
        raise RuntimeError("db down")

    monkeypatch.setattr(chk.flow.notes, "get", broken)
    message, buttons = await asked(chk, ub)
    await click(chk, OWNER, buttons[0][1], msg_id=message)
    await chk.flow.idle()
    assert shown(chk)[1] == f"❌ <b>Something went wrong</b>\n<code>{NAME}</code>\n{dbflow._why(RuntimeError('db down'))}" and shown(chk)[2] == TRY_AGAIN
    assert not chk.client.files and ub.swaps == [] and not chk.flow._note_lock.locked() and chk.flow._busy == set()  # (nothing was sent: it can be tried again)
    monkeypatch.undo()
    await click(chk, OWNER, TRY_AGAIN[0][1], msg_id=message)
    await chk.flow.idle()
    assert shown(chk)[1].splitlines()[-1] == FIRST and await held(chk) == Holder(1, 5, [SAME], [])


# ---------------------------------------------------------------------------
# when the swap does not work
# ---------------------------------------------------------------------------


async def test_a_swap_that_fails_says_why_and_leaves_the_note_where_it_is(chk, ub):
    ub.swap_error = UserbotError("Telegram refused the userbot (ChatAdminRequiredError). The userbot needs the “Edit messages of others” admin right.")
    await holds_note(chk, ub, 1150, 290)
    await replaced(chk, ub)
    entity, text, buttons, message = shown(chk)
    assert text == swap_failed_text(NAME, str(ub.swap_error)) and message == 2001
    assert buttons == TRY_AGAIN  # (the link of a range is never replaced: there is no other way)
    assert ub.restores == [] and await held(chk) == Holder(1, 1150, [290], []) and len(questions(chk)) == 0  # (and nobody is asked about the subscribers)
    assert chk.client.deleted == [(USERBOT_ID, [3001])] and chk.flow._busy == set() and not chk.flow._note_lock.locked()


async def test_try_again_swaps_once_more_and_moves_the_note(chk, ub):
    ub.swap_error = UserbotError("no")
    await holds_note(chk, ub, 1150, 290)
    await replaced(chk, ub, piece(1155), 300)
    assert shown(chk)[2][0][0] == "🔁 Try again" and ub.restores == [] and await held(chk) == Holder(1, 1150, [290], [])
    ub.swap_error = None
    await click(chk, OWNER, shown(chk)[2][0][1], msg_id=2001)
    await chk.flow.idle()
    assert shown(chk)[1] == swapped_text(piece(1155), 300, link(300), False, True, HOW, [moved_from(1150, 290)])
    assert len(ub.swaps) == 2 and ub.swaps[0]["token"] != ub.swaps[1]["token"] and ub.cleaned == [290]
    assert chk.client.deleted == [(USERBOT_ID, [3001]), (USERBOT_ID, [3002])] and await held(chk) == Holder(1, 1155, [300], [])


async def test_try_again_after_a_failure_gives_the_note_to_the_episode(chk, ub):
    ub.swap_error = UserbotError("no")
    await replaced(chk, ub)
    ub.swap_error = None
    await click(chk, OWNER, TRY_AGAIN[0][1], msg_id=2001)
    await chk.flow.idle()
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK, False, True, HOW, [FIRST]) and ub.swaps[-1]["caption"] == CAPTION
    assert await held(chk) == Holder(1, 5, [SAME], []) and len(questions(chk)) == 1


async def test_a_file_that_cannot_be_swapped_does_not_stop_the_others_and_has_no_note(chk, ub):
    ub.swap_errors[TWIN] = UserbotError("Telegram refused the userbot (MessageIdInvalidError).")
    await replaced(chk, ub, files=[SAME, TWIN])
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN]  # (both were tried)
    entity, text, buttons, message = shown(chk)
    assert text == swap_some_text(NAME, [(SAME, DB_LINK)], [(TWIN, TWIN_LINK, str(ub.swap_errors[TWIN]))], (), [FIRST])
    assert buttons == TRY_AGAIN and message == 2001 and "Replaced (1 of 2)" in text
    assert await held(chk) == Holder(1, 5, [SAME], []) and not questions(chk)  # (the note is on the file that was swapped; the failed one is not one of them)
    ub.swap_errors.clear()
    await click(chk, OWNER, TRY_AGAIN[0][1], msg_id=2001)
    await chk.flow.idle()
    assert shown(chk)[1] == swapped_many_text(NAME, [(SAME, DB_LINK), (TWIN, TWIN_LINK)], (), True, HOW, [STAYS])
    assert await held(chk) == Holder(1, 5, [SAME, TWIN], []) and len(questions(chk)) == 1 and ub.restores == []


async def test_the_note_stays_when_all_the_swaps_fail(chk, ub):
    ub.swap_errors.update({300: UserbotError("no"), 250: UserbotError("no")})
    await holds_note(chk, ub, 1150, 290)
    await replaced(chk, ub, piece(1155), 300, files=[300, 250])
    assert shown(chk)[1] == swap_some_text(piece(1155), [], [(300, link(300), "no"), (250, link(250), "no")])
    assert shown(chk)[1].startswith("❌ <b>The files were not replaced</b>") and "📝" not in shown(chk)[1]
    assert ub.restores == [] and await held(chk) == Holder(1, 1150, [290], []) and not questions(chk)


async def test_a_file_without_an_episode_number_gets_its_default_caption_and_a_warning(chk, ub):
    name = "Movie.mkv"
    ub.files[name] = SAME
    chk.client.messages[555] = document_message(name, 10 * 1024 * 1024, mid=555)
    await holds_note(chk, ub, 1150, 290)
    await chk.flow._run_swap((OWNER, 2001), OWNER, 555, SAME, SHOW, 0, True)
    assert ub.swaps[0]["caption"] == default_caption(name) and ub.restores == []
    assert shown(chk)[1] == swapped_text(
        name, SAME, DB_LINK, False, True, "default caption",
        ["⚠️ I could not read the episode number from the file name, so the file has its default caption and no English-dub note."],
    )
    assert await held(chk) == Holder(1, 1150, [290], []) and not questions(chk)  # (nothing to say to the subscribers about it either)


async def test_an_episode_that_is_gone_is_said_and_the_note_is_not_waited_for(chk, ub):
    message, buttons = await asked(chk, ub)
    del chk.client.messages[555]
    await chk.flow._note_lock.acquire()  # (somebody else is moving the note: this one does not even ask)
    try:
        await click(chk, OWNER, buttons[0][1], msg_id=message)
        await chk.flow.idle()
    finally:
        chk.flow._note_lock.release()
    assert shown(chk)[1] == "❌ <b>That episode is not there anymore</b>\nIt was deleted from the chat, so there is nothing to swap in."
    assert not chk.client.files and ub.swaps == [] and chk.flow._busy == set() and not chk.flow._note_lock.locked()


async def test_a_userbot_that_is_not_set_up_any_more_is_said(chk, ub):
    message, buttons = await asked(chk, ub)
    chk.flow.userbot = None
    await click(chk, OWNER, buttons[0][1], msg_id=message)
    await chk.flow.idle()
    assert shown(chk)[1] == swap_failed_text(NAME, "The userbot is not set up (USERBOT_SESSION is empty).") and shown(chk)[2] == TRY_AGAIN
    assert not chk.client.files and ub.swaps == [] and not chk.flow._note_lock.locked()


async def test_a_swap_that_takes_too_long_is_given_up_and_the_note_does_not_move(chk, ub):
    chk.flow.swap_wait = 0.1
    ub.gate = asyncio.Event()  # (never opened)
    await holds_note(chk, ub, 1150, 290)
    await replaced(chk, ub)
    assert shown(chk)[1] == swap_failed_text(NAME, "The userbot did not finish within 0 seconds.") and shown(chk)[2] == TRY_AGAIN
    assert ub.restores == [] and await held(chk) == Holder(1, 1150, [290], []) and chk.client.deleted == [(USERBOT_ID, [3001])]
    assert not chk.flow._note_lock.locked() and chk.flow._busy == set()


async def test_an_error_nobody_expected_is_said_with_the_way_on(chk, ub):
    ub.swap_error = RuntimeError("boom")
    await replaced(chk, ub)
    assert shown(chk)[1] == f"❌ <b>Something went wrong</b>\n<code>{NAME}</code>\n{dbflow._why(RuntimeError('boom'))}" and shown(chk)[2] == TRY_AGAIN
    assert not chk.flow._note_lock.locked() and await held(chk) is None


async def test_a_search_that_fails_when_yes_is_pressed_is_said_and_nothing_is_sent(chk, ub):
    message, buttons = await asked(chk, ub)
    ub.search_error = UserbotError("Telegram asks the userbot to wait 30 seconds.")
    await click(chk, OWNER, buttons[0][1], msg_id=message)
    await chk.flow.idle()
    assert shown(chk)[1] == swap_failed_text(NAME, "Telegram asks the userbot to wait 30 seconds.") and shown(chk)[2] == TRY_AGAIN
    assert not chk.client.files and ub.swaps == [] and not chk.flow._note_lock.locked()


async def test_the_files_are_looked_for_again_when_yes_is_pressed_for_a_range_too(chk, ub):
    message, buttons = await asked(chk, ub, files=[SAME])
    ub.files[NAME] = [SAME, TWIN]  # (another file with the name is uploaded in the meantime)
    await click(chk, OWNER, buttons[0][1], msg_id=message)
    await chk.flow.idle()
    assert [swap["message"] for swap in ub.swaps] == [SAME, TWIN] and ub.searches == [(DB, NAME), (DB, NAME)]
    assert await held(chk) == Holder(1, 5, [SAME, TWIN], [])


# ---------------------------------------------------------------------------
# the buttons
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        f"dbu:w:{OWNER}:555:{SAME}",  # no channel
        f"dbu:w:{OWNER}:555",
        f"dbu:w:{OWNER}:555:{SAME}:{SHOW}:57",  # a post: the data of a range names none
        f"dbu:w:{OWNER}:555:{SAME}:{SHOW}:57:9",
        f"dbu:w:{OWNER}:abc:{SAME}:{SHOW}",
        f"dbu:w:{OWNER}:0:{SAME}:{SHOW}",
        f"dbu:w:{OWNER}:-5:{SAME}:{SHOW}",
        f"dbu:w:{OWNER}:555:0:{SHOW}",
        f"dbu:w:{OWNER}:555:-4:{SHOW}",
        f"dbu:w:{OWNER}:555:{SAME}:0",
        f"dbu:w:{OWNER}:555:{SAME}:x",
        "dbu:w",
    ],
)
async def test_a_button_that_is_not_one_of_ours_does_nothing(chk, ub, data):
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    cb = await click(chk, OWNER, data, msg_id=2001)
    await chk.flow.idle()
    assert cb.answers == [(None, False)] and cb.edits == []
    assert ub.swaps == [] and not chk.client.files and chk.flow._busy == set() and not chk.flow._note_lock.locked() and await held(chk) is None


async def test_the_data_of_a_swap_that_moves_no_note_is_still_read_as_it_was(chk, ub):
    chk.client.messages[555] = document_message(NAME, 10 * 1024 * 1024, mid=555)
    for data in (f"dbu:m:{OWNER}:555:{SAME}", f"dbu:m:{OWNER}:555:{SAME}:{SHOW}:57"):
        ub.swaps.clear()
        await click(chk, OWNER, data, msg_id=2001)
        await chk.flow.idle()
        assert [swap["caption"] for swap in ub.swaps] == [default_caption(NAME)]
    assert await held(chk) is None


async def test_strangers_cannot_press_the_button_of_a_range(chk, ub):
    chk.client.messages[555] = document_message(NAME, 10, mid=555)
    cb = await click(chk, STRANGER, W, msg_id=2001)
    assert cb.edits == [] and not chk.client.files and ub.swaps == [] and await held(chk) is None


async def test_a_second_tap_while_it_works_does_nothing(chk, ub):
    ub.gate = asyncio.Event()
    message, buttons = await asked(chk, ub)
    await click(chk, OWNER, buttons[0][1], msg_id=message)
    await asyncio.wait_for(ub.entered.wait(), 3)
    again = await click(chk, OWNER, buttons[0][1], msg_id=message)
    assert again.answers == [("I'm already on it…", False)] and again.edits == []
    ub.gate.set()
    await chk.flow.idle()
    assert len(ub.swaps) == 1 and len(chk.client.files) == 1 and await held(chk) == Holder(1, 5, [SAME], [])


# ---------------------------------------------------------------------------
# two at once: the note is on one episode only
# ---------------------------------------------------------------------------

WAITING = "⏳ Another episode is being replaced first…"


async def test_a_replacement_waits_while_another_one_moves_the_note(chk, ub):
    message, buttons = await asked(chk, ub)
    await chk.flow._note_lock.acquire()
    try:
        await click(chk, OWNER, buttons[0][1], msg_id=message)
        await wait_for(lambda: chk.client.edited[-1][1] == dbflow.processing_text(NAME, WAITING))
        assert ub.swaps == [] and not chk.client.files and chk.flow._busy == {(OWNER, message)}  # (it has not started: nothing is sent)
    finally:
        chk.flow._note_lock.release()
    await chk.flow.idle()
    assert shown(chk)[1].splitlines()[-1] == FIRST and len(ub.swaps) == 1 and not chk.flow._note_lock.locked()


async def test_a_replacement_does_not_say_it_waits_when_nobody_is_before_it(chk, ub):
    await replaced(chk, ub)
    assert all(text != dbflow.processing_text(NAME, WAITING) for _entity, text, _kw in chk.client.edited)


async def test_a_swap_that_moves_no_note_does_not_wait_for_the_one_that_does(chk, ub):
    await chk.flow._note_lock.acquire()
    try:
        await replaced(chk, ub, reply=found_reply)  # (a post of one episode)
    finally:
        chk.flow._note_lock.release()
    assert shown(chk)[1] == swapped_text(NAME, SAME, DB_LINK) and len(ub.swaps) == 1


async def test_two_episodes_replaced_at_once_go_one_after_the_other(chk, ub):
    ub.gate = asyncio.Event()
    first, first_buttons = await asked(chk, ub, piece(1155), 300, mid=555)
    second, second_buttons = await asked(chk, ub, piece(1156), 310, mid=556)
    await click(chk, OWNER, first_buttons[0][1], msg_id=first)
    await asyncio.wait_for(ub.entered.wait(), 3)  # (1155 is in the userbot)
    await click(chk, OWNER, second_buttons[0][1], msg_id=second)
    await wait_for(lambda: any(text == dbflow.processing_text(piece(1156), WAITING) for _entity, text, _kw in chk.client.edited))
    assert [swap["message"] for swap in ub.swaps] == [300]  # (1156 waits)
    ub.gate.set()
    await chk.flow.idle()
    assert [swap["message"] for swap in ub.swaps] == [300, 310] and ub.cleaned == [300]
    assert ub.captions[300] == default_caption(piece(1155)) and ub.captions[310].endswith("Japanese with English sub</b>")
    assert await held(chk) == Holder(1, 1156, [310], []) and not chk.flow._note_lock.locked() and chk.flow._busy == set()
    results = {kw["message"]: text for _entity, text, kw in chk.client.edited}  # (the last text of each message)
    assert results[first].splitlines()[-1] == FIRST and results[second].splitlines()[-1] == moved_from(1155, 300)


async def test_which_episode_is_older_is_decided_when_it_is_its_turn(chk, ub):
    ub.gate = asyncio.Event()
    newer, newer_buttons = await asked(chk, ub, piece(1160), 330, mid=555)
    older, older_buttons = await asked(chk, ub, piece(1156), 310, mid=556)  # (when this question was asked nobody had the note)
    await click(chk, OWNER, newer_buttons[0][1], msg_id=newer)
    await asyncio.wait_for(ub.entered.wait(), 3)
    await click(chk, OWNER, older_buttons[0][1], msg_id=older)
    await wait_for(lambda: any(text == dbflow.processing_text(piece(1156), WAITING) for _entity, text, _kw in chk.client.edited))
    ub.gate.set()
    await chk.flow.idle()
    assert [swap["message"] for swap in ub.swaps] == [330, 310]
    assert ub.swaps[0]["caption"] == note_caption(default_caption(piece(1160)), 1160) and ub.swaps[1]["caption"] == default_caption(piece(1156))
    assert ub.restores == [] and await held(chk) == Holder(1, 1160, [330], [])
    assert shown(chk)[1] == swapped_text(piece(1156), 310, link(310), False, True, "default caption", [stays_on(1160, 330)])


# ---------------------------------------------------------------------------
# small things
# ---------------------------------------------------------------------------


async def test_without_a_database_the_note_is_kept_in_memory(chk, ub):
    flow = chk.flow
    flow.notes = Notes()  # (a flow without a database: as the tests of the older flows build it)
    await replaced(chk, ub, piece(1155), 300)
    await replaced(chk, ub, piece(1156), 310, mid=556)
    assert await flow.notes.get(SHOW) == Holder(1, 1156, [310], []) and ub.cleaned == [300] and await held(chk) is None
