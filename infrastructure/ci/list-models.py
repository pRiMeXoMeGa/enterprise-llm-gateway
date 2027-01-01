"""Lists the models an API key may use, with the official OpenAI library, as an application would.

Used by the product journey (web/admin/e2e-product) once it has made a key in the website. The key comes only
from the GATEWAY_KEY environment variable, never from the command line, and is never printed.
Prints the model names as JSON.
"""

import json
import os

import openai

client = openai.OpenAI(
    base_url=os.environ.get("GATEWAY_URL", "http://127.0.0.1:8000/v1"),
    api_key=os.environ["GATEWAY_KEY"],
    max_retries=0,
)
print(json.dumps([m.id for m in client.models.list()]))
