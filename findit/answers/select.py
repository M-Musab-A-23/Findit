"""Select bounded source passages and detect explicit numeric disagreements."""

from hashlib import sha256
import json
import re

from findit.store.catalog import canonical
from findit.search.tokens import tokenize


MEASUREMENT = re.compile(r"(?<![\w.])([+-]?\d+(?:\.\d+)?)\s*(°C|°F|kWh|km|mm|kg|ms|%)\b|(?<![\w.])([+-]?\d+(?:\.\d+)?)\s*(%)")
SENTENCE = re.compile(r"[^.!?\n]+(?:[.!?]|$)")


def conflict(citations) -> bool:
    seen = {}
    for citation in citations:
        for match in SENTENCE.finditer(citation["excerpt"]):
            sentence = match.group().strip()
            values = list(MEASUREMENT.finditer(sentence))
            if len(values)!=1:
                continue
            value = values[0]
            unit = value.group(2) or value.group(4)
            literal = value.group(1) or value.group(3)
            template = (sentence[:value.start()]+" <value> "+unit+" "+sentence[value.end():]).casefold()
            context = " ".join(template.split())
            if len(context.split())<5:
                continue
            old = seen.get(context)
            if old and old[0]!=float(literal) and old[1]!=citation["did"]:
                return True
            seen[context] = float(literal),citation["did"]
    return False


QUESTION_WORDS = frozenset("a an the this that is was were are be does do did have has had of in on from with at for as to and or what which when where who why how it its".split())


def pick(searcher, connection, trace_id, ranked, query):
    citations = []
    span_keys = set()
    sources = set()
    remaining = 2000
    terms = query.matched_terms - QUESTION_WORDS
    ordered = [(hit,metadata) for ordinal in range(2) for hit in tuple(ranked)[:10]
               for metadata in hit.evidence[ordinal:ordinal+1]]
    for hit,metadata in ordered:
        if len(citations)>=6 or remaining<32:
            break
        did,version,chunk_id = metadata["did"],metadata["version"],metadata["chunk_id"]
        if did not in sources and len(sources)>=4:
            continue
        if metadata["seq"]<0:
            continue
        chunk, display = searcher.display_chunk(connection,did,version,chunk_id)
        start,end = chunk["start"],chunk["end"]
        original = display[start:end]
        if not query.phrases and not query.literals and (not terms or not terms.intersection(t.term for t in tokenize(original, code=True))):
            continue
        if len(original.encode("utf-8"))>remaining:
            sentences = [match.end() for match in SENTENCE.finditer(original)
                         if len(original[:match.end()].encode("utf-8"))<=remaining
                         and original[match.end()-1] in ".!?"]
            if not sentences:
                continue
            end = start+sentences[-1]
        excerpt = display[start:end]
        fingerprint = sha256(excerpt.encode()).hexdigest()
        if not excerpt.strip() or fingerprint in span_keys:
            continue
        if any(item["did"]==did and item["version"]==version
               and min(item["end"],end)-max(item["start"],start) > .5*min(item["end"]-item["start"],end-start)
               for item in citations):
            continue
        key = sha256(canonical([trace_id,did,version,chunk_id,start,end]).encode()).hexdigest()[:32]
        citations.append({"id":key,"cid":hit.cid,"gid":hit.gid,"did":did,"version":version,"chunk_id":chunk_id,
                          "title":metadata["title"],"safe_link":None,"location":json.loads(chunk["location"]),
                          "start":start,"end":end,"excerpt":excerpt})
        sources.add(did)
        span_keys.add(fingerprint)
        remaining -= len(excerpt.encode("utf-8"))
    return citations
