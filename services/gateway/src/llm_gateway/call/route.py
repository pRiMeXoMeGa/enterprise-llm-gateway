"""Step 3 of a call: choose the possible models from the route, leaving out any that are not allowed, not healthy or
not in the region.

Step 1.19 chooses one connected model for the model asked for: usable (enabled or preview), of an active account
with an adapter, taking this format, at a place the region approves. Routes with steps, sharing and health come
in step 1.24. The address of its account is checked again just before the call (providers.py).
"""

from llm_gateway.adapters.registry import ADAPTERS
from llm_gateway.call import Call
from llm_gateway.errors import GatewayError
from llm_gateway.published import PublishedSettings
from llm_shared.region import TRIAL_LOCATION, Region

FORMAT = {"chat": "chat_completions"}


class Chooser:
    def __init__(self, published: PublishedSettings, region: Region) -> None:
        self._published, self._places = published, region.location_codes()

    async def run(self, call: Call) -> None:
        if call.model is None:
            return  # only chat chooses a model so far
        assert call.caller is not None
        release = self._published.get(call.caller.organization_id)
        snapshot = release.snapshot if release else {}
        accounts = {a["id"]: a for a in snapshot.get("accounts", [])}
        for d in snapshot.get("deployments", []):
            account = accounts.get(d["account_id"])
            if (
                d["model_id"] == call.model["id"]
                and d["status"] in ("enabled", "preview")
                and FORMAT[call.operation] in d["accepts_formats"]
                and account is not None
                and account["connection_type"] in ADAPTERS
                and self._approved(d["processing_location"], account["is_self_hosted"])
            ):
                call.deployment, call.account = d, account
                return
        raise GatewayError("no_healthy_route")

    def _approved(self, place: str, self_hosted: bool) -> bool:
        """A place the region file approves, or this computer for our own server: the built-in test model."""
        return place in self._places or (place == TRIAL_LOCATION and self_hosted)


async def skip(call: Call) -> None:
    """This step left out, as the frame's own tests do."""
