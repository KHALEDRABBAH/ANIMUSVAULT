def fmt_size(b: int) -> str:
    if b <= 0: return "-"
    for u in ("B","KiB","MiB","GiB","TiB"):
        if abs(b) < 1024: return f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} PB"

# P0-H: user-facing state labels (raw enum names stay available for logs/diagnostics)
STATE_LABELS = {
    "IDLE": "Waiting",
    "EXTRACTING": "Extracting link…",
    "RESOLVING": "Resolving link…",
    "PREPARING": "Preparing download…",
    "QUEUED": "Queued",
    "DOWNLOADING": "Downloading…",
    "PAUSED": "Paused",
    "STOPPED": "Stopped",
    "COMPLETE": "Completed",
    "ERROR": "Error",
    "RETRYING": "Waiting for retry…",
    "VERIFYING": "Finalizing / verifying file…",
    "REFRESHING": "Refreshing download link…",
    "VERIFY_FAILED": "Verification failed",
}

def friendly_state(state) -> str:
    name = state.name if hasattr(state, "name") else str(state)
    return STATE_LABELS.get(name, name)

def fmt_speed(s: float) -> str:
    return f"{fmt_size(int(s))}/s" if s > 0 else "-"

def fmt_eta(s: float) -> str:
    if s < 0: return "-"
    s = int(s)
    if s < 60: return f"{s}s"
    if s < 3600: return f"{s//60}m {s%60}s"
    return f"{s//3600}h {(s%3600)//60}m"

def get_file_icon(filename: str) -> str:
    if filename.startswith("magnet:"): return "🧲"
    ext = filename.split('.')[-1].lower() if '.' in filename else ''
    if ext in ('torrent',): return "📜"
    if ext in ('zip', 'rar', '7z', 'tar', 'gz'): return "📦"
    if ext in ('mp4', 'mkv', 'avi', 'mov', 'webm'): return "🎬"
    if ext in ('mp3', 'wav', 'flac', 'm4a'): return "🎵"
    if ext in ('jpg', 'jpeg', 'png', 'gif', 'webp'): return "🖼"
    if ext in ('exe', 'msi', 'bin', 'sh'): return "⚙"
    if ext in ('iso', 'img'): return "💿"
    if ext in ('pdf', 'doc', 'docx', 'txt', 'epub'): return "📄"
    return "📁"
