"""Asks a model one question through the Gateway, with the official OpenAI library, as an application would.

Used by the product journey (web/admin/e2e-product) once it has made a key in the website. The key comes only
from the GATEWAY_KEY environment variable, never from the command line, and is never printed. The question is
made up. Prints the answer's token counts and the Gateway's cost as JSON, not the answer itself.
"""

import json
import os
import sys

import openai

client = openai.OpenAI(
    base_url=os.environ.get("GATEWAY_URL", "http://127.0.0.1:8000/v1"),
    api_key=os.environ["GATEWAY_KEY"],
    max_retries=0,
)
raw = client.chat.completions.with_raw_response.create(
    model=sys.argv[1], messages=[{"role": "user", "content": "Hello from the product journey."}]
)
reply = raw.parse()
assert reply.usage is not None
print(
    json.dumps(
        {
            "answered": bool(reply.choices[0].message.content),
            "prompt_tokens": reply.usage.prompt_tokens,
            "completion_tokens": reply.usage.completion_tokens,
            "cost": json.loads(raw.text)["gateway"]["cost"],
            "model": raw.headers.get("gateway-model"),
        }
    )
)
