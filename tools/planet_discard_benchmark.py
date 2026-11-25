"""A/B of the same recorded native states; counts internal scorer evaluations."""
import argparse,hashlib,json,os,statistics,subprocess,sys,tempfile,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def worker(root,fixture):
    sys.path.insert(0,str(root))
    import ctypes as C
    import derrisor as d
    from pairplay.catalog import state_from_dict
    lib=d._lib();lib.measured_read.restype=C.c_ulonglong
    result=[]
    for row in json.loads(fixture.read_text()):
        state=state_from_dict(row['native_state']);lib.measured_reset();start=time.perf_counter()
        r=d.decide_blind(state)
        result.append(dict(source_line=row['source_line'],seconds=time.perf_counter()-start,
            scorer_evaluations=lib.measured_read(),action=r['action'],evaluation=r['evaluation'],
            decision_context=r['decision_context']))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path);p.add_argument('--output',type=Path)
    p.add_argument('--repeats',type=int,default=3);p.add_argument('--worker',type=Path);p.add_argument('--fixture',type=Path,default=ROOT/'tests/fixtures/raised-fist-discard.json')
    a=p.parse_args()
    if a.worker:print(json.dumps(worker(a.worker,a.fixture)));return
    if not a.baseline or not a.output or a.repeats<1:p.error('baseline, output and positive repeats required')
    from refactor_benchmark import instrument
    measured={};hashes={}
    with tempfile.TemporaryDirectory(prefix='derisor-discard-ab-') as temp:
        for label,root in [('before',a.baseline.resolve()),('after',ROOT)]:
            folder=Path(temp)/label;folder.mkdir();library=instrument(root,folder)
            hashes[label]={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in ('blind.c','decision.c','decision.h','policy.h','derrisor_api.c')}
            measured[label]=[]
            for repeat in range(a.repeats):
                env={**os.environ,'DERRISOR_LIBRARY':str(library),'PYTHONPATH':str(root)}
                raw=subprocess.check_output([sys.executable,str(Path(__file__).resolve()),'--worker',str(root),'--fixture',str(a.fixture.resolve())],cwd=root,env=env,text=True,timeout=180)
                measured[label].append(json.loads(raw));print(label,repeat+1,'evaluated',flush=True)
    summary={}
    for label,runs in measured.items():
        summary[label]=dict(mean_seconds_per_decision=statistics.mean(row['seconds'] for run in runs for row in run),
            scorer_evaluations=sum(row['scorer_evaluations'] for row in runs[0]),
            discards=sum(row['action']['type']=='DISCARD_CARDS' for row in runs[0]),
            deterministic=all([{k:v for k,v in row.items() if k!='seconds'} for row in run]==[{k:v for k,v in row.items() if k!='seconds'} for row in runs[0]] for run in runs))
    changes=[dict(source_line=a['source_line'],before=a['action'],after=b['action'],native_score_unchanged=a['evaluation']['expected_awarded_score']==b['evaluation']['expected_awarded_score'])
             for a,b in zip(measured['before'][0],measured['after'][0]) if a['action']!=b['action']]
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(dict(summary=summary,changes=changes,measurements=measured,source_hashes=hashes,
        fixture_sha256=hashlib.sha256(a.fixture.read_bytes()).hexdigest(),repeats=a.repeats,
        baseline_path=str(a.baseline.resolve()), scope='Five independent observed states from D0000000; no new game or run-win claim. Compare recorded discard reasons and score/resource diagnostics to distinguish disabled analysis from evaluated alternatives.'),indent=2)+'\n')


if __name__=='__main__':main()
