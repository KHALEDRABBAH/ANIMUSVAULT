"""Backward-compatible re-export barrel for UI dialogs and widgets.

Canonical implementations now live under `ui/components/` and `ui/dialogs/`.
"""

from ui.components.metric_card import DashboardCard
from ui.components.segment_map import SegmentMapWidget
from ui.dialogs.discovery import AuthPromptDialog, DiscoveryDialog
from ui.dialogs.playlist import PlaylistQualityDialog, PlaylistSelectionDialog
from ui.dialogs.settings import SettingsDialog
from ui.dialogs.transfer_prompts import (
    AddUrlsDialog,
    DiskSpaceDialog,
    DuplicateDialog,
    InterceptDialog,
    ProbeThread,
)
from ui.dialogs.video_format import VideoFormatDialog

__all__ = [
    "ProbeThread",
    "InterceptDialog",
    "AddUrlsDialog",
    "DuplicateDialog",
    "DiscoveryDialog",
    "PlaylistSelectionDialog",
    "PlaylistQualityDialog",
    "DiskSpaceDialog",
    "VideoFormatDialog",
    "AuthPromptDialog",
    "SegmentMapWidget",
    "SettingsDialog",
    "DashboardCard",
]
