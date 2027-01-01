"""Step 8 of a call: replace the reserved cost with the real cost.

The frame runs it whenever something was reserved, also when the call failed.
"""

from llm_gateway.call import Call


async def run(call: Call) -> None:
    """Nothing to do until step 1.26."""
