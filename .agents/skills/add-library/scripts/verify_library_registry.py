#!/usr/bin/env python3
"""
Deterministic contract validator for registered museum & digital library adapters.

Verifies that every adapter in `src.services.museums.ADAPTERS` satisfies:
1. `schemas.MuseumKey` & `DiscoverySearchRequest.museums` max_length parity
2. Required metadata (`museum_name`, `present_location`, `description`)
3. SSRF hostname allowlisting (`ALLOWED_API_DOMAINS` / `ALLOWED_IMAGE_DOMAINS`)
4. Image URL normalization preservation (`ImageResponse` & `_normalize_image_url`)
5. Provenance rule registration and fallback ordering (`bm` last)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND_DIR = REPO_ROOT / "code" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Non-secret local placeholders so `src.config.Config` initializes outside Docker/CI
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "local-registry-check-placeholder-key-0123456789")
os.environ.setdefault("MINIO_ENDPOINT", "http://localhost:9000")
os.environ.setdefault("MINIO_ACCESS_KEY", "local-check-placeholder")
os.environ.setdefault("MINIO_SECRET_KEY", "local-check-placeholder")


def main() -> int:
    from src.services.museums import (
        ADAPTERS,
        RECOVERY_ADAPTER_ORDER,
        validate_library_registry,
    )

    errors = validate_library_registry()
    print(f"Registered libraries ({len(ADAPTERS)}):")
    for key, adapter in ADAPTERS.items():
        base_name = type(adapter).__mro__[1].__name__ if len(type(adapter).__mro__) > 1 else type(adapter).__name__
        auth_note = f"optional_env={adapter.api_key_env_var}" if adapter.api_key_env_var else "zero-key"
        print(
            f"  - {key:<12} | {adapter.museum_name:<40} | base={base_name} | "
            f"priority={adapter.recovery_priority} | {auth_note}"
        )

    print(f"Recovery order: {', '.join(RECOVERY_ADAPTER_ORDER)}")

    if errors:
        print("\n[!] Registry contract violations detected:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("\n=== LIBRARY REGISTRY VERIFIED: 0 VIOLATIONS ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
