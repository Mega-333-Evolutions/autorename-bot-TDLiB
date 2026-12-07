"""An episode sent as an MP4 is renamed to an .mkv (the pipeline then makes the file an MKV, see test_pipeline): the names the bot works out."""
import pytest

from .appkit import OWNER, click, send_doc, say
from .tgfakes import document_message

MP4 = "[SubsPlease] Tokyo Revengers - 05 (1080p).mp4"
NEW = "[S01E05] Tokyo Revengers [1080p]"


def only_job(ctx):
    (job,) = ctx.app.queue.jobs.values()
    return job


async def test_a_file_sent_as_mp4_is_queued_with_an_mkv_name_for_the_auto_rename(ctx):
    ev = await send_doc(ctx, OWNER, MP4, mid=50)
    job = only_job(ctx)
    assert job.file_name == MP4 and job.new_name == f"{NEW}.mkv" and job.fmt is None
    assert f"{NEW}.mkv" in ev.texts[0] and ".mp4" not in ev.texts[0]


async def test_the_auto_format_template_decides_the_name_and_the_extension_is_mkv(ctx):
    fmt = await ctx.db.create_format(OWNER, "Auto One", kind="auto")
    await ctx.db.update_format(OWNER, fmt["id"], template="{title} - E{episode}")
    await send_doc(ctx, OWNER, MP4, mid=50)
    assert only_job(ctx).new_name == "Tokyo Revengers - E05.mkv"


async def test_a_file_sent_as_mp4_gets_an_mkv_name_for_a_manual_rename_too(ctx):
    fmt = await ctx.db.create_format(OWNER, "One Piece", kind="manual")
    await ctx.db.update_format(OWNER, fmt["id"], template="One Piece - E{episode}")
    await click(ctx, OWNER, f"rn:p:{fmt['id']}")
    ev = await send_doc(ctx, OWNER, "1147 - One Piece [Dual] 720p.MP4", mid=51)
    job = only_job(ctx)
    assert job.new_name == "One Piece - E1147.mkv" and job.fmt["id"] == fmt["id"] and job.order == 51
    assert "One Piece - E1147.mkv" in ev.texts[0]


@pytest.mark.parametrize("extension", [".mkv", ".avi", ".mov", ".m4v", ".webm", ".ts"])
async def test_other_files_keep_their_extension(ctx, extension):
    await send_doc(ctx, OWNER, MP4.replace(".mp4", extension), mid=50)
    assert only_job(ctx).new_name == NEW + extension


async def test_check_shows_the_name_the_file_will_get_with_the_mkv_extension(ctx):
    ev = await say(ctx, OWNER, "/check", reply=document_message(MP4))
    assert f"{NEW}.mkv" in ev.texts[0] and f"{NEW}.mp4" not in ev.texts[0]


async def test_a_queued_file_keeps_its_original_name_to_fetch_from_telegram(ctx):
    await send_doc(ctx, OWNER, MP4, mid=50)
    job = only_job(ctx)
    assert job.file_name.endswith(".mp4") and job.msg_id == 50  # the original is downloaded as it is: only the name it goes out with changes
