"""Optional exact-vector retrieval over the already authorized search snapshots."""

from dataclasses import replace

from findit.index.reader import Reader
from findit.index.manifest import file_digest
from findit.search.fusion import fuse
from findit.search.lexical import Ranked, _metadata, _matches, _phrase
from findit.search.vector import VectorReader


class ExactSemantic:
    def __init__(self, embedder, *, fixture=False):
        self.embedder = embedder
        self.fixture = fixture

    def rank(self, readers, query, text, filters, budget):
        if not readers:
            return []
        model = self.embedder.describe()
        if model.fixture != self.fixture:
            raise ValueError("model_mismatch")
        connections = []
        for reader in readers:
            cid,gid = reader.manifest["cid"],reader.manifest["gid"]
            binding = reader.manifest.get("embedding")
            if not binding or binding["manifest_hash"] != file_digest(reader.path.parent/"vector_manifest.json"):
                raise ValueError("model_mismatch")
            vectors = VectorReader(reader.path.parent,cid,gid,model,fixture=self.fixture)
            connections.append((reader,vectors))
        query_vector, = self.embedder.encode("query",[text])
        documents = {}
        for reader,vectors in connections:
            with reader.open() as database:
                rows = {row["ordinal"]:dict(row) for row in database.execute("SELECT * FROM chunk") if filters.accepts(row)}
                allowed = set(rows)
                for phrase in query.phrases:
                    allowed.intersection_update(_phrase(database,phrase))
                for literal in query.literals:
                    allowed.intersection_update(index for index,_ in Reader.positions(database,"exact",literal))
                forbidden = set().union(*(_matches(database,token,False).keys() for token in query.excluded))
                excluded = {value["did"] for value in _metadata(database,forbidden).values()}
                metadata = {row["chunk_id"]:row for index,row in rows.items()
                            if index in allowed and row["did"] not in excluded}
                vector_order = vectors.iter_scores(query_vector,set(metadata))
                for chunk_id,score in vector_order:
                    row = metadata[chunk_id]
                    current = documents.get(row["did"])
                    candidate = Ranked(reader.manifest["cid"],reader.manifest["gid"],row,score,(row,),
                                       score_kind="cosine")
                    if current is None or (-score,row["seq"],chunk_id)<(
                        -current.score,current.metadata["seq"],current.metadata["chunk_id"]
                    ):
                        documents[row["did"]] = candidate
        output = sorted(documents.values(),key=lambda hit:(-hit.score,hit.metadata["did"]))[:budget]
        return [replace(hit,ranks={"semantic":rank}) for rank,hit in enumerate(output,1)]


def hybrid(keyword: list[Ranked], semantic: list[Ranked], rank_constant: int, budget: int) -> list[Ranked]:
    lexical_hits = {row.metadata["did"]:row for row in keyword}
    vector_hits = {row.metadata["did"]:row for row in semantic}
    lexical_order = list(lexical_hits)
    vector_order = list(vector_hits)
    items = []
    for score in fuse(lexical_order,vector_order,rank_constant,budget):
        lexical_hit,vector_hit = lexical_hits.get(score.did),vector_hits.get(score.did)
        strongest = (lexical_hit if score.ranks.get("keyword",999)<=score.ranks.get("semantic",999)
                     else vector_hit)
        items.append(replace(strongest,score=score.score,score_kind="rrf",ranks=score.ranks))
    return items
