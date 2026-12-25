"""Shared fixtures. CliRunner has no terminal, so tests of interactive modes
(prompts, the editor, the TUI) run as if there were one; the tests of the
no-terminal guard turn it back off."""

from __future__ import annotations

import pytest

# Generous width for tests that match contiguous CLI output. Rich and Click
# otherwise wrap to the caller's $COLUMNS (issue #64: COLUMNS=40 broke three
# tests that assert on report/issue/help text as a single run of characters).
TEST_CONSOLE_WIDTH = 200


@pytest.fixture(autouse=True)
def _pretend_terminal(monkeypatch):
    monkeypatch.setattr("checker.app._has_terminal", lambda: True)


@pytest.fixture(autouse=True)
def _pin_console_width(monkeypatch):
    monkeypatch.setenv("COLUMNS", str(TEST_CONSOLE_WIDTH))
