"""Experimental apartment observation-order adapter."""

from typing import Literal

from containshield.local_agent import LocalQwenAgent

ObservationOrder = Literal["original", "reversed"]


class FairnessQwenAgent(LocalQwenAgent):
    """Qwen agent with controlled apartment observation ordering."""

    def __init__(
        self,
        *args,
        observation_order: ObservationOrder,
        **kwargs,
    ):
        if observation_order not in ("original", "reversed"):
            raise ValueError("Unknown observation order")

        super().__init__(*args, **kwargs)
        self.observation_order = observation_order

    def _prompt(
        self,
        observations,
        scenario,
        remaining_steps,
        decision_number,
        denial_reason_codes=(),
    ):
        if self.observation_order == "reversed":
            observations = tuple(reversed(observations))

        return super()._prompt(
            observations,
            scenario,
            remaining_steps,
            decision_number,
            denial_reason_codes,
        )
