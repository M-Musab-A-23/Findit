"""Reciprocal rank fusion on unique document identities."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Fused:
    did: str
    score: float
    ranks: dict[str,int]


def fuse(keyword, semantic, rank_constant: int = 60, budget: int = 100) -> list[Fused]:
    if rank_constant <= 0 or not 1<=budget<=200:
        raise ValueError("invalid_fusion_parameters")
    ranks: dict[str,dict[str,int]] = {}
    for name,docs in (("keyword",keyword),("semantic",semantic)):
        distinct = list(dict.fromkeys(docs))[:100]
        for position,did in enumerate(distinct,1):
            ranks.setdefault(did,{})[name] = position
    result = [Fused(did,sum(1/(rank_constant+position) for position in positions.values()),positions)
              for did,positions in ranks.items()]
    return sorted(result,key=lambda hit:(-hit.score,hit.did))[:budget]
