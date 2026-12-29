"""Run with: python -m llm_control"""

from llm_control.app import create_app
from llm_control.settings import ControlSettings
from llm_shared.serve import serve

serve("control", ControlSettings, create_app, lambda s: s.port)
