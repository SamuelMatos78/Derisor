"""Seed/lifecycle/result controls with a fake API; never start real matches."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

from pairplay.benchmark import SEEDS,Runner,summarize,hand_summary


class FakeGame:
    def __init__(self):
        self.actions=[];self.revision=1
        self.game={'benchmark_schema_version':1,'skip_schema_version':1,'play_order_schema_version':1,'joker_sale_schema_version':1,'profile_id':2,'profile_name':'Derisor',
                   'phase':'MENU','busy':False,'deck_key':'b_red','profile_all_unlocked':True}

    def state(self):
        return {'action_revision':self.revision,'state':deepcopy(self.game)}

    def dispatch(self,action,revision):
        assert revision==self.revision
        self.actions.append(action);self.revision+=1
        if action['type']=='start_run':
            self.game.update(phase='BLIND_SELECT',run_id='owned:'+action['seed'],run_outcome=None)
        elif action['type']=='return_to_menu':self.game.update(phase='MENU',run_id=None,run_outcome=None)
        return {'ok':True}


class SeedBenchmarkTests(unittest.TestCase):
    def test_twenty_literal_decimal_labels_and_distinct_failure_metrics(self):
        self.assertEqual(len(SEEDS),20)
        self.assertEqual(SEEDS[0],'D0000000');self.assertEqual(SEEDS[-1],'D0000019')
        self.assertEqual(SEEDS[10],'D0000010')
        s=summarize([{'status':k} for k in ('win','loss','agent_error','pending')])
        self.assertEqual((s['wins'],s['losses'],s['agent_failures']),(1,1,1))
        self.assertEqual(s['game_win_rate'],.5);self.assertEqual(s['strict_success_rate'],1/3)

    def test_only_owned_failed_attempt_is_abandoned_and_not_counted_as_game_loss(self):
        game=FakeGame();plays=0
        def play(folder):
            nonlocal plays
            plays+=1
            game.game.update(phase='ROUND_EVAL',run_outcome='win') if plays==1 else game.game.update(phase='SELECTING_HAND',run_outcome=None)
            return 0 if plays==1 else 2
        with TemporaryDirectory() as folder,patch('pairplay.benchmark.SEEDS',SEEDS[:2]):
            report=Runner(folder,client=game,play=play).run()
            self.assertEqual(report['summary']['wins'],1)
            self.assertEqual(report['summary']['losses'],0)
            self.assertEqual(report['summary']['agent_failures'],1)
            self.assertTrue((Path(folder)/SEEDS[0]/'result.json').is_file())
        starts=[a for a in game.actions if a['type']=='start_run']
        self.assertEqual([a['seed'] for a in starts],list(SEEDS[:2]))
        self.assertTrue(all(a['deck']=='b_red' and a['stake']==1 for a in starts))
        self.assertTrue(starts[0]['replace_saved']);self.assertTrue(starts[1]['replace_saved'])
        aborted=[a for a in game.actions if a.get('abandon')]
        self.assertEqual(aborted,[{'type':'return_to_menu','run_id':'owned:'+SEEDS[1],'abandon':True}])

    def test_active_human_run_and_old_bridge_are_untouched(self):
        for phase,schema in [('SELECTING_HAND',1),('MENU',None)]:
            game=FakeGame();game.game.update(phase=phase,benchmark_schema_version=schema)
            with TemporaryDirectory() as folder,self.assertRaises(RuntimeError):
                Runner(folder,client=game,play=lambda _:0).run()
            self.assertEqual(game.actions,[])

    def test_changed_run_identity_never_gets_an_abandon_action(self):
        game=FakeGame()
        def play(_):game.game['run_id']='someone-else';return 2
        with TemporaryDirectory() as folder,patch('pairplay.benchmark.SEEDS',SEEDS[:1]),self.assertRaises(RuntimeError):
            Runner(folder,client=game,play=play).run()
        self.assertEqual([a['type'] for a in game.actions],['start_run'])

    def test_resume_preserves_finished_results_and_rejects_new_sampling_policy(self):
        game=FakeGame()
        def play(_):game.game.update(run_outcome='loss',phase='GAME_OVER');return 0
        with TemporaryDirectory() as folder,patch('pairplay.benchmark.SEEDS',SEEDS[:1]):
            first=Runner(folder,client=game,play=play,risk_profile='aggressive').run();count=len(game.actions)
            self.assertEqual(first['buyer_risk_profile'],'aggressive')
            again=Runner(folder,client=game,play=play,resume=True,risk_profile='aggressive').run()
            self.assertEqual(first,again);self.assertEqual(len(game.actions),count)
            with self.assertRaisesRegex(RuntimeError,'Buyer/Skip policy differs'):
                Runner(folder,client=game,play=play,resume=True).run()
            with self.assertRaises(RuntimeError):Runner(folder,client=game,play=play,resume=True,offer_samples=8).run()

    def test_aggressive_profile_is_forwarded_to_each_seed_process(self):
        with TemporaryDirectory() as folder,patch('pairplay.benchmark.subprocess.run',return_value=Mock(returncode=0)) as run:
            runner=Runner(folder,play=lambda _:0,risk_profile='aggressive')
            runner._play(Path(folder))
        command=run.call_args.args[0]
        option=command.index('--buyer-risk-profile')
        self.assertEqual(command[option+1],'aggressive')

    def test_benchmark_dry_run_reports_selected_risk_profile(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from pairplay.benchmark import main
        output=StringIO()
        with patch('sys.argv',['benchmark.py','--dry-run','--buyer-risk-profile','aggressive']),redirect_stdout(output):
            main()
        self.assertEqual(json.loads(output.getvalue())['buyer_risk_profile'],'aggressive')

    def test_interrupted_json_line_is_recorded_without_inventing_actions(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/'events.jsonl';path.write_text('{"kind":"api_action","action":{"type":"play_cards"}}\n{"partial"')
            r=hand_summary(path)
            self.assertEqual(r['play_actions'],1);self.assertEqual(r['truncated_records'],1)


if __name__=='__main__':unittest.main()
