"""A transient rename gap is retried; missing/stale/invalid snapshots still fail."""
import json
from pathlib import Path
import sys,tempfile,time,unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import IPCBridge,BridgeError


class SnapshotRetryTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.bridge=IPCBridge(Path(self.folder.name))
        self.good={'schema_version':1,'bridge_version':'1.0.0','session_id':self.bridge.session_id,
                   'connected':True,'updated_unix':time.time(),'state_revision':1,'action_revision':1,
                   'state':{'phase':'SHOP','busy':False},'actions_available':[],
                   'diagnostics':{'loaded':True,'errors':0,'last_error':None}}

    def test_single_rename_gap_reads_new_snapshot(self):
        with patch.object(Path,'read_text',side_effect=[FileNotFoundError(),json.dumps(self.good)]) as read,patch('server.time.sleep') as wait:
            self.assertEqual(self.bridge.snapshot()['action_revision'],1)
        self.assertEqual(read.call_count,2);wait.assert_called_once_with(.02)

    def test_persistent_absence_stops_after_one_second_of_retries(self):
        with patch.object(Path,'read_text',side_effect=FileNotFoundError()) as read,patch('server.time.sleep') as wait:
            with self.assertRaises(BridgeError) as error:self.bridge.snapshot()
        self.assertEqual(error.exception.code,'game_not_connected')
        self.assertEqual(read.call_count,51);self.assertEqual(wait.call_count,50)

    def test_invalid_json_is_not_retried_or_replaced_with_cached_state(self):
        with patch.object(Path,'read_text',return_value='invalid') as read,patch('server.time.sleep') as wait:
            with self.assertRaises(BridgeError) as error:self.bridge.snapshot()
        self.assertEqual(error.exception.code,'state_unavailable')
        self.assertEqual(read.call_count,1);wait.assert_not_called()

    def test_recovered_file_still_has_to_pass_freshness_validation(self):
        self.good['updated_unix']-=10
        with patch.object(Path,'read_text',side_effect=[FileNotFoundError(),json.dumps(self.good)]),patch('server.time.sleep'):
            with self.assertRaises(BridgeError) as error:self.bridge.snapshot()
        self.assertEqual(error.exception.code,'game_not_connected')

    def test_snapshot_rejects_unknown_envelope_fields_and_oversize_files(self):
        self.good['unexpected'] = 'must not leak through state'
        (self.bridge.ipc_dir/'state.json').write_text(json.dumps(self.good))
        with self.assertRaises(BridgeError) as error:self.bridge.snapshot()
        self.assertEqual(error.exception.code,'invalid_game_snapshot')
        (self.bridge.ipc_dir/'state.json').write_text(' ' * (64 * 1024 + 1))
        with self.assertRaises(BridgeError) as error:self.bridge.snapshot()
        self.assertEqual(error.exception.code,'invalid_game_snapshot')


if __name__=='__main__':unittest.main()
