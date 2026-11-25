"""Offline Balatro play-screen reader. Run: python -m view.reader image.png."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import shutil
import subprocess

import cv2
import numpy as np
from PIL import Image, ImageDraw
from .matching import CardMatcher, JokerMatcher, ConsumableMatcher
from .digits import glyph_text

ROOT = Path(__file__).resolve().parents[1]
RATIOS = {'hand_count': 24, 'joker_count': 30, 'consumable_count': 30, 'deck_count': 999}
FIELDS = ['target_chips', 'round_score', 'hands_left', 'discards_left', 'money',
          'ante', 'round', 'hand_chips', 'hand_multiplier', *RATIOS]


def target_line(image):
    """Isolate the tallest red text line: reward text moves with blind layout."""
    rgb = image.astype(np.float32)
    mask = ((rgb[:, :, 0]-rgb[:, :, 1] > 60) &
            (rgb[:, :, 0]-rgb[:, :, 2] > 60) & (rgb[:, :, 1] < 160))
    bands, start = [], None
    for y, occupied in enumerate([*mask.any(1), False]):
        if occupied and start is None:
            start = y
        if not occupied and start is not None:
            bands.append((start, y)); start = None
    if not bands:
        return np.zeros_like(image)
    top, bottom = max(bands, key=lambda band: band[1]-band[0])
    mask = mask[top:bottom].copy()
    # Thousands separators are shorter than every digit. Remove their entire
    # column group so a comma cannot be stretched into a full-height digit.
    start = None
    for x, occupied in enumerate([*mask.any(0), False]):
        if occupied and start is None:
            start = x
        if not occupied and start is not None:
            ys = np.flatnonzero(mask[:, start:x].any(1))
            if ys[-1]-ys[0]+1 < (bottom-top)*.5:
                mask[:, start:x] = False
            start = None
    result = image[top:bottom].copy()
    result[~mask] = 0
    return result


def score_digits(image):
    """Keep full-height score glyphs; the chip icon and commas are shorter."""
    mask = image.min(2) > 130
    edges = np.flatnonzero(np.diff(np.r_[False, mask.any(0), False]))
    groups = []
    for left, right in edges.reshape(-1, 2):
        rows = np.flatnonzero(mask[:, left:right].any(1))
        groups.append((left, right, rows[-1]-rows[0]+1))
    result = np.zeros_like(image)
    if groups:
        tallest = max(height for _, _, height in groups)
        for left, right, height in groups:
            if height >= tallest*.85:
                result[:, left:right] = image[:, left:right]
    return result


class NumericOCR:
    def __init__(self, enabled=True):
        self.executable = shutil.which('tesseract') if enabled else None

    def read(self, image, field):
        if self.executable is None:
            return {'value': None, 'status': 'unavailable', 'candidates': []}
        if field == 'joker_count':
            # The top two rows can contain the animated lower edge of a joker.
            image = image[2:]
        if field == 'target_chips':
            image = target_line(image)
        if field == 'round_score':
            image = score_digits(image)
        # Color isolation excludes chip icons and neighboring labels.
        mode = {'hands_left':'blue', 'discards_left':'red', 'target_chips':'red',
                'money':'gold', 'ante':'gold', 'round':'gold'}.get(field,'white')
        if field in RATIOS or field in ('hands_left','discards_left','target_chips','money','ante','round','round_score'):
            glyph = glyph_text(image, mode,
                               '0123456789/$' if field in RATIOS or field == 'money' else '0123456789')
            if glyph:
                value = glyph['text']
                parsed = None
                if field in RATIOS:
                    match = re.fullmatch(r'(\d+)/(\d+)',value)
                    if match:
                        current, capacity = map(int,match.groups())
                        if 0 < capacity <= RATIOS[field] and 0 <= current <= capacity:
                            parsed = {'current':current,'capacity':capacity}
                elif re.fullmatch(r'\$?\d+',value) and (field != 'money' or value.startswith('$')):
                    parsed = int(value.lstrip('$'))
                if parsed is not None:
                    return {'value':parsed,'status':'read','method':'font_shapes',**glyph}
        masks = []
        if field == 'target_chips':
            digits = image
            for threshold in (120, 160, 190):
                mask = ((digits[:, :, 0] > threshold) &
                        (digits[:, :, 0].astype(float)-digits[:, :, 1] > 60) &
                        (digits[:, :, 1] < 160)).astype(np.uint8)*255
                coords = cv2.findNonZero(mask)
                if coords is not None:
                    x, y, w, h = cv2.boundingRect(coords)
                    masks.append((255-cv2.resize(mask[y:y+h, x:x+w], None, fx=5, fy=5,
                                                 interpolation=cv2.INTER_CUBIC), 7))
        if field in RATIOS:
            # Thin pixel-font strokes are otherwise broken by the CRT shader.
            for threshold in (90, 110, 130, 150):
                mask = (image.min(2) > threshold).astype(np.uint8)*255
                coords = cv2.findNonZero(mask)
                if coords is not None:
                    x, y, w, h = cv2.boundingRect(coords)
                    masks.append((255-cv2.resize(mask[y:y+h, x:x+w], None, fx=5, fy=5,
                                                 interpolation=cv2.INTER_CUBIC), 7))
        channels = [cv2.cvtColor(image, cv2.COLOR_RGB2GRAY), image.max(2), image[:, :, 0], image[:, :, 2]]
        if field in ['hands_left', 'discards_left']:
            channel = image[:, :, 2 if field == 'hands_left' else 0].astype(float)-image[:, :, 1]
            coloured = channel > 35
            if field == 'discards_left':
                coloured &= image[:,:,1].astype(float) <= 1.5*image[:,:,2]
            mask = coloured.astype(np.uint8)*255
            coords = cv2.findNonZero(mask)
            if coords is not None:
                x, y, w, h = cv2.boundingRect(coords)
                masks.append((255-cv2.resize(mask[y:y+h, x:x+w], None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC), 8))
        if field in ['ante', 'hand_chips', 'hand_multiplier']:
            colored = ((image[:, :, 0].astype(float)-image[:, :, 2] > 60) & (image[:, :, 0] > 160)) if field == 'ante' else image.min(2) > 190
            mask = colored.astype(np.uint8)*255
            coords = cv2.findNonZero(mask)
            if coords is not None:
                x, y, w, h = cv2.boundingRect(coords)
                digit = 255-cv2.resize(mask[y:y+h, x:x+w], None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
                masks.extend([(digit, 7), (digit, 8)])
            channels = []
        for channel in channels:
            up = cv2.resize(channel, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
            _, mask = cv2.threshold(up, 0, 255, cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)
            masks.append((mask, 7))
        candidates, values = [], []
        for mask, psm in masks:
            padded = cv2.copyMakeBorder(mask, 25, 25, 25, 25, cv2.BORDER_CONSTANT, value=255)
            ok, encoded = cv2.imencode('.png', padded)
            if not ok:
                continue
            try:
                process = subprocess.run([self.executable, 'stdin', 'stdout', '-l', 'eng', '--psm', str(psm),
                                          '-c', 'tessedit_char_whitelist=0123456789,/$'],
                                         input=encoded.tobytes(), capture_output=True, timeout=5, check=True)
            except (subprocess.SubprocessError, OSError) as error:
                return {'value': None, 'status': 'error', 'error': str(error), 'candidates': candidates}
            text = process.stdout.decode('utf-8').strip()
            candidates.append(text)
            if field in RATIOS:
                match = re.fullmatch(r'(\d+)/(\d+)', text)
                if match:
                    current, capacity = map(int, match.groups())
                    if 0 < capacity <= RATIOS[field] and 0 <= current <= capacity:
                        values.append((current, capacity))
            elif re.fullmatch(r'\$?\d[\d,]*', text):
                if field == 'money' and not text.startswith('$'):
                    continue  # Currency symbol misread as a digit must not inflate money.
                value = int(text.replace('$', '').replace(',', ''))
                if field in ['hands_left', 'discards_left'] and value > 99:
                    continue
                values.append(value)
        if not values:
            return {'value': None, 'status': 'unreadable', 'candidates': candidates}
        votes = Counter(values).most_common()
        # Do not resolve equal conflicting readings arbitrarily.
        if len(votes) > 1 and votes[0][1] == votes[1][1]:
            return {'value': None, 'status': 'ambiguous', 'candidates': candidates}
        value, count = votes[0]
        if count < 2 and field not in ('hand_chips', 'hand_multiplier'):
            return {'value': None, 'status': 'single_reading',
                    'votes': count, 'candidates': candidates}
        if field in RATIOS:
            value = {'current': value[0], 'capacity': value[1]}
        return {'value': value, 'status': 'read' if count >= 2 else 'single_reading',
                'votes': count, 'candidates': candidates}


class ScreenReader:
    def __init__(self, joker_directory=None, atlas_directory=None, layout=None, ocr=True):
        self.layout = json.loads(Path(layout or Path(__file__).with_name('layout.json')).read_text())
        if self.layout['reference_size'] != [1366, 768]:
            raise ValueError('This card geometry profile requires reference_size [1366, 768]')
        self.jokers = JokerMatcher(joker_directory or ROOT/'human_data/jokers/img')
        self.cards = CardMatcher(atlas_directory or ROOT/'human_data/balatro_assets/raw/resources/textures/1x')
        self.ocr = NumericOCR(ocr)
        self.consumables = None  # Lazy: most early-run frames have no consumables.

    def read(self, source, viewport=None):
        """Read a path or RGB uint8 ndarray. viewport is (x, y, width, height)."""
        if isinstance(source, (str, Path)):
            with Image.open(source) as image:
                original = np.asarray(image.convert('RGB'))
        else:
            original = np.asarray(source)
        if original.ndim != 3 or original.shape[2] != 3 or original.dtype != np.uint8:
            raise ValueError('Expected an RGB uint8 image')
        height, width = original.shape[:2]
        vx, vy, vw, vh = viewport if viewport is not None else (0, 0, width, height)
        if min(vx, vy) < 0 or min(vw, vh) <= 0 or vx+vw > width or vy+vh > height:
            raise ValueError('Viewport must lie inside the image')
        if abs((vw/vh)/(1366/768)-1) > .03:
            raise ValueError('Expected a 16:9 game viewport; crop window borders with --viewport x y width height')
        image = cv2.resize(original[vy:vy+vh, vx:vx+vw], (1366, 768), interpolation=cv2.INTER_AREA)
        regions = self.layout['regions']
        def coordinates(box):
            x, y, x2, y2 = box
            return [round(vx+x*vw/1366), round(vy+y*vh/768), round(vx+x2*vw/1366), round(vy+y2*vh/768)]
        readings = {}
        for field in FIELDS:
            x, y, x2, y2 = regions[field]
            readings[field] = self.ocr.read(image[y:y2, x:x2], field)
        numbers = {field: value['value'] for field, value in readings.items()}
        hand_count = numbers['hand_count']
        cards = self.cards.read(image, hand_count['current'] if hand_count else None, regions['hand'])
        jokers = [] if numbers['joker_count'] and numbers['joker_count']['current'] == 0 else self.jokers.read(image, regions['jokers'])
        consumables = []
        if numbers['consumable_count'] and numbers['consumable_count']['current']:
            if self.consumables is None:
                self.consumables = ConsumableMatcher(ROOT/'human_data/consumables')
            consumables = self.consumables.read(image, regions['consumables'])
        for entry in cards+jokers+consumables:
            entry['box'] = coordinates(entry['box'])
        target, score = numbers['target_chips'], numbers['round_score']
        missing = max(0, target-score) if target is not None and score is not None else None
        warnings = []
        if self.ocr.executable is None:
            warnings.append('OCR unavailable/disabled: install tesseract-ocr with English data; numeric values and hand segmentation are unknown.')
        for field, reading in readings.items():
            if reading['status'] != 'read':
                warnings.append(f"{field}: {reading['status']}")
        if hand_count and len(cards) != hand_count['current']:
            warnings.append('Hand count and detected hand extent disagree; no unseen cards were invented.')
        if numbers['joker_count'] and len(jokers) != numbers['joker_count']['current']:
            warnings.append('Joker matches do not cover the displayed count; unmatched identities remain unknown.')
        for card in cards:
            if card['visibility'] == 'unknown' or card['ambiguous_identity']:
                warnings.append(f"Card {card['position']}: uncertain visibility or rank/suit; inspect alternatives.")
        for j in jokers:
            if j['status'] == 'ambiguous':
                warnings.append(f"Ambiguous joker candidate: {j['name']}; inspect alternatives before acting.")
        supported = target is not None and target > 0 and score is not None and hand_count is not None
        if not supported:
            warnings.append('Play layout not confirmed; do not use this reading to issue actions.')
        return {'schema_version': 1, 'layout': self.layout['name'], 'image_size': [width, height],
                'viewport': [vx, vy, vw, vh], 'play_layout_confirmed': supported,
                'regions': {name: coordinates(box) for name, box in regions.items()},
                'counters': numbers, 'chips_missing': missing, 'readings': readings,
                'cards': cards, 'jokers': jokers, 'consumables': consumables, 'warnings': warnings,
                'notes': ['Similarity scores are not calibrated probabilities.',
                          'Card boxes are approximate slots in the unselected hand fan.',
                          'Joker edition compares normal vs negative only; foil/holo/polychrome are not classified.',
                          'A face-down card never exposes a guessed rank or suit.']}


def annotate(source, result, destination):
    with Image.open(source) as original:
        image = original.convert('RGB')
    draw = ImageDraw.Draw(image)
    for name in ['target_chips', 'round_score', 'hands_left', 'discards_left', 'hand', 'jokers', 'consumables', 'deck']:
        box = result['regions'][name]
        draw.rectangle(box, outline='#ffd54a', width=2)
        draw.text((box[0]+2, box[1]+2), name, fill='#ffd54a', stroke_width=1, stroke_fill='black')
    for item in result['cards']:
        box = item['box']
        label = {'face_down': 'oculta', 'unknown': '?'}.get(item['visibility'], '') if not item['rank'] else item['rank']+item['suit']
        if item['ambiguous_identity']:
            label += '?'
        draw.rectangle(box, outline='#ff7272' if item['visibility']=='face_down' else '#44ffad', width=2)
        draw.text((box[0]+3, box[1]-15), f"{item['position']}: {label}", fill='white', stroke_width=1, stroke_fill='black')
    for item in result['jokers']:
        box = item['box']
        draw.rectangle(box, outline='#ffd54a' if item['status']=='ambiguous' else '#df89ff' if item['edition']=='negative' else '#44ffad', width=2)
        # Use two lines so long names do not cover the neighboring card.
        draw.text((box[0], box[3]+25), item['name'] + ('?' if item['status']=='ambiguous' else ''), fill='white', stroke_width=1, stroke_fill='black')
        draw.text((box[0], box[3]+38), f"{item['edition']} {item['score']:.2f}", fill='white', stroke_width=1, stroke_fill='black')
    destination = Path(destination); destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--json', type=Path)
    parser.add_argument('--overlay', type=Path)
    parser.add_argument('--viewport', type=int, nargs=4, metavar=('X', 'Y', 'WIDTH', 'HEIGHT'))
    parser.add_argument('--no-ocr', action='store_true')
    args = parser.parse_args()
    result = ScreenReader(ocr=not args.no_ocr).read(args.image, args.viewport)
    text = json.dumps(result, ensure_ascii=False, indent=2)+'\n'
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True); args.json.write_text(text)
    else:
        print(text, end='')
    if args.overlay:
        annotate(args.image, result, args.overlay)


if __name__ == '__main__':
    main()
