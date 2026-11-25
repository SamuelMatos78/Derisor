"""Offline shop replay. Reads a public snapshot; never connects to the game."""
import argparse
import json
from pathlib import Path
import resource
import sys
import time

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root',required=True,type=Path)
parser.add_argument('--input',required=True,type=Path)
parser.add_argument('--output',required=True,type=Path,help='Prefix for .report.json and .metrics.json')
args=parser.parse_args()
sys.dont_write_bytecode=True
sys.path.insert(0,str(args.root.resolve()))
from Buyer.purchase import analyze_shop
snapshot=json.loads(args.input.read_text())
started=time.perf_counter();report=analyze_shop(snapshot);elapsed=time.perf_counter()-started
metrics={'seconds':elapsed,'peak_rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
         'model':report.get('model','archived-v1'),'action':report.get('recommended_action'),
         'plan':report.get('recommended'),'status':report.get('status'),
         'native_finalist_verification':report.get('native_finalist_verification') is not None,
         'mode':'offline public snapshot; no game actions'}
Path(str(args.output)+'.report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
Path(str(args.output)+'.metrics.json').write_text(json.dumps(metrics,indent=2)+'\n')
print(json.dumps(metrics))
