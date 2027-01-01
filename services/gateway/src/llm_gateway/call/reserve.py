"""Step 5 of a call: in one step in Valkey, check emergency stops, then limits, then budgets, and reserve the cost.

Sets call.reserved, so the frame gives the reservation back if the call fails.
"""

from llm_gateway.call import Call


async def run(call: Call) -> None:
    """Nothing to do until step 1.25."""
