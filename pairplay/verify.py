"""Offline audit of recorded decisions and frame hashes; never opens the game."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import derrisor
from .catalog import state_from_dict


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(directory):
    events_path = directory/'events.jsonl'
    events = [json.loads(line) for line in events_path.read_text().splitlines() if line]
    frames = [row for row in events if row['kind'] == 'frame']
    bad_frames = [row['path'] for row in frames
                  if not (directory/row['path']).is_file() or digest(directory/row['path']) != row['sha256']]
    cases = []
    for path in sorted(directory.glob('case-*.json')):
        row = json.loads(path.read_text())
        policy = row.get('config', {}).get('policy', {})
        try:
            current = derrisor.decide_blind(state_from_dict(row['state']), **policy)
            matches, error = current == row['decision'], None
        except (derrisor.Error, ValueError) as exception:
            matches, error = False, str(exception)
        outcome = row.get('observed_outcome', {})
        before_score = (row.get('observation', {}).get('counters') or {}).get('round_score')
        after_score = (outcome.get('after', {}).get('counters') or {}).get('round_score')
        delta = after_score-before_score if isinstance(before_score, (int,float)) and isinstance(after_score, (int,float)) else None
        cases.append(dict(path=path.name, sha256=digest(path), replay_matches=matches,
                          error=error, action=row['decision']['action']['type'],
                          expected_score=row['decision']['evaluation']['expected_score'],
                          evaluation_scope=row['decision']['evaluation_scope'],
                          execution_confirmed=outcome.get('verified'),
                          observed_score_delta=delta if row['decision']['action']['type'] == 'PLAY_CARDS' else None,
                          after_phase=outcome.get('after', {}).get('phase')))
    manifest = json.loads((directory/'manifest.json').read_text())
    root = Path(__file__).resolve().parents[1]
    different_sources = [name for name, expected in manifest.items()
                         if not (root/name).is_file() or digest(root/name) != expected]
    return dict(directory=str(directory), events_sha256=digest(events_path),
                manifest_sha256=digest(directory/'manifest.json'),
                frames_checked=len(frames), bad_frames=bad_frames,
                source_files_differing_from_capture=different_sources, cases=cases,
                final_wait=next((row for row in reversed(events) if row['kind'] == 'waiting'), None))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sessions', type=Path, nargs='+')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    sessions = [verify(path) for path in args.sessions]
    ok = all(not row['bad_frames'] and all(case['replay_matches'] for case in row['cases']) for row in sessions)
    report = dict(verified_at=datetime.now(timezone.utc).isoformat(),
                  replay_and_frame_hashes_pass=ok,
                  note='Replay equality and hashes do not establish OCR correctness, execution, or an HS benchmark win.',
                  sessions=sessions)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)+'\n'
    if args.output:
        args.output.write_text(rendered)
    print(rendered, end='')
    if not ok:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
