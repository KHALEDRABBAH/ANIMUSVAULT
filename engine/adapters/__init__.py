"""Transfer Engine Adapters package (Phase 3)."""
from engine.adapters.aria2_adapter import Aria2EngineAdapter
from engine.adapters.base import EngineCapabilities, TransferEngineAdapter
from engine.adapters.gallery_adapter import GalleryEngineAdapter
from engine.adapters.http_adapter import HttpEngineAdapter
from engine.adapters.registry import AdapterRegistry, default_adapter_registry
from engine.adapters.stream_adapter import StreamEngineAdapter
from engine.adapters.ytdlp_adapter import YtDlpEngineAdapter

__all__ = [
    "EngineCapabilities",
    "TransferEngineAdapter",
    "HttpEngineAdapter",
    "YtDlpEngineAdapter",
    "Aria2EngineAdapter",
    "StreamEngineAdapter",
    "GalleryEngineAdapter",
    "AdapterRegistry",
    "default_adapter_registry",
]
