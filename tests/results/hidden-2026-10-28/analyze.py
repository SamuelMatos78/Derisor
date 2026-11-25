"""Pair public before/after states; a posterior mean is not an exact forecast."""
from collections import Counter
from pathlib import Path
import json
import sys

folder = Path(sys.argv[1])
rows = [json.loads(s) for s in (folder / 'events.jsonl').read_text().splitlines() if s.strip()]
last = proposal = pending = None
hands, gaps, sorts, actions, buys = [], [], [], [], []
for row in rows:
    kind = row['kind']
    if kind == 'snapshot':
        last = row['snapshot']
        game = last['state']
        blind = game.get('blind', {})
        if pending and game['phase'] in ('SELECTING_HAND', 'ROUND_EVAL', 'SHOP', 'GAME_OVER') and (
            not game['busy'] or game['phase'] in ('ROUND_EVAL', 'GAME_OVER')
        ):
            n, score = game.get('hands_played'), blind.get('score')
            if type(n) is int and n == pending['hands_before'] + 1 and type(score) in (int, float) and score >= pending['score_before']:
                actual = score - pending['score_before']
                predicted = pending['evaluation']['expected_awarded_score']
                u = pending['uncertainty']
                lower, upper = pending['evaluation']['minimum_score'], pending['evaluation']['maximum_score']
                pending.update(actual_awarded=actual, actual_hand_type=game.get('last_hand_played'),
                    expected_residual=actual - predicted,
                    exact_forecast_match=(abs(actual - predicted) < 1e-6) if not u else None,
                    score_check_scope='hidden_distribution_forecast' if u else (
                        'visible_lower_bound' if upper is None else 'full_native_range'),
                    within_declared_range=lower - 1e-6 <= actual and (upper is None or actual <= upper + 1e-6))
                hands.append(pending)
                pending = None
            elif type(n) is int and n > pending['hands_before'] + 1:
                gaps.append({'reason': 'multiple hands between snapshots', 'pending': pending})
                pending = None
    elif kind == 'decision':
        proposal = row
    elif kind == 'api_action':
        action = row.get('action') or {}
        actions.append(action)
        if action.get('type') == 'sort_hand':
            sorts.append({'time': row['time'], 'action': action, 'message': row.get('message')})
        if action.get('type') == 'play_cards' and proposal and last:
            game = last['state']
            pending = {'time': row['time'], 'ante': game['ante'], 'blind': game['blind']['name'],
                'score_before': game['blind']['score'], 'target': game['blind']['target_score'],
                'hands_before': game['hands_played'], 'hands_remaining': game['hands_left'],
                'discards_remaining': game['discards_left'], 'cards': action['cards'],
                'evaluation': proposal['evaluation'], 'uncertainty': proposal.get('uncertainty'),
                'information_boundary': proposal.get('information_boundary'),
                'hidden_cards_before': sum(bool(c.get('face_down') or c.get('hidden')) for c in game['hand'])}
    elif kind == 'buyer_decision':
        report = row['report']
        buys.append({'time': row['time'], 'recommended': report.get('recommended'),
                     'selected': report.get('buylist', [])[:1], 'reroll': report.get('reroll')})
cleared = {}
for hand in hands:
    if hand['score_before'] + hand['actual_awarded'] >= hand['target']:
        key = (hand['ante'], hand['blind'])
        cleared[key] = {'ante': key[0], 'blind': key[1], 'score': hand['score_before'] + hand['actual_awarded'],
                        'target': hand['target'], 'hands_played': hand['hands_before'] + 1}
summary = {'completed_hands': len(hands), 'hidden_hands': sum(bool(h['uncertainty']) for h in hands),
    'visible_exact_matches': sum(h['exact_forecast_match'] is True for h in hands),
    'visible_exact_mismatches': sum(h['exact_forecast_match'] is False for h in hands),
    'declared_range_mismatches': sum(not h['within_declared_range'] for h in hands),
    'blinds_cleared': list(cleared.values()), 'actions': dict(Counter(a.get('type') for a in actions)),
    'sort_actions': sorts, 'scoring': hands, 'buyer_decisions': buys, 'gaps': gaps,
    'unconfirmed_play': pending,
    'last_state': {k: last['state'].get(k) for k in ('phase', 'busy', 'ante', 'blind', 'money', 'hands_left', 'discards_left')} if last else None,
    'stops': [{k: r.get(k) for k in ('time', 'kind', 'reason', 'error_type')} for r in rows if r['kind'] in ('paused', 'stopped')],
    'interpretation': 'Hidden posterior means are not deterministic predictions. Ranges, means and observed realizations are kept separately. This is one current run, not a win-rate benchmark.'}
(folder / 'analysis.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
print(json.dumps({k: v for k, v in summary.items() if k not in ('scoring', 'buyer_decisions', 'sort_actions', 'unconfirmed_play')}, ensure_ascii=False, indent=2))
