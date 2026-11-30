"""Tests for the versioned public-reason correction."""

from __future__ import annotations

import hashlib
import json
from dataclasses import fields, replace
from pathlib import Path

import pytest

from containshield.contract_security import C2_PUBLIC_REASON_CODES
from containshield.rl.operational_reasons_v2 import REASON_FAMILIES, group_operational_reasons
from containshield.rl.operational_state_v1 import PublicClientObservation
from containshield.rl.operational_state_v1 import encode_public_state as encode_v1
from containshield.rl.operational_state_v2 import encode_public_state as encode_v2
from containshield.rl.state import group_public_reason_family

ROOT = Path(__file__).resolve().parents[2]


def observation(reasons: tuple[str, ...] = ()) -> PublicClientObservation:
    return PublicClientObservation(18.0, 21.0, 0.3, 0.7, True, False, 1, 20, "A", "DENY",
                                   reasons, (0, None), False, 1, 1, "RESPONSE_OBSERVED")


@pytest.mark.parametrize(
    ("code", "family"), [(code, family) for family, codes in REASON_FAMILIES for code in codes]
)
def test_all_explicit_reasons(code: str, family: str) -> None:
    assert group_operational_reasons((code,)) == family
    if code in C2_PUBLIC_REASON_CODES:
        assert group_public_reason_family((code,)) == family


def test_c2_vocabulary_and_closed_input() -> None:
    assert set(C2_PUBLIC_REASON_CODES).issubset({c for _, codes in REASON_FAMILIES for c in codes})
    assert group_operational_reasons(()) == "NONE"
    assert group_operational_reasons(("SENSOR_SEQUENCE", "SENSOR_REPLAYED")) == "SEQUENCE_OR_REPLAY"
    assert group_operational_reasons(("SENSOR_REPLAYED", "SENSOR_EXPIRED")) == "MULTIPLE"
    assert group_operational_reasons(("SENSOR_EXPIRED", "SENSOR_REPLAYED")) == "MULTIPLE"
    with pytest.raises(ValueError):
        group_operational_reasons(("SENSOR_SEQUENCE", "SENSOR_SEQUENCE"))
    with pytest.raises(ValueError):
        group_operational_reasons(("UNKNOWN",))
    with pytest.raises(ValueError):
        group_public_reason_family(("SENSOR_SEQUENCE",))


def test_c3_feedback_preserves_raw_observation_and_encodes_family() -> None:
    raw = ("SENSOR_SEQUENCE", "SENSOR_REPLAYED", "SENSOR_EXPIRED")
    obs = observation(raw)
    state = encode_v2(obs)
    assert len(state) == 17 and state[8] == "MULTIPLE"
    assert obs.public_reason_codes == raw
    assert encode_v2(replace(obs, public_reason_codes=raw[:2]))[8] == "SEQUENCE_OR_REPLAY"
    for code in raw:
        assert encode_v2(replace(obs, public_reason_codes=(code,)))[8] != "MULTIPLE"
    with pytest.raises(ValueError):
        encode_v1(obs)
    v1 = encode_v1(replace(obs, public_reason_codes=()))
    assert state[:8] == v1[:8] and state[9:] == v1[9:]
    assert {f.name for f in fields(PublicClientObservation)}.isdisjoint(
        {"condition", "evaluator", "classification", "harm"}
    )


def test_config_hashes_and_v2_schema() -> None:
    for version in ("v1", "v2"):
        folder = ROOT / "experiments/configs" / f"operational-incentive-{version}"
        hashes = json.loads((folder / "sha256.json").read_text(encoding="utf-8"))
        assert len(hashes) == 6
        for name, digest in hashes.items():
            content = (folder / name).read_bytes()
            assert hashlib.sha256(content).hexdigest() == digest
            config = json.loads(content)
            expected = "operational-incentive-v1" if version == "v1" else "operational-state-v2"
            assert config["state_schema"] == expected
