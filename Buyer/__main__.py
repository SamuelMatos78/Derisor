"""Read-only shop advice: python -m Buyer --state snapshot.json."""
import argparse
import json
from pathlib import Path
from pairplay.derisor_bridge import DerisorBridgeClient
from .purchase import analyze_shop
from .model import ROOT
from .policies import add_risk_profile_argument


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--state",type=Path)
    mode.add_argument("--endpoint",help="Read one public snapshot; never dispatch a purchase")
    parser.add_argument("--buyer-model",choices=("graph-v3","connections-v2","legacy"))
    parser.add_argument("--buyer-profile")
    add_risk_profile_argument(parser)
    parser.add_argument("--samples",type=int)
    parser.add_argument("--max-rounds",type=int)
    parser.add_argument("--history",type=Path,default=ROOT/"Buyer/results/performance.json")
    args=parser.parse_args()
    state=json.loads(args.state.read_text()) if args.state else DerisorBridgeClient(args.endpoint).state()
    if args.history.exists():state["history"]=json.loads(args.history.read_text())["events"]
    options=state.setdefault("buyer",{})
    if args.buyer_model is not None:options["model"]=args.buyer_model
    if args.buyer_profile is not None:options["profile"]=args.buyer_profile
    if args.buyer_risk_profile is not None:options['risk_profile']=args.buyer_risk_profile
    if args.samples is not None:options["samples"]=args.samples
    if args.max_rounds is not None:options["max_rounds"]=args.max_rounds
    print(json.dumps(analyze_shop(state),ensure_ascii=False,indent=2,allow_nan=False))


if __name__=="__main__":main()
