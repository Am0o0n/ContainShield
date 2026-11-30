"""Tabular RL extension for the shared-heater control problem."""

from .actions import (
    COMPACT_ACTION_DURATIONS,
    COMPACT_ACTION_SHARES,
    COMPACT_EVIDENCE_SELECTORS,
    EVIDENCE_SELECTORS,
    ActionCatalogue,
    RLAction,
    decode_action,
    derive_action_catalogue,
    derive_compact_action_catalogue,
    encode_action,
)
from .checkpoint_migration import load_migrated_checkpoint
from .environment import RLContractAgent
from .q_learning import EpsilonSchedule, QLearningConfig, TabularQLearning
from .rewards import REWARD_VARIANTS, RewardVariant, compute_reward
from .state import (
    NONE_REASON_STATE,
    PUBLIC_C2_REASON_CODES,
    PUBLIC_REASON_FAMILIES,
    TicketSlotState,
    build_compact_rl_state,
    build_rl_state,
    encode_public_reason_codes,
    group_public_reason_family,
    state_to_vector,
    summarize_evidence_cache,
    summarize_evidence_cache_slot,
    temperature_deficit_bin,
)

__all__ = [
    "ActionCatalogue",
    "COMPACT_ACTION_DURATIONS",
    "COMPACT_ACTION_SHARES",
    "COMPACT_EVIDENCE_SELECTORS",
    "EVIDENCE_SELECTORS",
    "EpsilonSchedule",
    "QLearningConfig",
    "RLAction",
    "RLContractAgent",
    "REWARD_VARIANTS",
    "RewardVariant",
    "PUBLIC_C2_REASON_CODES",
    "PUBLIC_REASON_FAMILIES",
    "NONE_REASON_STATE",
    "TabularQLearning",
    "TicketSlotState",
    "build_compact_rl_state",
    "build_rl_state",
    "compute_reward",
    "decode_action",
    "derive_action_catalogue",
    "derive_compact_action_catalogue",
    "encode_action",
    "encode_public_reason_codes",
    "group_public_reason_family",
    "load_migrated_checkpoint",
    "state_to_vector",
    "summarize_evidence_cache",
    "summarize_evidence_cache_slot",
    "temperature_deficit_bin",
]
