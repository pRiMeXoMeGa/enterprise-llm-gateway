"""Step 9 of a call: put one usage record on the queue.

The frame runs it for every call of a known caller, also a refused or failed one.
"""

from llm_gateway.call import Call


async def run(call: Call) -> None:
    """Nothing to do until step 1.23."""
