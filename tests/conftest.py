from collections.abc import Callable

import pytest

from app.llm.mock_client import MockLLMClient, MockScenario


@pytest.fixture
def mock_llm_factory() -> Callable[[MockScenario], MockLLMClient]:
    return MockLLMClient


@pytest.fixture
def mock_llm_client(mock_llm_factory: Callable[[MockScenario], MockLLMClient]) -> MockLLMClient:
    return mock_llm_factory(MockScenario.SUCCESS)
