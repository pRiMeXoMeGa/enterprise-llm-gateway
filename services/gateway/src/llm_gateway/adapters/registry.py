"""Which adapters serve each of our formats, for each connection type.

A connected model lists the provider's formats it takes (accepts_formats). One account can hold models that speak
different formats: a Microsoft Foundry resource holds GPT, which speaks OpenAI's formats, and Claude, which speaks
Anthropic's. For each of our formats the adapters are listed in order, and the first whose format the model takes is
used. Amazon Bedrock and SageMaker come in part 2 of step 1.21.

Microsoft Foundry's addresses hold the format in their path, so its account has an empty base path: GPT is under
/openai/v1 and Claude under /anthropic/v1, on the same resource.
"""

from llm_gateway.adapters import Adapter
from llm_gateway.adapters.anthropic_messages import AnthropicMessages
from llm_gateway.adapters.openai_chat import OpenAIChat
from llm_gateway.adapters.openai_embeddings import OpenAIEmbeddings
from llm_gateway.adapters.openai_responses import OpenAIResponses

OPENAI: dict[str, tuple[Adapter, ...]] = {
    "chat_completions": (OpenAIChat(),),
    "responses": (OpenAIResponses(),),
    "embeddings": (OpenAIEmbeddings(),),
}
ADAPTERS: dict[str, dict[str, tuple[Adapter, ...]]] = {
    "test_model": OPENAI,
    "openai": OPENAI,
    "openai_compatible": OPENAI,  # vLLM, Ollama and others that copy OpenAI's formats
    # The region approves Anthropic only for processing in the US, so every call asks for it.
    "anthropic": {"chat_completions": (AnthropicMessages("/messages", inference_geo="us"),)},
    "azure_foundry": {
        "chat_completions": (OpenAIChat("/openai/v1/chat/completions"), AnthropicMessages("/anthropic/v1/messages")),
        "responses": (OpenAIResponses("/openai/v1/responses"),),
        "embeddings": (OpenAIEmbeddings("/openai/v1/embeddings"),),
    },
}
FORMATS = {"chat": "chat_completions", "responses": "responses", "embeddings": "embeddings"}
OTHER = {"chat": "responses", "responses": "chat_completions"}  # the format a chat request can be translated into


def adapter_for(connection_type: str, ours: str, accepts: list[str]) -> Adapter | None:
    """The adapter that takes our format `ours` and speaks a format the connected model takes, if there is one."""
    for adapter in ADAPTERS.get(connection_type, {}).get(ours, ()):
        if adapter.wire in accepts:
            return adapter
    return None
