from dataclasses import replace

from findit.api.search import SearchRequest
from findit.config import load_settings
from findit.index.generations import Generations
from findit.ingest.stage import stage_fixture
from findit.models.fixture import FixtureEmbedder
from findit.search.semantic import ExactSemantic
from findit.search.service import SearchService
from findit.store.catalog import Catalog


class FixtureWithText(FixtureEmbedder):
    def encode(self,role,texts):
        return super().encode(role,[text.split()[0] for text in texts])


def test_exact_vector_and_rrf_share_snapshot_and_filters(tmp_path):
    settings = replace(load_settings(),runtime=tmp_path)
    catalog = Catalog(tmp_path/"catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("local","Synthetic",["txt"])
    for name,text in (("A",b"A q"),("B",b"B q"),("C",b"C")):
        stage_fixture(catalog,tmp_path,"local",cid,name,"txt",text)
    generations = Generations(catalog,settings)
    embedder = FixtureWithText()
    generations.rebuild("local",cid,fixtures=True,embedder=embedder)
    search = SearchService(generations,semantic=ExactSemantic(embedder,fixture=True))
    semantic = search.search("local","session",SearchRequest(query="q",collection_ids=[cid],mode="semantic"))
    assert semantic["effective_mode"]=="semantic"
    assert [item["source_label"] for item in semantic["items"]]==["A","B","C"]
    assert semantic["items"][0]["score_kind"]=="cosine"
    hybrid = search.search("local","session",SearchRequest(query="q",collection_ids=[cid],mode="hybrid"))
    assert hybrid["effective_mode"]=="hybrid"
    assert hybrid["items"][0]["score_kind"]=="rrf"
    assert set(hybrid["items"][0]["ranks"])=={"keyword","semantic"}
    masked = search.search("local","session",SearchRequest(query="q",collection_ids=[cid],mode="semantic",
                                                          filters={"sources":["B"]}))
    assert [item["source_label"] for item in masked["items"]]==["B"]
    production = SearchService(generations,semantic=ExactSemantic(embedder))
    fallback = production.search("local","session",SearchRequest(query="q",collection_ids=[cid],mode="hybrid"))
    assert fallback["effective_mode"]=="keyword"
