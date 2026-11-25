"""Auditable execution and replay corpus. A click is not a confirmed game outcome."""
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import re
from pathlib import Path
import time
import cv2
import numpy as np
from PIL import Image
from .vision import normalized, phase, text, plain, label
from .observer import Unreadable


def _card_label(observed):
    """Terminal labels describe the confirmed facts, including rankless Stone."""
    facts = observed.get('facts')
    if not facts:
        return (observed.get('rank') or '?')+(observed.get('suit') or '?')
    stone = facts.get('enchant') == 'ENCHANT_STONE'
    rank = facts['level']
    suit = facts['nipe']
    name = 'Stone' if stone else ({14:'A', 13:'K', 12:'Q', 11:'J'}.get(rank, str(rank))+
                                  ('HCDS'[suit] if 0 <= suit < 4 else '?'))
    modifiers = []
    for field, prefix in (('enchant', 'ENCHANT_'), ('edit', 'EDIT_'), ('seal', 'SEAL_')):
        value = facts.get(field, prefix+'NONE').removeprefix(prefix)
        if value != 'NONE' and not (field == 'enchant' and stone):
            modifiers.append(value.title()+(' Seal' if field == 'seal' else ''))
    if facts.get('debuffed'):
        modifiers.append('Debuffed')
    return name+(' ('+', '.join(modifiers)+')' if modifiers else '')


class Recorder:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        if (self.directory/'events.jsonl').exists():
            raise ValueError('Recording directory already used; choose a new --record directory')
        self.frame = 0
        self.step = 0
        self.log = (self.directory/'events.jsonl').open('a', buffering=1)
        root = Path(__file__).resolve().parents[1]
        sources = [*root.glob('*.c'), *root.glob('*.h'), *root.glob('*.py'),
                   *root.glob('pairplay/*.py'), *root.glob('view/*.py'),
                   *root.glob('view/*.json'), root/'human_data/consumables/consumables.json',
                   root/'human_data/jokers/jokers.json', root/'human_data/cards/enhancements.json',
                   root/'.build/libderrisor.so']
        manifest = {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in sources if path.is_file()}
        (self.directory/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
        import platform
        from PIL import __version__ as pillow_version
        self.event('session', protocol_version=1, source='visible_game',
                   runtime={'python':platform.python_version(),'opencv':cv2.__version__,
                            'numpy':np.__version__,'pillow':pillow_version},
                   note='Decisions are predictions; outcomes below are separately observed.')

    def event(self, kind, **data):
        row = dict(time=datetime.now(timezone.utc).isoformat(), kind=kind, step=self.step, **data)
        self.log.write(json.dumps(row, ensure_ascii=False, allow_nan=False)+'\n')
        if kind not in ('frame', 'tooltip'):
            shown = row
            if kind == 'outcome':
                after = data['after']
                shown = dict(row, after={'phase':after['phase'], 'counters':after.get('counters')})
            print(json.dumps(shown, ensure_ascii=False), flush=True)
        return row

    def image(self, label, image):
        self.frame += 1
        name = f'{self.frame:05d}-{label}.png'
        Image.fromarray(image).save(self.directory/name)
        digest = hashlib.sha256((self.directory/name).read_bytes()).hexdigest()
        self.event('frame', path=name, sha256=digest)
        return name

    def decision(self, observation, state, decision, config):
        self.step += 1
        row = dict(schema_version=1, source='visible_game', observation=observation,
                   state=asdict(state), decision=decision, config=config)
        (self.directory/f'case-{self.step:04d}.json').write_text(json.dumps(row, ensure_ascii=False, indent=2)+'\n')
        labels = [_card_label(observation['cards'][target['slot']])
                  for target in decision['action'].get('targets', [])]
        self.event('decision', action=decision['action'], selected_cards=labels,
                   required_play_count=state.required_play_count, evaluation=decision['evaluation'],
                   evaluation_scope=decision['evaluation_scope'],
                   rank_completion_probability=decision['discard_rank_completion_probability'])

    def outcome(self, result):
        path = self.directory/f'case-{self.step:04d}.json'
        row = json.loads(path.read_text()); row['observed_outcome'] = result
        path.write_text(json.dumps(row, ensure_ascii=False, indent=2)+'\n')
        self.event('outcome', **result)

    def close(self):
        self.log.close()


def _raised_slots(observation, baseline, candidate, size):
    """Find cards whose rank strip is raised in a full-screen capture."""
    base, current = normalized(baseline), normalized(candidate)
    positions = [round(card['box'][0]*1366/size[0]) for card in observation['cards']]
    step = min(np.diff(positions)) if len(positions)>1 else 114
    raised = []
    for index, x in enumerate(positions):
        # The previous raised card overlaps this slot; inspect only the strip
        # that belongs to this card and ends before the next one begins.
        left = int(max(35, 114-step+8))
        width = int(min(24, step-left-4))
        if width < 8:
            raise Unreadable('Hand too dense for reliable selection confirmation')
        x += left
        x2 = min(x+width, 1125)
        before = (base[410:448, x:x2].min(2)>165).sum()
        after = (current[410:448, x:x2].min(2)>165).sum()
        if after-before > width*5:
            raised.append(index)
    return raised


class Executor:
    def __init__(self, window, observer, recorder):
        self.window, self.observer, self.record = window, observer, recorder

    def assert_current(self, observation):
        self.window.neutral()
        image, current = self.observer.hud()
        if current['phase'] != 'play' or not current.get('play_layout_confirmed'):
            raise Unreadable('Screen changed before execution; action cancelled')
        for field in ['target_chips', 'round_score', 'hands_left', 'discards_left', 'money',
                      'hand_count', 'joker_count', 'consumable_count', 'deck_count', 'round']:
            if current['counters'][field] != observation['counters'][field]:
                self.record.event('state_change_before_action', field=field,
                                  expected=observation['counters'][field],
                                  observed=current['counters'][field],
                                  ocr_reading=current.get('readings', {}).get(field))
                raise Unreadable('Counter changed before execution: '+field)
        before = [(c['rank'], c['suit'], c['visibility']) for c in observation['cards']]
        now = [(c['rank'], c['suit'], c['visibility']) for c in current['cards']]
        if before != now:
            if len(before) != len(now):
                raise Unreadable('Hand changed before execution; action cancelled')
            for slot, (earlier, latest) in enumerate(zip(before, now)):
                if earlier == latest:
                    continue
                expected = observation['cards'][slot].get('facts')
                if not expected:
                    raise Unreadable('Unresolved hand changed before execution; action cancelled')
                raw = self.observer.hover(current['cards'][slot]['box'],
                                          f'pre-action-card-{slot+1}', hand=True)
                try:
                    _, facts = self.observer.card_facts(raw, current['cards'][slot], slot)
                except ValueError as error:
                    raise Unreadable('Hand could not be reverified before execution: '+str(error)) from error
                fields = ('level', 'nipe', 'enchant', 'edit', 'seal')
                matches = all(facts.get(field) == expected.get(field) for field in fields)
                self.record.event('pre_action_card_reverified', slot=slot,
                                  earlier_raster=earlier, current_raster=latest,
                                  expected={field:expected.get(field) for field in fields},
                                  observed={field:facts.get(field) for field in fields}, matches=matches)
                if not matches:
                    raise Unreadable(f'Card {slot+1} facts changed before execution; action cancelled')
            self.window.neutral()
        return image

    def select(self, observation, slots, baseline):
        if len(slots) != len(set(slots)) or not 0 <= len(slots) <= 5:
            raise ValueError('Invalid selection')
        self.window.click(*self.window.point(1100, 380), button=3, settle=.2)
        for slot in slots:
            if not 0 <= slot < len(observation['cards']):
                raise ValueError('Card slot outside observed hand')
            x, y, x2, y2 = observation['cards'][slot]['box']
            self.window.click(x+min(34*self.window.size[0]/1366, (x2-x)/2), (y+y2)/2, settle=.15)
        self.window.neutral()
        selected_image = self.observer.shot('selected')
        # Selected cards rise roughly 30px. Verify each exposed rank strip against
        # its own baseline before pressing Play/Discard/Use.
        raised = _raised_slots(observation, baseline, selected_image, self.window.size)
        if sorted(raised) != sorted(slots):
            self.window.click(*self.window.point(1100,380), button=3)
            raise Unreadable(f'Card selection not confirmed: wanted {slots}, saw raised {raised}')
        return selected_image

    def execute(self, observation, state, decision):
        action = decision['action']; kind = action['type']
        if kind not in ('PLAY_CARDS', 'DISCARD_CARDS', 'USE_CONSUMABLE', 'USE_PLANET'):
            raise ValueError('Paired play never buys, sells, skips or reorders: '+kind)
        slots = [entry['slot'] for entry in action['targets']]
        required = observation.get('required_play_count', 0) or state.required_play_count
        if kind == 'PLAY_CARDS' and required and len(slots) != required:
            raise ValueError(f'Blind requires exactly {required} played cards; got {len(slots)}')
        baseline = self.assert_current(observation)
        for entry in action['targets']:
            if state.cards_in_hand[entry['slot']].id != entry['id']:
                raise ValueError('Action references a stale card id')
        selected_image = self.select(observation, slots, baseline)
        action_point = None
        if kind in ('PLAY_CARDS', 'DISCARD_CARDS'):
            if kind == 'DISCARD_CARDS' and state.discard <= 0:
                raise ValueError('No discards left')
            box = observation['regions']['play_button' if kind == 'PLAY_CARDS' else 'discard_button']
            x, y, x2, y2 = box
            action_point = ((x+x2)/2, (y+y2)/2)
            self.window.click(*action_point, settle=.8)
        else:
            native_slot = action['slot']
            if state.items[native_slot].id != action['id']:
                raise ValueError('Action references a stale consumable id')
            visible_slot = observation['item_slots'][native_slot]
            box = observation['consumables'][visible_slot]['box']
            x, y, x2, y2 = box
            region = (x2-12, y+12, x2+110, y2+30)
            image = self.observer.shot('consumable-ready')
            point = find_button(image, ('use', 'usar'), region=region)
            if point is None:
                self.window.click((x+x2)/2, (y+y2)/2, settle=.5)
                image = self.observer.shot('consumable-selected')
                point = find_button(image, ('use', 'usar'), region=region)
            # Locate the literal Use button, never the neighbouring Sell button.
            if point is None:
                self.window.click(*self.window.point(1100,380), button=3, settle=.2)
                self.window.neutral()
                self.record.event('selection_cleared', reason='Use button unreadable; no consumable use sent')
                raise Unreadable('Use button not positively identified; consumable not used')
            self.window.click(*point, settle=1)
            self.observer.levels = None
        self.window.neutral()
        # A mutating action is observed before any retry is considered.
        before = observation['counters']
        verified = False
        retried = False
        while True:
            time.sleep(1.5)
            deadline = time.monotonic()+15
            after_image = None
            for attempt in range(8):
                after_image, after = self.observer.hud()
                if after['phase'] == 'play':
                    counters = after['counters']
                    key = 'hands_left' if kind == 'PLAY_CARDS' else 'discards_left' if kind == 'DISCARD_CARDS' else 'consumable_count'
                    if kind in ('USE_CONSUMABLE', 'USE_PLANET'):
                        verified = counters[key] is not None and counters[key]['current'] < before[key]['current']
                    else:
                        verified = counters[key] is not None and counters[key] == before[key]-1
                else:
                    verified = kind == 'PLAY_CARDS' and after['phase'] in ('round_end', 'shop', 'game_over')
                if verified or time.monotonic() >= deadline or attempt == 7:
                    break
                # Scoring animations temporarily remove buttons/hand layout.
                self.record.event('awaiting_outcome', attempt=attempt+1, phase=after['phase'])
                time.sleep(.75)
            if verified:
                break
            # A missed Play/Discard click can leave the exact same cards raised.
            # Retry the button once only when every state counter is unchanged
            # and the original selection is still visibly present. A changed or
            # uncertain screen retains the fail-closed pause below.
            unchanged_fields = ('target_chips', 'round_score', 'hands_left', 'discards_left',
                                'money', 'hand_count', 'joker_count', 'consumable_count',
                                'deck_count', 'round')
            unchanged = (not retried and action_point is not None and after['phase'] == 'play' and
                         all(after['counters'].get(field) == before.get(field)
                             for field in unchanged_fields))
            still_selected = (unchanged and
                              _raised_slots(observation, baseline, after_image, self.window.size) == sorted(slots))
            if not still_selected:
                break
            self.record.event('action_retry_no_state_change', action=kind,
                              selected_slots=slots, reason='Counters unchanged and the same cards remain selected')
            self.window.click(*action_point, settle=.8)
            self.window.neutral()
            retried = True
        result = dict(verified=verified, action=kind, after=after)
        if kind == 'PLAY_CARDS' and observation.get('forced_discard_count'):
            after_discards = (after.get('counters') or {}).get('discards_left')
            before_discards = before.get('discards_left')
            result['forced_discard_rule'] = dict(
                expected_cards=min(observation['forced_discard_count'],len(state.cards_in_hand)-len(slots)),
                uses_discard_charge=False, timing=observation['forced_discard_timing'],
                observed_discard_charge_delta=(after_discards-before_discards
                    if isinstance(after_discards,int) and isinstance(before_discards,int) else None))
        self.record.outcome(result)
        if not verified:
            raise Unreadable('Action sent, but outcome not confirmed. Inspect the saved frame; no automatic retry.')
        return after


def find_button(image, labels, *, region=None):
    """Use OCR word boxes to locate a visible button in a current screenshot."""
    import subprocess
    import csv
    import io
    left, top = 0, 0
    if region is not None:
        left, top, right, bottom = map(round, region)
        left, top = max(0,left), max(0,top)
        image = image[top:min(image.shape[0],bottom), left:min(image.shape[1],right)]
    if not image.size:
        return None
    _, encoded = cv2.imencode('.png', cv2.cvtColor(image, cv2.COLOR_RGB2BGR))
    result = subprocess.run(['tesseract', 'stdin', 'stdout', '-l', 'eng+por', '--psm', '11', 'tsv'],
                            input=encoded.tobytes(), capture_output=True, timeout=10, check=True)
    matches = []
    for row in csv.DictReader(io.StringIO(result.stdout.decode()), delimiter='\t'):
        if plain(row['text']).strip() in labels and float(row['conf']) >= 45:
            x, y, w, h = (int(row[k]) for k in ('left','top','width','height'))
            matches.append((x+w/2, y+h/2))
    if len(matches) == 1:
        x, y = matches[0]
        return left+x, top+y
    if not set(labels) & {'use', 'usar'}:
        return None
    # The enabled Use button is red; Sell is green. Isolate its complete label
    # rather than relying on whole-screen OCR beside overlapping card artwork.
    rgb = image.astype(np.int16)
    red = ((rgb[:,:,0] > 180) & (rgb[:,:,1] > 35) & (rgb[:,:,1] < 160) &
           (rgb[:,:,2] > 35) & (rgb[:,:,2] < 150) &
           (rgb[:,:,0]-rgb[:,:,1] > 60)).astype(np.uint8)*255
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((3,3),np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(red)
    buttons = []
    for x, y, w, h, area in stats[1:]:
        if w < 25 or h < 16 or area < 300 or area < w*h*.45:
            continue
        inset_x, inset_y = max(2,round(w*.08)), max(2,round(h*.07))
        raw = label(image[y+inset_y:y+h-inset_y, x+inset_x:x+w-inset_x])
        words = {re.sub(r'[^a-z]', '', plain(line)) for line in raw.splitlines()}
        if words & set(labels):
            buttons.append((left+x+w/2, top+y+h/2))
    return buttons[0] if len(buttons) == 1 else None
