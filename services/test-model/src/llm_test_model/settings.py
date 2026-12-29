"""Settings of the test model."""

from typing import Annotated

from pydantic import Field

from llm_shared.settings import Port, ServiceSettings, TrialSettings, trial_problems


class TestModelSettings(ServiceSettings, TrialSettings, frozen=True):
    __test__ = False  # not a test class, despite its name

    port: Port = 8010
    # How long test-slow waits before it answers.
    slow_seconds: Annotated[float, Field(ge=0, le=300)] = 5.0

    def problems(self) -> list[str]:
        return trial_problems(self.environment, self.allow_trial_parts_in_production, ["test model"])
