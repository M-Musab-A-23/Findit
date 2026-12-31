"""Format contracts. Binary parsers are available only to fixture tests until isolated."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Block:
    display: str
    kind: str
    location: dict = field(default_factory=dict)


class ParseError(ValueError):
    """Stable error code safe for job status."""
