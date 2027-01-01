"""Step 2 of a call: check the request against the model's limits, and add missing tags."""

from llm_gateway.call import Call


async def run(call: Call) -> None:
    """Nothing to do until step 1.19."""
