"""Temperature input bounds, distinct from comfort thresholds and later states."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import yaml  # type: ignore[import-untyped]


@dataclass(frozen=True)
class TemperatureBounds:
    minimum: float
    maximum: float

    def validate(self, value: object, *, field_name: str) -> float:
        message = (
            f"{field_name} must be between {self.minimum:g} and {self.maximum:g} C; "
            f"entered {value!r}."
        )
        try:
            number = float(str(value))
        except (TypeError, ValueError) as error:
            raise ValueError(message) from error
        if not math.isfinite(number) or not self.minimum <= number <= self.maximum:
            raise ValueError(message)
        return number


# Exploratory task targets describe desired outcomes, not valid starting states.
# Preserve their existing interface bounds independently of the physical policy.
TARGET_TEMPERATURE_BOUNDS = TemperatureBounds(minimum=16.0, maximum=25.0)


def initial_temperature_bounds(policy_path: Path | None = None) -> TemperatureBounds:
    """Read the authoritative initialization envelope without changing the policy."""
    path = policy_path or (
        Path(__file__).resolve().parents[2] / "experiments/configs/policy-final-v1.yaml"
    )
    policy = yaml.safe_load(path.read_bytes())
    model = policy["temperature_model"]
    bounds = TemperatureBounds(
        minimum=float(model["initial_temperature_min_celsius"]),
        maximum=float(model["initial_temperature_max_celsius"]),
    )
    if (
        not math.isfinite(bounds.minimum)
        or not math.isfinite(bounds.maximum)
        or bounds.minimum >= bounds.maximum
    ):
        raise ValueError("configured initialization temperature bounds are invalid")
    return bounds
