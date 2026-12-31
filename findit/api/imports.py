"""Bound multipart intake before passing staged file handles to the job queue."""

import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError
from python_multipart import MultipartParser
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import parse_options_header
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from findit.api.errors import problem
from findit.ingest.jobs import JobError
from findit.store.blobs import BlobStage


router = APIRouter(prefix="/api/v1")


class Consent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    rights_basis: str
    confirmed: bool
    source_ids: list[str | None]
    retry_of: str | None = None


class MultipartIntake:
    def __init__(self, stage: BlobStage, maximum_files: int, boundary: bytes):
        self.stage = stage
        self.maximum_files = maximum_files
        self.body = bytearray()
        self.field = bytearray()
        self.value = bytearray()
        self.headers: dict[bytes, bytes] = {}
        self.name = ""
        self.filename: str | None = None
        self.media_type = ""
        self.metadata: bytes | None = None
        self.ended = False
        self.parser = MultipartParser(boundary, {
            "on_part_begin": self.begin,
            "on_header_field": lambda d, a, b: self.add_header(self.field, d[a:b]),
            "on_header_value": lambda d, a, b: self.add_header(self.value, d[a:b]),
            "on_header_end": self.header,
            "on_headers_finished": self.header_done,
            "on_part_data": self.add,
            "on_part_end": self.end,
            "on_end": self.finish,
        })

    def begin(self):
        self.headers.clear()
        self.body.clear()

    def add_header(self, buffer, data):
        if len(buffer) + len(data) > 1024:
            raise ValueError("upload_header_limit")
        buffer.extend(data)

    def header(self):
        field = bytes(self.field).lower()
        if field in self.headers or len(self.headers) >= 8:
            raise ValueError("invalid_upload_headers")
        self.headers[field] = bytes(self.value)
        self.field.clear()
        self.value.clear()

    def header_done(self):
        disposition, options = parse_options_header(self.headers.get(b"content-disposition", b""))
        if disposition != b"form-data":
            raise ValueError("invalid_upload_part")
        self.name = options.get(b"name", b"").decode("ascii")
        filename = options.get(b"filename")
        self.filename = filename.decode("utf-8") if filename is not None else None
        self.media_type = self.headers.get(b"content-type", b"").decode("ascii")
        if self.name == "files" and self.filename is not None:
            if len(self.stage.files) >= self.maximum_files:
                raise ValueError("upload_limit")
        elif self.name != "metadata" or self.filename is not None or self.metadata is not None:
            raise ValueError("invalid_upload_part")

    def add(self, data, start, end):
        maximum = self.stage.file_limit if self.filename is not None else 32768
        size = len(self.body) + end - start
        if size > maximum or (self.filename is not None and size + self.stage.total > self.stage.batch_limit):
            raise ValueError("upload_limit")
        self.body.extend(memoryview(data)[start:end])

    def end(self):
        if self.filename is None:
            self.metadata = bytes(self.body)
        else:
            self.stage.append(self.filename, self.media_type, [self.body])

    def finish(self):
        self.ended = True


@router.post("/collections/{cid}/imports", status_code=202)
async def admit_import(request: Request, cid: str):
    jobs = request.app.state.jobs
    if jobs is None:
        return problem(request, 503, "index_unavailable", "Import publication is unavailable.", True)
    media, options = parse_options_header(request.headers.get("content-type", ""))
    boundary = options.get(b"boundary", b"")
    if media != b"multipart/form-data" or not 1 <= len(boundary) <= 70:
        return problem(request, 415, "unsupported_media", "Send a multipart file upload.")
    key = request.headers.get("idempotency-key", "")

    def available():
        with jobs.catalog.read() as connection:
            return connection.execute(
                "SELECT 1 FROM collection WHERE cid=? AND owner=? AND state='active'",
                (cid, request.app.state.owner),
            ).fetchone() is not None

    if not await run_in_threadpool(available):
        return problem(request, 404, "not_found", "The collection is unavailable.")
    settings = request.app.state.settings
    maximum = settings.batch_mib * 1024 * 1024
    stage = BlobStage(settings.runtime / "staging", settings.file_mib * 1024 * 1024, maximum)
    accepted = False
    try:
        intake = MultipartIntake(stage, settings.import_files, boundary)
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > maximum + 128 * 1024:
                raise ValueError("upload_limit")
            await run_in_threadpool(intake.parser.write, chunk)
        await run_in_threadpool(intake.parser.finalize)
        if not intake.ended or intake.metadata is None:
            raise ValueError("invalid_upload")
        consent = Consent.model_validate_json(intake.metadata)
        if not consent.confirmed:
            raise ValueError("rights_confirmation_required")
        job, accepted = await run_in_threadpool(
            jobs.admit, request.app.state.owner, cid, key, stage, consent.rights_basis,
            consent.source_ids, {"retry_of": consent.retry_of},
        )

        def admitted():
            with jobs.catalog.read() as connection:
                return connection.execute(
                    "SELECT state, phase, counts, cancel_requested, output_gid, safe_code FROM job WHERE job_id=?", (job,),
                ).fetchone()

        row = await run_in_threadpool(admitted)
        return JSONResponse(
            {"job_id": job, "cid": cid, "kind": "import", "state": row["state"], "phase": row["phase"],
             "counts": json.loads(row["counts"]), "cancel_requested": bool(row["cancel_requested"]),
             "output_gid": row["output_gid"], "warnings": [row["safe_code"]] if row["safe_code"] else []},
            status_code=202, headers={"Location": f"/api/v1/jobs/{job}"},
        )
    except JobError as error:
        code = error.code
        status = {"not_found": 404, "idempotency_conflict": 409, "queue_full": 429}.get(code, 422)
        response = problem(request, status, code, "The import could not be queued.", status == 429)
        if status == 429:
            response.headers["Retry-After"] = "5"
        return response
    except (ValueError, MultipartParseError, ValidationError, ClientDisconnect) as error:
        if isinstance(error, ValueError) and error.args and error.args[0] == "upload_limit":
            return problem(request, 413, "upload_limit", "The file or batch exceeds the upload limit.")
        return problem(request, 422, "invalid_upload", "Check the file names and consent fields.")
    finally:
        if not accepted:
            stage.discard()
