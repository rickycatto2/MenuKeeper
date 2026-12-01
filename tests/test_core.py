import pytest
from pydantic import ValidationError
from app.schema import Recipe, Ingredient, Amount, Step, Usage
from app.quantities import render, warnings, parse_amount, amount_text, tidy_ingredient, tidy_recipe, unit_text
from app.importer import local_normalize, fetch_url

def oil_recipe():
    return Recipe(title='Split oil',servings=4,ingredients=[Ingredient(id='oil',name='olive oil',amount=Amount(quantity=3,unit='tbsp'))],steps=[Step(text='Add {{oil}}.',uses=[Usage(id='oil',ingredient_id='oil',mode='amount',amount=Amount(quantity=q,unit='tbsp'))]) for q in (1.5,.5,1)])
def test_split_scaling():
    r=oil_recipe();v=render(r,[],2,'us')
    assert v['ingredients'][0]['text']=='6 tbsp olive oil'
    assert [s['text'] for s in v['steps']]==['Add 3 tbsp olive oil.','Add 1 tbsp olive oil.','Add 2 tbsp olive oil.']
    assert not warnings(r)
def test_metric_liquids_and_no_invented_density():
    r=oil_recipe();d=[{'name':'olive oil','aliases':[],'liquid':True}]
    v=render(r,d,.5,'metric')
    assert '22.5 ml / 1.5 tbsp' in v['ingredients'][0]['text']
    assert '11.25 ml / 0.75 tbsp' in v['steps'][0]['text']
    r.ingredients[0].name='mystery powder';r.ingredients[0].amount=Amount(quantity=1,unit='cup')
    assert render(r,d)['ingredients'][0]['text']=='1 cup mystery powder'
def test_local_density_and_recipe_override():
    i=Ingredient(id='flour',name='flour',amount=Amount(quantity=1,unit='cup'))
    r=Recipe(title='Flour',ingredients=[i]);d=[{'name':'all-purpose flour','aliases':['flour'],'grams_per_cup':125}]
    assert render(r,d)['ingredients'][0]['text']=='125 g / 1 cup flour'
    i.equivalent=Amount(quantity=140,unit='g')
    assert render(r,d,2)['ingredients'][0]['text']=='280 g / 2 cup flour'
    r.steps=[Step(text='Use {{f}}',uses=[Usage(id='f',ingredient_id='flour',mode='amount',amount=Amount(quantity=70,unit='g'))])]
    assert render(r,d,2,'us')['steps'][0]['text']=='Use 1 cup / 140 g flour'
def test_ranges_and_fraction():
    a,tail=parse_amount('1 to 2 cups tomatoes')
    assert (a.quantity,a.maximum,a.unit,tail)==(1,2,'cup','tomatoes')
    a,_=parse_amount('1½ cups flour');assert a.quantity==1.5
    r=oil_recipe();r.steps=[Step(text='Use {{half}}',uses=[Usage(id='half',ingredient_id='oil',mode='fraction',fraction=.5)])]
    assert render(r,[],2)['steps'][0]['text']=='Use 3 tbsp olive oil'
def test_degenerate_range_is_dropped():
    # Generated imports used to copy the quantity into maximum, rendering "15–15 ml".
    assert Amount(quantity=15,maximum=15,unit='ml').maximum is None
    assert Ingredient(id='o',name='o',amount=Amount(quantity=1,unit='Tbsp'),equivalent=Amount(quantity=15,maximum=15,unit='ml')).equivalent.maximum is None
    i=Ingredient(id='oil',name='Olive Oil',amount=Amount(quantity=1,maximum=1,unit='Tbsp'),equivalent=Amount(quantity=15,maximum=15,unit='ml'))
    r=Recipe(title='Oil',ingredients=[i],steps=[Step(text='Add {{o}}.',uses=[Usage(id='o',ingredient_id='oil')])])
    assert render(r,[],1,'metric')['ingredients'][0]['text']=='15 ml / 1 tbsp Olive Oil'
    assert render(r,[],2,'metric')['ingredients'][0]['text']=='30 ml / 2 tbsp Olive Oil'
    # Stored bodies written before the fix are still filtered at render time.
    legacy=Amount(quantity=15,unit='ml').model_copy(update={'maximum':15})
    assert amount_text(legacy)=='15 ml'
    # Real ranges keep both ends.
    r.ingredients[0].amount=Amount(quantity=1,maximum=2,unit='Tbsp');r.ingredients[0].equivalent=None
    assert render(r,[],2,'us')['ingredients'][0]['text']=='2–4 tbsp Olive Oil'
    assert Amount(quantity=1/3,maximum=0.3333333333,unit='cup').maximum is None
def test_units_display_in_canonical_form():
    # Imports kept the model's spelling: "2 Tbsp", "0.5 LB", "0.25 Cups".
    assert (unit_text('Tbsp'),unit_text('LB'),unit_text('Cups'),unit_text('Cloves'),unit_text('ounces'))==('tbsp','lb','cup','clove','oz')
    r=Recipe(title='Pasta',ingredients=[Ingredient(id='p',name='rigatoni',amount=Amount(quantity=0.5,unit='LB')),Ingredient(id='c',name='cream',amount=Amount(quantity=0.25,unit='Cups'))])
    assert [i['text'] for i in render(r,[],1,'us')['ingredients']]==['0.5 lb / 227 g rigatoni','0.25 cup cream']
def test_converted_amounts_are_rounded_not_the_source():
    oz=Recipe(title='Cheese',ingredients=[Ingredient(id='m',name='mascarpone cheese',amount=Amount(quantity=8,unit='oz'))])
    assert render(oz,[])['ingredients'][0]['text']=='227 g / 8 oz mascarpone cheese'
    grams=Recipe(title='Yeast',ingredients=[Ingredient(id='y',name='yeast',amount=Amount(quantity=5,unit='g'))])
    assert render(grams,[],1,'us')['ingredients'][0]['text']=='0.18 oz / 5 g yeast'
    # A source quantity keeps its precision; only conversions are rounded.
    source=Recipe(title='Spice',ingredients=[Ingredient(id='c',name='cinnamon',amount=Amount(quantity=0.125,unit='tsp'))])
    assert render(source,[])['ingredients'][0]['text']=='0.125 tsp cinnamon'
def test_tidy_moves_generated_text_into_structure():
    mascarpone=Ingredient(id='m',name='mascarpone cheese',amount=Amount(quantity=8,unit='oz',text='(225 g), cold'),preparation='cold')
    tidy_ingredient(mascarpone)
    assert (mascarpone.amount.text,mascarpone.equivalent.quantity,mascarpone.equivalent.unit)==('',225,'g')
    assert render(Recipe(title='Cake',ingredients=[mascarpone]),[])['ingredients'][0]['text']=='225 g / 8 oz mascarpone cheese'
    broth=Ingredient(id='b',name='beef broth',amount=Amount(quantity=32,unit='Oz',text='or about 4 cups'))
    tidy_ingredient(broth)
    assert (broth.amount.text,broth.equivalent.quantity,broth.equivalent.unit)==('',4,'cup')
    assert render(Recipe(title='Pasta',ingredients=[broth]),[])['ingredients'][0]['text']=='32 oz / 4 cup beef broth'
    cinnamon=Ingredient(id='c',name='cinnamon',amount=Amount(quantity=1,unit='tsp',text='optional'))
    tidy_ingredient(cinnamon)
    assert (cinnamon.optional,cinnamon.amount.text)==(True,'')
    salt=Ingredient(id='s',name='salt',amount=Amount(text='to taste'))
    assert tidy_ingredient(salt).amount.text=='to taste'
    steps=[Step(text='Add {{o}}.',uses=[Usage(id='o',ingredient_id='m',amount=Amount(quantity=8,unit='Oz'))])]
    tidy_recipe(Recipe(title='Cake',ingredients=[mascarpone],steps=steps))
    assert steps[0].uses[0].amount.unit=='oz'
def test_broken_links_rejected():
    with pytest.raises(ValidationError):Recipe(title='Bad',steps=[Step(text='Use {{bad}}',uses=[Usage(id='bad',ingredient_id='missing')])])
    with pytest.raises(ValidationError):Recipe(title='Bad',steps=[Step(text='Use {{bad}}')])

@pytest.mark.parametrize('factor', [0.5, 1, 2])
@pytest.mark.parametrize('preference', ['metric', 'us'])
def test_chat_import_repeated_measures_render_once(factor, preference):
    # Actual shape produced by the Beans on Toast AI import: measurements were
    # copied into the qualifier as well as the structured quantity/unit fields.
    recipe = Recipe(title='Classic Beans on Toast', servings=2, ingredients=[
        Ingredient(id='beans', name='baked beans', amount=Amount(quantity=1, unit='tin', text='1 tin'), equivalent=Amount(quantity=415, unit='g')),
        Ingredient(id='bread', name='bread', amount=Amount(quantity=4, unit='slices', text='4 slices')),
        Ingredient(id='butter', name='butter', amount=Amount(quantity=2, unit='tbsp')),
        Ingredient(id='pepper', name='black pepper', amount=Amount(text='to taste')),
        Ingredient(id='cheese', name='mature cheddar', amount=Amount(quantity=40, unit='g'), optional=True),
    ], steps=[Step(text='Toast {{bread}} and spread with {{butter}}.', uses=[
        Usage(id='bread', ingredient_id='bread'),
        Usage(id='butter', ingredient_id='butter', mode='amount', amount=Amount(quantity=2, unit='tbsp', text='2 tbsp')),
    ])])
    before = recipe.model_dump()
    view = render(recipe, [], factor, preference)
    assert view['ingredients'][1]['text'] == f'{4 * factor:g} slice bread'
    assert view['steps'][0]['text'] == f'Toast {4 * factor:g} slice bread and spread with {2 * factor:g} tbsp butter.'
    assert view['ingredients'][0]['text'].count('tin') == 1
    assert {0.5: '208 g', 1: '415 g', 2: '830 g'}[factor] in view['ingredients'][0]['text']
    assert view['ingredients'][3]['text'] == 'to taste black pepper'
    assert view['ingredients'][4]['optional'] is True
    assert recipe.model_dump() == before

def test_import_cleanup_covers_explicit_step_amounts(monkeypatch):
    from app import importer
    recipe = Recipe(title='Toast', ingredients=[Ingredient(id='b', name='butter', amount=Amount(quantity=2, unit='tbsp', text='2 tbsp'))],
        steps=[Step(text='Spread {{b}}.', uses=[Usage(id='b', ingredient_id='b', mode='amount', amount=Amount(quantity=2, unit='tbsp', text='2 tbsp'))])])
    monkeypatch.setattr(importer, 'extract_recipe', lambda text: (recipe, {'method': 'test'}))
    cleaned, _ = importer.normalize_recipe('source')
    assert cleaned.ingredients[0].amount.text == ''
    assert cleaned.steps[0].uses[0].amount.text == ''
    # Conflicting source measurements must remain visible for review.
    for amount in [Amount(quantity=2, unit='tbsp', text='3 tbsp'), Amount(quantity=2, unit='tbsp', text='2 tsp'), Amount(quantity=2, maximum=3, unit='tbsp', text='2 tbsp')]:
        original_text = amount.text
        ingredient = Ingredient(id='x', name='oil', amount=amount)
        assert tidy_ingredient(ingredient).amount.text == original_text

@pytest.mark.parametrize('source, expected_unit, expected_tail', [
    ('1 tin (415 g) baked beans', 'tin', '(415 g) baked beans'),
    ('4 slices bread', 'slice', 'bread'),
    ('2 tins tomatoes', 'tin', 'tomatoes'),
])
def test_count_units_in_chat_recipe_text(source, expected_unit, expected_tail):
    amount, tail = parse_amount(source)
    assert amount.unit == expected_unit and tail == expected_tail
def test_conflict_preserved():
    r=oil_recipe();r.ingredients[0].amount.quantity=2
    assert any('do not exactly reconcile' in x for x in warnings(r))
    assert r.ingredients[0].amount.quantity==2
def test_local_groups_and_links():
    r=local_normalize('Example\nIngredients\n2 tbsp olive oil\n1 to 2 cups tomatoes, halved\nSauce\n1 tbsp olive oil\nInstructions\nToss tomatoes (1 to 2 cups) with olive oil (2 tbsp).\nStir yogurt with olive oil (1 tbsp).')
    assert len(r.ingredients)==3 and r.ingredients[2].group=='Sauce'
    assert r.ingredients[1].preparation=='halved'
    assert '4 tbsp olive oil' in render(r,[],2)['steps'][0]['text']
def test_ssrf_rejected():
    for url in ('http://127.0.0.1','http://169.254.169.254','file:///etc/passwd','http://localhost:5059'):
        with pytest.raises(ValueError):fetch_url(url)

def test_unlinked_quantities_warn():
    r=Recipe(title='Incomplete',steps=[Step(text='Add 2 tbsp butter.')])
    assert any('Step 1 contains a quantity outside' in w for w in warnings(r))
