from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

from engine.crypto.jcs import canonicalize
from engine.policy.models import PolicyConfig

DEFAULT_POLICY_PATH: Path = Path(__file__).resolve().parent / "default_policy.yaml"


def load_policy(path: Path | None = None) -> tuple[PolicyConfig, str]:
    """Load and validate a YAML policy file and compute its RFC 8785 SHA-256 digest."""
    resolved = Path(path) if path is not None else DEFAULT_POLICY_PATH
    if not resolved.is_file():
        raise FileNotFoundError(f"Policy YAML file not found: {resolved}")

    raw_data = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        raise ValueError(f"Policy YAML at {resolved} must deserialize to a mapping")

    policy = PolicyConfig.model_validate(raw_data)
    policy_digest = hashlib.sha256(canonicalize(policy.model_dump(mode="json"))).hexdigest()
    return policy, policy_digest
