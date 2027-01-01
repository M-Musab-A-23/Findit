"""Isolated synthetic runtime for the browser test, never the user's catalog."""

from contextlib import nullcontext
from dataclasses import replace
from shutil import copyfile
from uuid import uuid4

import uvicorn

from findit.api.models import ReadyHealth
from findit.app import create_app
from findit.config import load_settings
from findit.files.contents import LocalContents
from findit.files.meaning import LocalModel, NotReady
from findit.files.places import make
from findit.index.generations import Generations
from findit.ingest.coordinator import Coordinator
from findit.ingest.jobs import Jobs
from findit.runtime import check_private_directory
from findit.security.session import Sessions
from findit.store.catalog import Catalog


class NoModel(LocalModel):
    def check(self):
        raise NotReady("no_service")


def main():
    settings = load_settings()
    check_private_directory(settings.runtime)
    root = settings.runtime/"runs"/"P06"/("test-"+uuid4().hex)
    root.mkdir(parents=True)
    summary = settings.runtime/"runs"/"P07"/"e1-summary.json"
    if summary.is_file():
        target = root/"runs"/"P07"/"e1-summary.json"
        target.parent.mkdir(parents=True)
        copyfile(summary,target)
    config = replace(settings,runtime=root)
    catalog = Catalog(root/"catalog.sqlite3")
    generations = Generations(catalog,config)
    jobs = Jobs(catalog,config.queue)
    sessions = Sessions()
    laptop = root/"laptop"
    for name in ("Desktop/lab report.docx","Desktop/notes.txt","Downloads/climate-report.pdf","Downloads/setup.exe","Downloads/final2.txt"):
        (laptop/name).parent.mkdir(parents=True,exist_ok=True)
        (laptop/name).write_bytes(b"Quarterly budget for the greenhouse.")
    files = LocalContents(
        root/"files.sqlite3",model=NoModel(),opener=lambda path,reveal:None,
        locate=lambda:[make(name,laptop/name,name.lower()) for name in ("Desktop","Downloads")],
    )
    app = create_app(
        config,catalog=catalog,generations=generations,jobs=jobs,coordinator=Coordinator(generations,jobs),
        files=files,sessions=sessions,lease=lambda _:nullcontext(),
        catalog_health=lambda:ReadyHealth(state="ready",schema_version=1,keyword=False,vector=False),
    )
    print(f"TICKET {sessions.issue_ticket()}",flush=True)
    uvicorn.run(app,host=config.host,port=config.port,workers=1,access_log=False,proxy_headers=False)


if __name__=="__main__":
    main()
