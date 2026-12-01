"""MCP server so a chat assistant can save recipes into the cookbook.

ChatGPT custom connectors support OAuth or no authentication only, so this
endpoint is protected by a secret token in the URL (MCP_TOKEN). Scripts and
other MCP clients may send it as Authorization: Bearer instead. With MCP_TOKEN
empty the endpoint is disabled and answers 404.
"""
import hmac
import os
from urllib.parse import parse_qs

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from sqlalchemy import select

from app.db import ConversionRow, RecipeRow, Session
from app.quantities import render
from app.schema import Recipe

mcp = FastMCP(
    'MenuKeeper',
    instructions=(
        'MenuKeeper is Ricky and Ellie\'s shared household cookbook. '
        'Use save_recipe when they ask to keep a recipe, passing either the public recipe URL or the full text. '
        'Use search_recipes and get_recipe to answer questions about recipes already saved. '
        'Never invent a recipe: save only what the source contains. Report back the title and ingredient count.'
    ),
    stateless_http=True,
    json_response=True,
    # The endpoint is public behind the tunnel and every request needs MCP_TOKEN,
    # so host-header pinning would only break the connector when the hostname changes.
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def token():
    return os.environ.get('MCP_TOKEN', '').strip()


def _supplied(scope):
    path = scope.get('path', '')
    if path.startswith('/mcp/'):
        candidate = path[len('/mcp/'):].strip('/')
        if candidate:
            return candidate
    query = parse_qs(scope.get('query_string', b'').decode('utf-8', 'replace'))
    if query.get('token'):
        return query['token'][0]
    for name, value in scope.get('headers', []):
        if name == b'authorization' and value.lower().startswith(b'bearer '):
            return value[7:].decode('utf-8', 'replace').strip()
    return ''


def authorized(scope):
    expected = token()
    if not expected:
        return False
    supplied = _supplied(scope)
    return bool(supplied) and hmac.compare_digest(supplied.encode(), expected.encode())


def summary(row):
    recipe = row.body or {}
    return {
        'id': row.id,
        'title': recipe.get('title', ''),
        'servings': recipe.get('servings'),
        'total_minutes': recipe.get('total_minutes'),
        'tags': list(dict.fromkeys(t for t in [recipe.get('category'), *recipe.get('dietary_tags', []), *recipe.get('tags', [])] if t)),
        'ingredients': len(recipe.get('ingredients', [])),
    }


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def search_recipes(query: str = '', limit: int = 10) -> list[dict]:
    """Search the household cookbook. Use this before saving if the user may already have the recipe.

    query: words to match in the title, ingredients, tags, cuisine or notes. Empty returns the most recently updated recipes.
    limit: how many recipes to return, 1-50.
    Returns id, title, servings, total_minutes, tags and ingredient count for each match.
    """
    words = query.lower().split()
    limit = max(1, min(int(limit or 10), 50))
    with Session() as db:
        stmt = select(RecipeRow).where(RecipeRow.household_id == 'home', RecipeRow.deleted_at.is_(None))
        for word in words:
            stmt = stmt.where(RecipeRow.search_text.contains(word, autoescape=True))
        rows = db.scalars(stmt.order_by(RecipeRow.updated_at.desc()).limit(limit)).all()
        return [summary(row) for row in rows]


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def get_recipe(id: str) -> dict:
    """Read one saved recipe in full, with scaled ingredient lines and instruction steps.

    id: the recipe id from search_recipes.
    Returns title, servings, ingredient lines as the cookbook displays them, and steps.
    """
    with Session() as db:
        row = db.get(RecipeRow, id)
        if not row or row.household_id != 'home' or row.deleted_at:
            raise ValueError('No recipe with that id in the cookbook.')
        recipe = Recipe.model_validate(row.body)
        dictionary = [r.body for r in db.scalars(select(ConversionRow))]
        rendered = render(recipe, dictionary)
        return {
            'id': row.id,
            'title': recipe.title,
            'servings': recipe.servings,
            'ingredients': [item['text'] for item in rendered['ingredients']],
            'steps': [step['text'] for step in rendered['steps']],
            'source': (row.source or {}).get('resolved_url') or (row.source or {}).get('url', ''),
        }


@mcp.tool()
def save_recipe(url: str = '', text: str = '') -> dict:
    """Save a recipe into the household cookbook. Use this when the user asks to keep a recipe.

    Pass exactly one of:
      url  - a public recipe page; the server fetches, extracts and structures it.
      text - the full recipe as plain text: title, ingredients list, then instructions.

    Saving the same URL or the same text twice returns the existing recipe instead of a copy.
    Returns saved, id, title and ingredient count, or an error message.
    """
    from fastapi import HTTPException
    from app import main

    url, text = (url or '').strip(), (text or '').strip()
    if bool(url) == bool(text):
        return {'saved': False, 'error': 'Provide exactly one of url or text.'}
    try:
        data = main.import_from_url(url) if url else main.import_from_text(text)
    except HTTPException as error:
        return {'saved': False, 'error': error.detail}
    except Exception as error:
        return {'saved': False, 'error': f'{type(error).__name__}: could not import that recipe.'}
    recipe = data.get('recipe', {})
    saved = not data.get('duplicate')
    return {
        'saved': saved,
        'already_saved': bool(data.get('duplicate')),
        'id': data.get('id'),
        'title': recipe.get('title', ''),
        'ingredients': len(recipe.get('ingredients', [])),
        'steps': len(recipe.get('steps', [])),
        'message': 'Saved to the cookbook.' if saved else 'That source is already in the cookbook; the existing recipe is unchanged.',
    }


http = mcp.streamable_http_app()