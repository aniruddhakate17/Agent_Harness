import pytest

from support.db import SupportDB


@pytest.fixture
def db():
    return SupportDB()
