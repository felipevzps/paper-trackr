"""Provider-independent interface for optional article summaries."""
from collections.abc import Mapping
from typing import Protocol


class Summarizer(Protocol):
    def summarize(self, abstracts: Mapping[int, str]) -> dict[int, str]:
        """Return successful summaries keyed by the original article IDs."""
        ...
