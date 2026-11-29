"""测试隔离：每个用例都从示例数据重新开始，避免前一个用例的流转污染后续断言。"""
from __future__ import annotations

import pytest

from app.store import store


@pytest.fixture(autouse=True)
def reset_store():
    store.reset()
    yield
    store.reset()
