"""Repair ingredient amounts left behind by older AI-normalized imports.

Three generated defects, all filtered on load now:

  * Amount.maximum repeated the quantity, rendering "15-15 ml";
  * units kept the model spelling ("Tbsp", "LB", "Cups");
  * Amount.text carried second measures and preparation ("(225 g), cold").

This rewrites stored bodies through the current schema and tidy pass. Dry run by
default; created_at, updated_at, history, source and search text are preserved.

    docker compose run --rm recipes python scripts/repair_imports.py
    docker compose run --rm recipes python scripts/repair_imports.py --apply
"""
import json
import sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from app.db import Session, RecipeRow
from app.quantities import ALT_MEASURE, tidy_recipe, unit_text, strip_repeated_quantity
from app.schema import Amount
from app.schema import Recipe


def amounts(body):
    """Every stored amount in one recipe body, with where it came from."""
    for ingredient in body.get('ingredients', []):
        if ingredient.get('amount'): yield ingredient['amount']
        if ingredient.get('equivalent'): yield ingredient['equivalent']
    for step in body.get('steps', []):
        for use in step.get('uses', []):
            if use.get('amount'): yield use['amount']


def defects(body):
    found = []
    for amount in amounts(body):
        quantity, maximum = amount.get('quantity'), amount.get('maximum')
        if quantity is not None and maximum is not None and abs(maximum - quantity) < 1e-9:
            found.append('repeated maximum')
        if (amount.get('unit') or '') != unit_text(amount.get('unit')):
            found.append('unit spelling')
        text = (amount.get('text') or '').strip()
        if strip_repeated_quantity(Amount.model_validate(amount), text) != text:
            found.append('repeated quantity text')
        if text.lower().rstrip('.') == 'optional' or '(' in text or text.startswith(',') or ALT_MEASURE.match(text):
            found.append('leaked text')
    return Counter(found)


def describe(before, after):
    """One readable line per repaired field, so a dry run can be audited."""
    lines = []
    for old, new in zip(before.get('ingredients', []), after.get('ingredients', [])):
        name = old.get('name')
        old_amount, new_amount = old.get('amount') or {}, new.get('amount') or {}
        for field in ('unit', 'text'):
            if (old_amount.get(field) or '') != (new_amount.get(field) or ''):
                lines.append(f'{name}: {field} {old_amount.get(field)!r} -> {new_amount.get(field)!r}')
        if old_amount.get('maximum') is not None and new_amount.get('maximum') is None:
            lines.append(f'{name}: dropped repeated maximum {old_amount.get("maximum")!r}')
        if old.get('preparation') != new.get('preparation'):
            lines.append(f'{name}: preparation {old.get("preparation")!r} -> {new.get("preparation")!r}')
        if bool(old.get('optional')) != bool(new.get('optional')):
            lines.append(f'{name}: optional {bool(old.get("optional"))} -> {bool(new.get("optional"))}')
        if (old.get('equivalent') or {}) != (new.get('equivalent') or {}):
            lines.append(f'{name}: equivalent {old.get("equivalent")} -> {new.get("equivalent")}')
    for number, (old_step, new_step) in enumerate(zip(before.get('steps', []), after.get('steps', [])), 1):
        for old_use, new_use in zip(old_step.get('uses', []), new_step.get('uses', [])):
            old_amount, new_amount = old_use.get('amount') or {}, new_use.get('amount') or {}
            for field in ('unit', 'text'):
                if (old_amount.get(field) or '') != (new_amount.get(field) or ''):
                    lines.append(f'Step {number} / {old_use.get("id")}: {field} {old_amount.get(field)!r} -> {new_amount.get(field)!r}')
    return lines


def main():
    apply = '--apply' in sys.argv
    rows = changed = 0
    with Session() as db:
        for row in db.scalars(select(RecipeRow)).all():
            rows += 1
            try:
                body = tidy_recipe(Recipe.model_validate(row.body)).model_dump()
            except Exception as error:
                print(f'skip {row.id}: {error}')
                continue
            if json.dumps(body, sort_keys=True) == json.dumps(row.body, sort_keys=True):
                continue
            summary = ', '.join(f'{n} {name}' for name, n in sorted(defects(row.body).items())) or 'normalised'
            print(f'{row.body.get("title", row.id)}: {summary}')
            for line in describe(row.body, body):
                print(f'  {line}')
            changed += 1
            if apply:
                row.body = body
        if apply:
            db.commit()
    print(f'\n{rows} recipes read; {changed} ' + ('rewritten' if apply else 'would change (dry run)'))
    if not apply:
        print('Re-run with --apply to write the repaired bodies.')


if __name__ == '__main__':
    main()
