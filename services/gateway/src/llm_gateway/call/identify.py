"""Step 1 of a call: read the key or token, and find the organization, project, team and person.

There are no keys before step 1.18, so every call is refused as an unknown caller. Nothing is saved for it.
"""

from llm_gateway.call import Call
from llm_gateway.errors import GatewayError


async def run(call: Call) -> None:
    """Sets call.identified once the caller is known. From step 1.18."""
    raise GatewayError("invalid_key")
