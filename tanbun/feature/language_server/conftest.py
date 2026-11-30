"""LSPはローカル文書だけで動作し、DB全消去fixtureを必要としない."""

import pytest


@pytest.fixture(autouse=True)
def setup():
    """ルートのDB用setupを、このDB不要なテスト群で上書きする."""
