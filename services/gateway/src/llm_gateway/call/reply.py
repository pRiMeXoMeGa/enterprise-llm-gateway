"""Step 7 of a call: send the reply, part by part when streaming (streaming from the second part of step 1.19).

The reply is the provider's answer in our format, named by the model that was asked for, with the `gateway` part:
request ID, run ID, model, provider, region, attempts, fallback, the exact cost and every warning.
"""

from datetime import UTC, datetime

from fastapi.responses import JSONResponse

from llm_gateway.call import Call
from llm_gateway.pricing import price_in_force, priced
from llm_gateway.published import PublishedSettings


class Replier:
    def __init__(self, published: PublishedSettings, region: str) -> None:
        self._published, self._region = published, region

    async def run(self, call: Call) -> None:
        if call.answer is None or call.model is None or call.deployment is None or call.caller is None:
            return
        release = self._published.get(call.caller.organization_id)
        snapshot = release.snapshot if release else {}
        lines = price_in_force(snapshot, call.model["id"], call.deployment["service_tier"], datetime.now(UTC))
        call.cost = priced(lines, call.answer.usage)
        name = call.model["name"]
        body = {
            **call.answer.body,
            "model": name,
            "gateway": {
                "request_id": call.request_id,
                "run_id": call.run_id,
                "model": name,
                "provider": call.model["provider"],
                "region": self._region,
                "attempts": call.attempts,
                "used_fallback": False,
                "cost": call.cost.shown(),
                "warnings": call.warnings,
            },
        }
        call.response = JSONResponse(body, headers={"Gateway-Model": name})


async def skip(call: Call) -> None:
    """This step left out, as the frame's own tests do."""
