"""Check two production loopback starts and persist sanitized verification."""

import json
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter, sleep
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from findit.config import load_settings


def main():
    settings=load_settings()
    origin=settings.origin
    client=build_opener(ProxyHandler({}))

    def request(path,method="GET",headers=None,payload=None):
        req=Request(origin+path,data=json.dumps(payload).encode() if payload is not None else None,
                    headers=headers or {},method=method)
        try:
            with client.open(req,timeout=1) as reply:
                return reply.status,reply.headers,reply.read()
        except HTTPError as reply:
            return reply.code,reply.headers,reply.read()

    try:
        request("/api/v1/health/live")
    except URLError:
        pass
    else:
        raise RuntimeError("Port 8765 is already in use")
    starts=[]
    for _ in range(2):
        start=perf_counter()
        child=subprocess.Popen([sys.executable,"-B","-m","findit.launch"],stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT,text=True)
        try:
            for attempt in range(150):
                if child.poll() is not None:
                    raise RuntimeError("Service failed during startup")
                try:
                    code,_,_=request("/api/v1/health/live")
                    if code==200:
                        break
                except URLError:
                    sleep(.05)
            else:
                raise RuntimeError("Liveness probe deadline reached")
            elapsed_ms=(perf_counter()-start)*1000
            launch=child.stdout.readline()
            match=re.search(r"#ticket=([A-Za-z0-9_-]{43})",launch)
            if not match:
                raise RuntimeError("Invalid local bootstrap")
            code,headers,body=request("/api/v1/session","POST",{
                "Origin":origin,"Content-Type":"application/json"}, {"ticket":match[1]})
            if code!=200:
                raise RuntimeError("Session exchange failed")
            csrf=json.loads(body)["csrf"]
            cookie=headers["set-cookie"].split(";",1)[0]
            ready,_,_=request("/api/v1/health/ready",headers={"Cookie":cookie})
            web,_,html=request("/")
            metrics,_,summaries=request("/api/v1/evaluations",headers={"Cookie":cookie})
            signout,_,_=request("/api/v1/session","DELETE",{"Origin":origin,"Cookie":cookie,"X-CSRF-Token":csrf})
            assert (ready,web,metrics,signout)==(200,200,200,204)
            assert b'<div id="root">' in html
            assert any(run["kind"]=="fixture" for run in json.loads(summaries)["items"])
            starts.append({"liveness_ms":round(elapsed_ms,1),"ready":ready,"web":web,"fixture_report":metrics,"logout":signout})
        finally:
            child.terminate()
            child.wait(timeout=8)
    target=settings.runtime/"runs"/"P08"/"startup.json"
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps({"starts":starts},indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"evidence":str(target),"starts":starts}))


if __name__=="__main__":
    main()
