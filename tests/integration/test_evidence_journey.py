from contextlib import nullcontext
from dataclasses import replace

from fastapi.testclient import TestClient

from findit.app import create_app
from findit.config import load_settings
from findit.index.generations import Generations
from findit.ingest.stage import stage_fixture
from findit.security.session import Sessions
from findit.store.catalog import Catalog


def test_evidence_exact_citation_insufficient_and_scope(tmp_path):
    settings = replace(load_settings(),runtime=tmp_path)
    catalog = Catalog(tmp_path/"catalog.sqlite3")
    catalog.initialize()
    cid = catalog.create_collection("local","Evidence",["txt"])
    text = b"The shaded plots stayed 2 degrees cooler at noon."
    stage_fixture(catalog,tmp_path,"local",cid,"A","txt",text)
    generation = Generations(catalog,settings)
    gid = generation.rebuild("local",cid,fixtures=True)
    sessions = Sessions()
    app = create_app(settings,catalog=catalog,generations=generation,sessions=sessions,lease=lambda _:nullcontext())
    with TestClient(app,base_url=settings.origin) as client:
        def headers():
            exchange = client.post("/api/v1/session",json={"ticket":sessions.issue_ticket()},
                                   headers={"Origin":settings.origin})
            return {"Origin":settings.origin,"X-CSRF-Token":exchange.json()["csrf"]}
        auth = headers()
        result = client.post("/api/v1/search",json={"query":"shaded","collection_ids":[cid]},headers=auth)
        assert result.status_code==200,result.text
        search_id = result.json()["search_id"]
        response = client.post("/api/v1/answers",json={"search_id":search_id},headers=auth)
        assert response.status_code==200,response.text
        evidence = response.json()
        assert evidence["state"]=="source_only"
        assert evidence["claims"]==[]
        anchor, = evidence["citations"]
        assert anchor["excerpt"]==text.decode()
        assert anchor["end"]-anchor["start"]==len(anchor["excerpt"])
        preview = client.get(f"/api/v1/chunks/{anchor['chunk_id']}?gid={gid}&version={anchor['version']}")
        assert preview.json()["display"]==anchor["excerpt"]
        empty = client.post("/api/v1/search",json={"query":"zzabsent","collection_ids":[cid]},headers=auth).json()
        assert client.post("/api/v1/answers",json={"search_id":empty["search_id"]},
                           headers=auth).json()["state"]=="insufficient"
        unrelated = client.post("/api/v1/search",json={"query":"When did the volcano erupt?","collection_ids":[cid]},
                                headers=auth).json()
        assert unrelated["items"]
        response = client.post("/api/v1/answers",json={"search_id":unrelated["search_id"]},headers=auth)
        assert response.json()["state"]=="insufficient"
        auth = headers()
        assert client.post("/api/v1/answers",json={"search_id":search_id},headers=auth).status_code==404
