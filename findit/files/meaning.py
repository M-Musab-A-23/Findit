"""Search by purpose with the embedding model already installed in Ollama on this computer."""

from array import array
import heapq
import http.client
import json
from math import sqrt, sumprod
import os
from pathlib import Path
import shutil
import subprocess
from threading import Lock


NAME = "nomic-embed-text"
SIZE = 768
FLOOR = 2 * 1024 ** 3
LOW_FLOOR = 1024 ** 3  # used only after a person chooses it in Settings
# Unrelated text scores about 0.45 to 0.53 with this model.
LEAST = 0.54
LEAST_SHORT = 0.58  # one or two words describe little, so they need a clearer match
BELOW_BEST = 0.1


class NotReady(RuntimeError):
    """The model cannot be used now. The message is a stable reason."""


def available_memory() -> int:
    if os.name != "nt":
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (name, ctypes.c_uint64) for name in ("total", "available", "page_total", "page_available",
                                                 "virtual_total", "virtual_available", "extended")]

    status = Status(length=ctypes.sizeof(Status))
    return status.available if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else 0


class LocalModel:
    """Only ever talks to Ollama on this computer, and never downloads a model."""

    def __init__(self, memory=available_memory):
        self.memory = memory
        self.floor = FLOOR
        self._server: subprocess.Popen | None = None
        self._tried = False
        self._name: str | None = None

    def _request(self, path: str, body: dict | None = None, seconds: float = 5) -> dict:
        connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=seconds)
        try:
            connection.request("POST" if body else "GET", path, json.dumps(body) if body else None,
                               {"Content-Type": "application/json"})
            reply = connection.getresponse()
            data = reply.read(8 * 1024 * 1024)
            if reply.status != 200:
                raise NotReady("model_error")
            return json.loads(data)
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise NotReady("no_service") from error
        finally:
            connection.close()

    def _launch(self) -> None:
        """Start the installed Ollama service once, without a window, if it is not running."""
        if self._tried:
            return
        self._tried = True
        places = [shutil.which("ollama"), os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")]
        program = next((path for path in places if path and os.path.isfile(path)), None)
        if os.name == "nt" and program:
            self._server = subprocess.Popen(
                [program, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={**os.environ, "OLLAMA_HOST": "127.0.0.1:11434"},
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)

    def close(self) -> None:
        if self._server is not None:
            self._server.terminate()
            self._server = None

    @staticmethod
    def _is_known(model: dict) -> bool:
        """Match the model by name and kind. Its fingerprint in this list differs between Ollama versions."""
        return (model.get("name", "").partition(":")[0] == NAME
                and model.get("details", {}).get("family", "nomic-bert") == "nomic-bert")

    def check(self) -> None:
        """Raise NotReady unless the known model is installed and there is memory to load it."""
        if self._name is None:
            try:
                models = self._request("/api/tags").get("models", [])
            except NotReady:
                self._launch()
                raise
            self._name = next((model["name"] for model in models if self._is_known(model)), None)
            if self._name is None:
                raise NotReady("no_model")
        loaded = self._request("/api/ps").get("models", [])
        if self.memory() < self.floor and not any(model.get("name") == self._name for model in loaded):
            raise NotReady("low_memory")

    def encode(self, texts: list[str], role: str, seconds: float = 60) -> list[bytes]:
        self.check()
        reply = self._request("/api/embed", {
            "model": self._name, "input": [f"{role}: {text}" for text in texts], "truncate": True, "keep_alive": "5m",
            "options": {"num_ctx": 2048, "num_thread": max(1, min(4, (os.cpu_count() or 2) // 2))}}, seconds)
        vectors = reply.get("embeddings", [])
        if len(vectors) != len(texts) or any(len(vector) != SIZE for vector in vectors):
            raise NotReady("model_error")
        return [pack(vector) for vector in vectors]


def pack(vector: list[float]) -> bytes:
    """Store one byte per dimension. Rounding moves a similarity by about 0.001."""
    peak = max(map(abs, vector)) or 1
    return array("b", (round(value * 127 / peak) for value in vector)).tobytes()


def _numbers(data: bytes) -> list[int]:
    return memoryview(data).cast("b").tolist()


def _signs(numbers: list[int]) -> int:
    return int("".join("1" if number > 0 else "0" for number in numbers), 2)


class Vectors:
    """Compare signs first, which takes milliseconds in plain Python, then score the best exactly."""

    def __init__(self, connect):
        self.connect = connect
        self.last = 0
        self._lock = Lock()
        self.rows: list[tuple[int, int]] = []

    def refresh(self) -> None:
        with self._lock, self.connect() as db:
            newest, count = db.execute("SELECT coalesce(max(id),0),count(*) FROM vector").fetchone()
            if count < len(self.rows) or newest < self.last:
                self.rows, self.last = [], 0
            rows = [(row["id"], _signs(_numbers(row["data"]))) for row in
                    db.execute("SELECT id,data FROM vector WHERE id>? ORDER BY id", (self.last,))]
            self.rows = self.rows + rows
            self.last = newest

    def search(self, query: bytes, floor: float = LEAST, limit: int = 40) -> list[tuple[int, int | None, float]]:
        """Return text, passage and similarity, best first, once per text."""
        self.refresh()
        numbers = _numbers(query)
        signs = _signs(numbers)
        near = heapq.nsmallest(400, self.rows, key=lambda row: (row[1] ^ signs).bit_count())
        with self.connect() as db:
            marks = ",".join("?" * len(near))
            stored = db.execute(f"SELECT text,passage,data FROM vector WHERE id IN ({marks})",
                                [row[0] for row in near]).fetchall()
        length = sqrt(sumprod(numbers, numbers)) or 1
        best: dict[int, tuple[int, int | None, float]] = {}
        for row in stored:
            other = _numbers(row["data"])
            score = sumprod(numbers, other) / (length * (sqrt(sumprod(other, other)) or 1))
            if row["text"] not in best or score > best[row["text"]][2]:
                best[row["text"]] = row["text"], row["passage"], score
        ranked = sorted(best.values(), key=lambda item: -item[2])[:limit]
        least = max(floor, ranked[0][2] - BELOW_BEST) if ranked else 0
        return [item for item in ranked if item[2] >= least]
