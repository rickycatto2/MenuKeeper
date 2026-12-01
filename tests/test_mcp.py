import pytest

TOKEN = 'test-mcp-token'
JSON_RPC = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}

@pytest.fixture(autouse=True)
def mcp_token(monkeypatch):
    monkeypatch.setenv('MCP_TOKEN', TOKEN)

def rpc(client, method, params=None, token=TOKEN, path='/mcp', identifier=1):
    headers = dict(JSON_RPC)
    if token:
        headers['Authorization'] = 'Bearer ' + token
    body = {'jsonrpc': '2.0', 'id': identifier, 'method': method}
    if params is not None:
        body['params'] = params
    return client.post(path, json=body, headers=headers)

def initialize(client, **kwargs):
    return rpc(client, 'initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'pytest', 'version': '1'}}, **kwargs)

def call(client, name, arguments, **kwargs):
    return rpc(client, 'tools/call', {'name': name, 'arguments': arguments}, **kwargs)

def test_mcp_needs_the_token(client):
    assert client.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, headers=JSON_RPC).status_code == 401
    assert initialize(client, token='wrong').status_code == 401

def test_mcp_handshake_and_tool_list(client):
    response = initialize(client)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['result']['serverInfo']['name'] == 'MenuKeeper'
    tools = rpc(client, 'tools/list').json()['result']['tools']
    names = [tool['name'] for tool in tools]
    assert names == ['search_recipes', 'get_recipe', 'save_recipe']
    by_name = {tool['name']: tool for tool in tools}
    assert by_name['search_recipes']['annotations']['readOnlyHint'] is True
    assert 'readOnlyHint' not in (by_name['save_recipe'].get('annotations') or {})

def test_mcp_saves_searches_and_reads(client):
    text = 'MCP soup\nIngredients\n2 tbsp olive oil\n1 onion, diced\nInstructions\nHeat the olive oil and cook the onion.'
    saved = call(client, 'save_recipe', {'text': text}).json()
    result = saved['result']
    assert result['isError'] is False or result['isError'] is None
    payload = result.get('structuredContent') or {}
    if not payload:
        import json
        payload = json.loads(result['content'][0]['text'])
    assert payload['saved'] is True and payload['title'] == 'MCP soup' and payload['ingredients'] == 2
    again = call(client, 'save_recipe', {'text': text}).json()['result']
    again_payload = again.get('structuredContent') or {}
    if not again_payload:
        import json
        again_payload = json.loads(again['content'][0]['text'])
    assert again_payload['already_saved'] is True and again_payload['id'] == payload['id']
    found = call(client, 'search_recipes', {'query': 'mcp soup'}).json()['result']
    found_payload = found.get('structuredContent') or {}
    if not found_payload:
        import json
        found_payload = json.loads(found['content'][0]['text'])
    rows = found_payload.get('result', found_payload) if isinstance(found_payload, dict) else found_payload
    assert any(row['id'] == payload['id'] for row in (rows if isinstance(rows, list) else rows['result']))
    full = call(client, 'get_recipe', {'id': payload['id']}).json()['result']
    full_payload = full.get('structuredContent') or {}
    if not full_payload:
        import json
        full_payload = json.loads(full['content'][0]['text'])
    assert full_payload['title'] == 'MCP soup'
    assert any('olive oil' in line for line in full_payload['ingredients'])

def test_mcp_token_also_accepted_in_the_url(client):
    assert initialize(client, token='', path='/mcp?token=' + TOKEN).status_code == 200
    assert initialize(client, token='', path='/mcp/' + TOKEN).status_code == 200
    assert initialize(client, token='', path='/mcp?token=wrong').status_code == 401

def test_mcp_disabled_without_a_token(client, monkeypatch):
    monkeypatch.delenv('MCP_TOKEN', raising=False)
    assert initialize(client).status_code == 404