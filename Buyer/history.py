"""Factual hand-score history and configuration-scoped robust summaries."""
from collections import Counter, defaultdict
from dataclasses import asdict, is_dataclass
import hashlib
import json
from pathlib import Path
from statistics import median


def configuration_version(configuration):
    """Content fingerprint; facts change the cache key without erasing events."""
    def encode(value):
        if is_dataclass(value):return asdict(value)
        raise TypeError(type(value).__name__)
    return hashlib.sha256(json.dumps(configuration,sort_keys=True,default=encode,
                                    allow_nan=False,separators=(",",":")).encode()).hexdigest()


def scoring_version(state):
    """Only persistent public scoring facts, excluding UI selection and prices."""
    jokers=[]
    for row in state.get("jokers",[]):
        jokers.append({key:row.get(key) for key in ("id","name","engine","edition_key","debuffed",
            "visible_properties","sell_value","eternal","perishable","perish_tally") if key in row})
    return configuration_version({"deck":state.get("full_deck",state.get("shop_analysis",{}).get("full_deck")),
        "jokers":jokers,"levels":state.get("poker_hand_levels",state.get("poker_hands",{})),
        "hand_size":state.get("hand_limit",8),"joker_limit":state.get("joker_limit",state.get("jokers_capacity",5)),
        "modifiers":state.get("modifiers",{}),"tarot_usage":state.get("tarot_usage")})


class PerformanceHistory:
    def __init__(self, events=()):
        self.events=[dict(row) for row in events]

    def record_hand(self, score, hand_type, version, *, event_id=None):
        """Record one REAL awarded hand score; aggregates are not hand samples."""
        from math import isfinite
        if type(score) not in (int,float) or not isfinite(score) or score<0 or not str(version):raise ValueError("invalid hand event")
        if event_id is not None and any(row.get("event_id")==event_id for row in self.events):return
        self.events.append({"kind":"hand","score":score,"hand_type":hand_type,"version":version,"event_id":event_id})

    def upgrade(self, version, *, reason):
        self.events.append({"kind":"upgrade","version":version,"reason":reason})

    def metrics(self, version=None):
        """Median and median absolute deviation, in awarded points per hand."""
        if version is None:
            version=next((e["version"] for e in reversed(self.events) if "version" in e),None)
        start=max((i for i,e in enumerate(self.events) if e.get("kind")=="upgrade" and e.get("version")==version),default=-1)
        rows=[e for e in self.events[start+1:] if e.get("kind")=="hand" and e.get("version")==version]
        scores=[e["score"] for e in rows];center=median(scores) if scores else None
        groups=defaultdict(list)
        for e in rows:groups[e["hand_type"]].append(e["score"])
        return {"scoring_configuration_version":version,"samples":len(rows),"median_hand_score":center,
                "recent_score_dispersion":median([abs(s-center) for s in scores]) if scores else None,
                "frequency":dict(Counter(e["hand_type"] for e in rows)),
                "median_by_type":{k:median(v) for k,v in groups.items()},
                "status":"insufficient_history" if len(rows)<3 else "observed_window"}

    def save(self,path):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix(path.suffix+".tmp")
        temporary.write_text(json.dumps({"schema_version":1,"events":self.events},indent=2)+"\n")
        temporary.replace(path)

    @classmethod
    def load(cls,path):
        data=json.loads(Path(path).read_text())
        if data.get("schema_version")!=1:raise ValueError("incompatible history")
        return cls(data["events"])


class HistoryObserver:
    """Persist actual per-hand score deltas; gaps never become fake samples."""
    def __init__(self,path):
        self.path=Path(path)
        data=json.loads(self.path.read_text()) if self.path.exists() else {"schema_version":1,"events":[]}
        if data.get("schema_version")!=1:raise ValueError("incompatible performance history")
        self.history=PerformanceHistory(data["events"]);self.pending=data.get("pending");self.version=data.get("version")

    def _save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_suffix(self.path.suffix+".tmp")
        tmp.write_text(json.dumps({"schema_version":1,"events":self.history.events,
                                  "pending":self.pending,"version":self.version},indent=2)+"\n")
        tmp.replace(self.path)

    def observe(self,snapshot):
        state=snapshot["state"];version=scoring_version(state);changed=False
        pending=self.pending
        stable=state.get("phase") in ("SELECTING_HAND","ROUND_EVAL","GAME_OVER","SHOP")
        if pending and stable and (not state.get("busy") or state.get("phase") in ("ROUND_EVAL","GAME_OVER")):
            count=state.get("hands_played");score=state.get("blind",{}).get("score")
            same=(snapshot.get("session_id")==pending.get("session_id"))
            if state.get("phase")=="SELECTING_HAND":
                same=same and state.get("ante")==pending.get("ante") and state.get("blind",{}).get("name")==pending.get("blind")
            if not same:
                self.history.events.append({"kind":"gap","reason":"session or blind changed before score confirmation"})
                self.pending=None;changed=True
            elif type(count) is int and count==pending["count"]+1 and type(score) in (int,float) and score>=pending["score"]:
                kind=pending["hand_type"] if pending.get("acknowledged") else None
                if pending.get("uncertain_hand"):
                    kind=state.get("last_hand_played") if pending.get("acknowledged") else None
                self.history.record_hand(score-pending["score"],kind,pending["version"],event_id=pending["event_id"])
                self.pending=None;changed=True
            elif type(count) is int and count>pending["count"]+1:
                self.history.events.append({"kind":"gap","reason":"multiple hands between observations; individual scores unknown"})
                self.pending=None;changed=True
        if self.version!=version:
            self.history.upgrade(version,reason="observed persistent scoring configuration changed")
            self.version=version;changed=True
        if changed:self._save()

    def prepare(self,snapshot,decision):
        state=snapshot["state"]
        self.pending={"count":state["hands_played"],"score":state["blind"]["score"],
                      "hand_type":decision["evaluation"]["hand"],"uncertain_hand":bool(decision.get("uncertainty")),"version":scoring_version(state),
                      "event_id":f"{snapshot.get('session_id')}:{snapshot['action_revision']}","acknowledged":False,
                      "session_id":snapshot.get("session_id"),"ante":state.get("ante"),"blind":state["blind"].get("name")}
        self._save()

    def acknowledge(self):
        self.pending["acknowledged"]=True;self._save()

    def cancel_rejected(self):
        self.pending=None;self._save()
