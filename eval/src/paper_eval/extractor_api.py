"""Internal Docker service with no access to the store, secrets or public internet."""

import asyncio

from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .config import Settings
from .extraction import Extraction, ExtractionFailed, run_child

app = FastAPI(openapi_url=None)
settings = Settings()
slot = asyncio.Semaphore(1)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/extract")
async def extract_pdf(request: Request) -> Extraction:
    if slot.locked():
        raise HTTPException(503, "Busy")
    async with slot:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > settings.max_bytes:
                raise HTTPException(413, "Too large")
            data.extend(chunk)
        try:
            return await run_in_threadpool(run_child, bytes(data), settings)
        except ExtractionFailed as exc:
            raise HTTPException(422, exc.code, headers={"X-Extraction-Error": exc.code}) from exc
