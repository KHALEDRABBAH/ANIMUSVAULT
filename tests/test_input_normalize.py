"""Section 4: universal input normalization tests."""
import os

from discovery.input import (
    normalize_input, extract_urls, detect_input_kind, InputKind,
)


def test_extracts_urls_from_arbitrary_text():
    text = """
    Hey check this out:
    https://example.com/file.zip and also
    watch https://youtube.com/watch?v=abc123 later.
    Junk line without links. magnet:?xt=urn:btih:ABCDEF1234567890&dn=ubuntu
    """
    urls = extract_urls(text)
    assert "https://example.com/file.zip" in urls
    assert "https://youtube.com/watch?v=abc123" in urls
    assert any(u.startswith("magnet:?xt=urn:btih:") for u in urls)
    assert len(urls) == 3


def test_extracts_urls_strips_trailing_punctuation():
    urls = extract_urls("see https://example.com/a.png, then https://example.com/b.zip.")
    assert urls == ["https://example.com/a.png", "https://example.com/b.zip"]


def test_dedupe():
    urls = extract_urls("https://a.com/x.zip https://a.com/x.zip")
    assert urls == ["https://a.com/x.zip"]


def test_kind_detection():
    assert detect_input_kind("magnet:?xt=urn:btih:ABC") == InputKind.MAGNET
    assert detect_input_kind("https://x.com/a.zip") == InputKind.DIRECT_URL
    assert detect_input_kind("https://x.com/course/page") == InputKind.WEBPAGE_URL
    assert detect_input_kind("https://youtube.com/playlist?list=PL123") == InputKind.PLAYLIST_URL
    assert detect_input_kind("https://x.com/t.torrent") == InputKind.TORRENT_FILE
    assert detect_input_kind("file:///C:/down/file.metalink") == InputKind.METALINK_FILE


def test_normalize_basic():
    entries = normalize_input("https://x.com/a.zip\nhttps://y.com/page")
    assert len(entries) == 2
    assert entries[0].kind == InputKind.DIRECT_URL
    assert entries[1].kind == InputKind.WEBPAGE_URL


def test_metalink_expansion(tmp_path):
    metalink = """<?xml version="1.0" encoding="UTF-8"?>
    <metalink version="3.0">
      <file name="report.pdf">
        <size>102400</size>
        <hash type="sha-256">""" + "a" * 64 + """</hash>
        <url priority="1">https://mirror.example.com/report.pdf</url>
        <url priority="2">http://mirror2.example.com/report.pdf</url>
      </file>
      <file name="data.csv">
        <hash type="md5">""" + "b" * 32 + """</hash>
        <url>https://mirror.example.com/data.csv</url>
      </file>
    </metalink>
    """
    p = tmp_path / "list.metalink"
    p.write_text(metalink, encoding="utf-8")
    entries = normalize_input(f"file:///{str(p).replace(os.sep, '/')}")
    assert len(entries) == 2
    pdf = entries[0]
    assert pdf.kind == InputKind.DIRECT_URL
    assert pdf.filename == "report.pdf"
    assert pdf.size == 102400
    assert pdf.expected_checksum == "a" * 64
    assert pdf.checksum_algo == "sha256"
    # https mirror preferred
    assert pdf.url == "https://mirror.example.com/report.pdf"
    csv = entries[1]
    assert csv.checksum_algo == "md5"
    assert csv.expected_checksum == "b" * 32


def test_invalid_metalink_falls_back(tmp_path):
    p = tmp_path / "broken.metalink"
    p.write_text("this is not xml <<<", encoding="utf-8")
    entries = normalize_input(f"file:///{str(p).replace(os.sep, '/')}")
    # not dropped: kept as a webpage URL for the resolver to handle
    assert len(entries) == 1
    assert entries[0].kind == InputKind.WEBPAGE_URL
    assert "broken.metalink" in entries[0].url


def test_http_metalink_via_injected_fetcher():
    xml = ('<metalink><file name="f.zip">'
           f'<hash type="sha-256">{"c" * 64}</hash>'
           '<url>https://m.io/f.zip</url></file></metalink>')
    entries = normalize_input("https://example.com/list.metalink",
                              fetch_metalink=lambda url: xml.encode())
    assert len(entries) == 1
    assert entries[0].filename == "f.zip"
    assert entries[0].expected_checksum == "c" * 64


def test_empty_input():
    assert normalize_input("") == []
    assert normalize_input(None) == []
    assert extract_urls("no links here") == []
