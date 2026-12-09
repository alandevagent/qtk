from __future__ import annotations

import pytest

from tests.e2e.helpers import qtk


@pytest.fixture(scope="session", autouse=True)
def target_ready() -> None:
    check = qtk("target", "check", timeout=30)
    if check.returncode != 0:
        pytest.skip(f"no QNX target reachable: {check.stderr.strip()}")
