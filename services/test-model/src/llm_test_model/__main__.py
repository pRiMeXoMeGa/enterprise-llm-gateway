"""Run with: python -m llm_test_model"""

from llm_shared.serve import serve
from llm_test_model.app import create_app
from llm_test_model.settings import TestModelSettings

serve("test-model", TestModelSettings, create_app, lambda s: s.port)
