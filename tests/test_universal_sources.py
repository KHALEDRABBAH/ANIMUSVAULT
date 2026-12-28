"""Universal source classification, cloud/file-host handlers, and cookiefile tests."""
from __future__ import annotations

import os
import sys
from types import ModuleType, SimpleNamespace

import pytest

from authentication.browser_session import temp_netscape_cookiefile
from discovery.input import InputKind, detect_input_kind
from engine.link_resolver import LinkResolver
from engine.site_handlers import (
    DropboxHandler,
    GitHubHandler,
    GoogleDriveHandler,
    HuggingFaceHandler,
    OneDriveHandler,
)


@pytest.mark.parametrize("url,expected", [
    # Cloud & file hosts -> DIRECT_URL (routed straight to LinkResolver/SITE_HANDLERS)
    ("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view?usp=sharing", InputKind.DIRECT_URL),
    ("https://drive.google.com/open?id=1AbCdEfGhIjKlMnOpQrStUvWxYz", InputKind.DIRECT_URL),
    ("https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit", InputKind.DIRECT_URL),
    ("https://www.dropbox.com/scl/fi/abc123/report.pdf?rlkey=xyz&dl=0", InputKind.DIRECT_URL),
    ("https://1drv.ms/u/s!AhBcDeFgHiJkLmNo", InputKind.DIRECT_URL),
    ("https://github.com/owner/repo/blob/main/README.md", InputKind.DIRECT_URL),
    ("https://huggingface.co/org/model/blob/main/weights.safetensors", InputKind.DIRECT_URL),
    ("https://www.mediafire.com/file/abc123/archive/file", InputKind.DIRECT_URL),
    ("https://pixeldrain.com/u/abc12345", InputKind.DIRECT_URL),
    ("https://gofile.io/d/abc123", InputKind.DIRECT_URL),
    # Social & media platforms -> MEDIA_URL (routed straight to yt-dlp)
    ("https://www.facebook.com/watch/?v=123456789", InputKind.MEDIA_URL),
    ("https://www.facebook.com/reel/987654321", InputKind.MEDIA_URL),
    ("https://fb.watch/abc123XYZ/", InputKind.MEDIA_URL),
    ("https://www.instagram.com/reel/CxYz12345/", InputKind.MEDIA_URL),
    ("https://www.instagram.com/p/CxYz12345/", InputKind.MEDIA_URL),
    ("https://www.tiktok.com/@creator/video/7123456789012345678", InputKind.MEDIA_URL),
    ("https://vm.tiktok.com/ZM123456/", InputKind.MEDIA_URL),
    ("https://x.com/user/status/1800000000000000000", InputKind.MEDIA_URL),
    ("https://twitter.com/user/status/1800000000000000000", InputKind.MEDIA_URL),
    ("https://www.reddit.com/r/videos/comments/abc123/cool_clip/", InputKind.MEDIA_URL),
    ("https://v.redd.it/abc123xyz", InputKind.MEDIA_URL),
    ("https://vimeo.com/123456789", InputKind.MEDIA_URL),
    ("https://www.twitch.tv/videos/123456789", InputKind.MEDIA_URL),
    ("https://soundcloud.com/artist/track-name", InputKind.MEDIA_URL),
    ("https://www.pinterest.com/pin/1234567890/", InputKind.MEDIA_URL),
    ("https://www.threads.net/@user/post/AbCdEf123", InputKind.MEDIA_URL),
    ("https://bsky.app/profile/user.bsky.social/post/3k12345", InputKind.MEDIA_URL),
    ("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT", InputKind.MEDIA_URL),
    # HLS & DASH streaming manifests -> MEDIA_URL (yt-dlp + FFmpeg)
    ("https://cdn.example.com/live/master.m3u8", InputKind.MEDIA_URL),
    ("https://cdn.example.com/vod/manifest.mpd", InputKind.MEDIA_URL),
    # Generic webpages remain WEBPAGE_URL (Discovery + yt-dlp fallback)
    ("https://x.com/course/page", InputKind.WEBPAGE_URL),
    ("https://example.com/articles/download-guide", InputKind.WEBPAGE_URL),
])
def test_universal_input_kind_detection(url, expected):
    assert detect_input_kind(url) == expected


def test_google_drive_handler_parses_confirmation_form():
    html = """
    <html><body>
      <form id="download-form" action="https://drive.usercontent.google.com/download" method="get">
        <input type="hidden" name="id" value="1AbCdEfGhIjKlMnOpQrStUvWxYz">
        <input type="hidden" name="export" value="download">
        <input type="hidden" name="confirm" value="t">
        <input type="hidden" name="uuid" value="550e8400-e29b-41d4-a716-446655440000">
      </form>
    </body></html>
    """

    class FakeResp:
        url = "https://drive.usercontent.google.com/download?id=1AbCdEfGhIjKlMnOpQrStUvWxYz"
        headers = {"content-type": "text/html; charset=utf-8"}
        text = html
        def close(self):
            pass

    class FakeSession:
        def get(self, *args, **kwargs):
            return FakeResp()

    handler = GoogleDriveHandler()
    direct = handler.extract(
        "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view?usp=sharing",
        FakeSession(),
    )
    assert direct is not None
    assert "drive.usercontent.google.com/download" in direct
    assert "uuid=550e8400-e29b-41d4-a716-446655440000" in direct
    assert "confirm=t" in direct


def test_google_docs_export_url():
    handler = GoogleDriveHandler()
    assert handler.extract(
        "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit",
        SimpleNamespace(),
    ) == "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/export?format=docx"
    assert handler.extract(
        "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit#gid=0",
        SimpleNamespace(),
    ) == "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/export?format=xlsx"


def test_dropbox_onedrive_github_huggingface_handlers():
    dbx = DropboxHandler().extract(
        "https://www.dropbox.com/scl/fi/abc/file.zip?rlkey=tok123&dl=0", SimpleNamespace()
    )
    assert "dl=1" in dbx and "rlkey=tok123" in dbx

    od = OneDriveHandler().extract("https://1drv.ms/u/s!TestShareToken", SimpleNamespace())
    assert od.startswith("https://api.onedrive.com/v1.0/shares/u!")
    assert od.endswith("/root/content")

    gh = GitHubHandler().extract(
        "https://github.com/KHALEDRABBAH/assaclimi-downloader/blob/main/README.md", SimpleNamespace()
    )
    assert gh == "https://raw.githubusercontent.com/KHALEDRABBAH/assaclimi-downloader/main/README.md"

    hf = HuggingFaceHandler().extract(
        "https://huggingface.co/org/repo/blob/main/model.bin", SimpleNamespace()
    )
    assert hf == "https://huggingface.co/org/repo/resolve/main/model.bin?download=true"


def test_temp_netscape_cookiefile_creates_and_cleans_up():
    captured_path = None
    with temp_netscape_cookiefile("sessionid=abc123; csrftoken=xyz", "https://www.instagram.com/reel/123/") as path:
        assert path is not None
        captured_path = path
        content = open(path, "r", encoding="utf-8").read()
        assert "# Netscape HTTP Cookie File" in content
        assert ".instagram.com\tTRUE\t/\tTRUE\t0\tsessionid\tabc123" in content
        assert ".instagram.com\tTRUE\t/\tTRUE\t0\tcsrftoken\txyz" in content
    assert not os.path.exists(captured_path)


def test_link_resolver_synthesizes_format_and_passes_cookiefile(monkeypatch):
    captured_opts = {}

    class FakeYoutubeDL:
        def __init__(self, opts):
            captured_opts.update(opts)
            if "cookiefile" in opts:
                captured_opts["_cookiefile_existed"] = os.path.exists(opts["cookiefile"])

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def extract_info(self, url, download=False):
            return {
                "title": "Instagram Reel",
                "ext": "mp4",
                "url": "https://cdn.instagram.com/v/video.mp4",
                "height": 1080,
                "formats": [],
            }

    fake_ytdlp = ModuleType("yt_dlp")
    fake_ytdlp.YoutubeDL = FakeYoutubeDL
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_ytdlp)

    resolver = LinkResolver(headers={"Cookie": "sessionid=secret_test_cookie"})
    res = resolver._try_ytdlp("https://www.instagram.com/reel/CxYz12345/")
    assert res is not None
    assert res.engine == "yt-dlp"
    assert len(res.metadata["formats"]) == 1
    assert res.metadata["formats"][0]["height"] == 1080
    assert captured_opts.get("_cookiefile_existed") is True
    # Temp cookiefile must be removed after extraction
    assert not os.path.exists(captured_opts["cookiefile"])


def test_sharepoint_view_only_videomanifest_helpers_and_routing():
    from engine.sharepoint import is_videomanifest_url, clean_videomanifest_url

    manifest = (
        "https://contoso-my.sharepoint.com/_api/v2.1/drives/b!123/items/456"
        "/transform/videomanifest?docid=abc&part=index&format=dash&extra=ignored"
    )
    assert is_videomanifest_url(manifest) is True
    assert is_videomanifest_url("https://northeurope1-mediap.svc.ms/transform/videomanifest?part=index&format=dash") is True
    assert is_videomanifest_url("https://evil.example.com/transform/videomanifest?format=dash") is False
    assert is_videomanifest_url("http://contoso.sharepoint.com/transform/videomanifest?format=dash") is False
    assert clean_videomanifest_url(manifest).endswith("&format=dash")
    assert detect_input_kind(manifest) == InputKind.MEDIA_URL


def test_sharepoint_manifest_uses_concurrent_fragments_in_ytdlp(tmp_path, monkeypatch):
    from engine.downloader import DownloadManager, TaskState

    ffmpeg_path = tmp_path / "ffmpeg.exe"
    ffmpeg_path.write_bytes(b"ffmpeg")
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: str(ffmpeg_path))
    captured = {}

    class FakeYoutubeDL:
        def __init__(self, opts):
            captured.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def extract_info(self, url, download=True):
            captured["_called_url"] = url
            out = tmp_path / "Lecture.mp4"
            out.write_bytes(b"video bytes")
            return {"filepath": str(out)}

        def prepare_filename(self, _info):
            return str(tmp_path / "Lecture.mp4")

    fake_ytdlp = ModuleType("yt_dlp")
    fake_ytdlp.YoutubeDL = FakeYoutubeDL
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_ytdlp)

    mgr = DownloadManager(save_dir=str(tmp_path))
    raw_manifest = (
        "https://northeurope1-mediap.svc.ms/transform/videomanifest"
        "?docid=abc&part=index&format=dash&trailing=1"
    )
    tid = mgr.add_task(
        raw_manifest,
        filename="Lecture.mp4",
        engine="yt-dlp",
        ytdlp_output_template="Lecture.%(ext)s",
    )
    task = mgr.tasks[tid]
    task._run_ytdlp()

    assert task.state is TaskState.COMPLETE
    assert captured["concurrent_fragment_downloads"] == 4
    assert captured["noplaylist"] is True
    assert captured["_called_url"].endswith("format=dash")


def test_sharepoint_stream_and_share_urls_detected_and_parsed():
    from engine.sharepoint import (
        is_sharepoint_video_url,
        parse_stream_url,
        transform_url_to_videomanifest,
        extract_manifest_from_html,
    )

    stream_url = (
        "https://contoso.sharepoint.com/sites/Ai-machine/_layouts/15/stream.aspx"
        "?id=%2Fsites%2FAi%2Dmachine%2FShared%20Documents%2FR5%20%20Machine%20Learning%20Engineer"
        "%2FGIZ5%5FAIS2%5FS5%2FMeeting%20Recording%2Emp4"
        "&share=DUMMY_SHARE_TOKEN&referrer=StreamWebApp%2EWeb"
    )
    assert is_sharepoint_video_url(stream_url) is True
    assert detect_input_kind(stream_url) == InputKind.MEDIA_URL
    parsed = parse_stream_url(stream_url)
    assert parsed is not None
    assert parsed.filename == "Meeting Recording.mp4"
    assert parsed.tenant_host == "contoso.sharepoint.com"

    share_link = "https://contoso.sharepoint.com/:v:/s/Ai-machine/DUMMY_ID?e=abcd"
    assert is_sharepoint_video_url(share_link) is True
    assert detect_input_kind(share_link) == InputKind.MEDIA_URL

    t_url = "https://northeurope1-mediap.svc.ms/transform/thumbnail?provider=spo&docid=https%3A%2F%2Fcontoso.sharepoint.com%2Fitem"
    manifest = transform_url_to_videomanifest(t_url)
    assert manifest is not None
    assert "/transform/videomanifest" in manifest
    assert "part=index" in manifest
    assert manifest.endswith("format=dash")

    html = f'<script>window.g_fileInfo = {{".transformUrl": "{t_url.replace("/", "\\/")}"}};</script>'
    assert extract_manifest_from_html(html) == manifest


