"""Entry point used only inside the isolated Linux parser worker."""

import ctypes
import errno
import json
import os
from pathlib import Path
import resource
import socket
import sys

from findit.ingest.parsers import ParseError
from findit.ingest.worker import parse_sandboxed


def enforce_limits(memory_mib: int) -> None:
    size = memory_mib * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (size, size))
    resource.setrlimit(resource.RLIMIT_CPU, (20, 21))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    seccomp = ctypes.CDLL("libseccomp.so.2")
    seccomp.seccomp_init.argtypes = [ctypes.c_uint32]
    seccomp.seccomp_init.restype = ctypes.c_void_p
    seccomp.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    seccomp.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    seccomp.seccomp_load.argtypes = [ctypes.c_void_p]
    seccomp.seccomp_release.argtypes = [ctypes.c_void_p]
    context = seccomp.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not context:
        raise RuntimeError("Unable to initialize seccomp")
    try:
        action = 0x00050000 | errno.EPERM  # SCMP_ACT_ERRNO
        for name in ("socket", "socketpair", "fork", "vfork", "clone", "clone3", "execve", "execveat"):
            syscall = seccomp.seccomp_syscall_resolve_name(name.encode())
            if syscall < 0 or seccomp.seccomp_rule_add(context, action, syscall, 0):
                raise RuntimeError("Unable to add parser syscall restriction")
        if seccomp.seccomp_load(context):
            raise RuntimeError("Unable to enforce parser syscall restrictions")
    finally:
        seccomp.seccomp_release(context)


def probe() -> dict:
    def denied(call):
        try:
            call()
        except PermissionError:
            return True
        return False

    def new_socket():
        with socket.socket():
            pass

    def fork_child():
        child = os.fork()
        if child == 0:
            os._exit(1)
        os.waitpid(child, 0)

    return {"network_denied": denied(new_socket), "fork_denied": denied(fork_child),
            "host_mount_hidden": not Path("/mnt/d").exists(),
            "memory_bytes": resource.getrlimit(resource.RLIMIT_AS)[0]}


def main():
    mode, memory = sys.argv[1:3]
    enforce_limits(int(memory))
    if mode == "probe":
        print(json.dumps(probe()), flush=True)
        return
    extension, media_type, limit = sys.argv[3:6]
    maximum = int(limit)
    payload = sys.stdin.buffer.read(maximum + 1)
    try:
        if len(payload) > maximum:
            raise ParseError("upload_limit")
        blocks, warnings = parse_sandboxed(extension, media_type, payload)
        result = {
            "blocks": [{"display": x.display, "kind": x.kind, "location": x.location} for x in blocks],
            "warnings": warnings,
        }
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    except ParseError as err:
        print(json.dumps({"error": str(err)}))
    except Exception:
        print('{"error":"malformed"}')


if __name__ == "__main__":
    main()
