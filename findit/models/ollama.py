"""Pinned local Nomic adapter for explicitly approved benchmark execution."""

from hashlib import file_digest, sha256
import http.client
import json
from pathlib import Path

from findit.models.ports import ModelInfo, Role
from findit.search.vector import normalize


MANIFEST_SHA = "8688dbc0926c1dfdc1b8b7489034e1fedb06f6ac66472dd2d7f0ed6d7d23ba29"
MODEL_SHA = "970aa74c0a90ef7482477cf803618e776e173c007bf957f635f1015bfcfef0e6"
NOMIC_NAME = "nomic-embed-text:latest"


class LocalNomic:
    def __init__(self, model_root: Path, approved_memory_check):
        self.preflight = approved_memory_check
        self.model_root = model_root
        self._info: ModelInfo | None = None

    def _request(self, path: str, body=None) -> dict:
        connection = http.client.HTTPConnection("127.0.0.1",11434,timeout=12)
        try:
            connection.request("POST" if body is not None else "GET",path,
                               json.dumps(body) if body is not None else None,{"Content-Type":"application/json"})
            response = connection.getresponse()
            data = response.read(1024*1024+1)
            if response.status!=200 or len(data)>1024*1024:
                raise RuntimeError("embedding_unavailable")
            return json.loads(data)
        finally:
            connection.close()

    def describe(self):
        if self._info:
            return self._info
        if not self.preflight():
            raise RuntimeError("embedding_memory_floor")
        home = self.model_root
        manifest = home / "manifests/registry.ollama.ai/library/nomic-embed-text/latest"
        if sha256(manifest.read_bytes()).hexdigest()!=MANIFEST_SHA:
            raise RuntimeError("model_mismatch")
        with (home/"blobs"/("sha256-"+MODEL_SHA)).open("rb") as stream:
            if file_digest(stream,"sha256").hexdigest()!=MODEL_SHA:
                raise RuntimeError("model_mismatch")
        local = self._request("/api/tags")
        if not any(row.get("name")==NOMIC_NAME and row.get("digest")==MANIFEST_SHA for row in local.get("models",[])):
            raise RuntimeError("model_mismatch")
        version = self._request("/api/version").get("version")
        if not isinstance(version,str) or not version:
            raise RuntimeError("embedding_unavailable")
        self._info = ModelInfo("nomic-embed-text-v1.5",MODEL_SHA,MODEL_SHA,768,version)
        return self._info

    def encode(self, role: Role, texts):
        if not self.preflight() or not 1<=len(texts)<=4:
            raise RuntimeError("embedding_resource_limit")
        model = self.describe()
        prefix = "search_document: " if role=="document" else "search_query: "
        inputs = [prefix+text for text in texts]
        if any(len(text.encode("utf-8"))>2048 for text in inputs):
            raise ValueError("embedding_context_limit")
        response = self._request("/api/embed",{
            "model":NOMIC_NAME,"input":inputs,"truncate":False,"keep_alive":0,
            "options":{"num_gpu":0,"num_thread":1,"num_ctx":2048},
        })
        values = response.get("embeddings",[])
        if len(values)!=len(texts):
            raise RuntimeError("invalid_embedding_response")
        return [normalize(vector,model.dimension) for vector in values]
