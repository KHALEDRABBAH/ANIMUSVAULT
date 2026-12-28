"""P0-D: auto re-resolution of expired signed URLs."""
import os

from conftest import wait_until, make_task
from engine.downloader import TaskState


def test_expired_signed_url_refreshed_and_resumed(tmp_path, make_server):
    """A signed URL that expires mid-download is refreshed and the download resumes."""
    data = os.urandom(120 * 1024)
    srv = make_server(data, tokens_valid={"B"})
    url_a = srv.url + "?Expires=111&Signature=aaa&token=A"
    url_b = srv.url + "?Expires=999&Signature=bbb&token=B"

    task = make_task(tmp_path, url_a, num_segments=1, original_url="http://example.com/page")

    part = tmp_path / "file.bin.part"
    part.write_bytes(data[:50 * 1024])  # earlier progress with the expired link

    hook_calls = []

    def hook(t):
        hook_calls.append(t.task_id)
        return url_b

    task.re_resolve_hook = hook
    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    assert hook_calls, "re-resolve hook was never called"
    assert srv.expired_hits >= 1
    # The final successful range request resumed from the preserved byte offset (open-ended)
    assert f"bytes={50 * 1024}-" in srv.range_requests


def test_expired_signed_url_segmented(tmp_path, make_server):
    """Signed-URL refresh also works inside segmented downloads."""
    data = os.urandom(128 * 1024)
    srv = make_server(data, tokens_valid={"B"})
    url_a = srv.url + "?Expires=111&Signature=aaa&token=A"
    url_b = srv.url + "?Expires=999&Signature=bbb&token=B"

    task = make_task(tmp_path, url_a, num_segments=4, original_url="http://example.com/page")

    def hook(t):
        return url_b

    task.re_resolve_hook = hook
    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    assert srv.expired_hits >= 1


def test_reresolve_failure_preserves_partial(tmp_path, make_server):
    """If re-resolution fails, the task errors out but partial data survives."""
    data = os.urandom(100 * 1024)
    srv = make_server(data, tokens_valid={"B"})
    url_a = srv.url + "?Expires=111&Signature=aaa&token=A"

    task = make_task(tmp_path, url_a, num_segments=1, original_url="http://example.com/page")
    part = tmp_path / "file.bin.part"
    original_partial = data[:40 * 1024]
    part.write_bytes(original_partial)

    task.re_resolve_hook = lambda t: None  # refresh fails
    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state
    assert part.read_bytes() == original_partial
    assert not os.path.exists(tmp_path / "file.bin")
    assert "expired" in task.error_message.lower()


def test_plain_403_is_not_treated_as_expiry(tmp_path, make_server):
    """A 403 without signature parameters must not trigger re-resolution."""
    data = os.urandom(64 * 1024)
    srv = make_server(data, always_403=True)
    assert not srv.url.endswith(".bin?") and "?" not in srv.url  # no signature params

    task = make_task(tmp_path, srv.url, num_segments=1, original_url="http://example.com/page")
    hook_calls = []

    def hook(t):
        hook_calls.append(1)
        return srv.url

    task.re_resolve_hook = hook
    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state
    assert hook_calls == [], "re-resolution must not run for a plain 403"
    assert "403" in task.error_message


def test_refresh_limit_is_bounded(tmp_path, make_server):
    """Re-resolution attempts are capped to avoid infinite loops."""
    data = os.urandom(64 * 1024)
    srv = make_server(data, tokens_valid=set())  # every token invalid
    url_a = srv.url + "?Expires=111&Signature=aaa&token=A"

    task = make_task(tmp_path, url_a, num_segments=1, original_url="http://example.com/page")
    calls = {"n": 0}

    def hook(t):
        calls["n"] += 1
        return url_a  # always returns another expired URL

    task.re_resolve_hook = hook
    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state
    assert calls["n"] <= 5, "refresh attempts exceeded the bound"


