"""Which adapter speaks each format, for each connection type. The others come in step 1.21."""

from llm_gateway.adapters import Adapter
from llm_gateway.adapters.openai_chat import OpenAIChat
from llm_gateway.adapters.openai_embeddings import OpenAIEmbeddings
from llm_gateway.adapters.openai_responses import OpenAIResponses

OPENAI: dict[str, Adapter] = {
    "chat_completions": OpenAIChat(),
    "responses": OpenAIResponses(),
    "embeddings": OpenAIEmbeddings(),
}
ADAPTERS: dict[str, dict[str, Adapter]] = {
    "test_model": OPENAI,
    "openai": OPENAI,
    "openai_compatible": OPENAI,  # vLLM, Ollama and others that copy OpenAI's formats
}
FORMATS = {"chat": "chat_completions", "responses": "responses", "embeddings": "embeddings"}
OTHER = {"chat": "responses", "responses": "chat_completions"}  # the format a chat request can be translated into
