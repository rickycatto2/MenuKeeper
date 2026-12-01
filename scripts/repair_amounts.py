"""Drop generated range maxima that only repeat the quantity.

AI-normalized imports used to copy every quantity into Amount.maximum, which
rendered as "15-15 ml / 1-1 Tbsp Olive Oil". The schema now drops those maxima
on load, so displays are already correct; this rewrites the stored bodies so the
editor and API stop showing a phantom range too.

Dry run by default. Rewriting preserves created_at, updated_at, history, source
and search text; it only removes the redundant maximum fields.

    docker compose run --rm recipes python scripts/repair_amounts.py
    docker compose run --rm recipes python scripts/repair_amounts.py --apply
"""
import math
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from app.db import Session, RecipeRow
from app.schema import Recipe


def degenerate(amount):
    if not isinstance(amount, dict):
        return False
    quantity, maximum = amount.get('quantity'), amount.get('maximum')
    return quantity is not None and maximum is not None and math.isclose(maximum, quantity, rel_tol=1e-9, abs_tol=1e-9)


def count(body):
    """Number of redundant maxima in one stored recipe body."""
    found = 0
    for ingredient in body.get('ingredients', []):
        found += degenerate(ingredient.get('amount')) + degenerate(ingredient.get('equivalent'))
    for step in body.get('steps', []):
        for use in step.get('uses', []):
            found += degenerate(use.get('amount'))
    return found


def main():
    apply = '--apply' in sys.argv
    rows = changed = 0
    with Session() as db:
        for row in db.scalars(select(RecipeRow)).all():
            rows += 1
            before = count(row.body)
            if not before:
                continue
            try:
                recipe = Recipe.model_validate(row.body)
            except Exception as error:
                print(f'skip {row.id}: {error}')
                continue
            body = recipe.model_dump()
            if count(body):
                print(f'skip {row.id}: {count(body)} maxima survived validation')
                continue
            print(f'{row.body.get("title", row.id)}: {before} redundant maxima')
            if apply:
                row.body = body
                changed += 1
        if apply:
            db.commit()
    state = 'rewritten' if apply else 'rewritten (dry run)'
    print(f'\n{rows} recipes read; {changed} {state}')
    if not apply and rows:
        print('Re-run with --apply to write the repaired bodies.')


if __name__ == '__main__':
    main()