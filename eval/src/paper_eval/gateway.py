"""Outbound local inference contract. OpenAPI is generated from these wire models."""

from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, Field

from .config import Settings
from .models import Model
from .net import request_bytes


class Message(Model):
    role: Literal["system", "user", "assistant"]
    content: str


class ResponseFormat(Model):
    type: Literal["json_object"] = "json_object"


class ChatRequest(Model):
    model: str
    messages: list[Message]
    temperature: Literal[0] = 0
    max_tokens: int = 3500
    stream: Literal[False] = False
    response_format: ResponseFormat = Field(default_factory=ResponseFormat)


# Providers may include additional envelope fields (usage, model, IDs, etc.).
class ChatMessage(BaseModel):
    content: str = Field(min_length=2, max_length=48_000)


class Choice(BaseModel):
    message: ChatMessage
    finish_reason: str | None = None


class ChatResponse(BaseModel):
    choices: Annotated[list[Choice], Field(min_length=1)]


def complete(client: httpx.Client, settings: Settings, messages: list[Message]) -> str:
    if not settings.llm_url or not settings.llm_model:
        raise ValueError("No model configured")
    headers = {}
    if settings.llm_key:
        headers["Authorization"] = "Bearer " + settings.llm_key.get_secret_value()
    body = ChatRequest(model=settings.llm_model, messages=messages)
    data = request_bytes(
        client,
        "POST",
        str(settings.llm_url),
        limit=256_000,
        timeout=settings.llm_timeout,
        headers=headers,
        payload=body.model_dump(),
    )
    choice = ChatResponse.model_validate_json(data).choices[0]
    if choice.finish_reason not in (None, "stop"):
        raise ValueError("Incomplete model response")
    return choice.message.content


def openapi() -> dict:
    schemas = {}
    for model in (ChatRequest, ChatResponse):
        schema = model.model_json_schema(
            ref_template="#/components/schemas/{model}", mode="serialization"
        )
        schemas.update(schema.pop("$defs", {}))
        schemas[model.__name__] = schema

    def content(name: str):
        return {"application/json": {"schema": {"$ref": f"#/components/schemas/{name}"}}}

    # All request fields below are sent on every request, even fields with defaults.
    schemas["ChatRequest"]["required"] = list(schemas["ChatRequest"]["properties"])
    schemas["ResponseFormat"]["required"] = ["type"]
    spec = {
        "openapi": "3.1.0",
        "info": {
            "title": "Kap-ka local review model adapter",
            "version": "1.0.0",
            "description": "Non-streaming subset of chat completions. The first choice's message.content must encode one JSON object conforming to agent-reply.schema.json. Configure the full endpoint in EVAL_LLM_URL.",
        },
        "paths": {
            "/v1/chat/completions": {
                "post": {
                    "operationId": "completeReview",
                    "security": [{}, {"bearer": []}],
                    "requestBody": {"required": True, "content": content("ChatRequest")},
                    "responses": {
                        "200": {
                            "description": "Single completion",
                            "content": content("ChatResponse"),
                        },
                        "default": {"description": "Inference unavailable"},
                    },
                }
            }
        },
        "components": {
            "schemas": schemas,
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
        },
    }
    return spec
