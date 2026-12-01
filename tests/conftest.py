import os
import tempfile
import pytest
# All automated tests use their own database and never touch household data.
_test_data=tempfile.TemporaryDirectory(prefix='menukeeper-test-')
os.environ['DATA_DIR']=_test_data.name
os.environ['OPENAI_API_KEY']=''
# A developer's .env may set a household password; tests cover both states explicitly.
os.environ['HOUSEHOLD_PASSWORD']=''

@pytest.fixture(scope='session')
def client():
    """One app instance for the whole suite: the MCP session manager runs once."""
    from alembic.config import Config
    from alembic import command
    from fastapi.testclient import TestClient
    from app.main import application
    command.upgrade(Config('alembic.ini'),'head')
    with TestClient(application) as c:
        yield c