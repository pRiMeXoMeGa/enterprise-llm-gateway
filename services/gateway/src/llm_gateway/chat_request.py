"""The requests of the three operations that call a model, exactly as `ChatRequest`, `ResponseRequest` and
`EmbeddingRequest` in api/gateway.openapi.yaml list them. Tests compare them.

A field that is not listed is refused with unsupported_field, never dropped silently. A listed field with a wrong
value is refused with invalid_request. Both name the field, and neither repeats what was sent.
"""

import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from llm_gateway.errors import GatewayError

Tag = Annotated[str, Field(min_length=1, max_length=100)]


class Tags(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Tag | None = None
    module: Tag | None = None
    sub_module: Tag | None = None
    process: Tag | None = None
    api_operation: Tag | None = None
    agent: Tag | None = None
    work_scope: Tag | None = None
    cost_centre: Tag | None = None


class GatewayOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tags: Tags | None = None
    run_id: Annotated[str, Field(max_length=200)] | None = None
    work_item: Annotated[str, Field(max_length=200)] | None = None
    environment: Literal["development", "test", "production"] | None = None
    fallback: Annotated[list[str], Field(max_length=5)] | None = None  # used from step 1.24
    on_mismatch: Literal["adjust", "reject"] | None = None


class Message(BaseModel):
    """One message. Fields beyond these are the provider's to read, as the API file allows."""

    model_config = ConfigDict(extra="allow")

    role: Literal["developer", "system", "user", "assistant", "tool"]
    content: str | list[Any] | None = None
    name: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None


class FunctionTool(BaseModel):
    """Only tools that run in the caller's own code. Tools that run at the provider are refused."""

    model_config = ConfigDict(extra="allow")

    type: Literal["function"]


class StreamOptions(BaseModel):
    model_config = ConfigDict(extra="allow")

    include_usage: bool | None = None


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    messages: Annotated[list[Message], Field(min_length=1)]
    stream: bool = False
    stream_options: StreamOptions | None = None
    temperature: Annotated[float, Field(ge=0, le=2)] | None = None
    top_p: Annotated[float, Field(ge=0, le=1)] | None = None
    max_completion_tokens: Annotated[int, Field(ge=1)] | None = None
    max_tokens: Annotated[int, Field(ge=1)] | None = None  # the older name of max_completion_tokens
    n: Annotated[int, Field(ge=1, le=8)] | None = None
    seed: int | None = None
    stop: str | list[Any] | None = None
    presence_penalty: Annotated[float, Field(ge=-2, le=2)] | None = None
    frequency_penalty: Annotated[float, Field(ge=-2, le=2)] | None = None
    logprobs: bool | None = None
    top_logprobs: Annotated[int, Field(ge=0, le=20)] | None = None
    reasoning_effort: str | None = None
    verbosity: str | None = None
    response_format: dict[str, Any] | None = None
    tools: list[FunctionTool] | None = None
    tool_choice: str | dict[str, Any] | None = None
    parallel_tool_calls: bool | None = None
    prompt_cache_key: str | None = None
    store: Literal[False] | None = None  # provider-side storage is not available
    metadata: Any = None  # accepted, never sent on: the caller gets a warning
    user: Any = None  # as metadata
    gateway: GatewayOptions | None = None


class ResponseRequest(BaseModel):
    """The Responses format. What needs the provider to keep data (store, previous_response_id, conversation,
    background) is not a field, so it is refused as unknown; so are tools that run at the provider."""

    model_config = ConfigDict(extra="forbid")

    model: str
    input: str | Annotated[list[Any], Field(min_length=1)]
    instructions: str | None = None
    stream: bool = False
    stream_options: dict[str, Any] | None = None
    temperature: Annotated[float, Field(ge=0, le=2)] | None = None
    top_p: Annotated[float, Field(ge=0, le=1)] | None = None
    max_output_tokens: Annotated[int, Field(ge=1)] | None = None
    reasoning: dict[str, Any] | None = None
    text: dict[str, Any] | None = None
    tools: list[FunctionTool] | None = None
    tool_choice: str | dict[str, Any] | None = None
    parallel_tool_calls: bool | None = None
    include: list[str] | None = None
    prompt_cache_key: str | None = None
    store: Literal[False] | None = None
    metadata: Any = None
    user: Any = None
    gateway: GatewayOptions | None = None


class EmbeddingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    input: str | list[str] | list[int] | list[list[int]]  # one text, texts, one token list, or token lists
    dimensions: Annotated[int, Field(ge=1)] | None = None
    encoding_format: Literal["float", "base64"] | None = None
    user: Any = None
    gateway: GatewayOptions | None = None


type Request = ChatRequest | ResponseRequest | EmbeddingRequest


def many_inputs(given: object) -> bool:
    """Whether the input of embeddings is a list of inputs, not one text or one list of tokens."""
    return isinstance(given, list) and not (given and isinstance(given[0], int))


def read_json(body: bytes) -> object:
    """The body as JSON, refusing what a provider could not be sent: NaN, Infinity and numbers too large to hold, a
    broken character (a lone
    half of a pair), and nesting so deep that it cannot be read."""

    def constant(name: str) -> object:
        raise ValueError(f"{name} is not a JSON number")

    try:
        data = json.loads(body, parse_constant=constant)
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")  # also 1e400, read as infinity
    except ValueError, RecursionError:
        raise GatewayError("invalid_request", message="The body is not valid JSON.") from None
    return data


def parse_chat(data: object) -> ChatRequest:
    return parse(ChatRequest, data)


def parse[R: BaseModel](kind: type[R], data: object) -> R:
    """The request, checked strictly: a number must be a number and true must be true, as in the API file.
    Refuses the first problem found, naming its field."""
    if not isinstance(data, dict):
        raise GatewayError("invalid_request", message="The body must be a JSON object.")
    try:
        return kind.model_validate(data, strict=True)
    except ValidationError as e:
        problem = e.errors(include_input=False, include_url=False)[0]
        unknown = problem["type"] == "extra_forbidden"  # its place is the caller's own keys, kept as they are
        param = ".".join(str(p) for p in problem["loc"] if unknown or not _kind_of_value(p))[:200] or None
        if unknown or (param or "").startswith(("store", "tools.")):
            raise GatewayError(
                "unsupported_field", message=f"The field {param} is not supported.", param=param
            ) from None
        raise GatewayError("invalid_request", message=f"The field {param} is not valid.", param=param) from None


def _kind_of_value(part: object) -> bool:
    """A part of a field's place that names a kind of value the field may take, such as "str", not a field."""
    return isinstance(part, str) and (part in {"str", "int", "float", "bool", "dict", "list"} or "[" in part)
