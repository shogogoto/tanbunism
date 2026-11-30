"""言語サービスはDBに依存せず、共通のDB全消去fixtureも実行しない."""

import pytest


@pytest.fixture(autouse=True)
def setup():
    """ルートのDB用setupを、このDB不要なテスト群で上書きする."""
