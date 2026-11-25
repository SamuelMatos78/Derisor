"""Known-card decisions retain a proved lower bound without identifying a back."""
from copy import deepcopy
from pathlib import Path
import json,os,sys,unittest

STAGE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(STAGE))
from engine_adapter import choose,_make_state,SnapshotError
ENGINE=Path(os.environ.get('DERRISOR_ROOT',Path(__file__).resolve().parents[2]))
FIXTURE=Path(__file__).parent/'fixtures/wheel-known-cards-api.json'


class KnownCardTests(unittest.TestCase):
    def setUp(self):self.snapshot=json.loads(FIXTURE.read_text())

    def test_real_wheel_uses_only_visible_ids_and_reports_a_lower_bound(self):
        original=deepcopy(self.snapshot);result=choose(self.snapshot,ENGINE)
        hidden={c['id'] for c in self.snapshot['state']['hand'] if c.get('face_down')}
        self.assertTrue(hidden.isdisjoint(result['bridge_action']['cards']))
        self.assertEqual(result['evaluation']['minimum_score'],2832)
        self.assertIsNone(result['evaluation']['expected_awarded_score'])
        self.assertIsNone(result['evaluation']['maximum_score'])
        self.assertEqual(result['evaluation_scope'],'visible_cards_only_lower_bound')
        self.assertFalse(result['information_boundary']['hidden_card_identities_read'])
        for t in result['action']['targets']:self.assertEqual(self.snapshot['state']['hand'][t['slot']]['id'],t['id'])
        self.assertEqual(self.snapshot,original)

    def test_lower_bound_holds_for_all_52_ranks_suits_and_eight_enhancements(self):
        result=choose(self.snapshot,ENGINE);ids=set(result['bridge_action']['cards']);bound=result['evaluation']['minimum_score']
        where=next(i for i,c in enumerate(self.snapshot['state']['hand']) if c.get('face_down'))
        enhancements=[None,'m_bonus','m_mult','m_wild','m_glass','m_steel','m_stone','m_gold','m_lucky']
        for rank in range(2,15):
            for suit in ('Hearts','Clubs','Diamonds','Spades'):
                for enhancement in enhancements:
                    world=deepcopy(self.snapshot);identity=world['state']['hand'][where]['id']
                    world['state']['hand'][where]={'id':identity,'rank_id':rank,'suit':suit,'enhancement_key':enhancement}
                    drs,game,rows,_=_make_state(world,ENGINE)
                    slots=[i for i,row in enumerate(rows) if row['id'] in ids]
                    stats=drs.evaluate(game,slots)['evaluation']
                    self.assertGreaterEqual(stats['minimum_score'],bound,(rank,suit,enhancement))

    def test_malformed_hand_keeps_the_existing_controlled_validation(self):
        for hand in (None, {}, [None], [42]):
            snap=deepcopy(self.snapshot);snap['state']['hand']=hand
            with self.assertRaises(SnapshotError):choose(snap,ENGINE)

    def test_injected_identity_is_rejected_and_not_used(self):
        next(c for c in self.snapshot['state']['hand'] if c.get('face_down'))['rank_id']=12
        with self.assertRaisesRegex(SnapshotError,'oculta'):choose(self.snapshot,ENGINE)

    def test_nonmonotone_held_effects_are_not_misreported_as_lower_bounds(self):
        for name in ('Blackboard','Raised Fist'):
            snap=deepcopy(self.snapshot);snap['state']['jokers']=[{'id':'unsafe','name':name,'sell_value':1}]
            with self.assertRaisesRegex(SnapshotError,'efeitos das cartas retidas'):choose(snap,ENGINE)

    def test_insufficient_known_score_or_fully_hidden_hand_pauses(self):
        self.snapshot['state']['blind']['target_score']=1000000
        with self.assertRaisesRegex(SnapshotError,'insuficientes'):choose(self.snapshot,ENGINE)
        self.snapshot['state']['hand']=[{'id':'back','face_down':True}]
        with self.assertRaisesRegex(SnapshotError,'sem cartas visíveis'):choose(self.snapshot,ENGINE)


if __name__=='__main__':unittest.main()
