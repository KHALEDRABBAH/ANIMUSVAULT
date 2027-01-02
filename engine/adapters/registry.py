"""Transfer engine adapter registry and ranking utilities."""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from engine.adapters.aria2_adapter import Aria2EngineAdapter
from engine.adapters.base import TransferEngineAdapter
from engine.adapters.gallery_adapter import GalleryEngineAdapter
from engine.adapters.http_adapter import HttpEngineAdapter
from engine.adapters.stream_adapter import StreamEngineAdapter
from engine.adapters.ytdlp_adapter import YtDlpEngineAdapter


class AdapterRegistry:
    def __init__(self) -> None:
        self._adapters: Dict[str, TransferEngineAdapter] = {}

    def register(self, adapter: TransferEngineAdapter) -> None:
        self._adapters[adapter.name] = adapter

    def get(self, name: str) -> Optional[TransferEngineAdapter]:
        return self._adapters.get(name)

    def all(self) -> List[TransferEngineAdapter]:
        return list(self._adapters.values())

    def list_capabilities(self) -> List[dict]:
        return [a.capabilities().to_dict() for a in self._adapters.values()]

    def rank_adapters(
        self, url: str, *, resource_kind: str = "", mime_type: str = "", include_unavailable: bool = False
    ) -> List[Tuple[TransferEngineAdapter, int]]:
        ranked: List[Tuple[TransferEngineAdapter, int]] = []
        for adapter in self._adapters.values():
            caps = adapter.capabilities()
            if not include_unavailable and not caps.available:
                continue
            handled, score = adapter.can_handle(url, resource_kind=resource_kind, mime_type=mime_type)
            if handled and score > 0:
                ranked.append((adapter, score))
        ranked.sort(key=lambda item: (-item[1], item[0].name))
        return ranked


def default_adapter_registry() -> AdapterRegistry:
    reg = AdapterRegistry()
    reg.register(HttpEngineAdapter())
    reg.register(YtDlpEngineAdapter())
    reg.register(Aria2EngineAdapter())
    reg.register(StreamEngineAdapter())
    reg.register(GalleryEngineAdapter())
    return reg


__all__ = ["AdapterRegistry", "default_adapter_registry"]
