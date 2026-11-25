"""The Mouth constraint comes from its public label, never a guessed history."""
from copy import deepcopy
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine_adapter import _make_state, choose, SnapshotError, POKER_HAND_SYMBOLS
from test_integration_audit import snapshot, ROOT


class MouthAdapterTests(unittest.TestCase):
    def case(self, *, played=1, label='Play only 1 hand type this round [Pair]'):
        s = snapshot()
        s['state'].update(hands_played=played, discards_left=0,
            blind={'name': 'The Mouth', 'disabled': False, 'debuff_text': label, 'target_score': 10000, 'score': 0},
            hand=[{'id': f'c{i}', 'rank_id': rank, 'suit': suit} for i, (rank, suit) in enumerate(
                [(14, 'Hearts'), (14, 'Clubs'), (2, 'Hearts'), (4, 'Hearts'), (6, 'Hearts'), (8, 'Hearts')])])
        return s

    def test_first_hand_is_unrestricted(self):
        s = self.case(played=0, label='Play only 1 hand type this round')
        self.assertEqual(_make_state(s, ROOT)[1].forbidden_hands, [])
        self.assertEqual(choose(s, ROOT)['evaluation']['hand'], 'Flush')

    def test_locked_public_type_constrains_native_selection(self):
        s = self.case()
        before = deepcopy(s)
        # last_hand_played may describe an intervening invalid human play.
        # Only the boss's still-visible locked type is authoritative.
        s['state']['last_hand_played'] = 'Flush'
        result = choose(s, ROOT)
        self.assertEqual(result['evaluation']['hand'], 'Pair')
        self.assertEqual(result['bridge_action']['type'], 'play_cards')
        before['state']['last_hand_played'] = 'Flush'
        self.assertEqual(s, before)

    def test_missing_localized_or_invalid_labels_stop_without_guessing(self):
        for label in ('Play only 1 hand type this round', None, '[Par]', '[Pair] stale text', '[Unknown]'):
            with self.subTest(label=label), self.assertRaises(SnapshotError):
                choose(self.case(label=label), ROOT)
        for count in (None, True, -1):
            with self.subTest(count=count), self.assertRaises(SnapshotError):
                choose(self.case(played=count), ROOT)

    def test_disabled_boss_and_royal_alias(self):
        s = self.case(label='[Royal Flush]')
        forbidden = _make_state(s, ROOT)[1].forbidden_hands
        self.assertNotIn('ROYAL_FLUSH', forbidden)
        self.assertNotIn('STRAIGHT_FLUSH', forbidden)
        self.assertEqual(len(forbidden), len(set(POKER_HAND_SYMBOLS.values()))-2)
        s['state']['blind'].update(disabled=True, debuff_text=None)
        self.assertEqual(_make_state(s, ROOT)[1].forbidden_hands, [])


if __name__ == '__main__':
    unittest.main()
