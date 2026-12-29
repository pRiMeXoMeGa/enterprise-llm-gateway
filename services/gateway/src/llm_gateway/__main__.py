"""Run with: python -m llm_gateway"""

from llm_gateway.app import create_app
from llm_gateway.settings import GatewaySettings
from llm_shared.serve import serve

serve("gateway", GatewaySettings, create_app, lambda s: s.port)
