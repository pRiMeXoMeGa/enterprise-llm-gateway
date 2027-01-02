"""Step 3 of a call: choose the possible models from the route, leaving out any that are not allowed, not healthy or
not in the region.

Step 1.19 chooses one connected model for the model asked for: usable (enabled or preview), of an active account
with an adapter, at a place the region approves. From step 1.20, one that takes the caller's format comes first; a
chat request can otherwise go to one that takes the other chat format, translated (adapters/translate.py). Routes
with steps, sharing and health come in step 1.24. The address of its account is checked again just before the call
(providers.py).
"""

from llm_gateway.adapters.registry import ADAPTERS, FORMATS, OTHER, adapter_for
from llm_gateway.adapters.translate import chat_from_responses, responses_from_chat
from llm_gateway.call import Call
from llm_gateway.call.check import warning
from llm_gateway.errors import GatewayError
from llm_gateway.published import PublishedSettings
from llm_shared.region import TRIAL_LOCATION, Region


class Chooser:
    def __init__(self, published: PublishedSettings, region: Region) -> None:
        self._published, self._places = published, region.location_codes()

    async def run(self, call: Call) -> None:
        if call.model is None:
            return  # only the operations that call a model choose one
        assert call.caller is not None and call.sent is not None
        release = self._published.get(call.caller.organization_id)
        snapshot = release.snapshot if release else {}
        accounts = {a["id"]: a for a in snapshot.get("accounts", [])}
        usable = [
            (d, accounts[d["account_id"]])
            for d in snapshot.get("deployments", [])
            if d["model_id"] == call.model["id"]
            and d["status"] in ("enabled", "preview")
            and d["account_id"] in accounts
            and accounts[d["account_id"]]["connection_type"] in ADAPTERS
            and self._approved(d["processing_location"], accounts[d["account_id"]]["is_self_hosted"])
        ]
        own, other = FORMATS[call.operation], OTHER.get(call.operation)
        for speaks in (own, other):  # a provider that speaks the caller's format first, as nothing is translated
            for d, account in usable:
                adapter = (
                    None if speaks is None else adapter_for(account["connection_type"], speaks, d["accepts_formats"])
                )
                if adapter is not None:
                    call.deployment, call.account, call.speaks, call.adapter = d, account, speaks, adapter
                    if speaks != own:
                        translate = chat_from_responses if speaks == "chat_completions" else responses_from_chat
                        call.sent, notes = translate(call.sent)
                        call.warnings += [warning(*note) for note in notes]
                    if adapter.wire != own:
                        call.warnings.append(warning("format_converted", "model", own, adapter.wire))
                    call.sent, notes = adapter.fit(call.sent, call.adjust)  # or refused, naming the field
                    call.warnings += [warning(*note) for note in notes]
                    return
        raise GatewayError("no_healthy_route")

    def _approved(self, place: str, self_hosted: bool) -> bool:
        """A place the region file approves, or this computer for our own server: the built-in test model."""
        return place in self._places or (place == TRIAL_LOCATION and self_hosted)


async def skip(call: Call) -> None:
    """This step left out, as the frame's own tests do."""
