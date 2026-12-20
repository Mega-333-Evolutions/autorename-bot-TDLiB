"""Upload a manually renamed episode to the Database Channel, and have the channel post bot publish it.

All of this exists only while DB_CHANNEL and COMMUNICATION_CHAT are both set.

1. After /rename with a manual format has sent the renamed episode, ``DbFlow.offer`` asks (Yes / No) whether to upload it.
2. Yes: the message becomes "Processing…" and the episode is copied into the Database Channel on Telegram's side (forwarded
   without the "Forwarded from" line): nothing is downloaded or uploaded again.
3. When the format has a Channel, "File uploaded to the Database Channel" is then written in the communication chat, with the
   episode number, that channel id, the file name and the id of the copy.  The channel post bot answers there, replying to it:
   "message received", then "post published successfully" or "publication failed: <reason>".
4. Those answers are read here (``on_chat_message``) and shown in the Processing message.  No answer at all: the channel post
   bot is down.

A format without a Channel is only uploaded: no notice is written and nothing is published.

No to the offer asks "upload it and get the Share URL?": Yes copies the episode into the Database Channel, waits for the file
store's Share URL button on the copy, and shows its link in monospace.  When this bot cannot see the button, it asks the channel
post bot ("Get the share URL" in the communication chat) whose userbot can.  Nothing is published.

Deleting what was published: the message that says "Post published successfully" has a "🗑 Delete post" button.
5. It asks "Are you sure you want to delete this post?" in a message of its own (Yes / No).
6. Yes: "Delete the published post" is written in the communication chat, with the channel and the id of the post (the channel
   post bot reported both).  The channel post bot deletes the post in its channel and in My posts and answers "post deleted
   successfully" or "deletion failed: <reason>" (the same Ref / reply conventions as above).
7. Only when that answer is "deleted" is the episode's copy in the Database Channel deleted here.  Any other outcome leaves
   everything as it was and offers "Try again" - asking again is harmless, a post that is already gone counts as deleted.

Is the episode posted already?  For a format with a Channel, ``DbFlow.offer`` first asks the channel post bot ("Check if the episode is
already uploaded" in the communication chat: the channel, the title, the season and the episode of the file) while its message says
"Checking…".  The channel post bot looks for the episode in that channel and answers "Episode check finished" with ``Found: yes`` and
the post that has it, or ``Found: no``.
8. Found: "This episode is already uploaded in the channel - replace it?"  No asks the same "get the Share URL?" question the No of
   the upload offer asks.  Yes copies the episode into the Database Channel with the default caption (its name in bold), writes
   "Replace the link of the published post" (the channel, the post that has the episode, the copy) in the communication chat, and the
   channel post bot puts the link of the copy on that post's button and answers "post updated successfully" or "replacement failed".
9. Not found, or the check failed or got no answer: the offer above, as it always was (with a line that says why, when there is a reason).
10. With a userbot (USERBOT_SESSION, see ``userbot``) a second check is made whatever the first one said (also for a format without a Channel, and
    when the first check could not be made): is there a file with the same name - the same letters and digits, as .mkv or as .mp4 - in the
    Database Channel?  (A bot cannot search a channel; the userbot can, on Telegram's servers, so a channel of any size is covered, and a file
    of any age: one uploaded long before this bot came is found as well as one of yesterday.)  When there is, Yes swaps the file of
    that message for this episode: the file goes to the chat of the userbot account with this bot and the userbot edits the message in place
    (default caption).  When the channel has several files of that name, all of them are swapped, newest first (the userbot looks again when Yes
    is pressed; one that cannot be swapped does not stop the others, and the message says which were not).  A message keeps its id, so every link
    to it stays valid and the channel post bot is told nothing.  The question is the
    one of 8 when a post has the episode, and "This file is already in the Database Channel" when no post is known.  Only the first check true
    (no such file, no userbot, or the userbot could not look): Yes works as in 8.  Neither true: the usual upload offer comes (with a line that
    says why when the userbot could not look).
11. When an episode is replaced - the link of the post (8) or, with a post that has the episode, the file in place (10) - a message of its own asks
    "Notify the channel's subscribers?" (Yes / No).  Yes writes "Announce the replaced episode" in the communication chat: the channel and the
    title, the season and the episode of the renamed file (the details of a check), with ``Notify: yes``.  The channel post bot looks the post
    that has the episode up by them and replies to it with a short notice - nothing here has to know that post - and answers "notice sent
    successfully" or "notice failed: <reason>" (the same Ref / reply conventions).  A channel keeps one notice: whatever is posted in it or
    replaced in it afterwards deletes the earlier one.  The channel post bot does that itself when it replaces a link; a swap never reaches it, so
    No writes the same message with ``Notify: no`` for a swap (nothing is posted, the earlier notice is deleted).  Try again repeats the message.
12. A post that holds a RANGE of episodes ("Episodes 361 to 380", one button for the whole range) has the episode too, but its link is the link of
    the range: it is never replaced (the channel post bot says so with a ``Range:`` line in its answer to the check).  When the userbot finds the
    file in the Database Channel, Yes swaps it in place as in 10, and its caption gets the English-dub note under the file name, all in bold
    (``dubnote``); the file that had the note until now gets its default caption back, so the note is on the newest replaced episode only (an
    older episode gets the default caption and the note stays where it is).  Where the note is, is kept for each channel in the database.  With no
    such file the usual upload offer comes, with a line that says why the post is not asked about.
13. When the track report of a manually renamed file found English audio (``DbFlow.offer(..., english=True)``), the copy that this bot makes in
    the Database Channel - the upload (Yes) and the one that only gets the Share URL - has the default caption, the file name in bold, in place
    of the caption of the manual format (the data of those buttons ends with ``:e`` to remember it).  A file without English audio, or whose
    tracks could not be read, keeps the caption of its format.
Guest admins are never asked anything (see ``App._offer_upload``).

Nothing about a running upload or deletion is stored: the buttons carry what is needed, and a restart in the middle just leaves
the Processing message as it was.
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import unquote

from . import panels
from .config import Config
from .db import DEFAULT_CAPTION
from .dubnote import NOTE_MARKER, Holder, Notes, episode_number, note_caption
from .errors import MessageGone, UserbotError
from .parser import parse_info, render_caption, split_ext
from .tg import errors
from .utils import clip, esc

log = logging.getLogger(__name__)

PREFIX = "dbu"  # callback data: dbu:y:<chat>:<message>:<channel or 0> (Yes), dbu:n (No);
#                 dbu:d:<copy>:<channel>:<post> (🗑 Delete post), dbu:dy:<copy>:<channel>:<post>:<that message> (Yes), dbu:dn (No);
#                 dbu:r:<chat>:<message>:<channel>:<post> (Yes, replace the post that has the episode), dbu:rr:<copy>:<channel>:<post> (Try again);
#                 dbu:m:<chat>:<message>:<file of the Database Channel>[:<channel>:<post>] (Yes, swap that file for the episode, with the userbot);
#                 dbu:w:<chat>:<message>:<file of the Database Channel>:<channel> (the same, for an episode in a post of a range: with the English-dub note);
#                 dbu:q:<y|n>:<file of the Database Channel>:<channel>:<l|s> (Notify the channel's subscribers? Yes / No; l: the link was
#                 replaced, s: the file was swapped);
#                 the data of y, n and l ends with :e for a file with English audio (its copy gets the default caption)
ENGLISH = "e"
ACK_WAIT = 60.0  # seconds the channel post bot has to say "message received" before it counts as down
RESULT_WAIT = 900.0  # ... and then to say whether the post was published (it waits at least 10 s for the Share URL button)
DELETE_WAIT = 300.0  # ... or whether the post was deleted (it may be busy making another post first)
CHECK_ACK_WAIT = 20.0  # seconds it has to say "message received" to the check (it only reads: it answers at once when it is up)
CHECK_WAIT = 150.0  # ... and then to say what it found (it reads the channel for 80 seconds at the most)
USERBOT_WAIT = 45.0  # seconds the userbot has to look for a file with the same name in the Database Channel (it logs in first, the first time)
SWAP_WAIT = 180.0  # ... and to swap the file of a message for the episode (the file goes to its chat first)
ANNOUNCE_WAIT = 300.0  # seconds the channel post bot has to say whether the notice is posted (it waits for its turn, then looks for the post for 80 s at the most)
NOTICE_HEAD = "File uploaded to the Database Channel"
DELETE_HEAD = "Delete the published post"
CHECK_HEAD = "Check if the episode is already uploaded"
REPLACE_HEAD = "Replace the link of the published post"
ANNOUNCE_HEAD = "Announce the replaced episode"
LINK_WAIT = 15.0
CALLBACK_MAX = 64  # bytes of callback data Telegram accepts

_SHARE_SHEET = re.compile(r"(?i)^https?://(?:t\.me|telegram\.me|telegram\.dog)/share(?:/url)?\?(.*)$")
_FAILED = re.compile(r"(?i)(?:publication|deletion|share\s+url|check|replacement|notice)\s+failed\s*[:\-–]?[ \t]*(.*)")
_SUCCESS = re.compile(
    r"(?i)post\s+(?:published|deleted|updated)\s+successfully|share\s+url\s+ready|episode\s+check\s+finished|notice\s+(?:sent\s+successfully|cleared)"
)
_RECEIVED = re.compile(r"(?i)message\s+received")
_CHECKED = re.compile(r"(?i)episode\s+check\s+finished")


def episode_of(file_name: str) -> str:
    """The episode number of a file name, as written in it (``05``); empty when it has none."""
    return parse_info(split_ext(file_name or "")[0]).episode


def line_of(label: str, text: str) -> str:
    """The value of a ``Label: value`` line of a message; empty when there is no such line."""
    m = re.search(rf"(?im)^[ \t]*{label}[ \t]*:[ \t]*(.+?)[ \t]*$", text or "")
    return m.group(1).strip() if m else ""


def classify(text: Optional[str]) -> Tuple[str, str]:
    """What a message of the channel post bot says: ``("fail", reason)``, ``("ok", "")``, ``("ack", "")`` or ``("other", "")``."""
    text = text or ""
    failed = _FAILED.search(text)
    if failed:
        return "fail", " ".join(failed.group(1).split())
    if _SUCCESS.search(text):
        return "ok", ""
    if _RECEIVED.search(text):
        return "ack", ""
    return "other", ""


def notice_text(*, episode: str, channel: int, file: str, post_id: Optional[int], ref: str) -> str:
    """The message for the communication chat.  The channel post bot reads the Episode and the Channel from it."""
    lines = [NOTICE_HEAD]
    if episode:
        lines.append(f"Episode: {episode}")
    lines.append(f"Channel: {channel}")
    lines.append(f"File: {file}")
    if post_id:
        lines.append(f"Post: {post_id}")
    lines.append(f"Ref: {ref}")
    return "\n".join(lines)


def delete_notice_text(*, channel: int, message: int, ref: str) -> str:
    """The message for the communication chat that has a published post deleted (channel and post as the channel post bot reported them)."""
    return "\n".join([DELETE_HEAD, f"Channel: {channel}", f"Message: {message}", f"Ref: {ref}"])


def post_message_id(reply: str) -> Optional[int]:
    """The new post as a message of its channel, from "Post published successfully": its "Message:" line, else the last number of its
    "Post:" link (https://t.me/name/57, https://t.me/c/123/57); None when the reply has neither."""
    number = line_of("message", reply)
    if re.fullmatch(r"[0-9]{1,12}", number):
        return int(number)
    found = re.search(r"/([0-9]{1,12})/?$", line_of("post", reply))
    return int(found.group(1)) if found else None


def delete_button(copy_id: int, channel: int, post: int) -> Optional[list]:
    """The 🗑 Delete post button of a published post's message; None when its data would not fit Telegram's limit."""
    data = f"{PREFIX}:d:{copy_id}:{channel}:{post}"
    return [[("🗑 Delete post", data)]] if len(data.encode()) <= CALLBACK_MAX else None


def link_notice_text(*, post_id: int, ref: str) -> str:
    """Asks the channel post bot (which has the userbot) for the Share URL of a file in the Database Channel; nothing is published."""
    return "\n".join(["Get the share URL", f"Post: {post_id}", f"Ref: {ref}"])


def check_notice_text(*, channel: int, title: str, season: int, episode: str, file: str, ref: str) -> str:
    """Asks the channel post bot whether an episode is posted in a channel already (it reads the channel; nothing is changed)."""
    return "\n".join(
        [CHECK_HEAD, f"Channel: {channel}", f"Title: {title}", f"Season: {season}", f"Episode: {episode}", f"File: {file}", f"Ref: {ref}"]
    )


def replace_notice_text(*, channel: int, message: int, episode: str, file: str, post_id: int, ref: str) -> str:
    """Has the channel post bot put the link of a file of the Database Channel (``post_id``) on the button of an episode that is posted
    already (``message``, a post of ``channel``)."""
    return "\n".join(
        [REPLACE_HEAD, f"Channel: {channel}", f"Message: {message}", f"Episode: {episode}", f"File: {file}", f"Post: {post_id}", f"Ref: {ref}"]
    )


def announce_notice_text(*, channel: int, title: str, season: int, episode: str, notify: bool, file: str, ref: str) -> str:
    """Tells the channel post bot an episode of a channel was replaced.  It looks the post that has the episode up by the title, the season and
    the episode (as it does for a check) and, with ``notify``, replies to that post with a notice; without it only the channel's earlier notice
    is deleted."""
    return "\n".join(
        [
            ANNOUNCE_HEAD, f"Channel: {channel}", f"Title: {title}", f"Season: {season}", f"Episode: {episode}",
            f"Notify: {'yes' if notify else 'no'}", f"File: {file}", f"Ref: {ref}",
        ]
    )


def notify_data(answer: str, message: int, channel: int, kind: str) -> str:
    """The data of the Yes (``y``) / No (``n``) button of "Notify the channel's subscribers?": the file of the Database Channel that is the episode
    now (its name tells which episode), the channel, and how it was replaced (``l`` the link of the post, ``s`` the file in place)."""
    return f"{PREFIX}:q:{answer}:{message}:{channel}:{kind}"


@dataclass(frozen=True)
class Ask:
    """What the channel post bot is asked about a renamed file: where, and which season and episode of which title."""

    channel: int
    title: str
    season: int
    episode: str


def ask_about(name: str, channel: Optional[int]) -> Optional[Ask]:
    """The question about a renamed file for the channel post bot; ``None`` when there is nothing to ask: no Channel, no title or no
    episode number in the file name.  A file that names no season is of season 1."""
    if not channel:
        return None
    info = parse_info(split_ext(name or "")[0])
    title = " ".join(info.title.split())
    if not title or not info.episode:
        return None
    season = int(info.season) if re.fullmatch(r"[0-9]{1,3}", info.season or "") else 1
    return Ask(channel=channel, title=title, season=season, episode=info.episode)


@dataclass(frozen=True)
class Found:
    """The post that has an episode, as the channel post bot reported it."""

    post: int  # its message id in the channel
    link: str = ""  # ... as a link
    banner: str = ""  # the banner (title and season) it stands under
    button: str = ""  # the name of the button that has the link of the episode
    span: str = ""  # "361 to 380" when the post holds a range of episodes (its link is the link of the range: it is never replaced); else empty


def read_check(reply: str) -> Tuple[Optional[Found], str]:
    """The answer to a check: ``(the post that has the episode, the note)``.  The post is ``None`` when the episode is not posted, or when
    its post cannot be told apart (no usable "Message:" line); the note (one line, may be empty) tells why it was not found."""
    note = " ".join(line_of("note", reply).split())
    if line_of("found", reply).lower() != "yes":
        return None, note
    number = line_of("message", reply)
    if not re.fullmatch(r"[0-9]{1,12}", number) or int(number) <= 0:
        return None, note
    span = re.fullmatch(r"([0-9]{1,5})\s+to\s+([0-9]{1,5})", line_of("range", reply), re.IGNORECASE)
    return Found(
        int(number), line_of("post", reply), line_of("banner", reply), line_of("button", reply).split(" → ")[0].strip(),
        f"{span.group(1)} to {span.group(2)}" if span else "",
    ), note


def default_caption(name: str) -> str:
    """The caption of a file that goes to the Database Channel for a replacement: the default one, its name in bold."""
    return render_caption(DEFAULT_CAPTION, {"filename": split_ext(name)[0]})[:1000]


def swap_data(target: int, sent_id: int, same: int, channel: int, post: int, note: bool = False) -> str:
    """The data of the Yes button that swaps the file of message ``same`` of the Database Channel for the episode.  It names the post that has
    the episode as well (when there is one, and when that fits Telegram's limit): a failure can then offer to replace the link of that post
    instead.  ``note``: the post holds a range of episodes: the file gets the English-dub note too (``w``), and the link of that post is never
    replaced, so the data names the channel (the note is kept for each one) and not the post."""
    if note:
        return f"{PREFIX}:w:{target}:{sent_id}:{same}:{channel}"
    short = f"{PREFIX}:m:{target}:{sent_id}:{same}"
    full = f"{short}:{channel}:{post}"
    return full if channel and post and len(full.encode()) <= CALLBACK_MAX else short


def channel_link(channel: int, message: int) -> str:
    """The link of a message of a channel (``t.me/c/...``: it opens for the members); empty for a chat that is not a channel."""
    return f"https://t.me/c/{-channel - 1_000_000_000_000}/{message}" if channel < -1_000_000_000_000 and message > 0 else ""


def share_link(msg: Any) -> str:
    """The file link of the "Share URL" button of a message ("" when it has none). A Share URL button usually opens Telegram's share
    sheet (t.me/share/url?url=<file link>): that wrapper is taken off."""
    for row in getattr(getattr(msg, "reply_markup", None), "rows", None) or []:
        for button in getattr(row, "buttons", None) or []:
            url = getattr(button, "url", None) or getattr(getattr(button, "type", None), "url", None)  # (older layers: button.url)
            if url and re.search(r"(?i)\bshare\s*url\b", getattr(button, "text", "") or ""):
                m = _SHARE_SHEET.match(url.strip())
                if not m:
                    return url.strip()
                inner = re.search(r"(?:^|&)url=(.*?)(?=&text=|$)", m.group(1))
                link = unquote(inner.group(1)) if inner else ""
                return link if re.match(r"(?i)^(https?://|tg://)\S+$", link) else ""
    return ""


def reply_target(event: Any) -> Optional[int]:
    """The id of the message an incoming message replies to."""
    message = getattr(event, "message", None)
    return getattr(message, "reply_to_msg_id", None) or getattr(event, "reply_to_msg_id", None) or None


def _name(name: str) -> str:
    return f"<code>{esc(clip(name, 120))}</code>" if name else ""


def _why(exc: BaseException) -> str:
    return esc(clip(f"{type(exc).__name__}: {exc}", 250))


def offer_text(name: str, episode: str, channel: Optional[int], extra: str = "") -> str:
    lines = ["📤 <b>Upload this episode to the Database Channel?</b>", _name(name)]
    if channel:
        lines.append(f"🎞 Episode: <b>{esc(episode)}</b>" if episode else "⚠️ No episode number found in the file name (the post uses it).")
        lines.append(f"📣 Channel: <code>{channel}</code>: the channel post bot posts it there.")
    else:
        lines.append("This format has no Channel, so the episode is only uploaded: no post is made.")
    lines.append(extra)  # (why the question about a post that has the episode was not asked, when there is something to say)
    return "\n".join(line for line in lines if line)


def processing_text(name: str, *steps: str) -> str:
    return "\n".join(line for line in ["⏳ <b>Processing…</b>", _name(name), *steps] if line)


def published_text(name: str, reply: str, channel: int) -> str:
    where = line_of("channel", reply) or str(channel)
    link = line_of("post", reply)
    lines = ["✅ <b>Post published successfully</b>", _name(name), f"📣 {esc(clip(where, 80))}"]
    if link:
        lines.append(esc(clip(link, 200)))
    return "\n".join(line for line in lines if line)


def failed_text(name: str, reason: str) -> str:
    lines = ["❌ <b>Publication failed</b>", _name(name), esc(clip(reason or "No reason was given.", 600)), "The episode is in the Database Channel."]
    return "\n".join(line for line in lines if line)


def down_text(name: str, seconds: float) -> str:
    return "\n".join(
        [
            "⚠️ <b>The channel post bot is down or not responding</b>",
            _name(name),
            f"It did not answer in the communication chat within {int(seconds)} seconds. "
            "The episode is in the Database Channel, but nothing was published.",
        ]
    )


def silent_text(name: str, seconds: float) -> str:
    return "\n".join(
        [
            "⚠️ <b>No word from the channel post bot</b>",
            _name(name),
            f"It got the message but did not say whether the post was published in {int(seconds // 60)} minutes. Check the channel.",
        ]
    )


def link_question_text() -> str:
    return (
        "🔗 <b>Upload it to the Database Channel and get the Share URL?</b>\n"
        "You get the link here. Nothing is published: the channel post bot makes no post in the channel of the format."
    )


def link_text(name: str, url: str) -> str:
    return "\n".join(["✅ <b>Uploaded to the Database Channel</b>", _name(name), "🔗 Share URL:", f"<code>{esc(url)}</code>"])


def checking_text(name: str) -> str:
    return "\n".join(["🔍 <b>Checking whether this episode is already uploaded…</b>", _name(name)])


def _message_ref(message: int, link: str) -> str:
    return f'<a href="{esc(link)}">message {message}</a>' if link else f"message {message}"


SHOWN_MESSAGES = 8  # messages of the Database Channel that a message of this bot names one by one (a longer list ends with "and N more")


def _message_refs(messages: Sequence[Tuple[int, str]]) -> str:
    """``message 40, message 25 and message 9`` for ``(id, link)`` pairs, each a link when it has one."""
    refs = [_message_ref(number, link) for number, link in messages[:SHOWN_MESSAGES]]
    if len(messages) > SHOWN_MESSAGES:
        return f"{', '.join(refs)} and {len(messages) - SHOWN_MESSAGES} more"
    return f"{', '.join(refs[:-1])} and {refs[-1]}" if len(refs) > 1 else "".join(refs)


def replace_question_text(
    name: str, ask: Optional[Ask], found: Optional[Found], same: Optional[int] = None, extra: str = "", same_link: str = "",
    more: Sequence[Tuple[int, str]] = (),
) -> str:
    """The question for an episode that is posted already.  ``same``: the file with this name that is in the Database Channel too (message id),
    which Yes swaps in place; without it Yes uploads the file and puts its link on the button.  ``more``: the other messages (id, link) that have
    a file of this name: Yes swaps all of them.  ``extra``: what else there is to say.  ``found`` is ``None`` when no post is known to have the
    episode and ``same`` is the reason to ask: only the swap is possible."""
    several = [(same or 0, same_link), *more] if more else []
    if found is None:
        lines = ["♻️ <b>This file is already in the Database Channel</b>", _name(name)]
        if ask is not None:
            lines.append(f"🎞 Season {ask.season}, episode {esc(ask.episode)}")
        if several:
            lines += [
                f"🗂 The same file is in the Database Channel {len(several)} times: {_message_refs(several)}",
                extra,
                f"Do you want to replace all {len(several)} of them with this file? Each one is swapped in place, so their links stay the same; nothing else changes.",
            ]
        else:
            lines += [
                f"🗂 The same file is in the Database Channel: {_message_ref(same or 0, same_link)}",
                extra,
                "Do you want to replace it with this file? That file is swapped in place, so its link stays the same; nothing else changes.",
            ]
        return "\n".join(line for line in lines if line)
    where = f"🎞 Season {ask.season}, episode {esc(ask.episode)}"
    if found.banner:
        where += f" - in <b>{esc(clip(found.banner, 100))}</b>"
    lines = ["♻️ <b>This episode is already uploaded in the channel</b>", _name(name), where]
    if re.fullmatch(r"https?://[^\s\"<>]+", found.link):
        lines.append(f'📎 <a href="{esc(found.link)}">The post</a>')
    if found.button:
        lines.append(f"🔘 Its button: <b>{esc(clip(found.button, 80))}</b>")
    if several:
        lines.append(f"🗂 The same file is in the Database Channel {len(several)} times: {_message_refs(several)}")
    elif same is not None:
        lines.append(f"🗂 The same file is in the Database Channel: {_message_ref(same, same_link)}")
    lines.append(extra)
    if several:
        lines.append(f"Do you want to replace all {len(several)} of them with this file? Each one is swapped in place, so the button keeps its link; nothing else changes.")
    elif same is not None:
        lines.append("Do you want to replace it with this file? That file is swapped in place, so the button keeps its link; nothing else changes.")
    else:
        lines.append("Do you want to replace it with this file? The link of that button becomes the link of this file; nothing else in the post changes.")
    return "\n".join(line for line in lines if line)


def range_question_text(
    name: str, ask: Optional[Ask], found: Found, same: Optional[int] = None, extra: str = "", same_link: str = "", more: Sequence[Tuple[int, str]] = (),
) -> str:
    """The question for an episode that is in a post of a range of episodes (``found.span``).  The link of such a post is the link of the whole
    range, so it is never replaced: only the file of the Database Channel (``same``; ``more``: the other messages that have a file of this name)
    is swapped, and it gets the English-dub note.  The arguments are those of ``replace_question_text``."""
    several = [(same or 0, same_link), *more] if more else []
    where = f"🎞 Season {ask.season}, episode {esc(ask.episode)}" if ask is not None else "🎞 This episode"
    if found.banner:
        where += f" - in <b>{esc(clip(found.banner, 100))}</b>"
    lines = ["♻️ <b>This episode is in a post of a range of episodes</b>", _name(name), where]
    post = f"episodes {esc(found.span)}"
    lines.append(f'📎 <a href="{esc(found.link)}">The post</a>: {post}' if re.fullmatch(r"https?://[^\s\"<>]+", found.link) else f"📎 The post: {post}")
    if found.button:
        lines.append(f"🔘 Its button: <b>{esc(clip(found.button, 80))}</b>")
    if several:
        lines.append(f"🗂 The same file is in the Database Channel {len(several)} times: {_message_refs(several)}")
    else:
        lines.append(f"🗂 The same file is in the Database Channel: {_message_ref(same or 0, same_link)}")
    lines.append(extra)
    note = "The English-dub note is on the newest episode only: it moves to " + ("these files" if several else "this file") + " unless the file that has it is for a newer episode."
    if several:
        lines.append(
            f"Do you want to replace all {len(several)} of them with this file? Each one is swapped in place, so the link of the range stays the same and the post is not touched. {note}"
        )
    else:
        lines.append(f"Do you want to replace it with this file? That file is swapped in place, so the link of the range stays the same and the post is not touched. {note}")
    return "\n".join(line for line in lines if line)


def range_alone_text(found: Found, reason: str = "") -> str:
    """Why the usual upload offer comes for an episode that is in a post of a range of episodes: the link of such a post is never replaced, and
    ``reason`` says why no file of the Database Channel can be swapped instead."""
    first = f"ℹ️ This episode is in a post of a range of episodes ({esc(found.span)}), whose link is never replaced."
    return f"{first} {reason}" if reason else first


def swapped_text(
    name: str, same: int, same_link: str = "", buttons_lost: bool = False, post: bool = True, caption: str = "default caption", extra: Sequence[str] = ()
) -> str:
    """The file of a message of the Database Channel is the episode now.  ``post``: a post that has the episode is known (and was left alone).
    ``caption``: what its caption is (the English-dub note makes it another one); ``extra``: more lines for the end."""
    lines = [
        "✅ <b>Replaced in the Database Channel</b>",
        _name(name),
        f"🗂 The file of {_message_ref(same, same_link)} is this episode now ({caption}).",
        "Its link is the same as before, so the post keeps working; the post was not touched."
        if post else "Its link is the same as before, so whatever points to it keeps working.",
    ]
    if buttons_lost:
        lines.append("⚠️ Telegram took the buttons off that message with the edit (a user account cannot set buttons). The link still works.")
    return "\n".join([*lines, *extra])


def swap_failed_text(name: str, reason: str) -> str:
    return "\n".join(["❌ <b>The file was not replaced</b>", _name(name), esc(clip(reason or "No reason was given.", 600)), "The post was not touched."])


def _took_buttons_off(lost: Sequence[Tuple[int, str]]) -> str:
    return f"⚠️ Telegram took the buttons off {_message_refs(lost)} with the edit (a user account cannot set buttons). The links still work."


def swapped_many_text(
    name: str, done: Sequence[Tuple[int, str]], lost: Sequence[Tuple[int, str]] = (), post: bool = True, caption: str = "default caption",
    extra: Sequence[str] = (),
) -> str:
    """Every file of the Database Channel that has this name is the episode now (``done``: ``(message id, link)`` of each, newest first;
    ``lost``: the ones Telegram took the buttons off).  ``post``: a post that has the episode is known (and was left alone).  ``caption`` and
    ``extra`` as in ``swapped_text``."""
    lines = [
        "✅ <b>Replaced in the Database Channel</b>",
        _name(name),
        f"🗂 All {len(done)} files of this name are this episode now ({caption}): {_message_refs(done)}.",
        "Their links are the same as before, so the post keeps working; the post was not touched."
        if post else "Their links are the same as before, so whatever points to them keeps working.",
    ]
    if lost:
        lines.append(_took_buttons_off(lost))
    return "\n".join([*lines, *extra])


def swap_some_text(
    name: str, done: Sequence[Tuple[int, str]], failed: Sequence[Tuple[int, str, str]], lost: Sequence[Tuple[int, str]] = (), extra: Sequence[str] = ()
) -> str:
    """Not every file of the Database Channel that has this name was swapped.  ``failed``: ``(message id, link, why)`` of each that was not; the
    ones with one reason are one line.  ``extra``: more lines, before the last one."""
    lines = ["⚠️ <b>Not all the files were replaced</b>" if done else "❌ <b>The files were not replaced</b>", _name(name)]
    if done:
        lines.append(f"🗂 Replaced ({len(done)} of {len(done) + len(failed)}): {_message_refs(done)}")
    reasons: Dict[str, list] = {}
    for number, link, why in failed:
        reasons.setdefault(why or "No reason was given.", []).append((number, link))
    for why, messages in list(reasons.items())[:4]:
        lines.append(f"❌ {_message_refs(messages)}: {esc(clip(why, 300))}")
    if len(reasons) > 4:
        lines.append(f"❌ … and {sum(len(m) for m in list(reasons.values())[4:])} more, for other reasons.")
    if lost:
        lines.append(_took_buttons_off(lost))
    lines += extra
    lines.append("The post was not touched." + (" Try again goes through all of them once more; the ones that are done stay as they are." if done else ""))
    return "\n".join(lines)


def _holder_text(holder: Holder, ask: Ask, db: int) -> str:
    """Where the English-dub note is, for a line of a message: ``episode 1155 (message 300)``; the season is named when it is not the one of ``ask``."""
    label = f"episode {holder.episode}" if holder.season == ask.season else f"season {holder.season}, episode {holder.episode}"
    refs = _message_refs([(number, channel_link(db, number)) for number in holder.messages])
    return f"{label} ({refs})" if refs else label


def replaced_text(name: str, reply: str) -> str:
    """The link is replaced: the post and the button as the channel post bot reported them, and its notes."""
    lines = ["✅ <b>Link replaced</b>", _name(name)]
    for label, mark in (("channel", "📣"), ("post", ""), ("button", "🔘")):
        value = line_of(label, reply)
        if value:
            lines.append(f"{mark} {esc(clip(value, 250))}".strip())
    lines += [esc(clip(line.strip(), 200)) for line in (reply or "").splitlines() if line.strip().startswith("ℹ️")]
    return "\n".join(lines)


def replace_failed_text(name: str, reason: str) -> str:
    return "\n".join(
        [
            "❌ <b>The link was not replaced</b>",
            _name(name),
            esc(clip(reason or "No reason was given.", 600)),
            "The file is in the Database Channel; the post was not changed.",
        ]
    )


def replace_down_text(name: str, seconds: float) -> str:
    return "\n".join(
        [
            "⚠️ <b>The channel post bot is down or not responding</b>",
            _name(name),
            f"It did not answer in the communication chat within {int(seconds)} seconds. "
            "The file is in the Database Channel, but the post was not changed.",
        ]
    )


def replace_silent_text(name: str, seconds: float) -> str:
    return "\n".join(
        [
            "⚠️ <b>No word from the channel post bot</b>",
            _name(name),
            f"It got the message but did not say whether the link was replaced in {int(seconds // 60)} minutes. Check the post, then try again.",
        ]
    )


def notify_question_text(name: str, ask: Ask) -> str:
    return "\n".join(
        [
            "🔔 <b>Notify the channel's subscribers?</b>",
            _name(name),
            f"🎞 Season {ask.season}, episode {esc(ask.episode)} was replaced.",
            "The channel post bot replies to its post in the channel with a short notice, so the subscribers know it is the new version.",
            "ℹ️ The notice is deleted again when something new is posted in that channel or another episode of it is replaced.",
        ]
    )


def _notes(reply: str) -> list:
    """The ℹ️ lines of an answer of the channel post bot (what it did on the way, or noticed)."""
    return [esc(clip(line.strip(), 200)) for line in (reply or "").splitlines() if line.strip().startswith("ℹ️")]


def notified_text(name: str, reply: str) -> str:
    """The notice is under the post of the episode: the channel, the post and the notice as the channel post bot reported them, and its notes."""
    lines = ["✅ <b>The subscribers are notified</b>", _name(name)]
    where = line_of("channel", reply)
    if where:
        lines.append(f"📣 {esc(clip(where, 80))}")
    for label, what in (("post", "The post of the episode"), ("notice", "The notice under it")):
        link = line_of(label, reply)
        if re.fullmatch(r"https?://[^\s\"<>]+", link):
            lines.append(f'📎 <a href="{esc(link)}">{what}</a>')
    return "\n".join(lines + _notes(reply))


def quiet_text(name: str = "", reply: str = "") -> str:
    """Nobody is told.  When the channel post bot was asked to delete the channel's earlier notice, its notes say what became of it."""
    return "\n".join(line for line in ["👍 <b>Okay, nobody is notified</b>", _name(name), *_notes(reply)] if line)


def notify_failed_text(name: str, reason: str, yes: bool) -> str:
    return "\n".join(
        [
            "❌ <b>The subscribers were not notified</b>" if yes else "❌ <b>The channel's earlier notice was not deleted</b>",
            _name(name),
            esc(clip(reason or "No reason was given.", 600)),
            "The episode itself is replaced; only the notice is missing." if yes
            else "Nobody is notified. The earlier notice stays until something new is posted in that channel or another episode of it is replaced.",
        ]
    )


def notify_down_text(name: str, seconds: float, yes: bool) -> str:
    return "\n".join(
        [
            "⚠️ <b>The channel post bot is down or not responding</b>",
            _name(name),
            f"It did not answer in the communication chat within {int(seconds)} seconds, so "
            + ("the subscribers are not notified." if yes else "the channel's earlier notice was not deleted.")
            + " The episode itself is replaced.",
        ]
    )


def notify_silent_text(name: str, seconds: float, yes: bool) -> str:
    return "\n".join(
        [
            "⚠️ <b>No word from the channel post bot</b>",
            _name(name),
            f"It got the message but did not say whether the {'notice is posted' if yes else 'earlier notice is deleted'} in {int(seconds // 60)} minutes. "
            "Check the channel, then try again.",
        ]
    )


def confirm_text(channel: int) -> str:
    return (
        "🗑 <b>Are you sure you want to delete this post?</b>\n"
        f"It is deleted from the channel <code>{channel}</code> and from My posts of the channel post bot, "
        "and its file from the Database Channel. This cannot be undone."
    )


def deleting_text(*steps: str) -> str:
    return "\n".join(line for line in ["⏳ <b>Deleting the post…</b>", *steps] if line)


def deleted_text(reply: str, copy: bool) -> str:
    """The post is gone: what the channel post bot reported (its channel and notes), and the copy in the Database Channel."""
    lines = ["🗑 <b>Post deleted</b>"]
    where = line_of("channel", reply)
    if where:
        lines.append(f"📣 {esc(clip(where, 80))}")
    lines.append("✅ Deleted from the channel and from My posts")
    lines += [esc(clip(line.strip(), 200)) for line in (reply or "").splitlines() if line.strip().startswith("ℹ️")]
    lines.append("✅ Deleted from the Database Channel" if copy else "ℹ️ There was no copy in the Database Channel to delete.")
    return "\n".join(lines)


def delete_failed_text(reason: str) -> str:
    return "\n".join(
        [
            "❌ <b>The post was not deleted</b>",
            esc(clip(reason or "No reason was given.", 600)),
            "The file in the Database Channel was not touched.",
        ]
    )


def delete_down_text(seconds: float) -> str:
    return "\n".join(
        [
            "⚠️ <b>The channel post bot is down or not responding</b>",
            f"It did not answer in the communication chat within {int(seconds)} seconds, so the post is not deleted. "
            "The file in the Database Channel was not touched.",
        ]
    )


def delete_silent_text(seconds: float) -> str:
    return "\n".join(
        [
            "⚠️ <b>No word from the channel post bot</b>",
            f"It got the message but did not say whether the post was deleted in {int(seconds // 60)} minutes. "
            "Check the channel, then try again. The file in the Database Channel was not touched.",
        ]
    )


def copy_kept_text(reason: str) -> str:
    return "\n".join(
        [
            "⚠️ <b>The post is deleted, but not its file in the Database Channel</b>",
            esc(clip(reason, 400)),
            "Check that the bot is an admin of the Database Channel and may delete messages there, then try again.",
        ]
    )


@dataclass
class Flow:
    """An upload or a deletion that waits for the channel post bot's answers."""

    ref: str  # in the notice and echoed in every answer: how the answers find their way back
    inbox: "asyncio.Queue[Tuple[str, str]]" = field(default_factory=asyncio.Queue)  # (ack | ok | fail, the message)
    notice_id: int = 0  # the notice in the communication chat; an answer is a reply to it
    kind: str = ""  # "check": waits for the answer to a check (what a check says is of no use to any other flow)


class DbFlow:
    def __init__(
        self, client: Any, cfg: Config, *, ack_wait: float = ACK_WAIT, result_wait: float = RESULT_WAIT, delete_wait: float = DELETE_WAIT,
        userbot: Any = None, db: Any = None,
    ):
        self.client = client
        self.cfg = cfg
        self.userbot = userbot if userbot is not None else make_userbot(cfg)  # looks for the same file in the Database Channel, and swaps it
        self.userbot_wait = USERBOT_WAIT
        self.swap_wait = SWAP_WAIT
        self.announce_wait = ANNOUNCE_WAIT
        self.ack_wait = ack_wait
        self.result_wait = result_wait
        self.delete_wait = delete_wait
        self.link_wait = LINK_WAIT  # seconds this bot looks for the Share URL button itself before it asks the channel post bot
        self.link_poll = 3.0
        self.check_enabled = cfg.check_uploaded  # ask whether an episode is posted already before offering the upload
        self.check_ack_wait = CHECK_ACK_WAIT
        self.check_wait = CHECK_WAIT
        self._check_lock = asyncio.Lock()  # one check at a time: the channel post bot reads the whole channel for each
        self.notes = Notes(db)  # where the English-dub note is, for each channel (kept in the database)
        self._note_lock = asyncio.Lock()  # the swaps that move the note go one after the other: it is on one episode only
        self.flows: Dict[str, Flow] = {}
        self._busy: Set[Tuple[int, int]] = set()  # (chat, message) of the uploads and deletions under way: a second tap does nothing
        self._tasks: Set["asyncio.Future[Any]"] = set()

    # ------------------------------------------------------------------ the offer
    async def offer(self, job: Any, target: int, sent: Any, english: bool = False) -> None:
        """Ask whether the episode that was just sent (``sent``, in ``target``) goes to the Database Channel too.  ``english``: its track report
        found English audio, so its copy there gets the default caption (the file name in bold) and not the caption of its format."""
        sent_id = getattr(sent, "id", None)
        if not isinstance(sent_id, int):
            return  # nothing to point at
        channel = (job.fmt or {}).get("channel")
        reply_to = sent_id if target == job.chat_id else job.msg_id
        ask = ask_about(job.new_name, channel) if self.check_enabled else None
        looks = self.check_enabled and self._userbot_on()  # the userbot looks for the file in the Database Channel, whatever the first check says
        waiting = None
        if ask is not None or looks:  # is it there already?  The answer decides which question this message turns into
            waiting = await self.client.send_message(
                job.chat_id, checking_text(job.new_name), parse_mode="html", link_preview=False, reply_to=reply_to
            )
        shown = _id_of(waiting)
        if (ask is not None or looks) and shown is not None:
            self._spawn(self._check(job.chat_id, shown, job.new_name, target, sent_id, ask, channel, english))
            return
        text, rows = self._offer(job.new_name, target, sent_id, channel, english=english)
        await self.client.send_message(
            job.chat_id, text, buttons=panels.to_buttons(rows), parse_mode="html", link_preview=False, reply_to=reply_to
        )

    @staticmethod
    def _offer(name: str, target: int, sent_id: int, channel: Optional[int], extra: str = "", english: bool = False) -> Tuple[str, list]:
        """The question "Upload this episode to the Database Channel?" and its buttons (``english``: they remember the English audio)."""
        tail = f":{ENGLISH}" if english else ""
        rows = [[("✅ Yes", f"{PREFIX}:y:{target}:{sent_id}:{channel or 0}{tail}"), ("❌ No", f"{PREFIX}:n:{target}:{sent_id}{tail}")]]
        return offer_text(name, episode_of(name), channel, extra), rows

    # ------------------------------------------------------------ is it posted already?
    def _userbot_on(self) -> bool:
        return self.userbot is not None and bool(self.userbot.enabled)

    async def _check(
        self, chat_id: int, msg_id: int, name: str, target: int, sent_id: int, ask: Optional[Ask], channel: Optional[int], english: bool = False
    ) -> None:
        """Turn the "Checking…" message into the question that fits.  First the channel post bot is asked whether the episode is posted already
        (``ask``: there is nothing to ask for a format without a Channel or a file without a title and an episode), then the userbot whether this
        very file is in the Database Channel, whatever the first answer was.  A post that has the episode: "replace it?" (the swap when the file is
        there too, else the link is replaced); no post but the file is there: "replace it?" with the swap only; neither, or nothing could be
        checked: the usual upload offer."""
        found: Optional[Found] = None
        extra = ""
        if ask is not None:
            try:
                found, extra = await self._asked(ask, name)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - whatever goes wrong, the usual offer comes
                log.exception("the check whether the episode is posted already went wrong")
                extra = f"⚠️ I could not check whether this episode is already uploaded: {_why(exc)}"
        ranged = found is not None and bool(found.span)  # a post of a range of episodes: its link is the link of the range, never replaced
        files, why = await self._same_file(name, found is not None and not ranged)  # the second check: is this very file in the Database Channel?
        same = files[0] if files else None  # (the newest: the button names it, Yes looks for the others again)
        if ranged and same is None:  # nothing to swap, and the link is not replaced: only the usual offer is left, with the reason
            reason = "" if why else (
                "The userbot is not set up (USERBOT_SESSION is empty), so a file cannot be swapped in place." if not self._userbot_on()
                else "The Database Channel has no file with this name to swap in place."
            )
            extra = "\n".join(line for line in (extra, range_alone_text(found, reason), why) if line)
            found, why, ranged = None, "", False
        if found is not None or same is not None:
            if same is not None:
                yes = swap_data(target, sent_id, same, ask.channel if found is not None else 0, found.post if found is not None else 0, ranged)
            else:
                yes = f"{PREFIX}:r:{target}:{sent_id}:{ask.channel}:{found.post}"
            if len(yes.encode()) <= CALLBACK_MAX:
                no = f"{PREFIX}:n:{target}:{sent_id}" + (f":{ENGLISH}" if english else "")  # the same No as the upload offer has: it asks about the Share URL
                db = self.cfg.db_channel or 0
                question = range_question_text if ranged else replace_question_text
                text = question(
                    name, ask, found, same, "\n".join(line for line in (extra, why) if line),
                    channel_link(db, same) if same is not None else "", [(number, channel_link(db, number)) for number in files[1:]],
                )
                await self._show(chat_id, msg_id, text, [[("✅ Yes, replace it", yes), ("❌ No", no)]])
                return
            extra = "ℹ️ It is posted already, but its data does not fit a button, so it cannot be replaced from here."
            why = ""
        text, rows = self._offer(name, target, sent_id, channel, "\n".join(line for line in (extra, why) if line), english)
        await self._show(chat_id, msg_id, text, rows)

    async def _same_file(self, name: str, posted: bool = True) -> Tuple[List[int], str]:
        """The second check: the files with this name (the same letters and digits) in the Database Channel - or with the other video
        extension, .mkv / .mp4 - (their message ids, newest first), looked for by the userbot.  ``([], "")`` when there is none, or no userbot is
        set up (nothing to say); ``([], a line)`` when the userbot could not look: ``posted`` (a post has the episode), the link is replaced then;
        otherwise it is not known whether the file is there.  The line says why."""
        userbot = self.userbot
        if not self._userbot_on():
            return [], ""
        try:
            return list(await asyncio.wait_for(userbot.find_same_name(self.cfg.db_channel, name), self.userbot_wait)), ""
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            why = f"it did not answer within {int(self.userbot_wait)} seconds"
        except UserbotError as exc:
            why = str(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("the userbot could not look in the Database Channel")
            why = f"{type(exc).__name__}: {exc}"
        then = "the link is replaced instead" if posted else "I do not know whether it is there already"
        return [], f"ℹ️ The userbot could not look for this file in the Database Channel, so {then}: {esc(clip(why, 300))}"

    async def _asked(self, ask: Ask, name: str) -> Tuple[Optional[Found], str]:
        """The check: ``(the post that has the episode or None, a line for the message that says why not, or what the channel post bot
        noted)``.  Checks wait for their turn: the channel post bot reads the channel for every one of them."""
        async with self._check_lock:
            flow = Flow(ref=secrets.token_hex(3), kind="check")
            self.flows[flow.ref] = flow  # before the notice goes out, so that no answer can come back too early
            try:
                try:
                    note = await self.client.send_message(
                        self.cfg.comm_chat,
                        check_notice_text(channel=ask.channel, title=ask.title, season=ask.season, episode=ask.episode, file=name, ref=flow.ref),
                        parse_mode=None, link_preview=False,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    log.warning("could not write in the communication chat: %s: %s", type(exc).__name__, exc)
                    return None, f"⚠️ I could not check whether this episode is already uploaded: I could not write in the communication chat ({_why(exc)})"
                flow.notice_id = _id_of(note) or 0
                verdict, reply = await self._answers(flow, _nothing, self.check_wait, ack_wait=self.check_ack_wait)
            finally:
                self.flows.pop(flow.ref, None)
        if verdict == "ok":
            found, said = read_check(reply)
            return found, (f"ℹ️ {esc(clip(said, 500))}" if said else "")
        why = {
            "fail": classify(reply)[1] or "No reason was given.",
            "down": f"The channel post bot did not answer within {int(self.check_ack_wait)} seconds (down?).",
            "silent": f"The channel post bot did not say what it found in {int(self.check_wait)} seconds.",
        }.get(verdict, "No reason was given.")
        return None, f"⚠️ I could not check whether this episode is already uploaded: {esc(clip(why, 400))}"

    async def on_callback(self, event: Any, parts: list) -> None:
        english = len(parts) > 3 and parts[1] in ("y", "n", "l") and parts[-1] == ENGLISH  # the upload of a file with English audio
        if english:
            parts = parts[:-1]
        action = parts[1] if len(parts) > 1 else ""
        if action in ("d", "dy", "dn", "x"):
            await self._on_delete(event, parts)
            return
        if action in ("l", "g", "z") or (action == "n" and len(parts) == 4):
            await self._on_link(event, parts, english)
            return
        if action in ("r", "rr"):
            await self._on_replace(event, parts)
            return
        if action in ("m", "w"):
            await self._on_swap(event, parts)
            return
        if action == "q":
            await self._on_notify(event, parts)
            return
        if action == "n":
            await event.answer()
            await event.edit("👍 Okay, it is not uploaded to the Database Channel.", buttons=None, parse_mode="html")
            return
        try:
            if action != "y" or len(parts) != 5:
                raise ValueError(parts)
            source_chat, source_id, channel = int(parts[2]), int(parts[3]), int(parts[4])
        except ValueError:
            await event.answer()
            return
        key = (event.chat_id, event.message_id)
        if key in self._busy:
            await event.answer("I'm already on it…")
            return
        self._busy.add(key)
        try:
            await event.answer()
            try:
                await event.edit(processing_text(""), buttons=None, parse_mode="html")
            except errors.MessageNotModifiedError:
                pass
        except BaseException:
            self._busy.discard(key)
            raise
        self._spawn(self._run(key, source_chat, source_id, channel or None, english))

    # --------------------------------------------------------------- the upload
    async def _run(self, key: Tuple[int, int], source_chat: int, source_id: int, channel: Optional[int], english: bool = False) -> None:
        chat_id, msg_id = key
        flow: Optional[Flow] = None
        name = ""
        try:
            msg = await self.client.get_messages(source_chat, ids=source_id)
            if msg is None or getattr(msg, "file", None) is None:
                await self._show(
                    chat_id, msg_id, "❌ <b>That episode is not there anymore</b>\nIt was deleted from the chat, so there is nothing to upload."
                )
                return
            name = getattr(msg.file, "name", None) or ""
            episode = episode_of(name)

            # ---- 1. the Database Channel
            try:
                copy = await self._copy(msg, source_chat, default_caption(name) if english and name else None)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("could not upload %s to the Database Channel: %s: %s", name, type(exc).__name__, exc)
                tail = f":{ENGLISH}" if english else ""
                retry = [[("🔁 Try again", f"{PREFIX}:y:{source_chat}:{source_id}:{channel or 0}{tail}"), ("✖ Close", "x:close")]]
                await self._show(
                    chat_id, msg_id,
                    f"❌ <b>The upload to the Database Channel failed</b>\n{_name(name)}\n{_why(exc)}\n"
                    "Check that the bot is an admin of the Database Channel and can post there.",
                    retry,
                )
                return
            if channel is None:
                await self._show(
                    chat_id, msg_id,
                    f"✅ <b>Uploaded to the Database Channel</b>\n{_name(name)}\nThis format has no Channel, so no post is made.",
                )
                return

            # ---- 2. the communication chat
            flow = Flow(ref=secrets.token_hex(3))
            self.flows[flow.ref] = flow  # before the notice goes out, so that no answer can come back too early
            uploaded = "✅ Uploaded to the Database Channel"
            await self._show(chat_id, msg_id, processing_text(name, uploaded, "⏳ Waiting for the channel post bot…"))
            try:
                note = await self.client.send_message(
                    self.cfg.comm_chat,
                    notice_text(episode=episode, channel=channel, file=name, post_id=_id_of(copy), ref=flow.ref),
                    parse_mode=None, link_preview=False,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("could not write in the communication chat: %s: %s", type(exc).__name__, exc)
                await self._show(
                    chat_id, msg_id,
                    f"⚠️ <b>Uploaded, but I could not write in the communication chat</b>\n{_name(name)}\n{_why(exc)}\n"
                    "Nothing was published. Is the bot a member of that chat?",
                )
                return
            flow.notice_id = _id_of(note) or 0

            # ---- 3. what the channel post bot says
            async def got_it() -> None:
                await self._show(chat_id, msg_id, processing_text(name, uploaded, "📥 The channel post bot got it and is publishing…"))

            rows = None
            verdict, reply = await self._answers(flow, got_it, self.result_wait)
            if verdict == "ok":
                text = published_text(name, reply, channel)
                post = post_message_id(reply)
                rows = delete_button(_id_of(copy) or 0, channel, post) if post else None  # no post id: nothing to delete later
            elif verdict == "fail":
                text = failed_text(name, classify(reply)[1])
            elif verdict == "down":
                text = down_text(name, self.ack_wait)
            else:
                text = silent_text(name, self.result_wait)
            await self._show(chat_id, msg_id, text, rows)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("the upload to the Database Channel went wrong")
            await self._show(chat_id, msg_id, f"❌ <b>Something went wrong</b>\n{_name(name)}\n{_why(exc)}")
        finally:
            self._busy.discard(key)
            if flow is not None:
                self.flows.pop(flow.ref, None)

    async def _copy(self, msg: Any, source_chat: int, caption: Optional[str] = None) -> Any:
        """The episode in the Database Channel, copied on Telegram's side: forwarded without the author, so nothing is downloaded or
        uploaded.  ``caption`` (html): the copy gets that one and not the caption the episode has (Telegram makes it as a copy with the new
        caption, which is as quick).  When Telegram refuses the forward (a chat that forbids forwarding), the file is sent again by its id."""
        if caption is not None:
            return await self.client.send_file(self.cfg.db_channel, msg, caption=caption, parse_mode="html")
        try:
            return await self.client.forward_messages(self.cfg.db_channel, msg.id, from_peer=source_chat, drop_author=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.info("forwarding to the Database Channel was refused (%s: %s); sending the file by its id", type(exc).__name__, exc)
        info = getattr(msg, "file", None)
        return await self.client.send_file(
            self.cfg.db_channel, (getattr(info, "id", "") or msg), caption=getattr(msg, "message", "") or "",
            formatting_entities=getattr(msg, "entities", None) or None, parse_mode=None,
        )

    async def _answers(self, flow: Flow, on_ack: Any, result_wait: float, ack_wait: Optional[float] = None) -> Tuple[str, str]:
        """Wait for the channel post bot: ``("ok" | "fail", its message)``, ``("down", "")`` when it never acknowledged the notice,
        ``("silent", "")`` when it acknowledged it but never said how it went in ``result_wait`` seconds.  ``on_ack()`` is awaited once,
        when the acknowledgement comes."""
        loop = asyncio.get_running_loop()
        acked = False
        deadline = loop.time() + (self.ack_wait if ack_wait is None else ack_wait)
        while True:
            try:
                kind, text = await asyncio.wait_for(flow.inbox.get(), timeout=max(0.01, deadline - loop.time()))
            except asyncio.TimeoutError:
                return ("silent" if acked else "down"), ""
            if kind != "ack":
                return kind, text
            if not acked:
                acked = True
                deadline = loop.time() + result_wait
                await on_ack()

    async def _show(self, chat_id: int, msg_id: int, text: str, rows: Optional[list] = None) -> None:
        try:
            await self.client.edit_message(
                chat_id, msg_id, text, buttons=panels.to_buttons(rows) if rows else None, parse_mode="html", link_preview=False
            )
        except errors.MessageNotModifiedError:
            pass
        except Exception as exc:  # noqa: BLE001
            log.warning("could not update the upload message: %s: %s", type(exc).__name__, exc)

    # ----------------------------------------------- replacing the link of a post that has the episode
    async def _on_replace(self, event: Any, parts: list) -> None:
        """Yes to "This episode is already uploaded in the channel" (``r``): upload the file and have the post's link replaced;
        Try again (``rr``) asks the channel post bot again, for a file that is uploaded already."""
        action = parts[1]
        try:
            if len(parts) != {"r": 6, "rr": 5}[action]:
                raise ValueError(parts)
            numbers = [int(x) for x in parts[2:]]
            first, channel, post = (numbers[1], numbers[2], numbers[3]) if action == "r" else (numbers[0], numbers[1], numbers[2])
            if first <= 0 or channel == 0 or post <= 0:
                raise ValueError(parts)
        except ValueError:
            await event.answer()
            return
        key = (event.chat_id, event.message_id)
        if key in self._busy:
            await event.answer("I'm already on it…")
            return
        self._busy.add(key)
        try:
            await event.answer()
            try:
                await event.edit(processing_text(""), buttons=None, parse_mode="html")
            except errors.MessageNotModifiedError:
                pass
        except BaseException:
            self._busy.discard(key)
            raise
        self._spawn(self._run_replace(key, *numbers) if action == "r" else self._run_again(key, *numbers))

    async def _run_replace(self, key: Tuple[int, int], source_chat: int, source_id: int, channel: int, post: int) -> None:
        chat_id, msg_id = key
        name = ""
        try:
            msg = await self.client.get_messages(source_chat, ids=source_id)
            if msg is None or getattr(msg, "file", None) is None:
                await self._show(chat_id, msg_id, "❌ <b>That episode is not there anymore</b>\nIt was deleted from the chat, so there is nothing to upload.")
                return
            name = getattr(msg.file, "name", None) or ""
            try:
                copy = await self.client.send_file(self.cfg.db_channel, msg, caption=default_caption(name), parse_mode="html")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("could not upload %s to the Database Channel: %s: %s", name, type(exc).__name__, exc)
                retry = [[("🔁 Try again", f"{PREFIX}:r:{source_chat}:{source_id}:{channel}:{post}"), ("✖ Close", "x:close")]]
                await self._show(
                    chat_id, msg_id,
                    f"❌ <b>The upload to the Database Channel failed</b>\n{_name(name)}\n{_why(exc)}\n"
                    "Check that the bot is an admin of the Database Channel and can post there.",
                    retry,
                )
                return
            await self._replace(chat_id, msg_id, name, _id_of(copy) or 0, channel, post)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("replacing the link of the post went wrong")
            await self._show(chat_id, msg_id, f"❌ <b>Something went wrong</b>\n{_name(name)}\n{_why(exc)}")
        finally:
            self._busy.discard(key)

    async def _run_again(self, key: Tuple[int, int], copy_id: int, channel: int, post: int) -> None:
        """Try again: the file is in the Database Channel already, only the channel post bot is asked again."""
        chat_id, msg_id = key
        try:
            copy = await self.client.get_messages(self.cfg.db_channel, ids=copy_id)
            if copy is None or getattr(copy, "file", None) is None:
                await self._show(chat_id, msg_id, "❌ <b>That file is not in the Database Channel anymore</b>\nIt was deleted there, so its link cannot be put on the post.")
                return
            await self._replace(chat_id, msg_id, getattr(copy.file, "name", None) or "", copy_id, channel, post)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("replacing the link of the post went wrong")
            await self._show(chat_id, msg_id, f"❌ <b>Something went wrong</b>\n{_why(exc)}")
        finally:
            self._busy.discard(key)

    async def _replace(self, chat_id: int, msg_id: int, name: str, copy_id: int, channel: int, post: int) -> None:
        """Have the channel post bot put the link of the copy (``copy_id`` in the Database Channel) on the post ``post`` of ``channel``, and
        show how it went."""
        done = "✅ Uploaded to the Database Channel"
        again = [[("🔁 Try again", f"{PREFIX}:rr:{copy_id}:{channel}:{post}"), ("✖ Close", "x:close")]]
        episode = episode_of(name)
        if not copy_id or not episode:
            why = "I do not know which post the file is in the Database Channel." if not copy_id else "The file name has no episode number."
            await self._show(chat_id, msg_id, f"⚠️ <b>Uploaded, but the link was not replaced</b>\n{_name(name)}\n{why}")
            return
        flow = Flow(ref=secrets.token_hex(3))
        self.flows[flow.ref] = flow  # before the notice goes out, so that no answer can come back too early
        try:
            await self._show(chat_id, msg_id, processing_text(name, done, "⏳ Waiting for the channel post bot…"))
            try:
                note = await self.client.send_message(
                    self.cfg.comm_chat,
                    replace_notice_text(channel=channel, message=post, episode=episode, file=name, post_id=copy_id, ref=flow.ref),
                    parse_mode=None, link_preview=False,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("could not write in the communication chat: %s: %s", type(exc).__name__, exc)
                await self._show(
                    chat_id, msg_id,
                    f"⚠️ <b>Uploaded, but I could not write in the communication chat</b>\n{_name(name)}\n{_why(exc)}\n"
                    "The post was not changed. Is the bot a member of that chat?",
                    again,
                )
                return
            flow.notice_id = _id_of(note) or 0

            async def got_it() -> None:
                await self._show(chat_id, msg_id, processing_text(name, done, "📥 The channel post bot got it and is replacing the link…"))

            verdict, reply = await self._answers(flow, got_it, self.result_wait)
        finally:
            self.flows.pop(flow.ref, None)
        rows = None
        if verdict == "ok":
            text = replaced_text(name, reply)
        elif verdict == "fail":
            text, rows = replace_failed_text(name, classify(reply)[1]), again
        elif verdict == "down":
            text, rows = replace_down_text(name, self.ack_wait), again
        else:
            text, rows = replace_silent_text(name, self.result_wait), again
        await self._show(chat_id, msg_id, text, rows)
        if verdict == "ok":
            await self._ask_notify(chat_id, msg_id, name, copy_id, channel, "l")

    # ----------------------------------------------- swapping the file of the Database Channel (both checks true)
    async def _on_swap(self, event: Any, parts: list) -> None:
        """Yes to "This episode is already uploaded in the channel" when the same file is in the Database Channel too (``m``); Try again is
        the same button.  ``w``: the episode is in a post of a range of episodes: the data names the channel, not the post, and the file gets the
        English-dub note."""
        note = parts[1] == "w"
        try:
            if len(parts) not in ((6,) if note else (5, 7)):
                raise ValueError(parts)
            source_chat, source_id, same, *rest = [int(x) for x in parts[2:]]
            channel, post = (rest[0], rest[1] if len(rest) > 1 else 0) if rest else (0, 0)
            if source_id <= 0 or same <= 0 or (rest and (channel == 0 or (post <= 0 and not note))):
                raise ValueError(parts)
        except ValueError:
            await event.answer()
            return
        key = (event.chat_id, event.message_id)
        if key in self._busy:
            await event.answer("I'm already on it…")
            return
        self._busy.add(key)
        try:
            await event.answer()
            try:
                await event.edit(processing_text(""), buttons=None, parse_mode="html")
            except errors.MessageNotModifiedError:
                pass
        except BaseException:
            self._busy.discard(key)
            raise
        self._spawn(self._run_swap(key, source_chat, source_id, same, channel, post, note))

    async def _run_swap(
        self, key: Tuple[int, int], source_chat: int, source_id: int, same: int, channel: int, post: int, note: bool = False
    ) -> None:
        """The file goes to the chat of the userbot account (the userbot has to find it there: a file belongs to one account), the userbot swaps
        it into every message of the Database Channel that has a file of this name (``same`` is the one that was asked about, the others are looked
        for again) with the default caption, newest first, and the helper message is deleted again.  A message that cannot be swapped is told, and
        the others are swapped all the same.

        ``note``: the episode is in a post of a range of episodes (``channel`` is the channel of the channel post bot, no post is known): the caption
        also has the English-dub note when this episode is not older than the one that has the note, and the files that had the note get their default
        caption back (``_move_note``).  The note is on one episode only, so these swaps go one after the other."""
        chat_id, msg_id = key
        name, user_id, helper_id = "", 0, None
        locked = False  # this swap holds the lock of the note
        again = swap_data(source_chat, source_id, same, channel, post, True) if note else (
            swap_data(source_chat, source_id, same, channel, post) if channel and post else f"{PREFIX}:m:{source_chat}:{source_id}:{same}"
        )
        rows = [[("🔁 Try again", again), ("✖ Close", "x:close")]]
        link = f"{PREFIX}:r:{source_chat}:{source_id}:{channel}:{post}"
        if channel and post and len(link.encode()) <= CALLBACK_MAX:
            rows.append([("📎 Replace the link instead", link)])  # the other way: upload the file as a new post and put its link on the post
        try:
            msg = await self.client.get_messages(source_chat, ids=source_id)
            if msg is None or getattr(msg, "file", None) is None:
                await self._show(chat_id, msg_id, "❌ <b>That episode is not there anymore</b>\nIt was deleted from the chat, so there is nothing to swap in.")
                return
            name = getattr(msg.file, "name", None) or ""
            userbot = self.userbot
            if userbot is None or not userbot.enabled:
                await self._show(chat_id, msg_id, swap_failed_text(name, "The userbot is not set up (USERBOT_SESSION is empty)."), rows)
                return
            ask: Optional[Ask] = None
            episode: Optional[int] = None
            holder: Optional[Holder] = None
            gets = False  # does this file get the note?
            if note:
                ask = ask_about(name, channel)
                episode = episode_number(ask.episode) if ask is not None else None
                if self._note_lock.locked():
                    await self._show(chat_id, msg_id, processing_text(name, "⏳ Another episode is being replaced first…"))
                await self._note_lock.acquire()
                locked = True
                holder = await self.notes.get(channel)
                gets = episode is not None and (holder is None or (ask.season, episode) >= holder.key)  # (the newest episode has it; an older one never takes it)
            await self._show(chat_id, msg_id, processing_text(name, "⏳ Sending the file to the userbot's chat…"))
            user_id = await asyncio.wait_for(userbot.account_id(), self.swap_wait)
            username = getattr(await self.client.get_me(), "username", None)
            if not username:
                raise UserbotError("This bot has no username, so the userbot cannot find its chat with it.")
            # Every message that has a file of this name: the question named the newest (``same``), one may have come or gone since.
            found = await asyncio.wait_for(userbot.find_same_name(self.cfg.db_channel, name), self.swap_wait)
            targets = sorted({same, *found}, reverse=True)
            token = f"dbu-{secrets.token_hex(4)}"
            try:
                helper_id = _id_of(await self.client.send_file(user_id, msg, caption=token, parse_mode=None, silent=True))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("could not send the file to the userbot account: %s: %s", type(exc).__name__, exc)
                raise UserbotError(
                    f"The bot could not send the file to the userbot account ({type(exc).__name__}: {exc}). "
                    "That account has to start this bot (/start) first."
                ) from exc
            caption = note_caption(default_caption(name), episode) if gets else default_caption(name)
            done: List[Tuple[int, str]] = []  # the messages that were swapped: (id, link)
            lost: List[Tuple[int, str]] = []  # ... of which Telegram took the buttons off
            failed: List[Tuple[int, str, str]] = []  # the messages that were not: (id, link, why)
            for number, message in enumerate(targets, 1):
                await self._show(chat_id, msg_id, processing_text(
                    name, "✅ The file is in the userbot's chat",
                    "⏳ The userbot is replacing the file…" if len(targets) == 1 else f"⏳ The userbot is replacing the files ({number} of {len(targets)})…",
                ))
                url = channel_link(self.cfg.db_channel or 0, message)
                try:
                    took = await asyncio.wait_for(
                        userbot.swap(self.cfg.db_channel, message, name=name, token=token, bot=username, caption=caption), self.swap_wait
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - with several files one that cannot be swapped does not stop the others
                    if len(targets) == 1:
                        raise  # (the one file: its failure is shown as it always was, below)
                    if isinstance(exc, asyncio.TimeoutError):
                        why = f"The userbot did not finish within {int(self.swap_wait)} seconds."
                    elif isinstance(exc, UserbotError):
                        why = str(exc)
                    else:
                        log.exception("swapping the file of message %s went wrong", message)
                        why = clip(f"{type(exc).__name__}: {exc}", 250)
                    failed.append((message, url, why))
                else:
                    done.append((message, url))
                    if took:
                        lost.append((message, url))
            lines = await self._move_note(channel, ask, episode, holder, gets, [number for number, _ in done]) if note and done else []
            if failed:
                await self._show(chat_id, msg_id, swap_some_text(name, done, failed, lost, lines), rows)
                return
            posted = bool(channel and post) or note
            how = "file name and English-dub note" if gets else "default caption"
            await self._show(
                chat_id, msg_id,
                swapped_text(name, done[0][0], done[0][1], bool(lost), posted, how, lines) if len(done) == 1
                else swapped_many_text(name, done, lost, posted, how, lines),
            )
            if posted:  # (without a post that has the episode there is nobody to tell; after a failure the files are not all the new ones yet)
                await self._ask_notify(chat_id, msg_id, name, done[0][0], channel, "s")
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            await self._show(chat_id, msg_id, swap_failed_text(name, f"The userbot did not finish within {int(self.swap_wait)} seconds."), rows)
        except UserbotError as exc:
            await self._show(chat_id, msg_id, swap_failed_text(name, str(exc)), rows)
        except Exception as exc:  # noqa: BLE001
            log.exception("swapping the file went wrong")
            await self._show(chat_id, msg_id, f"❌ <b>Something went wrong</b>\n{_name(name)}\n{_why(exc)}", rows)
        finally:
            self._busy.discard(key)
            if locked:
                self._note_lock.release()
            if helper_id:
                try:
                    await self.client.delete_messages(user_id, [helper_id])
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - at worst a message is left in the chat of the helper account
                    log.info("could not delete the helper message in the chat of the userbot: %s: %s", type(exc).__name__, exc)

    async def _move_note(
        self, channel: int, ask: Optional[Ask], episode: Optional[int], holder: Optional[Holder], gets: bool, done: List[int]
    ) -> List[str]:
        """After files were swapped for an episode that is in a post of a range of episodes: put the English-dub note where it belongs, and tell it
        in lines for the result.  ``done``: the messages of the Database Channel that were swapped; ``holder``: where the note was, ``gets``: this
        episode is not older than the one that had it, so the files just swapped have the note now.  Then the files that had it before get their
        default caption back (the ones that could not be cleaned are remembered and tried again the next time) and where the note is, is saved.
        An older episode changes nothing: its files have the default caption, and the note stays where it was."""
        db = self.cfg.db_channel or 0
        if ask is None or episode is None:
            return ["⚠️ I could not read the episode number from the file name, so the file has its default caption and no English-dub note."]
        if not gets and holder is not None:
            return [f"📝 The English-dub note stays on {_holder_text(holder, ask, db)}: this episode is older, so its file has the default caption."]
        same_episode = holder is not None and holder.key == (ask.season, episode)
        keep: List[int] = []  # the other files of this very episode: they keep the note
        clean: List[int] = []  # the files that have it, or may have it, and are not the episode now
        if holder is not None:
            keep = [n for n in holder.messages if n not in done] if same_episode else []
            clean = [n for n in ([] if same_episode else holder.messages) + holder.stale if n not in done]
        stale: List[int] = []  # ... of which the note could not be taken off
        problems: List[str] = []
        left: List[Tuple[int, str]] = []  # the ones that had no note any more
        lost: List[Tuple[int, str]] = []  # ... and the ones Telegram took the buttons off
        for number in clean:
            url = channel_link(db, number)
            try:
                changed, took = await asyncio.wait_for(
                    self.userbot.restore_caption(self.cfg.db_channel, number, caption_for=default_caption, marker=NOTE_MARKER), self.swap_wait
                )
            except asyncio.CancelledError:
                raise
            except MessageGone:
                continue  # it is not there any more: nothing to clean up
            except Exception as exc:  # noqa: BLE001 - one that cannot be cleaned does not stop the others
                if isinstance(exc, asyncio.TimeoutError):
                    why = f"the userbot did not finish within {int(self.swap_wait)} seconds"
                elif isinstance(exc, UserbotError):
                    why = str(exc)
                else:
                    log.exception("taking the English-dub note off message %s went wrong", number)
                    why = f"{type(exc).__name__}: {exc}"
                stale.append(number)
                problems.append(f"⚠️ The English-dub note could not be taken off {_message_ref(number, url)}: {esc(clip(why, 250))}")
            else:
                if not changed:
                    left.append((number, url))
                elif took:
                    lost.append((number, url))
        if holder is None:
            lines = ["📝 This episode has the English-dub note now."]
        elif same_episode:
            lines = ["📝 The English-dub note stays on this episode."]
        else:
            lines = [f"📝 The English-dub note moved here from {_holder_text(holder, ask, db)}."]
        if left:
            lines.append(f"ℹ️ {_message_refs(left)} had no English-dub note any more, so the caption was left as it is.")
        if lost:
            lines.append(_took_buttons_off(lost))
        unsaved: List[str] = []
        try:
            await self.notes.put(channel, Holder(ask.season, episode, sorted({*done, *keep}, reverse=True), sorted(set(stale), reverse=True)))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the swap is done: only the next one may not find the file that has the note
            log.exception("saving where the English-dub note is went wrong")
            unsaved.append(f"⚠️ I could not save where the English-dub note is ({_why(exc)}): the next replacement may not find the file that has it.")
        more = [f"⚠️ … and {len(problems) - 3} more message{'' if len(problems) == 4 else 's'} could not be cleaned up."] if len(problems) > 3 else []
        return lines + problems[:3] + more + unsaved

    # ------------------------------------------------------- telling the subscribers
    async def _ask_notify(self, chat_id: int, shown: int, name: str, message: int, channel: int, kind: str) -> None:
        """After a replacement: ask, in a message of its own under the result (``shown``), whether the channel's subscribers are told.  The data of
        the buttons is all ``_on_notify`` needs.  Whatever goes wrong here, the replacement is done and shown: nothing is raised."""
        ask = ask_about(name, channel)  # (the details of the episode: this is the question of a file that has a title and an episode)
        yes, no = notify_data("y", message, channel, kind), notify_data("n", message, channel, kind)
        if ask is None or message <= 0 or max(len(yes.encode()), len(no.encode())) > CALLBACK_MAX:
            return
        try:
            await self.client.send_message(
                chat_id, notify_question_text(name, ask), buttons=panels.to_buttons([[("✅ Yes, notify them", yes), ("❌ No", no)]]),
                parse_mode="html", link_preview=False, reply_to=shown,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("could not ask whether to notify the subscribers: %s: %s", type(exc).__name__, exc)

    async def _on_notify(self, event: Any, parts: list) -> None:
        """"Notify the channel's subscribers?" (``q``): Yes (``y``) has the channel post bot post the notice; No (``n``) tells nobody - after a swap
        the channel post bot hears about it as well (it deletes the channel's earlier notice), after a replaced link it knew already.  Try again
        is the same button."""
        try:
            if len(parts) != 6 or parts[2] not in ("y", "n") or parts[5] not in ("l", "s"):
                raise ValueError(parts)
            message, channel = int(parts[3]), int(parts[4])
            if message <= 0 or channel == 0:
                raise ValueError(parts)
        except ValueError:
            await event.answer()
            return
        yes, kind = parts[2] == "y", parts[5]
        if not yes and kind == "l":  # nothing to tell: the channel post bot deleted the earlier notice when it replaced the link
            await event.answer()
            await event.edit(quiet_text(), buttons=None, parse_mode="html")
            return
        key = (event.chat_id, event.message_id)
        if key in self._busy:
            await event.answer("I'm already on it…")
            return
        self._busy.add(key)
        try:
            await event.answer()
            try:
                await event.edit(processing_text(""), buttons=None, parse_mode="html")
            except errors.MessageNotModifiedError:
                pass
        except BaseException:
            self._busy.discard(key)
            raise
        self._spawn(self._run_notify(key, yes, message, channel, kind))

    async def _run_notify(self, key: Tuple[int, int], yes: bool, message: int, channel: int, kind: str) -> None:
        """Tell the channel post bot which episode of which channel was replaced (the title, the season and the episode of the file of ``message``
        in the Database Channel) and whether to post the notice, and show how it went."""
        chat_id, msg_id = key
        name = ""
        flow: Optional[Flow] = None
        again = [[("🔁 Try again", notify_data("y" if yes else "n", message, channel, kind)), ("✖ Close", "x:close")]]
        try:
            msg = await self.client.get_messages(self.cfg.db_channel, ids=message)
            if msg is None or getattr(msg, "file", None) is None:
                await self._show(
                    chat_id, msg_id, "❌ <b>That file is not in the Database Channel anymore</b>\nIt was deleted there, so I cannot tell which episode it is."
                )
                return
            name = getattr(msg.file, "name", None) or ""
            ask = ask_about(name, channel)
            if ask is None:
                await self._show(
                    chat_id, msg_id,
                    "\n".join(
                        line for line in ["⚠️ <b>The subscribers were not notified</b>", _name(name), "I cannot tell the title and the episode number from the file name."] if line
                    ),
                )
                return
            flow = Flow(ref=secrets.token_hex(3))
            self.flows[flow.ref] = flow  # before the notice goes out, so that no answer can come back too early
            await self._show(chat_id, msg_id, processing_text(name, "⏳ Waiting for the channel post bot…"))
            try:
                note = await self.client.send_message(
                    self.cfg.comm_chat,
                    announce_notice_text(channel=channel, title=ask.title, season=ask.season, episode=ask.episode, notify=yes, file=name, ref=flow.ref),
                    parse_mode=None, link_preview=False,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("could not write in the communication chat: %s: %s", type(exc).__name__, exc)
                await self._show(
                    chat_id, msg_id,
                    f"⚠️ <b>I could not write in the communication chat</b>\n{_name(name)}\n{_why(exc)}\nNobody was told. Is the bot a member of that chat?",
                    again,
                )
                return
            flow.notice_id = _id_of(note) or 0

            async def got_it() -> None:
                doing = "looking for the post of the episode…" if yes else "deleting the channel's earlier notice…"
                await self._show(chat_id, msg_id, processing_text(name, f"📥 The channel post bot got it and is {doing}"))

            verdict, reply = await self._answers(flow, got_it, self.announce_wait)
            rows = None
            if verdict == "ok":
                text = notified_text(name, reply) if yes else quiet_text(name, reply)
            elif verdict == "fail":
                text, rows = notify_failed_text(name, classify(reply)[1], yes), again
            elif verdict == "down":
                text, rows = notify_down_text(name, self.ack_wait, yes), again
            else:
                text, rows = notify_silent_text(name, self.announce_wait, yes), again
            await self._show(chat_id, msg_id, text, rows)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("telling the subscribers went wrong")
            await self._show(chat_id, msg_id, "\n".join(line for line in ["❌ <b>Something went wrong</b>", _name(name), _why(exc)] if line), again)
        finally:
            self._busy.discard(key)
            if flow is not None:
                self.flows.pop(flow.ref, None)

    # ------------------------------------------------------- only the Share URL
    async def _on_link(self, event: Any, parts: list, english: bool = False) -> None:
        """No to the upload offer asks about the link only (``n``); Yes (``l``) uploads and returns it; ``g`` looks for it again."""
        action = parts[1]
        if action == "z":
            await event.answer()
            await event.edit("👍 Okay, it is not uploaded to the Database Channel.", buttons=None, parse_mode="html")
            return
        try:
            if len(parts) != {"n": 4, "l": 4, "g": 3}[action]:
                raise ValueError(parts)
            numbers = [int(x) for x in parts[2:]]
            if action != "g" and numbers[1] <= 0:
                raise ValueError(parts)
        except ValueError:
            await event.answer()
            return
        if action == "n":
            await event.answer()
            yes = [[("✅ Yes", f"{PREFIX}:l:{numbers[0]}:{numbers[1]}" + (f":{ENGLISH}" if english else "")), ("❌ No", f"{PREFIX}:z")]]
            await event.edit(link_question_text(), buttons=panels.to_buttons(yes), parse_mode="html", link_preview=False)
            return
        key = (event.chat_id, event.message_id)
        if key in self._busy:
            await event.answer("I'm already on it…")
            return
        self._busy.add(key)
        try:
            await event.answer()
            try:
                await event.edit(processing_text(""), buttons=None, parse_mode="html")
            except errors.MessageNotModifiedError:
                pass
        except BaseException:
            self._busy.discard(key)
            raise
        self._spawn(self._run_link(key, *numbers, english=english) if action == "l" else self._run_url(key, numbers[0]))

    async def _run_link(self, key: Tuple[int, int], source_chat: int, source_id: int, english: bool = False) -> None:
        chat_id, msg_id = key
        name = ""
        try:
            msg = await self.client.get_messages(source_chat, ids=source_id)
            if msg is None or getattr(msg, "file", None) is None:
                await self._show(chat_id, msg_id, "❌ <b>That episode is not there anymore</b>\nIt was deleted from the chat, so there is nothing to upload.")
                return
            name = getattr(msg.file, "name", None) or ""
            try:
                copy = await self._copy(msg, source_chat, default_caption(name) if english and name else None)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("could not upload %s to the Database Channel: %s: %s", name, type(exc).__name__, exc)
                retry = [[("🔁 Try again", f"{PREFIX}:l:{source_chat}:{source_id}" + (f":{ENGLISH}" if english else "")), ("✖ Close", "x:close")]]
                await self._show(
                    chat_id, msg_id,
                    f"❌ <b>The upload to the Database Channel failed</b>\n{_name(name)}\n{_why(exc)}\n"
                    "Check that the bot is an admin of the Database Channel and can post there.",
                    retry,
                )
                return
            await self._url(chat_id, msg_id, name, _id_of(copy) or 0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("getting the share url went wrong")
            await self._show(chat_id, msg_id, f"❌ <b>Something went wrong</b>\n{_name(name)}\n{_why(exc)}")
        finally:
            self._busy.discard(key)

    async def _run_url(self, key: Tuple[int, int], copy_id: int) -> None:
        try:
            await self._url(key[0], key[1], "", copy_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("getting the share url went wrong")
            await self._show(key[0], key[1], f"❌ <b>Something went wrong</b>\n{_why(exc)}")
        finally:
            self._busy.discard(key)

    async def _url(self, chat_id: int, msg_id: int, name: str, copy_id: int) -> None:
        """The Share URL of the copy: looked for here first, and when this bot cannot see it, the channel post bot (whose userbot can) is asked."""
        done = "✅ Uploaded to the Database Channel" if name else ""
        again = [[("🔁 Look for the URL again", f"{PREFIX}:g:{copy_id}"), ("✖ Close", "x:close")]]
        if not copy_id:
            await self._show(chat_id, msg_id, f"⚠️ <b>Uploaded, but I do not know which post it is</b>\n{_name(name)}\nLook for the Share URL in the Database Channel.")
            return
        await self._show(chat_id, msg_id, processing_text(name, done, "⏳ Waiting for the Share URL button…"))
        url = await self._bot_url(copy_id)
        if not url:
            flow = Flow(ref=secrets.token_hex(3))
            self.flows[flow.ref] = flow
            try:
                try:
                    note = await self.client.send_message(
                        self.cfg.comm_chat, link_notice_text(post_id=copy_id, ref=flow.ref), parse_mode=None, link_preview=False
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    await self._show(
                        chat_id, msg_id,
                        f"⚠️ <b>I could not see the Share URL, and could not write in the communication chat</b>\n{_name(name)}\n{_why(exc)}", again,
                    )
                    return
                flow.notice_id = _id_of(note) or 0

                async def got_it() -> None:
                    await self._show(chat_id, msg_id, processing_text(name, done, "📥 The channel post bot is looking for the Share URL…"))

                await self._show(chat_id, msg_id, processing_text(name, done, "⏳ Asking the channel post bot (its userbot can see it)…"))
                verdict, reply = await self._answers(flow, got_it, self.delete_wait)
            finally:
                self.flows.pop(flow.ref, None)
            if verdict == "ok":
                url = line_of("url", reply)
            if not url:
                why = {
                    "fail": classify(reply)[1], "down": f"The channel post bot did not answer within {int(self.ack_wait)} seconds (down?).",
                    "silent": "The channel post bot did not say how it went.", "ok": "The channel post bot sent no link.",
                }[verdict]
                await self._show(
                    chat_id, msg_id,
                    f"⚠️ <b>Uploaded, but no Share URL</b>\n{_name(name)}\n{esc(clip(why or 'No reason was given.', 500))}", again,
                )
                return
        await self._show(chat_id, msg_id, link_text(name, url))

    async def _bot_url(self, copy_id: int) -> str:
        """Look at the copy for its Share URL button for ``link_wait`` seconds (the file store adds it a few seconds after the post)."""
        loop = asyncio.get_running_loop()
        end = loop.time() + self.link_wait
        while True:
            try:
                url = share_link(await self.client.get_messages(self.cfg.db_channel, ids=copy_id))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.info("could not read the copy in the Database Channel: %s: %s", type(exc).__name__, exc)
                return ""  # this bot cannot read it: no use waiting, the channel post bot is asked
            if url or loop.time() >= end:
                return url
            await asyncio.sleep(self.link_poll)

    # ------------------------------------------------------- deleting what was published
    async def _on_delete(self, event: Any, parts: list) -> None:
        """The buttons of a published post: 🗑 Delete post (``d``), Yes (``dy``), No (``dn``); ``x`` is the "🗑 Post deleted" note an
        earlier version left on the message of a deleted post: it has nothing to do, so pressing it just removes it."""
        action = parts[1]
        if action == "x":
            await event.answer("This post is already deleted.")
            await self._mark_deleted(event.chat_id, event.message_id)
            return
        if action == "dn":
            await event.answer("Okay, nothing is deleted.")
            await self._close(event)
            return
        try:
            if len(parts) != (5 if action == "d" else 6):
                raise ValueError(parts)
            copy_id, channel, post = int(parts[2]), int(parts[3]), int(parts[4])
            shown = int(parts[5]) if action == "dy" else event.message_id  # the message of the post, whose button this is
            if copy_id < 0 or post <= 0 or channel == 0:
                raise ValueError(parts)
        except ValueError:
            await event.answer()
            return
        if action == "d":  # ask first, in a message of its own: the post's message stays as it is
            await event.answer()
            yes = f"{PREFIX}:dy:{copy_id}:{channel}:{post}:{shown}"
            await self.client.send_message(
                event.chat_id, confirm_text(channel), buttons=panels.to_buttons([[("✅ Yes, delete it", yes), ("❌ No", f"{PREFIX}:dn")]]),
                parse_mode="html", link_preview=False, reply_to=shown,
            )
            return
        key = (event.chat_id, event.message_id)
        if key in self._busy:
            await event.answer("I'm already on it…")
            return
        self._busy.add(key)
        try:
            await event.answer()
            try:
                await event.edit(deleting_text(), buttons=None, parse_mode="html")
            except errors.MessageNotModifiedError:
                pass
        except BaseException:
            self._busy.discard(key)
            raise
        self._spawn(self._delete(key, copy_id, channel, post, shown))

    @staticmethod
    async def _close(event: Any) -> None:
        try:
            await event.delete()
        except Exception:  # noqa: BLE001 - Telegram refuses to delete messages older than 48 hours
            try:
                await event.edit("Closed.", buttons=None)
            except Exception:  # noqa: BLE001
                pass

    async def _delete(self, key: Tuple[int, int], copy_id: int, channel: int, post: int, shown: int) -> None:
        """Have the channel post bot delete the post, and when it says it is gone, delete the copy in the Database Channel."""
        chat_id, msg_id = key
        flow: Optional[Flow] = None
        again = [[("🔁 Try again", f"{PREFIX}:dy:{copy_id}:{channel}:{post}:{shown}"), ("✖ Close", f"{PREFIX}:dn")]]
        try:
            flow = Flow(ref=secrets.token_hex(3))
            self.flows[flow.ref] = flow  # before the notice goes out, so that no answer can come back too early
            await self._show(chat_id, msg_id, deleting_text("⏳ Waiting for the channel post bot…"))
            try:
                note = await self.client.send_message(
                    self.cfg.comm_chat, delete_notice_text(channel=channel, message=post, ref=flow.ref), parse_mode=None, link_preview=False
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("could not write in the communication chat: %s: %s", type(exc).__name__, exc)
                await self._show(
                    chat_id, msg_id,
                    f"⚠️ <b>I could not write in the communication chat</b>\n{_why(exc)}\nNothing was deleted. Is the bot a member of that chat?",
                    again,
                )
                return
            flow.notice_id = _id_of(note) or 0

            async def got_it() -> None:
                await self._show(chat_id, msg_id, deleting_text("📥 The channel post bot got it and is deleting the post…"))

            rows = again
            verdict, reply = await self._answers(flow, got_it, self.delete_wait)
            if verdict == "ok":
                problem = await self._delete_copy(copy_id)
                if problem is None:
                    text, rows = deleted_text(reply, bool(copy_id)), None
                    await self._mark_deleted(chat_id, shown)
                else:
                    text = copy_kept_text(problem)
            elif verdict == "fail":
                text = delete_failed_text(classify(reply)[1])
            elif verdict == "down":
                text = delete_down_text(self.ack_wait)
            else:
                text = delete_silent_text(self.delete_wait)
            await self._show(chat_id, msg_id, text, rows)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("deleting the published post went wrong")
            await self._show(chat_id, msg_id, f"❌ <b>Something went wrong</b>\n{_why(exc)}", again)
        finally:
            self._busy.discard(key)
            if flow is not None:
                self.flows.pop(flow.ref, None)

    async def _delete_copy(self, copy_id: int) -> Optional[str]:
        """Delete the episode's copy in the Database Channel: ``None`` when it is gone (it also counts when it was gone already),
        else why not, as text for the message."""
        if not copy_id:
            return None
        try:
            await self.client.delete_messages(self.cfg.db_channel, [copy_id])
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("could not delete message %s of the Database Channel: %s: %s", copy_id, type(exc).__name__, exc)
            return clip(f"{type(exc).__name__}: {exc}", 250)
        return None

    async def _mark_deleted(self, chat_id: int, msg_id: int) -> None:
        """The message of the post keeps its text and loses its Delete button: the post is gone, so there is nothing left to press."""
        try:
            await self.client.edit_message(chat_id, msg_id, buttons=None)
        except errors.MessageNotModifiedError:
            pass
        except Exception as exc:  # noqa: BLE001
            log.warning("could not remove the button of the post message: %s: %s", type(exc).__name__, exc)

    # ------------------------------------------------- the channel post bot's answers
    async def on_chat_message(self, event: Any) -> None:
        """A message of the channel post bot in the communication chat."""
        try:
            if getattr(event, "chat_id", None) != self.cfg.comm_chat or getattr(event, "sender_id", None) != self.cfg.post_bot_id:
                return  # (the event filter does this already)
            text = getattr(event, "raw_text", None) or ""
            kind = classify(text)[0]
            if kind == "other":
                return
            flow = self._flow_for(event, text)
            if flow is not None and (kind != "ok" or (flow.kind == "check") == bool(_CHECKED.search(text))):
                flow.inbox.put_nowait((kind, text))
        except Exception:  # noqa: BLE001
            log.exception("could not read a message in the communication chat")

    def _flow_for(self, event: Any, text: str) -> Optional[Flow]:
        """The upload an answer belongs to: the one whose Ref it repeats, or whose notice it replies to."""
        ref = line_of("ref", text)
        if ref and ref in self.flows:
            return self.flows[ref]
        target = reply_target(event)
        if target:
            return next((f for f in self.flows.values() if f.notice_id == target), None)
        if len(self.flows) == 1:  # a plain message, and only one upload waiting for an answer
            return next(iter(self.flows.values()))
        return None

    # ---------------------------------------------------------------- plumbing
    def _spawn(self, coro: Any) -> "asyncio.Future[Any]":
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def idle(self) -> None:
        """Wait until no upload is under way (the tests use this)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
            await asyncio.sleep(0)  # (a task that is done leaves the set by a callback, which needs the loop's turn: gather of done tasks gives none)

    async def shutdown(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)
        self._tasks.clear()
        if self.userbot is not None:
            try:
                await self.userbot.close()
            except Exception:  # noqa: BLE001
                log.debug("the userbot did not close cleanly", exc_info=True)


def make_userbot(cfg: Config) -> Any:
    """The userbot of USERBOT_SESSION; ``None`` when there is none, or when Telethon is not installed."""
    if not cfg.userbot_session:
        return None
    try:
        from .userbot import Userbot
    except ImportError:
        log.error("USERBOT_SESSION is set, but Telethon is not installed (pip install Telethon): the userbot is off")
        return None
    return Userbot(cfg)


async def _nothing() -> None:
    return None


def _id_of(sent: Any) -> Optional[int]:
    if isinstance(sent, (list, tuple)):
        sent = sent[0] if sent else None
    value = getattr(sent, "id", None)
    return value if isinstance(value, int) else None
