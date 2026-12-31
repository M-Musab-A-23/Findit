"""Run a parser in the approved Ubuntu WSL namespace sandbox."""

from pathlib import Path, PureWindowsPath
import json
import queue
import subprocess
from threading import Thread
from time import monotonic

from findit.config import PACKAGED, PROJECT_ROOT
from findit.ingest.parsers import Block, ParseError


RESULT_LIMIT = 24 * 1024 * 1024
TIMEOUT = 30


def _wsl_path(path: Path) -> str:
    windows = PureWindowsPath(path)
    drive = windows.drive
    if len(drive) != 2 or not drive[0].isalpha() or drive[1] != ":":
        raise ValueError("The parser requires a local drive path")
    return "/mnt/" + drive[0].lower() + "/" + "/".join(windows.parts[1:])


class SandboxedParser:
    def __init__(self, memory_mib: int = 384, file_mib: int = 10):
        if not 32 <= memory_mib <= 384 or not 1 <= file_mib <= 10:
            raise ValueError("Parser resource limits are out of range")
        self.memory_mib = memory_mib
        self.file_bytes = file_mib * 1024 * 1024

    def _command(self, mode: str, *options: str) -> list[str]:
        packages = _wsl_path(PROJECT_ROOT / ("packages" if PACKAGED else ".venv/Lib/site-packages"))
        return [
            "wsl.exe", "-d", "Ubuntu", "--exec", "/usr/bin/timeout", "-k", "1s", "26s",
            "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
            "--cap-drop", "ALL", "--clearenv",
            "--setenv", "PATH", "/usr/bin", "--setenv", "LANG", "C.UTF-8",
            "--setenv", "PYTHONPATH", "/app:/packages",
            "--ro-bind", "/usr/bin/python3.12", "/usr/bin/python3.12",
            "--ro-bind", "/usr/lib/python3.12", "/usr/lib/python3.12",
            "--ro-bind", "/usr/lib/x86_64-linux-gnu", "/usr/lib/x86_64-linux-gnu",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib/x86_64-linux-gnu", "/lib64",
            "--ro-bind", _wsl_path(PROJECT_ROOT / "findit"), "/app/findit",
            "--ro-bind", packages + "/pypdf", "/packages/pypdf",
            "--ro-bind", packages + "/defusedxml", "/packages/defusedxml",
            "--remount-ro", "/", "--chdir", "/app", "--",
            "/usr/bin/python3.12", "-s", "-B", "-m", "findit.ingest.sandbox_entry",
            mode, str(self.memory_mib), *options,
        ]

    def _invoke(self, mode: str, payload: bytes, *options: str, cancelled=lambda: False):
        events: queue.SimpleQueue[tuple[str, bytes | None]] = queue.SimpleQueue()
        try:
            child = subprocess.Popen(
                self._command(mode, *options), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as err:
            raise ParseError("parser_isolation_unavailable") from err

        def send():
            try:
                with child.stdin as stream:
                    stream.write(payload)
            except OSError:
                pass

        def receive():
            try:
                with child.stdout as stream:
                    result = stream.read(RESULT_LIMIT + 1)
                events.put(("result", result))
            except OSError:
                events.put(("io_error", None))

        Thread(target=send, daemon=True).start()
        Thread(target=receive, daemon=True).start()
        deadline = monotonic() + TIMEOUT
        try:
            while monotonic() < deadline:
                if cancelled():
                    raise ParseError("cancelled")
                try:
                    event, result = events.get(timeout=0.1)
                    break
                except queue.Empty:
                    continue
            else:
                raise ParseError("parser_timeout")
            if event != "result" or not result:
                raise ParseError("parser_isolation_unavailable")
            if len(result) > RESULT_LIMIT:
                raise ParseError("output_limit")
            try:
                returncode = child.wait(timeout=max(0.1, deadline - monotonic()))
            except subprocess.TimeoutExpired as err:
                raise ParseError("parser_timeout") from err
            if returncode:
                raise ParseError("parser_timeout" if returncode in (124, 137) else "parser_failure")
            try:
                return json.loads(result)
            except (ValueError, UnicodeError) as err:
                raise ParseError("malformed_worker_response") from err
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)

    def probe(self) -> dict:
        result = self._invoke("probe", b"")
        expected = {"network_denied": True, "fork_denied": True,
                    "host_mount_hidden": True, "memory_bytes": self.memory_mib * 1024 * 1024}
        if result != expected:
            raise ParseError("parser_isolation_unavailable")
        return result

    def parse(self, extension: str, media_type: str, payload: bytes, *, cancelled=lambda: False):
        if len(payload) > self.file_bytes:
            raise ParseError("upload_limit")
        result = self._invoke("parse", payload, extension, media_type, str(self.file_bytes), cancelled=cancelled)
        if not isinstance(result, dict):
            raise ParseError("malformed_worker_response")
        if "error" in result:
            code = result["error"]
            if code not in {"unsupported_format", "mime_mismatch", "upload_limit", "bad_encoding", "output_limit",
                            "binary_input", "empty", "csv_header", "csv_width", "malformed", "encrypted",
                            "no_text", "unsafe_archive", "unsupported_active_content"}:
                code = "malformed_worker_response"
            raise ParseError(code)
        try:
            blocks = [Block(**raw) for raw in result["blocks"]]
            warnings = result["warnings"]
            if not blocks or len(blocks) > 20000 or sum(len(b.display) for b in blocks) > 2000000:
                raise ValueError("Invalid block size")
            if not all(isinstance(b.display, str) and isinstance(b.kind, str) and isinstance(b.location, dict) for b in blocks):
                raise ValueError("Invalid block fields")
            if not isinstance(warnings, list) or not all(isinstance(w, str) for w in warnings):
                raise ValueError("Invalid warnings")
        except (KeyError, TypeError, ValueError) as err:
            raise ParseError("malformed_worker_response") from err
        return blocks, warnings
