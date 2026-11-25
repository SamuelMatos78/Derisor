#!/usr/bin/env python3
"""Editor visual local do grafo do Buyer; aceita gravações somente em loopback."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import sys
from functools import lru_cache
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "human_data" / "buyer"
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
HOST, PORT = "127.0.0.1", int(os.environ.get("BUYER_GRAPH_EDITOR_PORT", "8766"))
MAX_BODY = 1_000_000
BRIDGE_URL = f"http://127.0.0.1:{int(os.environ.get('DERISOR_BRIDGE_PORT', '8765'))}"
READABLE = {
    "graph.json": DATA / "generated" / "graph.json",
    "graph_edits.json": DATA / "graph_edits.json",
    "skips.json": DATA / "skips.json",
    "policies.json": DATA / "policies.json",
    "synergies.json": DATA / "synergies.json",
    "connection_rules.json": DATA / "connection_rules.json",
    "rules.json": DATA / "rules.json",
    "jokers.json": ROOT / "human_data/jokers/jokers.json",
    "consumables.json": ROOT / "human_data/consumables/consumables.json",
    "vouchers.json": ROOT / "human_data/vouchers/vouchers.json",
}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


from Buyer import profiles


def profile_store():
    saved = profiles.store(DATA)
    return {key: saved[key] for key in ('schema_version', 'active_profile')} | {
        'profiles': {name: {**{key: entry[key] for key in ('revision', *profiles.SECTIONS)},
                           'history': [prior['revision'] for prior in entry.get('history', [])]}
                     for name, entry in saved['profiles'].items()}}


def validate_edits(value, graph):
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError("Esquema de graph_edits.json inválido.")
    from Buyer.graph import validate_editor_data
    validate_editor_data(value)
    if any(name not in graph.get('items',{}) for name in value.get('item_values',{})):
        raise ValueError('Valor-base para item desconhecido do grafo.')
    rows = value.get("edges")
    if not isinstance(rows, list) or len(rows) > 300:
        raise ValueError("O editor aceita até 300 conexões manuais.")
    names = set(graph.get("items", {}))
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Uma conexão do grafo não é um objeto.")
        first, second = row.get("source"), row.get("target")
        if not isinstance(first, str) or not isinstance(second, str) or first not in names or second not in names or first == second:
            raise ValueError("Selecione dois itens diferentes que existam no grafo.")
        pair = tuple(sorted((first, second)))
        if pair in seen:
            raise ValueError("Há duas regras para o mesmo par de itens.")
        seen.add(pair)
        if row.get("polarity") not in ("attract", "repel"):
            raise ValueError("A relação deve ser atração ou repulsão.")
        formula = row.get("formula")
        if not isinstance(formula, dict) or set(formula) != {"base", "per_ante", "per_100_money"}:
            raise ValueError("A fórmula exige base, per_ante e per_100_money.")
        for key in ("base", "per_ante", "per_100_money"):
            number = formula.get(key, 0)
            if type(number) not in (int, float) or not math.isfinite(number) or abs(number) > 5:
                raise ValueError("Os coeficientes da fórmula devem estar entre -5 e 5.")
        # Historical repel edges use a signed base. Their polarity already
        # declares the sign; connections.py reads its absolute magnitude.
        if formula.get("base", 0) < 0 and row['polarity'] != 'repel':
            raise ValueError("O valor base de atração precisa ser não negativo.")
        if 'conditions' in row:
            from Buyer.policies import load,validate
            from copy import deepcopy
            sample=deepcopy(load()['data']);sample['rules']=[dict(id='edge',item=first,conditions=row['conditions'],decision='buy')]
            validate(sample)
        if not isinstance(row.get("reason", ""), str) or len(row.get("reason", "")) > 160:
            raise ValueError("A descrição da relação deve ter até 160 caracteres.")
    return value


def validate_skips(value, original):
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError("Esquema de skips.json inválido.")
    if set(value) != set(original):
        raise ValueError("O editor não pode adicionar ou remover campos estruturais do skips.json.")
    for key in original:
        if key in ("tags", "shop_rewards"):
            if not isinstance(value.get(key), dict) or set(value[key]) != set(original[key]):
                raise ValueError("As chaves de tags e recompensas devem permanecer iguais.")
        elif value[key] != original[key]:
            raise ValueError("Somente parâmetros visíveis de tags e recompensas de loja podem ser editados.")
    for tag, fields in original["tags"].items():
        edited=value["tags"].get(tag)
        if not isinstance(edited, dict) or set(edited) != set(fields):
            raise ValueError("Os campos de recompensa da tag não podem ser adicionados ou removidos.")
        for field, old in fields.items():
            new=edited[field]
            if type(old) not in (int, float) or type(new) not in (int, float) or not math.isfinite(new) or new < 0:
                raise ValueError("Parâmetros de tags precisam ser números finitos não negativos.")
    for tag, fields in original["shop_rewards"].items():
        edited=value["shop_rewards"].get(tag)
        if not isinstance(edited, dict) or set(edited) != set(fields):
            raise ValueError("Os campos de recompensa de loja não podem ser adicionados ou removidos.")
        for field, old in fields.items():
            new=edited[field]
            if field == "edition":
                if new not in ("foil", "holo", "polychrome", "negative"):
                    raise ValueError("Edição de coringa inválida.")
            elif field == "all_free":
                if type(new) is not bool:
                    raise ValueError("all_free precisa ser verdadeiro ou falso.")
            elif type(old) in (int, float):
                if type(new) not in (int, float) or not math.isfinite(new):
                    raise ValueError("Valor numérico de recompensa inválido.")
            elif type(new) is not type(old):
                raise ValueError("Tipo de recompensa inválido.")
    return value


def compile_graph():
    steps = [
        [sys.executable, "-m", "Buyer.build_graph"],
        ["make", "-s", ".build/libbuyergraph.so"],
    ]
    output = []
    for command in steps:
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=120)
        output.append((result.stdout + result.stderr).strip())
        if result.returncode:
            raise RuntimeError(output[-1] or "Falha ao compilar o grafo.")
    return "\n".join(part for part in output if part)


@lru_cache(maxsize=128)
def native_references(names, money, ante, hands):
    """Fresh-counter, standard-deck references using existing C responses."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0,str(ROOT))
    import derrisor as d
    from Buyer.model import joker, normalize, RULES, Unsupported
    from Buyer.response import ResponseEvaluator
    graph=read_json(READABLE['graph.json'])
    try:
        selected=[{'id':n,'name':n,'sell_value':max(1,int(graph['items'][n]['cost'])//2)} for n in names if graph['items'][n]['kind']=='Joker']
        if any(graph['items'][n].get('native_unsupported') for n in names):
            return {},'Referências do cenário: build contém efeito sem modelo C completo.'
        deck=[d.Card(str(rank)+'-'+str(suit),rank,11 if rank==14 else min(rank,10),suit)
              for suit in range(4) for rank in range(2,15)]
        engines=[dict(row,engine=asdict(joker(row,deck,{'tarot_usage':0},fresh=True))) for row in selected]
        table=RULES['base_blinds']['1']
        config=normalize({'full_deck':deck,'jokers':engines,'money':money,'ante':ante,
            'hand_limit':min(16,max(1,8+sum(RULES['hand_size'].get(r['name'],0) for r in selected))),
            'hands_left':hands,'discards_left':3,'target_score':table[min(ante,len(table))-1],
            'joker_limit':max(5,len(selected)),
            'buyer':{'max_rounds':1,'response_samples':4,'exact_limit':0}})
        evaluator=ResponseEvaluator();evaluator.budget=[0,200000]
        rows,_=evaluator._responses(config)
        references={key:sum(stats[key]*weight for stats,_,weight in rows) for key in ('chips','mult')}
        return references,'Referências C: 4 mãos do baralho padrão, níveis 1 e contadores iniciais; não é a partida aberta.'
    except (Unsupported,d.Error,OSError,ValueError,TypeError,KeyError) as error:
        return {},'Referências do cenário; consulta C indisponível: '+str(error)


def build_preview(body):
    """Standard-deck graph scenario; no game API, hidden RNG or game actions."""
    if not isinstance(body, dict):
        raise ValueError('Contexto da build inválido.')
    graph = read_json(READABLE['graph.json'])
    names = body.get('selected', [])
    if not isinstance(names, list) or len(names) > 32 or any(not isinstance(n, str) or n not in graph['items'] for n in names) or len(set(names)) != len(names):
        raise ValueError('Selecione até 32 itens diferentes do grafo.')
    values = {}
    for key, low, high, default in (('ante', 1, 24, 1), ('money', 0, 1000000, 20), ('final_ante', 1, 24, 8), ('hands', 1, 16, 4)):
        value = body.get(key, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError('Valor inválido de ' + key)
        values[key] = value
    if values['final_ante'] < values['ante']:
        raise ValueError('Ante final deve ser pelo menos a Ante atual.')
    sys.path.insert(0, str(ROOT)) if str(ROOT) not in sys.path else None
    from Buyer.context_graph import build_report, standard_patterns
    import derrisor as d
    rows = [dict(v, name=k, id=k) for k, v in graph['items'].items()]
    by_name = {r['name']: r for r in rows}
    config = {'ante': values['ante'], 'money': values['money'], 'cash_floor': 0,
              'options': {'final_ante': values['final_ante']}, 'next_kind': 'Small',
              'hands': values['hands'], 'hand_size': 8,
              'deck': [d.Card(str(rank) + '-' + str(suit), rank, 11 if rank == 14 else min(rank, 10), suit)
                       for suit in range(4) for rank in range(2, 15)],
              'jokers': [by_name[n] for n in names if by_name[n]['kind']=='Joker'],
              'selected_items': [by_name[n] for n in names], 'raw': {}, 'analysis': {}}
    from Buyer.model import RULES
    config['cash_floor']=sum(RULES['joker_profiles'].get(row['name'],{}).get('bankruptcy_floor',0) for row in config['jokers'])
    config['hand_size']=min(16,max(1,8+sum(RULES['hand_size'].get(r['name'],0) for r in config['jokers'])))
    from Buyer.policies import load, valuation_weight
    config['_runtime']=load(body.get('policies'))
    config['options']['growth_rounds']=config['_runtime']['data']['growth']['horizon_blinds']
    config.update(levels={},discards=3,joker_limit=max(5,len(config['jokers'])),target=RULES['base_blinds']['1'][min(values['ante'],len(RULES['base_blinds']['1']))-1])
    config['graph_hand_probabilities']=standard_patterns(config['hand_size'])
    references,reference_source=native_references(tuple(names),values['money'],values['ante'],values['hands'])
    config['graph_component_references']=references
    edits=validate_edits(body.get('graph_edits',read_json(READABLE['graph_edits.json'])),graph)
    config['_graph_edits']=edits
    report = build_report(config, rows)
    report['context']['reference_source']=reference_source
    by_pair = {tuple(sorted((e['source'], e['target']))): e for e in edits['edges']}
    synergy_weight=valuation_weight(config,'synergy_weight')
    for row in report['ranking']:
        row['native_unsupported'] = by_name[row['name']].get('native_unsupported')
        row['kind'] = by_name[row['name']]['kind']
        for name in names:
            edit = by_pair.get(tuple(sorted((row['name'], name))))
            if edit:
                f = edit['formula']
                strength = max(0, min(5, abs(f['base']) + f['per_ante'] * (values['ante'] - 1) + f['per_100_money'] * values['money'] / 100))
                from Buyer.policies import match,facts
                source=by_name[edit['source']]
                if not match(edit.get('conditions',[]),facts({**source,'cost':source.get('cost') or 0},config)):strength=0
                if edit['polarity'] == 'repel':
                    strength = -strength
                strength *= synergy_weight
                row['edges'] = [e for e in row['edges'] if e['with'] != name]
                row['edges'].append({'with': name, 'strength': strength, 'manual': True,
                                     'terms': [{'channel': edit.get('reason') or 'Edição manual', 'strength': strength}]})
        from Buyer.policies import item_rule
        decision=item_rule({**by_name[row['name']],'name':row['name'],'cost':row['intrinsic']['cost'] or 0},config,
            dict(graph_strength=row['strength'],growth_strength=row['intrinsic']['strength']))
        row['policy_priority']=config['_runtime']['data']['item_priorities'].get(row['name'],0)
        row['policy_value']=(decision or {}).get('strategic_value',0)
        if decision:row['policy_rule']=decision;row['policy_priority']=max(row['policy_priority'],decision['priority'])
        row['intrinsic']['strength']=row['intrinsic']['base_value']['value']+row['intrinsic']['growth_strength']*config['_runtime']['data']['growth']['weight']
        row['attraction_strength']=sum(e['strength'] for e in row['edges'])
        row['strength'] = row['intrinsic']['strength'] + row['attraction_strength']
    report['ranking'].sort(key=lambda r: (r['intrinsic']['affordable'],r['policy_priority'],r['policy_value'],r['strength'],r['strength'],r['name']), reverse=True)
    report['selected'] = names
    report['deck_source'] = 'Cenário de baralho padrão de 52 cartas; não representa o baralho da partida aberta.'
    return report


class Handler(BaseHTTPRequestHandler):
    server_version = "BuyerGraphEditor/1"

    def log_message(self, _format, *_args):
        pass

    def send_bytes(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, value):
        self.send_bytes(status, "application/json; charset=utf-8", json_bytes(value))

    def bridge_request(self, route, payload=None):
        headers = {"Content-Type": "application/json"}
        if key := self.headers.get("Idempotency-Key"):
            headers["Idempotency-Key"] = key
        request = Request(BRIDGE_URL + route, data=payload, headers=headers, method=self.command)
        with urlopen(request, timeout=8) as response:
            return response.status, json.load(response)

    def learning(self):
        try:
            if self.command != "GET":
                origin = self.headers.get("Origin")
                if origin and origin != f"http://{HOST}:{self.server.server_port}":
                    self.send_json(403, {"error": "Origem não autorizada."})
                    return
            payload = None
            if self.command in ("POST", "PUT"):
                length = int(self.headers.get("Content-Length", "-1"))
                if not 0 < length <= 16384:
                    raise ValueError("Tamanho da solicitação inválido.")
                payload = self.rfile.read(length)
            self.send_json(*self.bridge_request(self.path, payload))
        except HTTPError as error:
            with error:
                self.send_json(error.code, json.load(error))
        except (OSError, URLError, ValueError) as error:
            self.send_json(503, {"error": f"Bridge indisponível. {error}"})

    def do_PUT(self):
        self.learning() if self.path.startswith("/learning/v1/") else self.send_json(404, {"error": "Rota desconhecida."})

    def do_DELETE(self):
        self.do_PUT()

    def do_GET(self):
        route = unquote(urlsplit(self.path).path)
        if route.startswith("/learning/v1/"):
            self.learning()
            return
        if route == "/api/data":
            try:
                from Buyer.policies import OPTION_LIMITS, RISK_PROFILES
                payload = {key.removesuffix(".json"): read_json(path) for key, path in READABLE.items()}
                payload['risk_profiles'] = RISK_PROFILES
                payload['option_limits'] = OPTION_LIMITS
                payload['profile_store'] = profile_store()
                active = payload['profile_store']['profiles'][payload['profile_store']['active_profile']]
                payload.update({key: active[key] for key in profiles.SECTIONS})
                self.send_json(200, payload)
            except (OSError, ValueError, json.JSONDecodeError) as error:
                self.send_json(500, {"error": str(error)})
            return
        local = {"": DATA / "graph_editor.html",
                 "/": DATA / "graph_editor.html",
                 "/graph_editor.js": DATA / "graph_editor.js",
                 "/learning_editor.js": DATA / "learning_editor.js",
                 "/graph_editor.css": DATA / "graph_editor.css"}.get(route)
        if local is None and route.startswith("/human_data/"):
            local = ROOT / route.lstrip("/")
            try:
                local.resolve().relative_to(ROOT.resolve())
            except ValueError:
                local = None
        if local is None or not local.is_file():
            self.send_bytes(404, "text/plain; charset=utf-8", b"Not found")
            return
        suffix = local.suffix.lower()
        content_type = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                        ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
                        ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}.get(suffix, "application/octet-stream")
        contents=local.read_bytes()
        if contents.startswith((b'GIF87a',b'GIF89a')):
            content_type='image/gif'
        self.send_bytes(200, content_type, contents)

    def do_POST(self):
        route = urlsplit(self.path).path
        if route.startswith("/learning/v1/"):
            self.learning()
            return
        try:
            origin = self.headers.get("Origin")
            if origin and origin != f"http://{HOST}:{self.server.server_port}":
                self.send_json(403, {"error": "Origem não autorizada."})
                return
            size = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= size <= MAX_BODY:
                raise ValueError("Arquivo excede o limite local de 1 MB.")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("Envie um objeto JSON.")
            if route == "/api/build":
                self.send_json(200, build_preview(body))
                return
            if route == "/api/restore":
                revision = body.get("restore")
                if type(revision) is not int:
                    raise ValueError("Selecione uma revisão.")
                self.send_json(200, profiles.publish(body["name"], body["expected_revision"],
                                                          restore=revision, data=DATA))
                return
            if route == "/api/preview":
                from bridge.learning import recommendations
                observed = body.get("snapshot")
                if observed is None:
                    with urlopen(BRIDGE_URL + "/state", timeout=4) as response:
                        observed = json.load(response)
                current = profiles.snapshot(data=DATA)
                draft = dict(current)
                draft.update(self.validated_sections(body, current))
                from hashlib import sha256
                draft["hash"] = sha256(profiles.canonical({key: draft[key] for key in profiles.SECTIONS}).encode()).hexdigest()
                self.send_json(200, {"phase": observed["state"]["phase"],
                                     "active": recommendations(observed, current),
                                     "draft": recommendations(observed, draft)})
                return
            if route != "/api/save":
                self.send_json(404, {"error": "Rota desconhecida."})
                return
            if not {'graph_edits','skips'} <= set(body) <= {'graph_edits','skips','policies','profile'}:
                raise ValueError("Payload de gravação inválido.")
            current = profiles.snapshot(data=DATA)
            sections = self.validated_sections(body, current)
            metadata = body.get("profile", {"name": current["name"], "expected_revision": current["revision"]})
            graph = read_json(READABLE["graph.json"])
            result = profiles.publish(metadata["name"], metadata["expected_revision"], sections, data=DATA)
            self.send_json(200, {"saved": True, "graph_id": graph["graph_id"],
                                 "items": len(graph["items"]), **result})
        except profiles.RevisionConflict as error:
            self.send_json(409, {"error": str(error)})
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
            self.send_json(400, {"error": str(error)})

    def validated_sections(self, body, current):
        from Buyer.policies import validate
        return {
            "policies": validate(body.get("policies", current["policies"])),
            "graph_edits": validate_edits(body.get("graph_edits", current["graph_edits"]), read_json(READABLE["graph.json"])),
            "skips": validate_skips(body.get("skips", current["skips"]), read_json(READABLE["skips.json"])),
        }


if __name__ == "__main__":
    print(f"Editor local do Buyer: http://{HOST}:{PORT}/")
    print("As revisões ficam em human_data/buyer/profiles.json.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
