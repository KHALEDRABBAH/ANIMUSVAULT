"""Content discovery package: webpage analysis, resource classification,
and universal input normalization. UI-free and downloader-free so it stays
independently testable."""
from discovery.models import DiscoveredResource, DiscoveryResult, ResourceKind, Confidence
from discovery.classifier import classify_resource
from discovery.engine import DiscoveryEngine
from discovery.input import normalize_input, InputEntry, detect_input_kind

__all__ = [
    "DiscoveredResource", "DiscoveryResult", "ResourceKind", "Confidence",
    "classify_resource", "DiscoveryEngine",
    "normalize_input", "InputEntry", "detect_input_kind",
]
