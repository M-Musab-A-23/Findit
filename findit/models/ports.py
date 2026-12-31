from dataclasses import dataclass
from typing import Literal, Protocol, Sequence


Role = Literal["document", "query"]


@dataclass(frozen=True, slots=True)
class ModelInfo:
    name: str
    model_hash: str
    tokenizer_hash: str
    dimension: int
    provider_version: str
    fixture: bool = False


class Embedder(Protocol):
    def describe(self) -> ModelInfo:
        ...

    def encode(self, role: Role, texts: Sequence[str]) -> list[tuple[float, ...]]:
        ...
