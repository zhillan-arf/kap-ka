"""API-only intake and retrieval. PDF parsing and model requests stay off the request path."""

import asyncio
import secrets
import sqlite3
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from . import __version__
from .compare import CompareRequest, Comparison, compare
from .config import Settings
from .extraction import ExtractionFailed, check_envelope
from .models import Metadata, Report, Session, SkillInfo, State, Subject
from .playbooks import load_skill
from .render import markdown
from .store import QueueFull, Store

AUTH = HTTPBearer(auto_error=False)
UPLOAD_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file", "metadata"],
                    "additionalProperties": False,
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "metadata": {
                            "type": "string",
                            "contentMediaType": "application/json",
                            "contentSchema": {"$ref": "#/components/schemas/Metadata"},
                            "example": '{"subject":"physics"}',
                            "description": "JSON string matching Metadata.",
                        },
                    },
                },
                "encoding": {"file": {"contentType": "application/pdf"}},
            }
        },
    }
}


async def read_upload(request: Request, settings: Settings) -> tuple[Metadata, bytes]:
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "multipart/form-data":
        raise HTTPException(415, "Use multipart/form-data")
    max_request = settings.max_bytes + 64 * 1024
    if length := request.headers.get("content-length"):
        if not length.isdecimal() or len(length) > 18:
            raise HTTPException(400, "Invalid content length")
        if int(length) > max_request:
            raise HTTPException(413, "Upload too large")

    async def bounded():
        total = 0
        async for part in request.stream():
            total += len(part)
            if total > max_request:
                raise HTTPException(413, "Upload too large")
            yield part

    try:
        form = await MultiPartParser(
            request.headers, bounded(), max_files=1, max_fields=1, max_part_size=16 * 1024
        ).parse()
    except (MultiPartException, ValueError) as exc:
        raise HTTPException(400, "Invalid multipart data or field limits exceeded") from exc
    try:
        file, raw = form.get("file"), form.get("metadata")
        if not isinstance(file, UploadFile) or not isinstance(raw, str):
            raise HTTPException(422, "Expected one file and one metadata JSON field")
        if file.content_type not in ("application/pdf", "application/octet-stream"):
            raise HTTPException(415, "Expected a PDF file")
        try:
            metadata = Metadata.model_validate_json(raw)
        except ValidationError as exc:
            # Return actionable field errors without echoing page contents or user values.
            raise HTTPException(
                422,
                [
                    {"field": list(e["loc"]), "message": e["msg"]}
                    for e in exc.errors(include_input=False, include_url=False)
                ],
            ) from exc
        if metadata.allow_online and not settings.web_enabled:
            raise HTTPException(422, "Online checks are disabled by the operator")
        data = await file.read(settings.max_bytes + 1)
        if len(data) > settings.max_bytes:
            raise HTTPException(413, "PDF too large")
        try:
            check_envelope(data, settings)
        except ExtractionFailed as exc:
            raise HTTPException(422, "Empty, invalid or truncated PDF") from exc
        return metadata, data
    finally:
        await form.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    store = Store(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store.initialize()
        for subject in Subject:
            load_skill(subject)
        yield

    app = FastAPI(
        title="Kap-ka paper evaluation",
        version=__version__,
        description="Private editorial screening. Treat the session ID as a secret.",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def private_response(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(sqlite3.Error)
    async def store_error(request, exc):
        return JSONResponse(
            {"detail": "Storage unavailable"}, status_code=503, headers={"Retry-After": "5"}
        )

    async def authorize(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(AUTH)]):
        if settings.api_key:
            expected = settings.api_key.get_secret_value().encode()
            if not credentials or not secrets.compare_digest(
                credentials.credentials.encode(), expected
            ):
                raise HTTPException(
                    401, "Invalid bearer credential", headers={"WWW-Authenticate": "Bearer"}
                )

    protected = [Depends(authorize)]
    # Reserve space for multipart overhead and application temporaries on the
    # 128 MiB tmpfs. A burst of uploads should leave room for polling and deletion.
    slots = asyncio.Semaphore(max(1, min(4, 96 // settings.max_pdf_mb)))

    async def reserve():
        if slots.locked():
            raise HTTPException(503, "Intake busy", headers={"Retry-After": "2"})
        async with slots:
            yield

    bounded_requests = [*protected, Depends(reserve)]

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        if not store.ready():
            raise HTTPException(503, "No recent worker heartbeat")
        return {"status": "ready"}

    @app.get("/v1/subjects", dependencies=protected)
    def subjects() -> list[SkillInfo]:
        return [load_skill(s).info for s in Subject]

    @app.post(
        "/v1/sessions",
        status_code=202,
        openapi_extra=UPLOAD_SCHEMA,
        dependencies=bounded_requests,
        responses={
            400: {"description": "Malformed form"},
            413: {"description": "Upload exceeds limit"},
            415: {"description": "Unsupported media type"},
            422: {"description": "Invalid metadata or PDF"},
            503: {"description": "Capacity reached or store unavailable"},
        },
    )
    async def submit(request: Request, response: Response) -> Session:
        """Queue one PDF with a JSON metadata form field."""
        metadata, pdf = await read_upload(request, settings)
        try:
            session = await run_in_threadpool(store.enqueue, metadata, pdf)
        except QueueFull as exc:
            raise HTTPException(503, "Capacity reached", headers={"Retry-After": "60"}) from exc
        response.headers["Location"] = f"/v1/sessions/{session.session_id}"
        response.headers["Retry-After"] = "2"
        return session

    def resolve(session_id: str) -> Session:
        session = store.get(session_id)
        if not session:
            raise HTTPException(404, "Session not found")
        return session

    @app.get("/v1/sessions/{session_id}", dependencies=protected)
    def status(session_id: str, response: Response) -> Session:
        session = resolve(session_id)
        if session.state in (State.RUNNING, State.QUEUED):
            response.headers["Retry-After"] = "2"
        return session

    def resolved_report(session_id: str) -> Report:
        session = resolve(session_id)
        if session.state != State.COMPLETED:
            raise HTTPException(409, {"state": session.state, "error": session.error})
        report = store.report(session_id)
        if not report:
            raise HTTPException(404, "Session not found")
        return report

    responses: dict[int | str, dict[str, Any]] = {
        404: {"description": "Unknown or expired session"},
        409: {"description": "Report not ready"},
    }

    @app.get("/v1/sessions/{session_id}/report", responses=responses, dependencies=protected)
    def report(session_id: str) -> Report:
        return resolved_report(session_id)

    @app.get(
        "/v1/sessions/{session_id}/report.md",
        dependencies=protected,
        response_class=Response,
        responses={
            **responses,
            200: {"content": {"text/markdown": {"schema": {"type": "string"}}}},
        },
    )
    def report_markdown(session_id: str) -> Response:
        return Response(
            markdown(resolved_report(session_id)),
            media_type="text/markdown",
            headers={"Content-Disposition": 'attachment; filename="screening.md"'},
        )

    def compare_reports(ids: list[str]) -> Comparison:
        try:
            return compare([resolved_report(token) for token in ids])
        except ValueError as exc:
            raise HTTPException(422, "Supply distinct PDFs for comparison") from exc

    @app.post(
        "/v1/comparisons",
        dependencies=bounded_requests,
        responses={
            **responses,
            413: {"description": "Comparison request too large"},
            415: {"description": "Use application/json"},
            422: {"description": "Invalid session selection or identical files"},
            503: {"description": "Capacity reached or store unavailable"},
        },
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": CompareRequest.model_json_schema()}},
            }
        },
    )
    async def compare_selected(request: Request) -> Comparison:
        """Compare 2 to 8 completed sessions, in order. No new records are stored."""
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
            raise HTTPException(415, "Use application/json")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 4096:
                raise HTTPException(413, "Comparison request too large")
            body.extend(chunk)
        try:
            ids = CompareRequest.model_validate_json(body).session_ids
        except ValidationError as exc:
            raise HTTPException(422, "Expected 2 to 8 session IDs") from exc
        return await run_in_threadpool(compare_reports, ids)

    @app.delete("/v1/sessions/{session_id}", status_code=204, dependencies=protected)
    def remove(session_id: str) -> Response:
        """Remove the original and result. A running attempt can no longer publish."""
        if not store.delete(session_id):
            raise HTTPException(404, "Session not found")
        return Response(status_code=204)

    # Multipart parsing is manual to cap streamed bodies before they spill to disk.
    schema = app.openapi()
    meta = Metadata.model_json_schema(ref_template="#/components/schemas/{model}")
    schema["components"]["schemas"].update(meta.pop("$defs", {}), Metadata=meta)
    if not settings.api_key:
        for path in schema["paths"].values():
            for operation in path.values():
                operation.pop("security", None)
    return app
