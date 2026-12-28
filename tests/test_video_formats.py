from engine.video_formats import build_video_format_choices, preferred_choice_index


def _formats():
    return [
        {
            "format_id": "137", "ext": "mp4", "height": 1080, "fps": 30,
            "vcodec": "avc1.640028", "acodec": "none", "filesize": 8_000_000,
        },
        {
            "format_id": "22", "ext": "mp4", "height": 720, "fps": 30,
            "vcodec": "avc1.64001F", "acodec": "mp4a.40.2", "filesize": 5_000_000,
        },
        {
            "format_id": "140", "ext": "m4a", "vcodec": "none",
            "acodec": "mp4a.40.2", "abr": 128, "filesize": 1_000_000,
        },
        {
            "format_id": "137+bestaudio;exec=bad", "ext": "mp4", "height": 2160,
            "vcodec": "av01", "acodec": "none",
        },
    ]


def test_choices_only_expose_safe_and_playable_source_formats():
    choices = build_video_format_choices(_formats(), ffmpeg_available=True)

    selectors = [choice["selector"] for choice in choices]
    assert selectors == ["bestvideo+bestaudio/best", "137+bestaudio", "22", "140"]
    assert choices[1]["height"] == 1080
    assert choices[1]["size"] == 9_000_000
    assert choices[1]["requires_ffmpeg"] is True
    assert choices[-1]["audio_only"] is True


def test_without_ffmpeg_hides_unmergeable_video_only_formats():
    choices = build_video_format_choices(_formats(), ffmpeg_available=False)

    assert [choice["selector"] for choice in choices] == ["best", "22", "140"]


def test_quality_preferences_preselect_best_available_match():
    choices = build_video_format_choices(_formats(), ffmpeg_available=True)

    assert preferred_choice_index(choices, "ask") == -1
    assert preferred_choice_index(choices, "best") == 0
    assert choices[preferred_choice_index(choices, "up_to_720")]["height"] == 720
    assert choices[preferred_choice_index(choices, "lowest")]["height"] == 720
    assert choices[preferred_choice_index(choices, "audio")]["audio_only"] is True
    assert preferred_choice_index(choices, "up_to_144") == -1


def test_format_list_handles_empty_and_malformed_entries():
    assert build_video_format_choices([None, {}, {"format_id": "bad/id"}], ffmpeg_available=True) == [
        {
            "selector": "bestvideo+bestaudio/best",
            "label": "Best available",
            "details": "Let yt-dlp choose the best compatible source format.",
            "height": 0,
            "fps": 0,
            "size": 0,
            "ext": "",
            "vcodec": "",
            "acodec": "",
            "audio_only": False,
            "requires_ffmpeg": False,
        }
    ]
