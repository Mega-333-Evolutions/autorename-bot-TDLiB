"""The English-dub note of a channel whose episodes are posted in ranges.

Some channels do not post an episode at a time but a whole range ("Episodes 361 to 380", one button for the range).  Of such a series only
the first episodes may be dubbed in English; the rest are Japanese with English subtitles.  When the owner replaces an episode that sits in
such a post, its file in the Database Channel gets - under its name, all in bold - a note: "Only 1155 episodes are available in English dub
as of now ...".  The note is on the newest replaced episode only: the file that had it gets its default caption back (its name in bold).

This module has the words of the note (``DUB_NOTE``: change them here) and where the note is now, for each channel of the channel post bot: the
episode, and the messages of the Database Channel that are its files.  That is kept in the database of this bot (the table of settings), so
that a restart does not lose it; without a database it is kept in memory.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .utils import esc

DUB_NOTE = (
    "Only {episode} episodes are available in English dub as of now. When new English-dubbed episodes come out, they will be uploaded.\n\n"
    "The below 👇 episodes are Japanese with English sub"
)
NOTE_MARKER = DUB_NOTE.split("{episode}", 1)[1].split(".", 1)[0].strip()  # what every caption that has the note says: "episodes are available in English dub as of now"
KEY = "dubnote:"  # the key of the table of settings: dubnote:<channel of the channel post bot>


def episode_number(text: Optional[str]) -> Optional[int]:
    """The number of an episode as the file name has it ("08", "1155"); ``None`` when it is not a plain number."""
    return int(text) if text and text.isdecimal() else None


def note_html(episode: int) -> str:
    """The note for an episode, in bold (HTML)."""
    return f"<b>{esc(DUB_NOTE.format(episode=episode))}</b>"


def note_caption(base: str, episode: int) -> str:
    """The caption ``base`` (HTML: the name in bold) with the note under it, a blank line between."""
    return f"{base}\n\n{note_html(episode)}"


@dataclass
class Holder:
    """Where the note is: the episode (of a season) whose files have it, and the messages of the Database Channel that are those files.
    ``stale``: messages of earlier episodes the note could not be taken off yet; it is tried again the next time."""

    season: int
    episode: int
    messages: List[int] = field(default_factory=list)  # newest first
    stale: List[int] = field(default_factory=list)

    @property
    def key(self) -> Tuple[int, int]:
        """What tells which of two episodes is the newer one."""
        return self.season, self.episode


def encode(holder: Holder) -> str:
    return json.dumps({"season": holder.season, "episode": holder.episode, "messages": holder.messages, "stale": holder.stale})


def decode(raw: Optional[str]) -> Optional[Holder]:
    """What ``encode`` made, back; ``None`` for nothing or something that makes no sense (a row that was written by hand, say)."""
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return Holder(int(data["season"]), int(data["episode"]), [int(x) for x in data.get("messages") or []], [int(x) for x in data.get("stale") or []])
    except (ValueError, TypeError, KeyError):
        return None


class Notes:
    """Where the note is, for each channel (``get`` / ``put``)."""

    def __init__(self, db: Any = None):
        self.db = db
        self._memory: Dict[int, str] = {}

    async def get(self, channel: int) -> Optional[Holder]:
        raw = await self.db.kv_get(f"{KEY}{channel}") if self.db is not None else self._memory.get(channel)
        return decode(raw)

    async def put(self, channel: int, holder: Holder) -> None:
        if self.db is not None:
            await self.db.kv_set(f"{KEY}{channel}", encode(holder))
        else:
            self._memory[channel] = encode(holder)
