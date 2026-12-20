"""The small report after a manually renamed episode (English audio, Japanese audio, English subtitles) and the offer for the
Database Channel that comes after it."""
import asyncio
import itertools
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from bot import app as app_module
from bot import media, panels
from bot.app import App
from bot.config import load_config
from bot.db import Database
from bot.media import MediaError, MediaInfo, Stream, track_flags
from bot.pipeline import Result
from bot.queue import Job

from .appkit import ADMIN_CFG, GUEST, OWNER, click, env_for
from .conftest import needs_ffmpeg, run
from .tgfakes import FakeClient, FakeMessage, document_message, flat_buttons, make_file

DB = -1002000000001  # the Database Channel
COMM = -1003000000002  # the communication chat
SHOW = -1004000000003  # the channel the format publishes in
NAME = "[S01E05] Tokyo Revengers [1080p].mkv"
SENT = 555  # the id of the episode that was sent
JOB_MSG = 40  # the id of the message the user sent the file in


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def audio(lang="", title=""):
    return Stream(index=1, kind="audio", codec="aac", lang=lang, title=title, channels=2)


def sub(lang="", title="", forced=False):
    return Stream(index=2, kind="subtitle", codec="subrip", lang=lang, title=title, forced=forced)


def info_of(*streams):
    return MediaInfo(streams=[Stream(index=0, kind="video", codec="h264", width=1280, height=720), *streams])


ALL = [audio("eng"), audio("jpn"), sub("eng")]


def report_lines(text):
    return [line for line in text.splitlines() if line.endswith(("✅Yes", "❌No"))]


def expected_lines(eng_audio, jpn_audio, eng_subs):
    word = lambda has: "✅Yes" if has else "❌No"  # noqa: E731
    return [f"English Audio: {word(eng_audio)}", f"Japanese Audio: {word(jpn_audio)}", f"English Subtitles: {word(eng_subs)}"]


# ---------------------------------------------------------------------------
# which tracks count
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("streams, expected", [
    ([audio("eng"), audio("jpn"), sub("eng")], (True, True, True)),
    ([audio("jpn")], (False, True, False)),
    ([audio("eng")], (True, False, False)),
    ([], (False, False, False)),
    # subtitles in other languages are subtitles, but not English ones
    ([audio("jpn"), sub("spa"), sub("fre"), sub("ger"), sub("por")], (False, True, False)),
    ([audio("eng"), audio("jpn"), sub("jpn")], (True, True, False)),
    ([audio("jpn"), sub("hin"), sub("ara"), sub("ind")], (False, True, False)),
    # one English subtitle track among others is enough
    ([audio("jpn"), sub("spa"), sub("eng"), sub("fre")], (False, True, True)),
    # an English audio track is no subtitle, and English subtitles are no English audio
    ([audio("eng")], (True, False, False)),
    ([audio("jpn"), sub("eng")], (False, True, True)),
    ([audio("eng"), sub("jpn")], (True, False, False)),
    # codes with a region, codes of two and of three letters
    ([audio("en-US"), audio("ja"), sub("en-GB")], (True, True, True)),
    ([audio("en"), audio("jpn"), sub("en")], (True, True, True)),
    # no tag (or none that tells): the name in the title does
    ([audio("", "English [Dub]"), audio("und", "Japanese"), sub("", "English")], (True, True, True)),
    ([audio("und", "Original"), sub("und", "Subs")], (False, False, False)),
    ([audio("und"), sub("und")], (False, False, False)),
    ([audio("und", "Japanese"), sub("und", "Spanish")], (False, True, False)),
    # the tag decides when there is one
    ([sub("jpn", "English")], (False, False, False)),
    ([sub("eng", "Spanish")], (False, False, True)),
    ([sub("spa", "English subtitles")], (False, False, False)),
    # a "Signs & Songs" track is not English subtitles: it only holds the on-screen text and the songs, not the dialogue
    ([sub("eng", "Signs & Songs", forced=True)], (False, False, False)),
    ([audio("jpn"), sub("eng", "Signs & Songs")], (False, True, False)),
    ([audio("jpn"), sub("eng", "Signs and Songs"), sub("eng", "Signs/Songs"), sub("en", "signs + songs")], (False, True, False)),
    ([sub("eng", "English (Signs & Songs)")], (False, False, False)),
    ([sub("eng", "Songs & Signs"), sub("eng", "S&S"), sub("eng", "Signs&Songs"), sub("eng", "Sign & Song")], (False, False, False)),
    ([sub("eng", "Signs n Songs"), sub("eng", "Signs, Songs"), sub("eng", "Signs\\Songs"), sub("eng", "Signs Songs")], (False, False, False)),
    # ... but the full English track next to it is
    ([audio("jpn"), sub("eng", "Signs & Songs"), sub("eng", "English")], (False, True, True)),
    ([audio("jpn"), sub("eng", "Full subtitles"), sub("eng", "Signs & Songs")], (False, True, True)),
    ([audio("jpn"), sub("eng"), sub("eng", "Signs & Songs")], (False, True, True)),
    # names that only look like it
    ([sub("eng", "Design & Songs")], (False, False, True)),
    ([sub("eng", "Signs")], (False, False, True)),
    ([sub("eng", "Songs")], (False, False, True)),
    ([sub("eng", "Signs & Songstress")], (False, False, True)),
    ([sub("eng", "S&Sub")], (False, False, True)),
    # the rule is about subtitles: an audio track is read by its language only
    ([audio("eng", "Signs & Songs")], (True, False, False)),
])
def test_what_a_file_has(streams, expected):
    assert track_flags(info_of(*streams)) == expected


def test_only_audio_and_subtitle_tracks_count():
    other = [Stream(index=n, kind=kind, lang=lang) for n, (kind, lang) in enumerate(
        [("video", "eng"), ("video", "jpn"), ("attachment", "eng"), ("data", "jpn"), ("attachment", "jpn")]
    )]
    assert track_flags(MediaInfo(streams=other)) == (False, False, False)


# ---------------------------------------------------------------------------
# the text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flags", list(itertools.product([True, False], repeat=3)))
def test_the_report_has_the_three_lines_in_order(flags):
    text = panels.track_report_text(NAME, flags)
    assert report_lines(text) == expected_lines(*flags)
    assert NAME in text


def test_a_file_that_could_not_be_read_gets_no_yes_or_no():
    text = panels.track_report_text(NAME, None)
    assert "couldn't read" in text and NAME in text
    assert not report_lines(text) and "Audio" not in text and "Subtitles" not in text


def test_the_name_is_escaped_and_clipped():
    text = panels.track_report_text("A&B <i>x</i> " + "y" * 300 + ".mkv", (True, True, True))
    assert "A&amp;B &lt;i&gt;x&lt;/i&gt;" in text and "<i>" not in text and "y" * 200 not in text


# ---------------------------------------------------------------------------
# the setting
# ---------------------------------------------------------------------------


def test_the_report_is_on_unless_switched_off(tmp_path):
    env = env_for(tmp_path)
    del env["TRACK_REPORT"]
    assert load_config(env).track_report is True


@pytest.mark.parametrize("value, expected", [("on", True), ("1", True), ("true", True), ("off", False), ("0", False), ("no", False)])
def test_the_report_is_switched_with_track_report(tmp_path, value, expected):
    assert load_config(env_for(tmp_path, TRACK_REPORT=value)).track_report is expected


# ---------------------------------------------------------------------------
# the flow
# ---------------------------------------------------------------------------


@pytest.fixture
async def make(tmp_path):
    """Builds the app with the track report and the upload to the Database Channel on (the settings can be changed)."""
    made = []

    async def build(**extra):
        env = {"TRACK_REPORT": "on", "DB_CHANNEL": str(DB), "COMMUNICATION_CHAT": str(COMM), **extra}
        cfg = load_config(env_for(tmp_path, **env))
        db = Database(f"sqlite+aiosqlite:///{tmp_path}/app{len(made)}.db")
        await db.init()
        client = FakeClient()
        app = App(client, cfg, db)
        if app.dbflow is not None:
            app.dbflow.ack_wait, app.dbflow.result_wait, app.dbflow.delete_wait = 2.0, 4.0, 4.0
            app.dbflow.check_ack_wait, app.dbflow.check_wait = 1.0, 3.0
        app._register()
        made.append((app, db))
        return SimpleNamespace(app=app, client=client, db=db, cfg=cfg, tmp=tmp_path)

    yield build
    for app, db in made:
        await app.shutdown()
        await db.close()


@pytest.fixture
async def rep(make):
    return await make()


@pytest.fixture
def tracks(monkeypatch):
    """What ``media.probe`` finds: ``tracks.info`` (an exception is raised instead), or the next of ``tracks.answers`` while there are any.
    ``tracks.gate`` (an Event) holds every probe back until it is set."""
    state = SimpleNamespace(info=info_of(*ALL), answers=[], gate=None, calls=[])

    async def probe(path, *args, **kwargs):
        state.calls.append(Path(path))
        if state.gate is not None:
            await state.gate.wait()
        answer = state.answers.pop(0) if state.answers else state.info
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(media, "probe", probe)
    return state


def episode_job(name=NAME, user=OWNER, chat=OWNER, result=None):
    fmt = {"id": 5, "name": "One Piece", "kind": "manual", "channel": SHOW}
    return Job(
        id=1, user_id=user, chat_id=chat, msg_id=JOB_MSG, file_name="original.mkv", size=1, new_name=name, fmt=fmt,
        status_msg=SimpleNamespace(id=99), result=result,
    )


def looked(flags):
    """The record of a rename that looked at the file it sent and found these tracks (English audio, Japanese audio, English subtitles) in it."""
    return Result(state="done", tracks=flags)


async def settle(rep):
    await asyncio.gather(*list(rep.app._tasks))


async def deliver(rep, name=NAME, *, user=OWNER, chat=OWNER, target=None, data=b"\0" * 4096, wait=True, result=None):
    """The episode is in its chat: what the pipeline does next."""
    rep.client.file_data[SENT] = data
    sent = document_message(name, len(data), mid=SENT)
    await rep.app.renamer.on_delivered(episode_job(name, user=user, chat=chat, result=result), chat if target is None else target, sent)
    if wait:
        await settle(rep)
    return sent


def texts(rep):
    return [text for _entity, text, _kw in rep.client.sent]


def is_offer(text):
    return "Upload this episode to the Database Channel?" in text


async def test_the_report_comes_after_the_episode_and_before_the_offer(rep, tracks):
    await deliver(rep)
    report, offer = texts(rep)
    assert report_lines(report) == expected_lines(True, True, True) and NAME in report
    assert is_offer(offer)


async def test_the_report_and_the_offer_answer_the_episode(rep, tracks):
    await deliver(rep)
    assert [(entity, kw["reply_to"]) for entity, _text, kw in rep.client.sent] == [(OWNER, SENT)] * 2
    assert rep.client.sent[0][2]["parse_mode"] == "html" and rep.client.sent[0][2]["link_preview"] is False  # the file name is no link to preview


async def test_an_episode_sent_to_a_channel_gets_report_and_offer_in_the_chat_of_the_user(rep, tracks):
    await deliver(rep, target=SHOW)
    assert [(entity, kw["reply_to"]) for entity, _text, kw in rep.client.sent] == [(OWNER, JOB_MSG)] * 2
    assert report_lines(texts(rep)[0]) and is_offer(texts(rep)[1])
    assert rep.client.downloaded_to[0][0] == SENT  # the tracks are read from the copy in the channel


@pytest.mark.parametrize("streams, expected", [
    ([audio("eng"), audio("jpn"), sub("eng")], (True, True, True)),
    ([audio("jpn"), sub("eng")], (False, True, True)),
    ([audio("eng"), audio("jpn")], (True, True, False)),
    ([audio("jpn"), sub("spa"), sub("fre")], (False, True, False)),  # subtitles, but none in English
    ([audio("jpn")], (False, True, False)),
])
async def test_the_report_says_what_the_file_has(rep, tracks, streams, expected):
    tracks.info = info_of(*streams)
    await deliver(rep)
    assert report_lines(texts(rep)[0]) == expected_lines(*expected)


async def test_a_guest_admin_gets_no_report(rep, tracks):
    rep.app.guests.add(GUEST)
    assert rep.app.is_guest(GUEST)
    await deliver(rep, user=GUEST)
    assert rep.client.sent == [] and tracks.calls == [] and rep.client.downloaded_to == []  # guests get no offer either


async def test_an_admin_gets_it(rep, tracks):
    assert not rep.app.is_guest(ADMIN_CFG)
    await deliver(rep, user=ADMIN_CFG)
    assert report_lines(texts(rep)[0]) and is_offer(texts(rep)[1])


@pytest.mark.parametrize("name", [
    "[S01E05] Tokyo Revengers [1080p].mkv", "Show S01E05.mp4", "Show S01E05.m4v", "Show S01E05.avi", "Show S01E05.webm",
    "Show S01E05.MKV", "Show S01E05.mov",
])
async def test_videos_get_the_report(rep, tracks, name):
    await deliver(rep, name)
    assert report_lines(texts(rep)[0]) and is_offer(texts(rep)[1])


@pytest.mark.parametrize("name", ["Show S01E05.zip", "Show S01E05.pdf", "Show S01E05", "Show S01E05.mp3", "Show S01E05.flac", "Show S01E05.srt"])
async def test_what_is_no_video_gets_the_offer_only(rep, tracks, name):
    await deliver(rep, name)
    (offer,) = texts(rep)
    assert is_offer(offer) and tracks.calls == [] and rep.client.downloaded_to == []


async def test_with_the_report_off_only_the_offer_comes(make, tracks):
    off = await make(TRACK_REPORT="off")
    await deliver(off)
    (offer,) = texts(off)
    assert is_offer(offer) and tracks.calls == [] and off.client.downloaded_to == []


async def test_without_the_database_channel_the_report_still_comes(make, tracks):
    only = await make(DB_CHANNEL="", COMMUNICATION_CHAT="")
    assert only.app.dbflow is None
    await deliver(only)
    (report,) = texts(only)
    assert report_lines(report) == expected_lines(True, True, True)


async def test_a_file_in_an_auto_format_gets_no_report(rep, tracks):
    job = episode_job()
    job.fmt = {"id": 6, "name": "Auto", "kind": "auto", "channel": None}
    rep.client.file_data[SENT] = b"\0" * 10
    await rep.app.renamer._after_delivery(job, OWNER, document_message(NAME, 10, mid=SENT))
    await settle(rep)
    assert rep.client.sent == [] and tracks.calls == []


async def test_the_check_question_comes_after_the_report_too(make, tracks):
    chk = await make(CHECK_UPLOADED="on")
    await deliver(chk)
    first, second = texts(chk)[:2]
    assert report_lines(first) and "Checking whether this episode is already uploaded" in second


async def test_the_worker_is_not_held_up_while_the_tracks_are_read(rep, tracks):
    tracks.gate = asyncio.Event()
    await asyncio.wait_for(deliver(rep, wait=False), 2)  # the hook is back at once ... (a hook that waits for the report fails here)
    await asyncio.sleep(0.05)
    assert rep.client.sent == [] and rep.app._tasks  # ... and the report is still being made
    tracks.gate.set()
    await settle(rep)
    assert report_lines(texts(rep)[0]) and is_offer(texts(rep)[1])


async def test_the_start_of_the_file_is_what_is_read_and_it_is_cleaned_up(rep, tracks):
    await deliver(rep)
    (message_id, dest, max_bytes), = rep.client.downloaded_to
    assert message_id == SENT and max_bytes == app_module.TRACKS_PROBE_BYTES
    assert dest.name == "probe.mkv" and not dest.parent.exists() and tracks.calls == [dest]


async def test_a_file_that_needs_to_be_read_whole_says_so_and_the_report_replaces_that_message(rep, tracks, monkeypatch):
    monkeypatch.setattr(app_module, "TRACKS_PROBE_BYTES", 10)
    tracks.answers = [MediaError("moov atom not found"), info_of(audio("jpn"), sub("eng"))]
    await deliver(rep, "Show S01E05.mp4", data=b"\0" * 100)
    assert [max_bytes for _id, _dest, max_bytes in rep.client.downloaded_to] == [10, None]
    status, offer = texts(rep)
    assert "needs the whole file" in status and is_offer(offer)
    assert rep.client.sent[0][2]["reply_to"] == SENT and rep.client.sent[0][2]["link_preview"] is False  # the status answers the episode too
    (entity, report, kw), = rep.client.edited
    assert entity.id == 2001 and report_lines(report) == expected_lines(False, True, True)  # the status message turned into the report
    assert not any(report_lines(t) for t in texts(rep))
    assert not rep.client.downloaded_to[0][1].parent.exists()


async def test_a_status_message_that_cannot_be_edited_is_followed_by_the_report_as_a_new_message(rep, tracks, monkeypatch):
    monkeypatch.setattr(app_module, "TRACKS_PROBE_BYTES", 10)
    tracks.answers = [MediaError("moov atom not found"), info_of(audio("eng"))]

    async def refuse(*args, **kwargs):
        raise RuntimeError("the message is gone")

    monkeypatch.setattr(rep.client, "edit_message", refuse)
    await deliver(rep, "Show S01E05.mp4", data=b"\0" * 100)
    status, report, offer = texts(rep)
    assert "needs the whole file" in status and report_lines(report) == expected_lines(True, False, False) and is_offer(offer)
    assert rep.client.sent[1][2]["reply_to"] == SENT and rep.client.sent[1][2]["link_preview"] is False  # the new message answers the episode


async def test_a_file_too_big_to_read_whole_is_not_downloaded_whole(rep, tracks, monkeypatch):
    monkeypatch.setattr(app_module, "TRACKS_PROBE_BYTES", 10)
    monkeypatch.setattr(app_module, "TRACKS_FULL_LIMIT", 50)
    tracks.info = MediaError("moov atom not found")
    await deliver(rep, "Show S01E05.mp4", data=b"\0" * 100)
    assert len(rep.client.downloaded_to) == 1
    report, offer = texts(rep)
    assert "couldn't read" in report and is_offer(offer)


@pytest.mark.parametrize("found", [MediaError("Invalid data found when processing input"), MediaInfo(streams=[])])
async def test_a_file_whose_tracks_cannot_be_read_is_told_so_and_the_offer_still_comes(rep, tracks, found):
    tracks.info = found
    await deliver(rep)
    report, offer = texts(rep)
    assert "couldn't read" in report and not report_lines(report) and is_offer(offer)


async def test_a_file_that_is_read_and_has_none_of_the_three_gets_three_noes(rep, tracks):
    tracks.info = info_of()  # a video and nothing else
    await deliver(rep)
    assert report_lines(texts(rep)[0]) == expected_lines(False, False, False)


async def test_a_download_that_fails_is_told_so_and_the_offer_still_comes(rep, tracks, monkeypatch, caplog):
    async def refuse(*args, **kwargs):
        raise RuntimeError("the start of the file could not be downloaded")

    monkeypatch.setattr(rep.client, "download_to", refuse)
    with caplog.at_level(logging.WARNING):
        await deliver(rep)
    report, offer = texts(rep)
    assert "couldn't read" in report and not report_lines(report) and is_offer(offer)
    assert "could not read the tracks" in caplog.text and tracks.calls == []


async def test_a_read_that_takes_too_long_does_not_hold_the_offer_back(rep, tracks, monkeypatch):
    monkeypatch.setattr(app_module, "REPORT_WAIT", 0.05)
    tracks.gate = asyncio.Event()  # never opened
    await asyncio.wait_for(deliver(rep), 5)  # (without a limit this would wait for ever)
    report, offer = texts(rep)
    assert "couldn't read" in report and is_offer(offer)
    assert not tracks.calls[0].parent.exists()  # the folder of the file is removed all the same


async def test_a_report_that_goes_wrong_does_not_stop_the_offer(rep, tracks, monkeypatch, caplog):
    async def broken(*args, **kwargs):
        raise RuntimeError("something unexpected")

    monkeypatch.setattr(rep.app, "_report_tracks", broken)
    with caplog.at_level(logging.ERROR):
        await deliver(rep)
    (offer,) = texts(rep)
    assert is_offer(offer) and "could not report the tracks" in caplog.text


async def test_an_offer_that_goes_wrong_is_logged_and_does_not_escape(rep, tracks, monkeypatch, caplog):
    async def broken(*args, **kwargs):
        raise RuntimeError("something unexpected")

    monkeypatch.setattr(rep.app, "_offer_upload", broken)
    with caplog.at_level(logging.ERROR):
        await deliver(rep)
    assert report_lines(texts(rep)[0]) and "could not offer the upload to the Database Channel" in caplog.text


async def test_a_message_without_an_id_is_left_alone(rep, tracks):
    await rep.app.renamer.on_delivered(episode_job(), OWNER, SimpleNamespace())
    await settle(rep)
    assert rep.client.sent == [] and tracks.calls == []


# ---------------------------------------------------------------------------
# English audio: the offer remembers it, and the file then goes to the Database Channel with its name in bold as its caption
# ---------------------------------------------------------------------------

FORMAT_CAPTION = "The caption of the manual format"
BOLD_NAME = "<b>[S01E05] Tokyo Revengers [1080p]</b>"  # the default caption: the file name, without its extension, in bold


def offer_buttons(rep):
    """The labels and the data of the buttons of the offer."""
    (_entity, _text, kw), = [message for message in rep.client.sent if is_offer(message[1])]
    return flat_buttons(kw["buttons"])


def offer_of(english):
    tail = ":e" if english else ""
    return [("✅ Yes", f"dbu:y:{OWNER}:{SENT}:{SHOW}{tail}"), ("❌ No", f"dbu:n:{OWNER}:{SENT}{tail}")]


@pytest.mark.parametrize("streams, english", [
    ([audio("eng"), audio("jpn"), sub("eng")], True),  # dual audio has English audio
    ([audio("eng")], True),
    ([audio("jpn"), audio("eng")], True),
    ([audio("", "English [Dub]"), audio("jpn")], True),  # (named in its title)
    ([audio("jpn"), sub("eng")], False),  # English subtitles are no English audio
    ([audio("jpn")], False),
    ([audio("jpn"), sub("spa"), sub("fre")], False),
    ([], False),
])
async def test_the_offer_remembers_whether_the_report_found_english_audio(rep, tracks, streams, english):
    tracks.info = info_of(*streams)
    await deliver(rep)
    assert offer_buttons(rep) == offer_of(english)


@pytest.mark.parametrize("flags, english", [
    ((True, False, False), True), ((True, True, True), True), ((True, False, True), True),
    ((False, True, True), False), ((False, True, False), False), ((False, False, True), False), ((False, False, False), False),
])
async def test_the_english_audio_a_rename_saw_in_its_file_is_remembered_without_a_download(rep, tracks, flags, english):
    await deliver(rep, result=looked(flags))
    assert offer_buttons(rep) == offer_of(english) and tracks.calls == [] and rep.client.downloaded_to == []


async def test_english_audio_found_in_the_chat_is_remembered_too(rep, tracks):
    tracks.info = info_of(audio("eng"))
    await deliver(rep)  # (the rename saw nothing: the file is read from its chat)
    assert len(tracks.calls) == 1 and offer_buttons(rep) == offer_of(True)


@pytest.mark.parametrize("edit_fails", [False, True])
@pytest.mark.parametrize("streams, english", [([audio("eng")], True), ([audio("jpn"), sub("eng")], False)])
async def test_the_audio_of_a_file_that_was_read_whole_is_remembered_whether_or_not_the_report_replaces_the_status(
    rep, tracks, monkeypatch, streams, english, edit_fails
):
    monkeypatch.setattr(app_module, "TRACKS_PROBE_BYTES", 10)
    tracks.answers = [MediaError("moov atom not found"), info_of(*streams)]

    async def refuse(*args, **kwargs):
        raise RuntimeError("the message is gone")

    if edit_fails:
        monkeypatch.setattr(rep.client, "edit_message", refuse)
    await deliver(rep, "Show S01E05.mp4", data=b"\0" * 100)
    assert any("needs the whole file" in text for text in texts(rep))
    (_entity, _text, kw), = [message for message in rep.client.sent if is_offer(message[1])]
    tail = ":e" if english else ""
    assert flat_buttons(kw["buttons"]) == [
        ("✅ Yes", f"dbu:y:{OWNER}:{SENT}:{SHOW}{tail}"), ("❌ No", f"dbu:n:{OWNER}:{SENT}{tail}")
    ]


@pytest.mark.parametrize("found", [MediaError("Invalid data found when processing input"), MediaInfo(streams=[])])
async def test_a_file_whose_tracks_cannot_be_read_keeps_the_caption_of_its_format(rep, tracks, found):
    tracks.info = found
    await deliver(rep)
    assert offer_buttons(rep) == offer_of(False)


async def test_with_the_report_off_nothing_is_known_about_the_audio(make, tracks):
    off = await make(TRACK_REPORT="off")
    tracks.info = info_of(audio("eng"))
    await deliver(off)
    assert offer_buttons(off) == offer_of(False) and tracks.calls == []


async def test_a_report_that_goes_wrong_leaves_the_caption_of_the_format(rep, tracks, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("something unexpected")

    monkeypatch.setattr(rep.app, "_report_tracks", broken)
    tracks.info = info_of(audio("eng"))
    await deliver(rep)
    assert offer_buttons(rep) == offer_of(False)


async def uploaded(rep, data):
    """The user answers the offer with the Yes it has, and the copy in the Database Channel is made."""
    rep.client.messages[SENT] = document_message(NAME, 10, mid=SENT, caption=FORMAT_CAPTION)
    await click(rep, OWNER, data, msg_id=77)
    for _ in range(300):
        if any(entity == COMM for entity, _text, _kw in rep.client.sent):  # the channel post bot is told: the copy is made
            return
        await asyncio.sleep(0.01)
    raise AssertionError("nothing was told to the communication chat")


async def test_yes_uploads_a_file_with_english_audio_with_its_name_in_bold(rep, tracks):
    tracks.info = info_of(audio("eng"), audio("jpn"))
    await deliver(rep)
    await uploaded(rep, offer_buttons(rep)[0][1])
    assert rep.client.forwarded == []  # (a forward would keep the caption of the format)
    (entity, file, kw), = rep.client.files
    assert entity == DB and file is rep.client.messages[SENT] and kw == {"caption": BOLD_NAME, "parse_mode": "html"}
    assert rep.client.downloads == []  # the file is sent again by its id, not uploaded


async def test_yes_uploads_any_other_file_with_the_caption_of_its_format(rep, tracks):
    tracks.info = info_of(audio("jpn"), sub("eng"))
    await deliver(rep)
    await uploaded(rep, offer_buttons(rep)[0][1])
    assert rep.client.forwarded == [(DB, SENT, OWNER, {"drop_author": True})] and rep.client.files == []


# ---------------------------------------------------------------------------
# the rename has looked at the file it sent: nothing is downloaded again
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flags", list(itertools.product([True, False], repeat=3)))
async def test_a_rename_that_looked_at_its_file_gets_the_report_without_a_download(rep, tracks, flags):
    await deliver(rep, result=looked(flags))
    report, offer = texts(rep)  # (no "reading the tracks" message in between)
    assert report_lines(report) == expected_lines(*flags) and NAME in report and is_offer(offer)
    assert rep.client.downloaded_to == [] and tracks.calls == []  # not the start of the file, not the whole file: nothing


async def test_the_tracks_the_rename_saw_are_reported_not_what_the_copy_in_the_chat_would_show(rep, tracks):
    tracks.info = info_of(audio("eng"))  # what reading the copy in the chat would find
    await deliver(rep, result=looked((False, True, True)))
    assert report_lines(texts(rep)[0]) == expected_lines(False, True, True)


async def test_the_report_of_a_looked_at_file_answers_the_episode(rep, tracks):
    await deliver(rep, result=looked((True, True, True)))
    assert [(entity, kw["reply_to"]) for entity, _text, kw in rep.client.sent] == [(OWNER, SENT)] * 2
    assert rep.client.sent[0][2]["parse_mode"] == "html" and rep.client.sent[0][2]["link_preview"] is False


async def test_an_episode_sent_to_a_channel_is_reported_in_the_chat_of_the_user_without_a_download(rep, tracks):
    await deliver(rep, target=SHOW, result=looked((True, False, True)))
    assert [(entity, kw["reply_to"]) for entity, _text, kw in rep.client.sent] == [(OWNER, JOB_MSG)] * 2
    assert report_lines(texts(rep)[0]) == expected_lines(True, False, True) and is_offer(texts(rep)[1])
    assert rep.client.downloaded_to == [] and tracks.calls == []


async def test_a_looked_at_file_is_reported_while_the_worker_is_not_held_up(rep, tracks):
    await asyncio.wait_for(deliver(rep, wait=False, result=looked((True, True, True))), 2)
    await settle(rep)
    assert report_lines(texts(rep)[0]) and is_offer(texts(rep)[1])


@pytest.mark.parametrize("result", [None, Result(state="done")])  # (a streamed file is never saved: nothing was looked at)
async def test_a_rename_that_did_not_look_at_its_file_has_it_read_from_its_chat(rep, tracks, result):
    await deliver(rep, result=result)
    (message_id, dest, max_bytes), = rep.client.downloaded_to
    assert message_id == SENT and max_bytes == app_module.TRACKS_PROBE_BYTES and tracks.calls == [dest]
    assert report_lines(texts(rep)[0]) == expected_lines(True, True, True)


async def test_a_guest_admin_gets_no_report_when_the_tracks_are_known_either(rep, tracks):
    rep.app.guests.add(GUEST)
    await deliver(rep, user=GUEST, result=looked((True, True, True)))
    assert rep.client.sent == [] and tracks.calls == [] and rep.client.downloaded_to == []


@pytest.mark.parametrize("name", ["Show S01E05.zip", "Show S01E05.mp3", "Show S01E05.srt"])
async def test_what_is_no_video_gets_the_offer_only_when_the_tracks_are_known_either(rep, tracks, name):
    await deliver(rep, name, result=looked((True, True, True)))
    (offer,) = texts(rep)
    assert is_offer(offer)


async def test_with_the_report_off_only_the_offer_comes_when_the_tracks_are_known_either(make, tracks):
    off = await make(TRACK_REPORT="off")
    await deliver(off, result=looked((True, True, True)))
    (offer,) = texts(off)
    assert is_offer(offer)


async def test_a_message_without_an_id_is_left_alone_when_the_tracks_are_known_either(rep, tracks):
    await rep.app.renamer.on_delivered(episode_job(result=looked((True, True, True))), OWNER, SimpleNamespace())
    await settle(rep)
    assert rep.client.sent == [] and tracks.calls == []


@needs_ffmpeg
async def test_a_manual_rename_is_downloaded_once_and_its_tracks_are_reported_from_that_copy(rep, media_dir):
    """The whole way, with a real file: downloaded for the rename, renamed, sent; the report needs no second download."""
    sample = (media_dir / "sample.mkv").read_bytes()  # audio jpn, eng, hin; subtitles jpn, eng
    original = "[SubsPlease] Tokyo Revengers - 05 (1080p) [ABCD1234].mkv"
    rep.client.messages[JOB_MSG] = FakeMessage(file=make_file(original, len(sample)), mid=JOB_MSG, video=True)
    rep.client.file_data[JOB_MSG] = sample
    fmt = await rep.db.create_format(OWNER, "One Piece", template="One Piece - E{episode}")
    job = episode_job("One Piece - E05.mkv")
    job.file_name, job.size, job.fmt = original, len(sample), await rep.db.get_format(OWNER, fmt["id"])

    await rep.app.renamer.process(job)
    await settle(rep)

    assert job.state == "done" and len(rep.client.files) == 1
    assert [(mid, max_bytes) for mid, _dest, max_bytes in rep.client.downloaded_to] == [(JOB_MSG, None)]  # the rename's own, of the whole file
    report, offer = texts(rep)
    assert report_lines(report) == expected_lines(True, True, True) and "One Piece - E05.mkv" in report and is_offer(offer)


# ---------------------------------------------------------------------------
# real files
# ---------------------------------------------------------------------------


def build_mkv(folder, media_dir, audio_langs, sub_langs, name="real.mkv"):
    """A small MKV: video, one audio track per language of ``audio_langs`` and one subtitle track per language of ``sub_langs``."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=10"]
    for n, _lang in enumerate(audio_langs):
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={220 * (n + 1)}:duration=1"]
    for _lang in sub_langs:
        cmd += ["-i", str(media_dir / "b.srt")]
    cmd += ["-map", "0:v"]
    cmd += [arg for n in range(len(audio_langs)) for arg in ("-map", f"{n + 1}:a")]
    cmd += [arg for n in range(len(sub_langs)) for arg in ("-map", f"{len(audio_langs) + 1 + n}:s")]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-c:s", "srt"]
    for n, lang in enumerate(audio_langs):
        cmd += [f"-metadata:s:a:{n}", f"language={lang}"]
    for n, lang in enumerate(sub_langs):
        cmd += [f"-metadata:s:s:{n}", f"language={lang}"]
    cmd.append(str(folder / name))
    run(cmd)
    return folder / name


@needs_ffmpeg
@pytest.mark.parametrize("audio_langs, sub_langs, expected", [
    (["eng", "jpn"], ["eng"], (True, True, True)),
    (["jpn", "eng"], ["spa", "fre", "ger"], (True, True, False)),  # three subtitle tracks, none of them English
    (["jpn"], [], (False, True, False)),
    (["eng"], ["jpn", "eng"], (True, False, True)),
    (["hin", "tam"], ["hin"], (False, False, False)),
])
async def test_the_report_of_a_real_file(rep, media_dir, tmp_path, audio_langs, sub_langs, expected):
    path = build_mkv(tmp_path, media_dir, audio_langs, sub_langs)  # (nothing is replaced: the real ffprobe reads the file)
    await deliver(rep, data=path.read_bytes())
    report, offer = texts(rep)
    assert report_lines(report) == expected_lines(*expected) and is_offer(offer)


@needs_ffmpeg
async def test_the_report_of_the_sample_with_japanese_and_english_tracks(rep, media_dir):
    await deliver(rep, data=(media_dir / "sample.mkv").read_bytes())  # audio jpn, eng, hin; subtitles jpn, eng
    assert report_lines(texts(rep)[0]) == expected_lines(True, True, True)


@needs_ffmpeg
async def test_the_report_of_a_real_mp4(rep, media_dir):
    await deliver(rep, "Show S01E05.mp4", data=(media_dir / "sample.mp4").read_bytes())  # audio jpn, eng; one English subtitle
    assert report_lines(texts(rep)[0]) == expected_lines(True, True, True)


@needs_ffmpeg
async def test_a_file_that_is_no_media_at_all_is_told_so(rep, tmp_path):
    await deliver(rep, data=b"this is no video" * 100)
    report, offer = texts(rep)
    assert "couldn't read" in report and not report_lines(report) and is_offer(offer)
