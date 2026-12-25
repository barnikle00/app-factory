"""Every factory test runs as if no test server were configured.

verified.py reads ~/.config/factory/test-server.json. Without this, the day that file exists the
factory's own suite would ship its throwaway repositories to the real test server.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _no_real_test_server(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FACTORY_TEST_SERVER", str(tmp_path / "no-test-server.json"))
    monkeypatch.delenv("FACTORY_TESTS_LOCAL", raising=False)
    monkeypatch.delenv("FACTORY_SSH", raising=False)
