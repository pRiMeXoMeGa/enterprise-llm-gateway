"""Step 3 of a call: choose the possible models from the route, leaving out any that are not allowed, not healthy or
not in the region.
"""

from llm_gateway.call import Call


async def run(call: Call) -> None:
    """Nothing to do until step 1.24."""
