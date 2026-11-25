"""Market evaluation without compulsory savings or a default reroll cap."""
from .model import RULES, Unsupported
from .market import forecast, generation, projection_key, progression_left, _catalog, _showman
from .probability import item_distribution
from .context_graph import mechanics
from .priorities import parameters, safe


def reroll_cash_block(config, cost=None):
    """Block a paid reroll that leaves too little cash for a shop purchase."""
    cost = config['analysis'].get('reroll_cost', 0) if cost is None else cost
    free_shop_items = any(
        not row.get('debuffed') and mechanics(row).get('discounts')
        for row in config.get('jokers', [])
    )
    cash_after_reroll = config.get('money', 0) - cost
    from .policies import current
    rules = current(config).get('shop', {})
    minimum = rules.get('reroll_minimum_cash', 4)
    spend_limit = rules.get('reroll_spend_limit')
    if spend_limit is not None and config['options'].get('reroll_spent', 0) + cost > spend_limit:
        return {'status':'blocked','recommended':False,'reason':'configured reroll spending limit','cost':cost}
    if free_shop_items or cash_after_reroll >= minimum:
        return None
    return {
        'status': 'blocked',
        'recommended': False,
        'reason': f'reroll would leave less than ${minimum} for a shop purchase',
        'cost': cost,
        'cash_after_reroll': cash_after_reroll,
        'minimum_cash_after_reroll': minimum,
    }


def reinvestment_gain(config,projection,baseline):
    enabled=config['options'].get('reinvest_surplus',RULES['shop_policy']['reinvest_surplus'])
    return max(0,projection['mean_score_per_played_hand']-baseline['mean_score_per_played_hand']) if enabled and progression_left(config) else 0


def reroll_distribution(config):
    source=generation(config,reroll=True)
    return item_distribution(_catalog(),source,
        owned=[r.get('name') for r in config['jokers']+config['raw'].get('consumables',[])],
        showman=_showman(config),played_hands=config['analysis'].get('played_hand_types',[]))


def reroll_search(config,evaluator,baseline,reference):
    """Compare a paid full-row forecast with the best observed purchase plan."""
    blocked = reroll_cash_block(config)
    if blocked:
        return blocked
    try:
        if parameters(config)['require_absolute_floor']:
            cost=config['analysis'].get('reroll_cost',0)
            paid={**config,'money':config['money']-cost}
            prediction=evaluator.evaluate(paid,formation=False)
            allowed,reason=safe(config,paid,prediction,baseline)
            if not allowed:
                return {'status':'blocked','recommended':False,'reason':reason,'cost':cost}
        result=forecast(config,evaluator,baseline)
    except (Unsupported,ValueError,TypeError,KeyError) as error:
        return {'status':'unavailable','recommended':False,'reason':str(error)}
    result['recommended']=projection_key(config,result['prediction'],baseline)>projection_key(config,reference,baseline)
    result['reason']='predicted joint-shop benefit after costs' if result['recommended'] else 'observed plan is at least as good after costs'
    result['projected_shop_score_per_hand']=result['prediction']['mean_score_per_played_hand']
    result['mandatory_interest_reserve']=0
    return result
