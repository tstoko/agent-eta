"""Rights-aware source catalogue and metadata-only source parsers."""

from eta_data_sources.catalogue import (
    CLEARED,
    Artifact,
    Catalogue,
    RightsError,
    RightsStatus,
    Source,
    Use,
    load_catalogue,
)

__all__ = [
    "CLEARED",
    "Artifact",
    "Catalogue",
    "RightsError",
    "RightsStatus",
    "Source",
    "Use",
    "load_catalogue",
]
