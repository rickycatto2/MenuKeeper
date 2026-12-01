import os
import pytest
from alembic.config import Config
from alembic import command
from fastapi.testclient import TestClient
from app import auth
from app.main import app

PASSWORD = 'test-household-pass'

@pytest.fixture(scope='module')
def client():
    command.upgrade(Config('alembic.ini'), 'head')
    with TestClient(app) as c:
        yield c

@pytest.fixture
def locked_app(monkeypatch):
    monkeypatch.setenv('HOUSEHOLD_PASSWORD', PASSWORD)
    auth.reset()
    yield PASSWORD
    auth.reset()

def recipe(title='Password soup'):
    return {'title': title, 'ingredients': [{'id': 'i1', 'name': 'water', 'amount': {'quantity': 1, 'unit': 'cup'}}],
            'steps': [{'text': 'Boil {{u1}}.', 'uses': [{'id': 'u1', 'ingredient_id': 'i1'}]}]}

def test_reads_stay_open_when_locked(client, locked_app):
    client.cookies.clear()
    assert client.get('/api/recipes').status_code == 200
    assert client.get('/api/health').status_code == 200
    assert client.get('/api/session').json() == {'locked': True, 'editing': False}

def test_writes_need_the_password(client, locked_app):
    client.cookies.clear()
    assert client.post('/api/recipes', json=recipe()).status_code == 401
    assert client.post('/api/import', json={'text': 'x'}).status_code == 401
    assert client.post('/api/session', json={'password': 'wrong'}).status_code == 401
    unlocked = client.post('/api/session', json={'password': PASSWORD})
    assert unlocked.status_code == 200
    assert 'mk_edit' in client.cookies
    assert client.get('/api/session').json() == {'locked': True, 'editing': True}
    created = client.post('/api/recipes', json=recipe())
    assert created.status_code == 201
    assert client.delete('/api/recipes/' + created.json()['id']).status_code == 200

def test_password_header_for_scripts(client, locked_app):
    client.cookies.clear()
    headers = {'X-Edit-Password': PASSWORD}
    created = client.post('/api/recipes', json=recipe('Script soup'), headers=headers)
    assert created.status_code == 201
    assert client.delete('/api/recipes/' + created.json()['id'], headers=headers).status_code == 200
    assert client.post('/api/recipes', json=recipe(), headers={'X-Edit-Password': 'nope'}).status_code == 401

def test_lock_forgets_the_cookie(client, locked_app):
    client.cookies.clear()
    assert client.post('/api/session', json={'password': PASSWORD}).status_code == 200
    assert client.delete('/api/session').status_code == 200
    assert client.post('/api/recipes', json=recipe()).status_code == 401

def test_repeated_failures_are_throttled(client, locked_app):
    client.cookies.clear()
    for _ in range(auth.ATTEMPTS):
        assert client.post('/api/session', json={'password': 'wrong'}).status_code == 401
    blocked = client.post('/api/session', json={'password': PASSWORD})
    assert blocked.status_code == 429
    assert 'ten minutes' in blocked.json()['detail']

def test_open_when_no_password_is_configured(client, monkeypatch):
    monkeypatch.delenv('HOUSEHOLD_PASSWORD', raising=False)
    auth.reset()
    client.cookies.clear()
    assert client.get('/api/session').json() == {'locked': False, 'editing': True}
    created = client.post('/api/recipes', json=recipe('Open soup'))
    assert created.status_code == 201
    assert client.delete('/api/recipes/' + created.json()['id']).status_code == 200