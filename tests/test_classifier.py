"""Section 7: resource classifier tests."""
from discovery.classifier import classify_resource
from discovery.models import ResourceKind, Confidence


def test_mime_wins_over_lying_extension():
    kind, conf, detail = classify_resource("https://x/video.mp4", "application/zip")
    assert kind is ResourceKind.ARCHIVE
    assert conf is Confidence.HIGH
    assert "MIME" in detail


def test_video_mime():
    assert classify_resource("https://x/f", "video/mp4")[0] is ResourceKind.VIDEO


def test_audio_mime():
    assert classify_resource("https://x/f", "audio/mpeg")[0] is ResourceKind.AUDIO


def test_document_mime():
    assert classify_resource("https://x/f", "application/pdf")[0] is ResourceKind.DOCUMENT


def test_html_is_webpage():
    kind, conf, _ = classify_resource("https://x/page", "text/html")
    assert kind is ResourceKind.WEBPAGE
    assert conf is Confidence.HIGH
    assert kind.selectable is False


def test_manifest_mime():
    assert classify_resource("https://x/f", "application/vnd.apple.mpegurl")[0] is \
        ResourceKind.MEDIA_MANIFEST


def test_extension_fallback_low_confidence():
    kind, conf, _ = classify_resource("https://x/movie.mkv")
    assert kind is ResourceKind.VIDEO
    assert conf is Confidence.LOW


def test_installer_extension():
    assert classify_resource("https://x/app.msi")[0] is ResourceKind.INSTALLER
    assert classify_resource("https://x/app.apk")[0] is ResourceKind.INSTALLER


def test_dataset_extension():
    assert classify_resource("https://x/data.parquet")[0] is ResourceKind.DATASET


def test_no_extension_no_mime_is_webpage():
    kind, conf, _ = classify_resource("https://x/some/route")
    assert kind is ResourceKind.WEBPAGE
    assert conf is Confidence.NONE


def test_unknown_extension():
    kind, _, _ = classify_resource("https://x/file.xyz123")
    assert kind is ResourceKind.UNKNOWN


def test_mime_with_charset_parameter():
    assert classify_resource("https://x/f", "text/html; charset=utf-8")[0] is \
        ResourceKind.WEBPAGE


def test_name_used_for_extension_when_url_clean():
    # URL without extension, name with one
    kind, _, _ = classify_resource("https://x/get?id=1", "", "report.pdf")
    assert kind is ResourceKind.DOCUMENT
