"""Read document text in one restricted helper process that is reused between files.

Findit opens the file and sends its bytes. The helper cannot open other files, use the network or
start programs, has a memory limit, and is stopped when a file takes too long.
"""

import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from threading import Lock, Timer
from time import monotonic


PACKAGE = Path(__file__).resolve().parents[1]
MEMORY = 768 * 1024 * 1024
SECONDS = 90
SOFT_SECONDS = 45
TEXT_LIMIT = 2_000_000
REPLY_LIMIT = 48 * 1024 * 1024
BINARY = {"pdf": 60, "docx": 40, "pptx": 80, "xlsx": 25}
PLAIN = {"txt", "md", "csv", "html", "htm"}
READABLE = (*BINARY, *sorted(PLAIN))
PLAIN_BYTES = 2 * 1024 * 1024


class ReadError(Exception):
    """A stable reason why a file has no searchable text."""


# Helper side


def _limit_memory() -> bool:
    if os.name != "nt":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (2 * MEMORY, 2 * MEMORY))
        return True
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD),
                    ("minimum_set", ctypes.c_size_t), ("maximum_set", ctypes.c_size_t), ("processes", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t),
                    ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    limits = Extended()
    limits.basic.flags = 0x100 | 0x8 | 0x2000  # process memory, active process count, end with the job
    limits.basic.processes = 1
    limits.process_memory = MEMORY
    return bool(job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
                and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()))


def _command() -> list[str]:
    from findit.config import PACKAGED
    if PACKAGED:
        return [str(Path(sys.executable).with_name("findit-reader" + (".exe" if os.name == "nt" else "")))]
    return [sys.executable, "-B", "-m", "findit.files.reader"]


def _restrict() -> None:
    """Refuse everything a text parser has no reason to do. Python cannot remove this hook again."""
    library = tuple({os.path.normcase(os.path.abspath(path)) + os.sep for path in (sys.prefix, sys.base_prefix, PACKAGE)})
    # The packaged helper keeps its own Python modules inside its program file.
    program = os.path.normcase(os.path.abspath(sys.executable))
    banned = ("socket.", "subprocess.", "shutil.", "ctypes.", "winreg.", "ftplib.", "smtplib.", "http.", "urllib.",
              "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.startfile", "os.remove", "os.rename",
              "os.mkdir", "os.rmdir", "os.link", "os.symlink", "os.truncate", "os.chmod", "os.putenv", "sqlite3.")

    def hook(event, details):
        if event == "open":
            path, mode, flags = details
            writing = (isinstance(mode, str) and any(letter in mode for letter in "wax+")) or (
                isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))
            if writing or not isinstance(path, str):
                raise PermissionError("not available to the reader")
            path = os.path.normcase(os.path.abspath(path))
            if path != program and not path.startswith(library):
                raise PermissionError("not available to the reader")
        elif event.startswith(banned):
            raise PermissionError("not available to the reader")

    sys.addaudithook(hook)


def _pdf(data: bytes, deadline: float):
    """Unlike an import, keep the pages read so far when a book is too long."""
    from io import BytesIO
    from pypdf import PdfReader
    from findit.ingest.parsers import ParseError
    start = data[:1024].find(b"%PDF-")
    if start < 0:
        raise ParseError("mime_mismatch")
    pdf = PdfReader(BytesIO(data[start:]), strict=False)
    if pdf.is_encrypted:
        try:
            opened = pdf.decrypt("")
        except Exception:
            opened = False
        if not opened:
            raise ParseError("encrypted")
    parts, size, broken = [], 0, 0
    for number, page in enumerate(pdf.pages, 1):
        if size > TEXT_LIMIT or monotonic() > deadline:
            return parts, True
        try:
            text = page.extract_text().strip()
        except Exception:
            broken += 1
            continue
        size += len(text)
        if text:
            parts.append((text, {"page": number}))
    if not parts:
        raise ParseError("malformed" if broken else "no_text")
    return parts, False


def extract(extension: str, data: bytes, cut: bool = False) -> dict:
    from findit.ingest.parsers import csv, docx, html, office, text
    if extension == "pdf":
        parts, partial = _pdf(data, monotonic() + SOFT_SECONDS)
    else:
        partial = cut
        if cut:
            data = data[:data.rfind(b"\n") + 1] or data
        if extension == "docx":
            blocks, _ = docx.parse(data)
        elif extension in {"pptx", "xlsx"}:
            blocks, _ = office.parse(data, extension)
        elif extension == "csv":
            blocks, _ = csv.parse(data)
        elif extension in {"html", "htm"}:
            blocks, _ = html.parse(data)
        else:
            blocks, _ = text.parse(data, markdown=extension == "md")
        keep = ("page", "slide", "sheet", "row_start", "row_end", "line_start", "line_end", "paragraph")
        parts, size = [], 0
        for block in blocks:
            size += len(block.display)
            if size > TEXT_LIMIT:
                partial = True
                break
            parts.append((block.display, {key: block.location[key] for key in keep if key in block.location}))
    return {"parts": parts, "partial": partial}


def serve() -> None:
    source, sink = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr
    from findit.ingest.parsers import ParseError, csv, docx, html, office, pdf, text  # noqa: F401
    import defusedxml.ElementTree  # noqa: F401
    import pypdf  # noqa: F401

    def reply(value):
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
        sink.write(struct.pack(">I", len(payload)) + payload)
        sink.flush()

    limited = _limit_memory()
    _restrict()
    reply({"limited": limited})
    while header := source.read(4):
        request = json.loads(source.read(struct.unpack(">I", header)[0]))
        data = source.read(request["size"])
        try:
            reply(extract(request["extension"], data, request["cut"]))
        except ParseError as error:
            reply({"error": str(error)})
        except MemoryError:
            os._exit(3)
        except Exception:
            reply({"error": "malformed"})


# Findit side


class Reader:
    def __init__(self, seconds: float = SECONDS):
        self.seconds = seconds
        self.limited = False
        self._child: subprocess.Popen | None = None
        self._lock = Lock()

    @staticmethod
    def _receive(child: subprocess.Popen) -> dict:
        header = child.stdout.read(4)
        size = struct.unpack(">I", header)[0] if len(header) == 4 else REPLY_LIMIT + 1
        payload = child.stdout.read(size) if size <= REPLY_LIMIT else b""
        if len(payload) != size:
            raise ReadError("reader_stopped")
        return json.loads(payload)

    def _start(self) -> subprocess.Popen:
        flags = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) if os.name == "nt" else 0
        child = self._child = subprocess.Popen(
            _command(), cwd=PACKAGE.parent, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)
        self.limited = self._receive(child)["limited"]
        return child

    def close(self) -> None:
        child, self._child = self._child, None
        if child is not None:
            child.kill()
            child.wait()
            for stream in (child.stdin, child.stdout):
                try:
                    stream.close()
                except OSError:
                    pass  # Bytes meant for a stopped helper cannot be delivered.

    def read(self, extension: str, data: bytes, cut: bool = False) -> dict:
        with self._lock:
            slow = []

            def stop():
                slow.append(True)
                if self._child is not None:
                    self._child.kill()

            timer = Timer(self.seconds, stop)
            timer.daemon = True
            timer.start()
            try:
                child = self._child or self._start()
                if slow:
                    raise ReadError("too_slow")
                request = json.dumps({"extension": extension, "size": len(data), "cut": cut}).encode()
                child.stdin.write(struct.pack(">I", len(request)) + request + data)
                child.stdin.flush()
                reply = self._receive(child)
            except (OSError, ReadError, ValueError) as error:
                self.close()
                raise ReadError("too_slow" if slow else "reader_stopped") from error
            finally:
                timer.cancel()
        if "error" in reply:
            raise ReadError(reply["error"])
        return reply


if __name__ == "__main__":
    serve()
