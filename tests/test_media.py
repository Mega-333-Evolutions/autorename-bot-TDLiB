import asyncio

import pytest

from bot.errors import Cancelled, MediaError
from bot.media import (
    ImageTooBig,
    MediaInfo,
    Stream,
    apply_plan,
    build_plan,
    canonical_lang,
    check_remux,
    count_tracks,
    extract_frame,
    format_tracks,
    frame_seeks,
    image_size,
    make_video_thumbnail,
    needs_mkv,
    parse_probe,
    parse_track_tokens,
    prepare_thumb,
    probe,
    resize_exact,
    resolve_tokens,
    validate_track_tokens,
)

from .conftest import ffprobe_json, needs_ffmpeg


def audio(index, lang="", title=""):
    return Stream(index=index, kind="audio", codec="aac", lang=lang, title=title, channels=2)


def sub(index, lang="", title=""):
    return Stream(index=index, kind="subtitle", codec="subrip", lang=lang, title=title)


# ---------------------------------------------------------------------------
# pure logic
# ---------------------------------------------------------------------------


def test_parse_track_tokens():
    assert parse_track_tokens("English, Japanese") == ["english", "japanese"]
    assert parse_track_tokens("2 1") == ["2", "1"]
    assert parse_track_tokens("eng,eng jpn") == ["eng", "jpn"]
    assert parse_track_tokens("") == []


def test_validate_track_tokens():
    assert validate_track_tokens(["2", "english", "pt-br"]) is None
    assert validate_track_tokens(["0"]) is not None
    assert validate_track_tokens(["en;rm"]) is not None


def test_canonical_lang():
    assert canonical_lang("eng") == "english"
    assert canonical_lang("EN-us") == "english"
    assert canonical_lang("jpn") == "japanese"
    assert canonical_lang("chi") == canonical_lang("zho") == "chinese"
    assert canonical_lang("und") is None
    assert canonical_lang("") is None


def test_resolve_by_language_name_and_code_in_token_order():
    streams = [audio(1, "jpn"), audio(2, "eng"), audio(3, "hin")]
    assert [s.index for s in resolve_tokens(streams, ["english", "japanese"])] == [2, 1]
    assert [s.index for s in resolve_tokens(streams, ["eng", "jpn"])] == [2, 1]
    assert [s.index for s in resolve_tokens(streams, ["hindi"])] == [3]


def test_resolve_by_number_is_one_based_position_not_stream_index():
    streams = [audio(5, "jpn"), audio(9, "eng")]
    assert [s.index for s in resolve_tokens(streams, ["2", "1"])] == [9, 5]
    assert resolve_tokens(streams, ["3"]) == []


def test_resolve_dedupes_and_keeps_all_matches_of_a_language():
    streams = [audio(1, "eng", "Dub"), audio(2, "jpn"), audio(3, "eng", "Commentary")]
    assert [s.index for s in resolve_tokens(streams, ["english", "1"])] == [1, 3]
    assert [s.index for s in resolve_tokens(streams, ["english", "japanese"])] == [1, 3, 2]


def test_resolve_untagged_track_uses_title_words():
    streams = [audio(1, "und", "Japanese [Original]"), audio(2, "", "English Dub")]
    assert [s.index for s in resolve_tokens(streams, ["english"])] == [2]
    assert [s.index for s in resolve_tokens(streams, ["japanese"])] == [1]


def test_resolve_tagged_language_is_not_overridden_by_title():
    streams = [audio(1, "jpn", "English commentary")]
    assert resolve_tokens(streams, ["english"]) == []


def test_resolve_unknown_language_word_matches_raw_code():
    streams = [audio(1, "xyz"), audio(2, "eng")]
    assert [s.index for s in resolve_tokens(streams, ["xyz"])] == [1]


def make_info():
    return MediaInfo(
        duration=2,
        streams=[
            Stream(0, "video", codec="h264", width=320, height=240),
            audio(1, "jpn", "Japanese Original"),
            audio(2, "eng"),
            audio(3, "hin"),
            sub(4, "jpn"),
            sub(5, "eng"),
            Stream(6, "attachment", codec="ttf"),
        ],
    )


def test_build_plan_none_when_metadata_off_or_nothing_to_do():
    info = make_info()
    assert build_plan(info, {"metadata_on": False, "keep_audio": ["1"]}, ".mkv") is None
    assert build_plan(info, {"metadata_on": True, "meta": {}}, ".mkv") is None
    assert build_plan(info, {"metadata_on": True, "keep_audio": ["1"]}, ".avi") is None


def test_build_plan_maps_in_requested_order_and_drops_others():
    plan = build_plan(
        make_info(),
        {"metadata_on": True, "keep_audio": ["english", "japanese"], "keep_subtitle": ["2"], "meta": {}},
        ".mkv",
    )
    assert plan is not None
    maps = [plan.args[i + 1] for i, a in enumerate(plan.args) if a == "-map"]
    # video, audio eng(2) then jpn(1), subtitle #2 -> stream 5, attachment kept; hindi + jpn sub dropped
    assert maps == ["0:0", "0:2", "0:1", "0:5", "0:6"]
    assert plan.args[plan.args.index("-disposition:a:0") + 1] == "+default"
    assert plan.args[plan.args.index("-disposition:a:1") + 1] == "-default"
    assert plan.args[plan.args.index("-disposition:s:0") + 1] == "+default"


def test_build_plan_audio_safeguard():
    plan = build_plan(make_info(), {"metadata_on": True, "keep_audio": ["klingon"], "meta": {}}, ".mkv")
    assert plan is not None
    assert [s.index for s in plan.kept_audio] == [1, 2, 3]
    assert plan.warnings


@pytest.mark.parametrize("format_name, ext, forced", [
    ("matroska,webm", ".mp4", "matroska"),  # a Matroska file called .mp4: it stays Matroska (an MP4 cannot hold SRT or fonts)
    ("matroska,webm", ".m4v", "matroska"),
    ("matroska,webm", ".mov", "matroska"),
    ("mov,mp4,m4a,3gp,3g2,mj2", ".mkv", "mp4"),  # an MP4 called .mkv: Matroska cannot hold its subtitles
    ("mov,mp4,m4a,3gp,3g2,mj2", ".webm", "mp4"),
    ("matroska,webm", ".mkv", None),  # the name says what the file is: ffmpeg's own choice
    ("matroska,webm", ".webm", None),
    ("matroska,webm", ".mka", None),
    ("mov,mp4,m4a,3gp,3g2,mj2", ".mp4", None),
    ("mov,mp4,m4a,3gp,3g2,mj2", ".mov", None),
    ("mov,mp4,m4a,3gp,3g2,mj2", ".m4v", None),
    ("", ".mp4", None),  # not known: nothing is forced
    ("avi", ".mp4", None),  # not a container this knows: left to ffmpeg, as before
])
def test_build_plan_keeps_the_container_the_file_really_is(format_name, ext, forced):
    info = make_info()
    info.format_name = format_name
    plan = build_plan(info, {"metadata_on": True, "meta": {"title": "T"}}, ext)
    assert plan is not None
    if forced is None:
        assert "-f" not in plan.args
    else:
        assert plan.args[plan.args.index("-f") + 1] == forced
        assert plan.args.index("-f") > plan.args.index("copy")  # an output option, after the maps
        assert plan.args.count("-f") == 1


def test_build_plan_subtitles_dropped_when_nothing_matches():
    plan = build_plan(make_info(), {"metadata_on": True, "keep_subtitle": ["french"], "meta": {}}, ".mkv")
    assert plan.kept_subtitles == []
    maps = [plan.args[i + 1] for i, a in enumerate(plan.args) if a == "-map"]
    assert "0:4" not in maps and "0:5" not in maps


def test_build_plan_metadata_fields_and_lang_placeholder():
    plan = build_plan(
        make_info(),
        {
            "metadata_on": True,
            "keep_audio": ["japanese", "english"],
            "meta": {"title": "Tokyo Revengers", "author": "@chan", "artist": "@chan",
                     "audio": "{lang} Audio", "subtitle": "English", "video": "@chan"},
        },
        ".mkv",
    )
    a = plan.args
    assert ["-metadata", "title=Tokyo Revengers"] == a[a.index("title=Tokyo Revengers") - 1: a.index("title=Tokyo Revengers") + 1]
    assert "author=@chan" in a and "artist=@chan" in a
    assert "title=Japanese Audio" in a and "title=English Audio" in a
    assert a.index("title=Japanese Audio") < a.index("title=English Audio")
    assert "-metadata:s:v:0" in a and "-metadata:s:s:0" in a


def test_build_plan_mp3_tags_only():
    plan = build_plan(MediaInfo(), {"metadata_on": True, "meta": {"title": "T", "author": "A"}}, ".mp3")
    assert plan is not None
    assert "title=T" in plan.args and "artist=A" in plan.args
    assert build_plan(MediaInfo(), {"metadata_on": True, "meta": {}}, ".mp3") is None


def test_format_tracks():
    text = format_tracks(make_info())
    assert "1. Japanese (jpn)" in text and "2. English (eng)" in text and "3. Hindi (hin)" in text
    assert "Subtitles" in text and "“Japanese Original”" in text


def test_parse_probe_duration_fallbacks():
    info = parse_probe({"format": {"duration": "12.5"}, "streams": []})
    assert info.duration == 12.5
    info = parse_probe({"format": {}, "streams": [{"index": 0, "codec_type": "video", "tags": {"DURATION": "00:00:03.500000000"}}]})
    assert info.duration == 3.5


# ---------------------------------------------------------------------------
# real ffprobe / ffmpeg
# ---------------------------------------------------------------------------


@needs_ffmpeg
async def test_probe_real_mkv(media_dir):
    info = await probe(media_dir / "sample.mkv")
    assert [s.kind for s in info.streams] == ["video", "audio", "audio", "audio", "subtitle", "subtitle", "attachment"]
    assert [s.lang for s in info.audio] == ["jpn", "eng", "hin"]
    assert [s.lang for s in info.subtitles] == ["jpn", "eng"]
    assert info.width == 320 and info.height == 240
    assert 1.5 < info.duration < 2.6


@needs_ffmpeg
async def test_probe_missing_file_raises(tmp_path):
    with pytest.raises(MediaError):
        await probe(tmp_path / "nope.mkv")


@needs_ffmpeg
async def test_apply_plan_mkv_reorders_drops_and_tags(media_dir, tmp_path):
    src = media_dir / "sample.mkv"
    info = await probe(src)
    settings = {
        "metadata_on": True,
        "keep_audio": ["english", "japanese"],
        "keep_subtitle": ["english"],
        "meta": {"title": "Tokyo Revengers", "author": "@chan", "artist": "@chan",
                 "audio": "{lang} Audio", "subtitle": "{lang}", "video": "@chan video"},
    }
    plan = build_plan(info, settings, ".mkv")
    dst = tmp_path / "out.mkv"
    await apply_plan(src, dst, plan)

    data = ffprobe_json(dst, "-show_chapters")
    streams = data["streams"]
    kinds = [s["codec_type"] for s in streams]
    assert kinds == ["video", "audio", "audio", "subtitle", "attachment"]
    audios = [s for s in streams if s["codec_type"] == "audio"]
    assert [a["tags"]["language"] for a in audios] == ["eng", "jpn"]  # reordered, hindi dropped
    assert [a["tags"]["title"] for a in audios] == ["English Audio", "Japanese Audio"]
    assert audios[0]["disposition"]["default"] == 1 and audios[1]["disposition"]["default"] == 0
    sub_stream = next(s for s in streams if s["codec_type"] == "subtitle")
    assert sub_stream["tags"]["language"] == "eng" and sub_stream["tags"]["title"] == "English"
    assert sub_stream["disposition"]["default"] == 1
    video = streams[0]
    assert video["tags"]["title"] == "@chan video"
    fmt_tags = {k.lower(): v for k, v in data["format"]["tags"].items()}  # Matroska stores AUTHOR/ARTIST upper-case
    assert fmt_tags["title"] == "Tokyo Revengers"
    assert fmt_tags["author"] == "@chan" and fmt_tags["artist"] == "@chan"
    assert len(data["chapters"]) == 2  # chapters survive
    attach = next(s for s in streams if s["codec_type"] == "attachment")
    assert attach["tags"]["filename"] == "font.ttf"  # fonts survive


@needs_ffmpeg
async def test_apply_plan_numbers_follow_given_order(media_dir, tmp_path):
    src = media_dir / "sample.mkv"
    info = await probe(src)
    plan = build_plan(info, {"metadata_on": True, "keep_audio": ["3", "1"], "keep_subtitle": ["2", "1"], "meta": {}}, ".mkv")
    dst = tmp_path / "out.mkv"
    await apply_plan(src, dst, plan)
    out = await probe(dst)
    assert [s.lang for s in out.audio] == ["hin", "jpn"]
    assert [s.lang for s in out.subtitles] == ["eng", "jpn"]


@needs_ffmpeg
async def test_apply_plan_audio_safeguard_keeps_everything(media_dir, tmp_path):
    src = media_dir / "sample.mkv"
    info = await probe(src)
    plan = build_plan(info, {"metadata_on": True, "keep_audio": ["french"], "meta": {}}, ".mkv")
    dst = tmp_path / "out.mkv"
    await apply_plan(src, dst, plan)
    assert len((await probe(dst)).audio) == 3


@needs_ffmpeg
async def test_apply_plan_mp4(media_dir, tmp_path):
    src = media_dir / "sample.mp4"
    info = await probe(src)
    plan = build_plan(info, {"metadata_on": True, "keep_audio": ["english", "japanese"], "keep_subtitle": ["1"],
                             "meta": {"title": "MP4 Title"}}, ".mp4")
    dst = tmp_path / "out.mp4"
    await apply_plan(src, dst, plan)
    out = await probe(dst)
    assert [s.lang for s in out.audio] == ["eng", "jpn"]
    assert [s.kind for s in out.streams].count("subtitle") == 1
    assert out.tags.get("title") == "MP4 Title"


@needs_ffmpeg
async def test_apply_plan_matroska_called_mp4_stays_matroska_with_every_track(media_dir, tmp_path):
    """The failure that was reported: ``Could not find tag for codec subrip in stream #3, codec not currently supported in container``."""
    src = tmp_path / "Anime_Fury_S_04_EP_07_Tokyo_Revengers_1080p_Dual_Audio.mp4"
    src.write_bytes((media_dir / "sample.mkv").read_bytes())  # Matroska inside, MP4 on the label
    info = await probe(src)
    assert "matroska" in info.format_name
    plan = build_plan(info, {"metadata_on": True, "meta": {"title": "Tokyo Revengers", "audio": "{lang}", "subtitle": "{lang}"}}, ".mp4")
    dst = tmp_path / "Tokyo Revengers S04 E07.mp4"
    await apply_plan(src, dst, plan)
    out = await probe(dst)
    assert "matroska" in out.format_name  # still what it was
    assert [(s.kind, s.codec) for s in out.streams] == [(s.kind, s.codec) for s in info.streams]  # subtitles and the font included
    assert out.tags["title"] == "Tokyo Revengers" and [s.title for s in out.audio] == ["Japanese", "English", "Hindi"]


@needs_ffmpeg
async def test_apply_plan_matroska_called_mp4_with_keep_lists(media_dir, tmp_path):
    src = tmp_path / "episode.mp4"
    src.write_bytes((media_dir / "sample.mkv").read_bytes())
    plan = build_plan(await probe(src), {"metadata_on": True, "keep_audio": ["english"], "keep_subtitle": ["english"], "meta": {}}, ".mp4")
    dst = tmp_path / "out.mp4"
    await apply_plan(src, dst, plan)
    out = await probe(dst)
    assert [s.lang for s in out.audio] == ["eng"] and [s.lang for s in out.subtitles] == ["eng"]


@needs_ffmpeg
async def test_apply_plan_mp4_called_mkv_stays_mp4(media_dir, tmp_path):
    """The other way round: Matroska cannot hold the ``mov_text`` subtitles of an MP4, so this used to fail as well."""
    src = tmp_path / "episode.mkv"
    src.write_bytes((media_dir / "sample.mp4").read_bytes())
    info = await probe(src)
    plan = build_plan(info, {"metadata_on": True, "meta": {"title": "Kept"}}, ".mkv")
    dst = tmp_path / "out.mkv"
    await apply_plan(src, dst, plan)
    out = await probe(dst)
    assert "mp4" in out.format_name and out.tags["title"] == "Kept"
    assert [(s.kind, s.codec) for s in out.streams] == [(s.kind, s.codec) for s in info.streams]


@needs_ffmpeg
async def test_apply_plan_mp3_title(media_dir, tmp_path):
    src = media_dir / "sample.mp3"
    plan = build_plan(await probe(src), {"metadata_on": True, "meta": {"title": "New Title", "artist": "Me"}}, ".mp3")
    dst = tmp_path / "out.mp3"
    await apply_plan(src, dst, plan)
    out = await probe(dst)
    assert out.tags["title"] == "New Title" and out.tags["artist"] == "Me"


@needs_ffmpeg
async def test_apply_plan_failure_raises_media_error(tmp_path):
    bad = tmp_path / "bad.mkv"
    bad.write_bytes(b"not a video")
    from bot.media import Plan

    with pytest.raises(MediaError):
        await apply_plan(bad, tmp_path / "out.mkv", Plan(["-map", "0:0", "-c", "copy"]))


@needs_ffmpeg
async def test_cancel_kills_ffmpeg(media_dir, tmp_path):
    cancel = asyncio.Event()
    cancel.set()
    info = await probe(media_dir / "sample.mkv")
    plan = build_plan(info, {"metadata_on": True, "keep_audio": ["1"], "meta": {}}, ".mkv")
    with pytest.raises(Cancelled):
        await apply_plan(media_dir / "sample.mkv", tmp_path / "out.mkv", plan, cancel)


@needs_ffmpeg
async def test_thumbnail_and_prepare_thumb(media_dir, tmp_path):
    out = tmp_path / "t.jpg"
    assert await make_video_thumbnail(media_dir / "sample.mkv", out, 2.0)
    assert out.read_bytes()[:2] == b"\xff\xd8"
    from PIL import Image
    import io

    big = io.BytesIO()
    Image.effect_noise((1600, 1200), 80).convert("RGB").save(big, "PNG")
    jpg = prepare_thumb(big.getvalue())
    img = Image.open(io.BytesIO(jpg))
    assert max(img.size) <= 320 and len(jpg) <= 200 * 1024 and img.format == "JPEG"
    assert not await make_video_thumbnail(tmp_path / "missing.mkv", tmp_path / "x.jpg", 1.0)


# ---------------------------------------------------------------------------
# /ethumb, /size and /resize helpers
# ---------------------------------------------------------------------------


def test_frame_seeks_start_at_about_a_tenth_and_fall_back_to_earlier_positions():
    assert frame_seeks(1400) == [60.0, 20.0, 5.0, 0.0]
    assert frame_seeks(100) == [10.0, 5.0, 0.0]
    assert frame_seeks(2) == [0.2, 0.0]
    assert frame_seeks(0) == [1.0, 0.0]  # duration unknown (a cut-off file)
    assert frame_seeks(-5) == [1.0, 0.0]


def _png(size, color=(10, 120, 200), mode="RGB", exif_orientation=None):
    import io
    from PIL import Image

    img = Image.new(mode, size, color)
    kw = {}
    if exif_orientation:
        exif = img.getexif()
        exif[274] = exif_orientation
        kw["exif"] = exif
    buf = io.BytesIO()
    img.save(buf, "PNG", **kw)
    return buf.getvalue()


def _opened(data):
    import io
    from PIL import Image

    return Image.open(io.BytesIO(data))


def test_image_size_is_the_width_and_the_height():
    assert image_size(_png((1920, 1080))) == (1920, 1080)
    assert image_size(_png((7, 300))) == (7, 300)


def test_image_size_counts_a_picture_stored_sideways_as_turned_upright():
    assert image_size(_png((200, 100), exif_orientation=6)) == (100, 200)
    assert image_size(_png((200, 100), exif_orientation=8)) == (100, 200)
    assert image_size(_png((200, 100), exif_orientation=1)) == (200, 100)
    assert image_size(_png((200, 100), exif_orientation=3)) == (200, 100)  # upside down: the same width and height


def test_image_size_rejects_what_is_not_an_image():
    with pytest.raises(Exception):
        image_size(b"definitely not an image")


@pytest.mark.parametrize("source,wanted", [
    ((1920, 1080), (720, 1080)), ((100, 50), (400, 400)), ((1000, 2000), (3, 900)), ((640, 480), (1, 1)), ((64, 64), (64, 64)),
])
def test_resize_exact_gives_exactly_the_size_asked_for_whatever_the_shape(source, wanted):
    img = _opened(resize_exact(_png(source), *wanted))
    assert img.format == "PNG" and img.size == wanted


def test_resize_exact_stretches_the_whole_picture():
    from PIL import Image

    two_halves = Image.new("RGB", (200, 100), (0, 0, 255))
    two_halves.paste((255, 0, 0), (0, 0, 100, 100))
    import io

    buf = io.BytesIO()
    two_halves.save(buf, "PNG")
    out = _opened(resize_exact(buf.getvalue(), 40, 400)).convert("RGB")
    assert out.getpixel((2, 5)) == out.getpixel((2, 395)) == (255, 0, 0)
    assert out.getpixel((37, 5)) == out.getpixel((37, 395)) == (0, 0, 255)


def test_resize_exact_keeps_transparency_and_does_not_turn_it_white_or_black():
    img = _opened(resize_exact(_png((200, 200), (0, 0, 0, 0), mode="RGBA"), 100, 50))
    assert img.mode == "RGBA" and img.getpixel((50, 25))[3] == 0


def test_resize_exact_turns_a_picture_stored_sideways_upright_first():
    from PIL import Image
    import io

    img = Image.new("RGB", (200, 100), (0, 0, 255))
    img.paste((255, 0, 0), (0, 0, 100, 100))  # the left half is red
    exif = img.getexif()
    exif[274] = 6
    buf = io.BytesIO()
    img.save(buf, "PNG", exif=exif)
    out = _opened(resize_exact(buf.getvalue(), 100, 200)).convert("RGB")
    assert out.getpixel((50, 10)) == (255, 0, 0) and out.getpixel((50, 190)) == (0, 0, 255)  # red on top: it was turned


@pytest.mark.parametrize("mode,saved_as", [("P", "PNG"), ("1", "PNG"), ("LA", "PNG"), ("L", "PNG"), ("CMYK", "JPEG"), ("RGBA", "PNG")])
def test_resize_exact_takes_every_kind_of_picture(mode, saved_as):
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new(mode, (30, 20)).save(buf, saved_as)
    img = _opened(resize_exact(buf.getvalue(), 15, 10))
    assert img.format == "PNG" and img.size == (15, 10)


def test_resize_exact_keeps_a_palette_picture_smooth_not_blocky():
    import io
    from PIL import Image

    ramp = Image.new("L", (256, 1))
    ramp.putdata(list(range(256)))
    buf = io.BytesIO()
    ramp.convert("P").save(buf, "PNG")
    out = _opened(resize_exact(buf.getvalue(), 64, 1)).convert("L")
    values = [out.getpixel((x, 0)) for x in range(64)]
    assert len(set(values)) > 50 and values == sorted(values)  # a gradient, not a few flat bands


def test_resize_exact_refuses_a_picture_with_too_many_pixels(monkeypatch):
    monkeypatch.setattr("bot.media.RESIZE_MAX_PIXELS", 400)
    with pytest.raises(ImageTooBig):
        resize_exact(_png((21, 20)), 5, 5)
    assert _opened(resize_exact(_png((20, 20)), 5, 5)).size == (5, 5)  # right at the limit is fine
    assert issubclass(ImageTooBig, ValueError)


def test_resize_exact_rejects_what_is_not_an_image():
    with pytest.raises(Exception):
        resize_exact(b"definitely not an image", 100, 100)


@needs_ffmpeg
async def test_extract_frame_writes_a_jpeg_and_tries_the_next_position_after_a_miss(media_dir, tmp_path):
    out = tmp_path / "f.jpg"
    assert await extract_frame(media_dir / "sample.mkv", out, [1.0])
    assert out.read_bytes()[:2] == b"\xff\xd8"
    from PIL import Image

    assert Image.open(out).size == (320, 240)  # the sample is smaller than the 1280 px limit
    out.unlink()
    assert await extract_frame(media_dir / "sample.mkv", out, [500.0, 0.0])  # nothing at 500 s: the next position works
    assert out.stat().st_size > 0


@needs_ffmpeg
async def test_extract_frame_scales_down_wide_pictures(media_dir, tmp_path):
    from PIL import Image

    out = tmp_path / "small.jpg"
    assert await extract_frame(media_dir / "sample.mkv", out, [0.0], width=160)
    assert Image.open(out).size == (160, 120)


@needs_ffmpeg
async def test_extract_frame_gives_up_on_junk_without_raising(tmp_path):
    junk = tmp_path / "junk.mkv"
    junk.write_bytes(b"\x00" * 4096)
    assert not await extract_frame(junk, tmp_path / "j.jpg", [1.0, 0.0])
    assert not await extract_frame(tmp_path / "missing.mkv", tmp_path / "m.jpg", [0.0])


# ---------------------------------------------------------------------------
# looking at what ffmpeg made
# ---------------------------------------------------------------------------


def test_a_plan_says_what_the_new_file_has_to_hold():
    plan = build_plan(
        make_info(),
        {"metadata_on": True, "keep_audio": ["english", "japanese"], "keep_subtitle": ["2"],
         "meta": {"title": "Show", "author": "@chan", "artist": "@me", "audio": "{lang} Audio", "subtitle": "English", "video": "HD"}},
        ".mkv",
    )
    assert plan.expect == {"video": 1, "audio": 2, "subtitle": 1}
    assert plan.titles == [("video", 0, "HD"), ("audio", 0, "English Audio"), ("audio", 1, "Japanese Audio"), ("subtitle", 0, "English")]
    assert plan.tags == {"title": "Show", "artist": "@me"}  # the author is not looked for: a container may have no place for it


def test_a_plan_without_a_filter_expects_every_track_and_one_for_tags_only_expects_the_audio():
    plan = build_plan(make_info(), {"metadata_on": True, "meta": {"title": "T"}}, ".mkv")
    assert plan.expect == {"video": 1, "audio": 3, "subtitle": 2} and plan.titles == []
    song = MediaInfo(streams=[Stream(0, "audio", codec="mp3"), Stream(1, "video", codec="mjpeg", attached_pic=True)])
    plan = build_plan(song, {"metadata_on": True, "meta": {"title": "T", "artist": "A"}}, ".mp3")
    assert plan.expect == {"audio": 1} and plan.tags == {"title": "T", "artist": "A"}


def test_the_cover_picture_of_a_file_is_not_a_video_track_to_look_for():
    info = MediaInfo(streams=[Stream(0, "video", codec="h264"), Stream(1, "video", codec="mjpeg", attached_pic=True), audio(2, "eng")])
    plan = build_plan(info, {"metadata_on": True, "meta": {"title": "T", "video": "HD"}}, ".mkv")
    assert plan.expect["video"] == 1 and plan.titles == [("video", 0, "HD")]  # (the picture is no video track, and gets no title)


def test_the_tracks_of_a_file_are_counted_for_a_line_of_text():
    assert count_tracks(make_info()) == "1 video · 3 audio · 2 subtitles"
    assert count_tracks(MediaInfo(streams=[Stream(0, "audio")])) == "1 audio"
    assert count_tracks(MediaInfo()) == ""
    cover = MediaInfo(streams=[Stream(0, "video", attached_pic=True), Stream(1, "audio")])
    assert count_tracks(cover) == "1 audio"


def result_of(plan_info, **changes):
    """What ffprobe would say about the file made from ``plan_info``: the same, unless ``changes`` say otherwise."""
    done = MediaInfo(duration=plan_info.duration, format_name=plan_info.format_name, tags=dict(plan_info.tags),
                     streams=[Stream(**vars(s)) for s in plan_info.streams])
    for key, value in changes.items():
        setattr(done, key, value)
    return done


def planned(**meta):
    info = make_info()
    info.duration = 100.0
    plan = build_plan(info, {"metadata_on": True, "meta": meta or {"title": "Show"}}, ".mkv")
    return info, plan


def test_a_file_with_every_track_and_its_length_is_fine():
    info, plan = planned(title="Show", audio="{lang}")
    done = result_of(info, tags={"title": "Show"})
    for number, track in enumerate(done.audio):
        track.title = ["Japanese", "English", "Hindi"][number]
    assert check_remux(info, plan, done, 5000) == ([], [])


def test_an_empty_file_is_a_problem():
    info, plan = planned()
    assert check_remux(info, plan, result_of(info), 0) == (["the new file is empty"], [])


def test_a_track_that_did_not_come_through_is_a_problem():
    info, plan = planned()
    done = result_of(info, tags={"title": "Show"})
    done.streams = [s for s in done.streams if s.index not in (2, 5)]  # an audio track and a subtitle are gone
    problems, notes = check_remux(info, plan, done, 5000)
    assert problems == ["only 2 of 3 audio tracks came through", "only 1 of 2 subtitle tracks came through"] and notes == []
    done.streams = [s for s in done.streams if s.kind != "video"]
    assert "only 0 of 1 video tracks came through" in check_remux(info, plan, done, 5000)[0]


def test_extra_tracks_are_no_problem():
    info, plan = planned()
    done = result_of(info, tags={"title": "Show"})
    done.streams.append(Stream(9, "audio"))
    assert check_remux(info, plan, done, 5000) == ([], [])


@pytest.mark.parametrize("seconds, short", [(100.0, False), (98.5, False), (98.0, False), (97.9, True), (60.0, True), (0.0, False)])
def test_a_file_that_is_shorter_than_the_original_is_a_problem_but_a_little_is_not(seconds, short):
    info, plan = planned()  # 100 s: two seconds (or 2%, when that is more) are let go
    problems, _notes = check_remux(info, plan, result_of(info, duration=seconds, tags={"title": "Show"}), 5000)
    assert bool(problems) is short
    if short:
        assert problems[0].startswith("the new file is ") and "the original 1:40" in problems[0]


def test_the_allowed_difference_grows_with_the_length_of_the_file():
    info, plan = planned()
    info.duration = 3600.0  # 2% of an hour is 72 seconds
    assert check_remux(info, plan, result_of(info, duration=3530.0, tags={"title": "Show"}), 5000)[0] == []
    assert check_remux(info, plan, result_of(info, duration=3500.0, tags={"title": "Show"}), 5000)[0] != []


def test_a_length_that_is_not_known_is_not_held_against_the_file():
    info, plan = planned()
    assert check_remux(info, plan, result_of(info, duration=0.0, tags={"title": "Show"}), 5000)[0] == []
    info.duration = 0.0
    assert check_remux(info, plan, result_of(info, duration=50.0, tags={"title": "Show"}), 5000)[0] == []


def test_a_title_that_did_not_come_through_is_a_note_and_no_problem():
    info, plan = planned(title="Show", audio="Track {lang}", subtitle="English")
    done = result_of(info, tags={})
    done.audio[0].title = "Track Japanese"
    done.audio[1].title = "something else"
    problems, notes = check_remux(info, plan, done, 5000)
    assert problems == []
    assert notes == [
        "The title of audio track 2 was not applied.", "The title of audio track 3 was not applied.",
        "The title of subtitle track 1 was not applied.", "The title of subtitle track 2 was not applied.", "The title was not applied.",
    ]


def test_titles_are_compared_without_the_spaces_around_them():
    info, plan = planned(title="Show", audio="Japanese")
    done = result_of(info, tags={"title": " Show "})
    for track in done.audio:
        track.title = " Japanese\n"
    assert check_remux(info, plan, done, 5000) == ([], [])


def test_the_tags_of_an_audio_file_are_looked_for():
    info = MediaInfo(duration=10, streams=[Stream(0, "audio", codec="mp3")])
    plan = build_plan(info, {"metadata_on": True, "meta": {"title": "T", "artist": "A"}}, ".mp3")
    assert check_remux(info, plan, result_of(info, tags={"title": "T", "artist": "A"}), 100) == ([], [])
    assert check_remux(info, plan, result_of(info, tags={"title": "T"}), 100) == ([], ["The artist was not applied."])
    assert check_remux(info, plan, result_of(info, streams=[]), 100)[0] == ["only 0 of 1 audio tracks came through"]


@needs_ffmpeg
async def test_a_real_remux_passes_its_own_check(media_dir, tmp_path):
    source = await probe(media_dir / "sample.mkv")
    plan = build_plan(
        source, {"metadata_on": True, "keep_audio": ["english", "japanese"], "keep_subtitle": ["2"],
                 "meta": {"title": "Tokyo Revengers", "audio": "{lang}", "subtitle": "English", "video": "HD"}}, ".mkv",
    )
    out = tmp_path / "out.mkv"
    await apply_plan(media_dir / "sample.mkv", out, plan)
    assert check_remux(source, plan, await probe(out), out.stat().st_size) == ([], [])


@needs_ffmpeg
async def test_a_real_file_that_lost_tracks_fails_the_check_of_the_plan_that_wanted_them(media_dir, tmp_path):
    source = await probe(media_dir / "sample.mkv")
    wanted = build_plan(source, {"metadata_on": True, "meta": {"title": "T"}}, ".mkv")  # every track
    fewer = build_plan(source, {"metadata_on": True, "keep_audio": ["1"], "keep_subtitle": ["french"], "meta": {"title": "T"}}, ".mkv")
    out = tmp_path / "fewer.mkv"
    await apply_plan(media_dir / "sample.mkv", out, fewer)
    problems, _notes = check_remux(source, wanted, await probe(out), out.stat().st_size)
    assert problems == ["only 1 of 3 audio tracks came through", "only 0 of 2 subtitle tracks came through"]


@needs_ffmpeg
async def test_a_thumbnail_is_tried_nearer_the_start_when_there_is_no_picture_where_it_looks_first(media_dir, tmp_path):
    out = tmp_path / "t.jpg"
    assert await make_video_thumbnail(media_dir / "sample.mkv", out, 1400.0)  # ten percent of that is far past the end of the sample
    assert out.read_bytes()[:2] == b"\xff\xd8"


# ---------------------------------------------------------------------------
# an MP4 goes out as an MKV
# ---------------------------------------------------------------------------

MP4_FORMAT = "mov,mp4,m4a,3gp,3g2,mj2"


def mp4_info(*extra):
    """An MP4 the way ffprobe describes it: video, Japanese and English audio, an English ``mov_text`` subtitle, and what is given."""
    return MediaInfo(
        duration=2, format_name=MP4_FORMAT,
        streams=[
            Stream(0, "video", codec="h264", width=320, height=240),
            Stream(1, "audio", codec="aac", lang="jpn", channels=2),
            Stream(2, "audio", codec="aac", lang="eng", channels=2),
            Stream(3, "subtitle", codec="mov_text", lang="eng"),
            *extra,
        ],
    )


def maps_of(plan):
    return [plan.args[i + 1] for i, a in enumerate(plan.args) if a == "-map"]


@pytest.mark.parametrize("format_name, expected", [
    (MP4_FORMAT, True), ("mov,mp4,m4a,3gp,3g2,mj2", True), ("avi", True), ("mpegts", True), ("", True),
    ("matroska,webm", False), ("matroska", False), ("webm", False),
])
def test_only_a_file_that_is_not_matroska_has_to_be_remuxed_to_become_an_mkv(format_name, expected):
    assert needs_mkv(MediaInfo(format_name=format_name)) is expected


def test_an_mp4_is_remuxed_to_mkv_even_with_metadata_off():
    plan = build_plan(mp4_info(), {"metadata_on": False}, ".mkv", to_mkv=True)
    assert plan is not None
    assert maps_of(plan) == ["0:0", "0:1", "0:2", "0:3"]
    assert plan.args[:4] == ["-map_metadata", "0", "-map_chapters", "0"]
    assert plan.args[plan.args.index("-c") + 1] == "copy"
    assert plan.expect == {"video": 1, "audio": 2, "subtitle": 1}


def test_without_to_mkv_nothing_is_remuxed_when_metadata_is_off_or_there_is_nothing_to_change():
    assert build_plan(mp4_info(), {"metadata_on": False}, ".mkv") is None
    assert build_plan(mp4_info(), {"metadata_on": True, "meta": {}}, ".mkv") is None


def test_metadata_settings_are_not_applied_while_metadata_is_off_but_the_remux_still_is():
    settings = {"metadata_on": False, "keep_audio": ["english"], "keep_subtitle": ["spanish"], "meta": {"title": "T", "audio": "{lang}"}}
    plan = build_plan(mp4_info(), settings, ".mkv", to_mkv=True)
    assert plan is not None and maps_of(plan) == ["0:0", "0:1", "0:2", "0:3"]  # every track, nothing dropped
    assert "-metadata" not in plan.args and not any(a.startswith("-metadata:s") for a in plan.args) and plan.titles == [] and plan.tags == {}
    assert not any(a.startswith("-disposition") for a in plan.args)


def test_the_text_subtitles_of_an_mp4_are_written_as_srt_and_nothing_else_is_converted():
    info = mp4_info(Stream(4, "subtitle", codec="subrip", lang="spa"), Stream(5, "subtitle", codec="tx3g", lang="fre"))
    plan = build_plan(info, {"metadata_on": False}, ".mkv", to_mkv=True)
    # the subtitles come out in this order: mov_text, subrip, tx3g -> only the first and the third are converted
    assert plan.args.count("-c:s:0") == 1 and plan.args[plan.args.index("-c:s:0") + 1] == "srt"
    assert "-c:s:1" not in plan.args
    assert plan.args[plan.args.index("-c:s:2") + 1] == "srt"
    assert "-c:v" not in plan.args and "-c:a" not in plan.args  # video and audio are copied as they are
    assert plan.args.index("-c:s:0") > plan.args.index("copy")


def test_an_mp4_without_text_subtitles_has_nothing_converted():
    info = MediaInfo(format_name=MP4_FORMAT, streams=[Stream(0, "video", codec="h264"), Stream(1, "audio", codec="aac", lang="eng")])
    plan = build_plan(info, {"metadata_on": False}, ".mkv", to_mkv=True)
    assert plan is not None and not any(a.startswith("-c:s") for a in plan.args)


def test_the_subtitle_numbers_of_srt_follow_the_tracks_that_are_kept():
    info = mp4_info(Stream(4, "subtitle", codec="mov_text", lang="spa"))
    plan = build_plan(info, {"metadata_on": True, "keep_subtitle": ["spanish"], "meta": {}}, ".mkv", to_mkv=True)
    assert maps_of(plan) == ["0:0", "0:1", "0:2", "0:4"] and plan.args[plan.args.index("-c:s:0") + 1] == "srt"
    assert "-c:s:1" not in plan.args


@pytest.mark.parametrize("captions", ["eia_608", "eia_708", "cc_dec"])
def test_what_matroska_cannot_hold_is_left_out_of_the_mkv(captions):
    info = mp4_info(
        Stream(4, "data", codec="bin_data"),  # a timecode
        Stream(5, "video", codec="mjpeg", attached_pic=True),  # a cover picture
        Stream(6, "subtitle", codec=captions),  # closed captions
    )
    plan = build_plan(info, {"metadata_on": False}, ".mkv", to_mkv=True)
    assert maps_of(plan) == ["0:0", "0:1", "0:2", "0:3"]
    assert plan.expect == {"video": 1, "audio": 2, "subtitle": 1}


def test_a_plain_remux_to_the_same_kind_of_file_still_keeps_data_and_covers():
    info = mp4_info(Stream(4, "data", codec="bin_data"), Stream(5, "video", codec="mjpeg", attached_pic=True))
    plan = build_plan(info, {"metadata_on": True, "meta": {"title": "T"}}, ".mp4")
    assert maps_of(plan) == ["0:0", "0:5", "0:1", "0:2", "0:3", "0:4"]


def test_an_mp4_that_becomes_an_mkv_is_not_forced_to_stay_an_mp4():
    # without to_mkv an MP4 called .mkv is kept an MP4 (-f mp4); the file that is being made into an MKV must get the muxer of its name
    info = mp4_info()
    assert build_plan(info, {"metadata_on": True, "meta": {"title": "T"}}, ".mkv").args.count("-f") == 1
    plan = build_plan(info, {"metadata_on": True, "meta": {"title": "T"}}, ".mkv", to_mkv=True)
    assert "-f" not in plan.args


def test_metadata_and_tracks_are_applied_while_the_mp4_is_made_an_mkv():
    settings = {"metadata_on": True, "keep_audio": ["english", "japanese"], "keep_subtitle": ["english"],
                "meta": {"title": "T", "audio": "{lang}", "subtitle": "{lang}"}}
    plan = build_plan(mp4_info(), settings, ".mkv", to_mkv=True)
    assert maps_of(plan) == ["0:0", "0:2", "0:1", "0:3"]
    assert plan.args[plan.args.index("-c:s:0") + 1] == "srt"
    assert "title=T" in plan.args and "title=English" in plan.args and "title=Japanese" in plan.args
    assert plan.args[plan.args.index("-disposition:a:0") + 1] == "+default"
    assert plan.expect == {"video": 1, "audio": 2, "subtitle": 1} and plan.tags == {"title": "T"}


def test_to_mkv_is_for_video_containers_only():
    assert build_plan(mp4_info(), {"metadata_on": False}, ".avi", to_mkv=True) is None
    assert build_plan(MediaInfo(streams=[Stream(0, "audio", codec="mp3")]), {"metadata_on": False}, ".mp3", to_mkv=True) is None


@needs_ffmpeg
async def test_an_mp4_with_text_subtitles_becomes_a_real_mkv_with_every_track(media_dir, tmp_path):
    """A plain copy fails on the ``mov_text`` subtitles of an MP4 (Matroska has no place for them): they are written as SRT."""
    src = media_dir / "sample.mp4"
    info = await probe(src)
    assert needs_mkv(info) and [s.codec for s in info.subtitles] == ["mov_text"]
    plan = build_plan(info, {"metadata_on": False}, ".mkv", to_mkv=True)
    dst = tmp_path / "out.mkv"
    await apply_plan(src, dst, plan)
    out = await probe(dst)
    assert "matroska" in out.format_name and not needs_mkv(out)
    assert [s.lang for s in out.audio] == ["jpn", "eng"] and [s.codec for s in out.audio] == ["aac", "aac"]  # copied: not converted
    assert [(s.codec, s.lang) for s in out.subtitles] == [("subrip", "eng")]
    assert [s.codec for s in out.video] == ["h264"] and (out.width, out.height) == (320, 240)
    problems, notes = check_remux(info, plan, out, dst.stat().st_size)
    assert problems == [] and notes == []


@needs_ffmpeg
async def test_the_subtitle_text_survives_the_conversion_to_srt(media_dir, tmp_path):
    import subprocess

    dst = tmp_path / "out.mkv"
    src = media_dir / "sample.mp4"
    await apply_plan(src, dst, build_plan(await probe(src), {"metadata_on": False}, ".mkv", to_mkv=True))
    text = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(dst), "-map", "0:s:0", "-f", "srt", "-"], check=True, capture_output=True
    ).stdout.decode()
    assert "hello" in text  # the one line of tests/conftest.py's b.srt


@needs_ffmpeg
async def test_a_data_track_a_cover_picture_and_chapters_of_an_mp4(media_dir, tmp_path):
    """What breaks a plain ``-map 0`` copy into Matroska ("Only audio, video, and subtitles are supported"): a timecode track."""
    import subprocess

    cover = tmp_path / "cover.png"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1", "-frames:v", "1", str(cover)], check=True)
    src = tmp_path / "episode.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=15", "-f", "lavfi",
         "-i", "sine=frequency=440:duration=2", "-i", str(media_dir / "b.srt"), "-i", str(cover), "-i", str(media_dir / "meta.ffmeta"),
         "-map", "0:v", "-map", "1:a", "-map", "2:s", "-map", "3:v", "-map_metadata", "4", "-map_chapters", "4",
         "-c:v:0", "libx264", "-preset", "ultrafast", "-pix_fmt:v:0", "yuv420p", "-c:a", "aac", "-c:s", "mov_text",
         "-c:v:1", "mjpeg", "-pix_fmt:v:1", "yuvj420p", "-disposition:v:1", "attached_pic", "-timecode", "01:00:00:00", str(src)],
        check=True,
    )
    info = await probe(src)
    assert any(s.attached_pic for s in info.streams) and any(s.kind == "data" for s in info.streams)
    assert len(ffprobe_json(src, "-show_chapters")["chapters"]) == 2
    plan = build_plan(info, {"metadata_on": False}, ".mkv", to_mkv=True)
    dst = tmp_path / "out.mkv"
    await apply_plan(src, dst, plan)
    out = await probe(dst)
    assert "matroska" in out.format_name
    assert [s.kind for s in out.streams] == ["video", "audio", "subtitle"]  # no data track, no cover picture
    assert len(ffprobe_json(dst, "-show_chapters")["chapters"]) == 2 and out.tags.get("title") == "Original Title"
    assert check_remux(info, plan, out, dst.stat().st_size) == ([], [])


@needs_ffmpeg
async def test_metadata_and_tracks_are_applied_while_a_real_mp4_becomes_an_mkv(media_dir, tmp_path):
    src = media_dir / "sample.mp4"
    info = await probe(src)
    settings = {"metadata_on": True, "keep_audio": ["english"], "meta": {"title": "Tokyo Revengers", "audio": "{lang}", "subtitle": "{lang}"}}
    plan = build_plan(info, settings, ".mkv", to_mkv=True)
    dst = tmp_path / "out.mkv"
    await apply_plan(src, dst, plan)
    out = await probe(dst)
    assert "matroska" in out.format_name and out.tags["title"] == "Tokyo Revengers"
    assert [(s.lang, s.title) for s in out.audio] == [("eng", "English")] and [s.title for s in out.subtitles] == ["English"]
    assert check_remux(info, plan, out, dst.stat().st_size) == ([], [])


@needs_ffmpeg
async def test_a_matroska_file_called_mp4_does_not_need_the_remux(media_dir, tmp_path):
    src = tmp_path / "episode.mp4"
    src.write_bytes((media_dir / "sample.mkv").read_bytes())
    assert not needs_mkv(await probe(src))

