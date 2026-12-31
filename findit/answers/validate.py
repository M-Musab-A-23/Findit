"""Validate every draft claim against exact cited evidence before publication."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Support(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True)
    key: str = Field(min_length=1,max_length=128)
    quote: str = Field(min_length=1,max_length=512)


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True)
    text: str = Field(min_length=1,max_length=300)
    support: list[Support] = Field(min_length=1,max_length=3)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True)
    state: Literal["supported","insufficient","conflict"]
    claims: list[Claim] = Field(max_length=6)


def validated_claims(draft_text: str, citations: list[dict]) -> tuple[str,list[dict]]:
    if len(draft_text.encode())>24*1024:
        raise ValueError("draft_limit")
    draft = Draft.model_validate_json(draft_text)
    if draft.state!="supported":
        if draft.claims:
            raise ValueError("inconsistent_draft")
        return draft.state,[]
    if not draft.claims:
        raise ValueError("missing_claims")
    evidence = {item["id"]:item["excerpt"] for item in citations}
    result = []
    for claim in draft.claims:
        keys = []
        exact = False
        for support in claim.support:
            excerpt = evidence.get(support.key)
            if not excerpt or excerpt.count(support.quote)!=1 or support.key in keys:
                raise ValueError("invalid_support")
            keys.append(support.key)
            # Verbatim claims are checked against an entire excerpt or sentence, not a fragment
            # that could remove a negation, unit, comparison, or time qualifier.
            start = excerpt.index(support.quote)
            end = start+len(support.quote)
            previous = excerpt[:start].rstrip()
            following = excerpt[end:].lstrip()
            begins_sentence = not previous or previous[-1] in ".!?"
            ends_sentence = not following or support.quote.endswith((".", "!", "?"))
            exact = exact or (claim.text == support.quote and begins_sentence and ends_sentence)
        if not exact:
            raise ValueError("unsupported_claim")
        result.append({"text":claim.text,"citation_ids":keys})
    return "generated",result
