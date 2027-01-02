"""Which adapter speaks for each connection type. The others come in step 1.21."""

from llm_gateway.adapters import Adapter
from llm_gateway.adapters.openai_chat import OpenAIChat

ADAPTERS: dict[str, Adapter] = {
    "test_model": OpenAIChat(),
    "openai": OpenAIChat(),
    "openai_compatible": OpenAIChat(),  # vLLM, Ollama and others that copy OpenAI's format
}
