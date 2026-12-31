"""Document-level relevance metrics for a frozen judgment pool."""

from math import ceil, log2
from statistics import fmean


def evaluate(ranked: list[str], grades: dict[str,int], k: int) -> dict:
    if k<1 or len(ranked)!=len(set(ranked)) or any(v not in {0,1,2} for v in grades.values()):
        raise ValueError("Invalid judged ranking")
    relevant = sum(value>0 for value in grades.values())
    if not relevant:
        return {"precision":None,"recall":None,"rr":None,"ndcg":None,"no_hit":not ranked}
    received = [grades.get(did,0) for did in ranked[:k]]
    hits = sum(value>0 for value in received)
    def gain(values):
        return sum((2**grade-1)/log2(index+2) for index,grade in enumerate(values))
    dcg = gain(received)
    ideal = gain(sorted(grades.values(),reverse=True)[:k])
    return {"precision":hits/k,"recall":hits/relevant,"rr":next((1/i for i,v in enumerate(received,1) if v>0),0),
            "ndcg":dcg/ideal,"no_hit":not ranked}


def percentile(values: list[float], percent: int) -> float | None:
    if not values:
        return None
    return sorted(values)[ceil(len(values)*percent/100)-1]


def mean(values):
    valid = [value for value in values if value is not None]
    return fmean(valid) if valid else None
