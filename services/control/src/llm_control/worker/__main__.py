"""Run with: python -m llm_control.worker"""

from llm_control.settings import WorkerSettings
from llm_control.worker.app import create_worker_app
from llm_shared.serve import serve

serve("worker", WorkerSettings, create_worker_app, lambda s: s.port)
