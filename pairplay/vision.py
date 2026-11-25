"""Text probes supplement sprite matching with the game's visible tooltips."""
import re
import subprocess
import unicodedata
from collections import Counter
import cv2
import numpy as np


def plain(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text).lower()
                   if not unicodedata.combining(c))


def text(image, psm=11):
    image = cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    ok, encoded = cv2.imencode('.png', cv2.cvtColor(image, cv2.COLOR_RGB2BGR))
    if not ok:
        raise ValueError('Cannot encode OCR probe')
    result = subprocess.run(['tesseract', 'stdin', 'stdout', '-l', 'eng+por', '--psm', str(psm)],
                            input=encoded.tobytes(), capture_output=True, timeout=10, check=True)
    return result.stdout.decode().strip()


def normalized(image):
    return cv2.resize(image, (1366, 768), interpolation=cv2.INTER_AREA)


def sort_buttons(image):
    """Read the visible Rank/Suit controls as positive evidence of the play UI."""
    im = normalized(image)
    controls = plain(text(im[641:716, 674:815], 6))
    rank = bool(re.search(r'\b(rank|valor)\b', controls))
    suit = bool(re.search(r'\b(suit|naipe)\b', controls))
    title = 'sort hand' in controls or 'ordenar mao' in controls
    return {'sort_hand': title, 'rank': rank, 'suit': suit, 'text': controls}


def phase(image):
    """Positive phase evidence only; unknown/modal scenes never become plays."""
    im = normalized(image)
    reward = im[285:351, 535:956]
    orange = (reward[:,:,0]>180) & (reward[:,:,1]>80) & (reward[:,:,1]<200) & (reward[:,:,2]<100)
    if orange.mean() > .25:
        button = plain(label(reward))
        if 'cash out' in button or 'resgatar' in button:
            return 'round_end', button
    middle = plain(text(im[50:735, 360:1270]))
    if 'cash out' in middle or 'resgatar' in middle:
        return 'round_end', middle
    if ('next round' in middle or 'proxima rodada' in middle or 'reroll' in middle or 'reatualizar' in middle):
        return 'shop', middle
    if ('select' in middle or 'selecionar' in middle) and ('skip' in middle or 'pular' in middle):
        return 'blind_select', middle
    if 'remaining' in middle and 'full deck' in middle:
        return 'deck', middle
    if 'game over' in middle or 'fim de jogo' in middle:
        return 'game_over', middle
    controls = sort_buttons(im)
    if controls['sort_hand'] or (controls['rank'] and controls['suit']):
        evidence = (middle+' | sort_buttons=Rank:'+str(controls['rank'])+
                    ',Suit:'+str(controls['suit']))
        return 'play', evidence
    return 'unknown', middle


SUITS = {'hearts': 0, 'copas': 0, 'clubs': 1, 'cubs': 1, 'paus': 1,
         'diamonds': 2, 'ouros': 2, 'spades': 3, 'espadas': 3}
RANKS = {'ace': 14, 'as': 14, 'king': 13, 'rei': 13, 'queen': 12, 'rainha': 12,
         'dama': 12, 'jack': 11, 'valete': 11}
ENCHANTS = {'bonus': 'BONUS', 'mult': 'MULT', 'wild': 'WILD', 'curinga': 'WILD',
            'glass': 'GLASS', 'vidro': 'GLASS', 'steel': 'STEEL', 'aco': 'STEEL',
            'stone': 'STONE', 'pedra': 'STONE', 'gold': 'GOLD', 'ouro': 'GOLD',
            'lucky': 'LUCKY', 'sortuda': 'LUCKY', 'sortudo': 'LUCKY'}
EDITIONS = {'foil': 'FOIL', 'laminada': 'FOIL', 'laminado': 'FOIL',
            'holographic': 'HOLOGRAPHIC', 'holografica': 'HOLOGRAPHIC', 'holografico': 'HOLOGRAPHIC',
            'polychrome': 'POLYCHROME', 'policromatica': 'POLYCHROME', 'policromatico': 'POLYCHROME'}
SEALS = {'red': 'RED', 'vermelho': 'RED', 'gold': 'GOLD', 'dourado': 'GOLD',
         'blue': 'BLUE', 'azul': 'BLUE', 'purple': 'PURPLE', 'roxo': 'PURPLE'}


def card_tooltip(raw, visible=None, *, require_chips=False, rank_hint=None):
    """Parse card identity and the chip amount explicitly printed in its tooltip."""
    s = plain(raw)
    rank = suit = None
    rank_tokens = {str(value): value for value in range(2, 11)}
    rank_tokens.update(RANKS)
    rank_pattern = '|'.join(re.escape(name) for name in
                            sorted(rank_tokens, key=len, reverse=True))
    suit_pattern = '|'.join(re.escape(name) for name in
                            sorted(SUITS, key=len, reverse=True))
    header_pattern = re.compile(
        r'(?<![a-z0-9])(' + rank_pattern + r')\s*(?:of|de)\s+(' +
        suit_pattern + r')\b')
    headers = set()
    for match in header_pattern.finditer(s):
        token = match.group(1)
        header_rank = rank_tokens.get(token)
        header_suit = SUITS[match.group(2)]
        if header_rank is not None:
            headers.add((header_rank, header_suit))
    rank_hint_used = False
    if rank_hint is not None and headers:
        hinted = {identity for identity in headers if identity[0] == int(rank_hint)}
        if len(hinted) != 1:
            raise ValueError(f'Focused mouse rank {rank_hint} conflicts with card headers: ' +
                             repr(sorted(headers)))
        headers = hinted
        rank_hint_used = True
    for name, value in SUITS.items():
        if re.search(r'\b'+name+r'\b', s):
            suit = value
    for name, value in RANKS.items():
        if re.search(r'\b'+name+r'\b', s):
            rank = value
    # Numeric rank belongs to the header, never to '+30 chips' or odds.
    match = re.search(r'(?<![a-z0-9])(10|[2-9])\s+(?:of|de)\s+(?:'+ '|'.join(SUITS) + r')\b', s)
    if match:
        rank = int(match[1])
    if len(headers) == 1:
        rank, suit = next(iter(headers))
    enhancement = 'NONE'
    for name, enum in ENCHANTS.items():
        # '+4 Mult' is a description, not the name 'Mult Card'.
        if re.search(r'\b'+name+r'\s+(?:card|carta)\b|\bcarta\s+(?:de\s+)?'+name+r'\b', s):
            enhancement = enum
    # Stone deliberately has no rank/suit title. Its effect text remains
    # readable when the animated badge below it is lost by OCR.
    if (re.search(r'\bno\s+rank\s+or\s+suit\b', s) and
            re.search(r'\b50[ \t]*(?:chips?|fichas)\b', s)):
        enhancement = 'STONE'
    if (re.search(r'[1il]\s+in\s+5\s+chance', s) and re.search(r'\+?\s*20\s+mult', s) and
            re.search(r'[1il]\s+in\s+15\s+chance', s) and
            re.search(r'\b(win|earn|ganhe|ganhar)\b', s)):
        enhancement = 'LUCKY'
    edition = next((enum for name, enum in EDITIONS.items() if re.search(r'\b'+name+r'\b', s)), 'NONE')
    seal = next((enum for name, enum in SEALS.items()
                 if re.search(r'\b'+name+r'\s+seal\b|\bselo\s+'+name+r'\b', s)), 'NONE')
    chip_values = [int(value) for value in re.findall(
        r'(?<![a-z0-9$])(?:[+#=][ \t]*)?(\d{1,3})[ \t]*(?:chips?|fichas)\b', s)]
    chip_votes = Counter(chip_values)
    chip_candidates = sorted(chip_votes)
    identity_resolution = ('focused_mouse_header' if rank_hint_used else
                           'tooltip_header' if headers else 'tooltip_tokens')
    if len(headers) > 1:
        # OCR sometimes returns two ranks from different crops of the same
        # hover. Resolve only when repeated, consistent chip reads uniquely
        # select one exact card model; otherwise keep the observation unsafe.
        repeated_chips = [value for value, votes in chip_votes.items() if votes >= 2]
        compatible = []
        if enhancement != 'STONE' and len(chip_candidates) == 1 and len(repeated_chips) == 1:
            observed_chips = repeated_chips[0]
            for candidate_rank, candidate_suit in headers:
                base = 11 if candidate_rank == 14 else min(candidate_rank, 10)
                bonus = 30 if enhancement == 'BONUS' else 0
                foil = 50 if edition == 'FOIL' else 0
                total = base + bonus + foil
                allowed = {base, total}
                if bonus: allowed.add(bonus)
                if foil: allowed.add(foil)
                if bonus and foil: allowed.add(bonus + foil)
                if observed_chips in allowed:
                    compatible.append((candidate_rank, candidate_suit))
        if len(compatible) != 1:
            raise ValueError('Tooltip has conflicting card header identities: ' +
                             repr(sorted(headers)))
        rank, suit = compatible[0]
        identity_resolution = 'repeated_chip_consistency'
    if require_chips and rank_hint_used and rank is not None and enhancement != 'STONE' and chip_candidates:
        base = 11 if rank == 14 else min(rank, 10)
        bonus = 30 if enhancement == 'BONUS' else 0
        foil = 50 if edition == 'FOIL' else 0
        allowed = {base, base + bonus + foil}
        if bonus: allowed.add(bonus)
        if foil: allowed.add(foil)
        if bonus and foil: allowed.add(bonus + foil)
        consistent = [value for value in chip_candidates if value in allowed]
        if len(consistent) == 1:
            chip_candidates = consistent
    if len(chip_candidates) > 1 and require_chips:
        raise ValueError('Tooltip has conflicting chip amounts: '+repr(chip_candidates))
    if require_chips and not chip_candidates:
        raise ValueError('Tooltip does not expose a card chip amount: '+raw.replace('\n', ' ')[:160])
    if enhancement != 'STONE' and visible and visible.get('visibility') == 'face_up' and not visible.get('ambiguous_identity'):
        value = visible.get('rank')
        corner_rank = {'A':14,'K':13,'Q':12,'J':11}.get(value)
        if corner_rank is None and value and value.isdigit():
            corner_rank = int(value)
        corner_suit = 'HCDS'.find(visible.get('suit') or '?')
        # The tooltip was deliberately read after the raster pass. It wins on
        # disagreement; the visible corner may only fill an identity field the
        # tooltip OCR omitted when the available evidence is compatible.
        if corner_rank is not None and corner_suit >= 0 and re.search(r'chips|fichas|card|carta', s):
            if rank is None and (suit == corner_suit or enhancement != 'NONE'):
                rank = corner_rank
                identity_resolution = 'tooltip_plus_visual_completion'
            if suit is None and (rank is None or rank == corner_rank) and enhancement != 'NONE':
                suit = corner_suit
                identity_resolution = 'tooltip_plus_visual_completion'
    if enhancement != 'STONE' and (rank is None or suit is None):
        raise ValueError('Tooltip does not confirm rank/suit: '+raw.replace('\n', ' ')[:160])
    # Stone has no scoring rank/suit; placeholders are internal classifier inputs.
    if enhancement == 'STONE':
        rank, suit = rank or 2, suit if suit is not None else 255
    base_chips = 11 if rank == 14 else min(rank, 10)
    bonus_chips = 30 if enhancement == 'BONUS' else 0
    foil_chips = 50 if edition == 'FOIL' else 0
    total_chips = (50 if enhancement == 'STONE' else base_chips+bonus_chips)+foil_chips
    displayed = chip_candidates[0] if len(chip_candidates) == 1 else None
    if displayed is not None:
        allowed = {base_chips, total_chips}
        if bonus_chips: allowed.add(bonus_chips)
        if foil_chips: allowed.add(foil_chips)
        if bonus_chips and foil_chips: allowed.add(bonus_chips+foil_chips)
        if displayed not in allowed:
            if require_chips:
                raise ValueError(f'Tooltip chip amount {displayed} conflicts with parsed card total {total_chips}: '+
                                 raw.replace('\n', ' ')[:160])
            displayed = None
    return dict(level=rank, nipe=suit, chips=base_chips,
                displayed_chips=displayed, chip_candidates=chip_candidates,
                chip_source='tooltip_numeric' if displayed is not None else 'unresolved',
                chip_evidence=bool(re.search(r'chips|fichas', s)),
                total_chips=total_chips,
                royal=rank in (11, 12, 13), enchant='ENCHANT_'+enhancement,
                edit='EDIT_'+edition, seal='SEAL_'+seal,
                identity_resolution=identity_resolution,
                debuffed=bool(re.search(r'debuffed|debilitada|debilitado|enfraquecida', s)))


def _verbose_tooltip_text(im):
    """Fallback for tooltip panels that the single-panel OCR cannot resolve."""
    im = im[200:447]
    mask = (im.min(2) > 160).astype(np.uint8)*255
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    pieces = []
    for x, y, w, h, area in sorted(stats[1:], key=lambda row: (row[1], row[0])):
        if w < 65 or h < 14 or area < 600 or area < w*h*.3:
            continue
        if h > 30 and y >= 25:
            pieces.append(label(im[max(0,y-36):y-3, x:x+w]))
        if h <= 30:
            pieces.append(text(im[max(0,y-1):y+h+1, max(0,x-1):x+w+1], 7))
        crop = im[y+3:y+h-3, x+4:x+w-4]
        crop = cv2.copyMakeBorder(crop, 15, 15, 15, 15, cv2.BORDER_CONSTANT, value=(255,255,255))
        pieces.append(text(crop, 6))
        if h > 30:
            channel = crop[:, :, 1]
            pieces.append(text(np.repeat(channel[:, :, None], 3, axis=2), 6))
    return '\n'.join(dict.fromkeys(pieces))


def tooltip_chip_text(image):
    """Isolate the card tooltip's bottom stat line where the pixel-font value sits."""
    im = normalized(image)
    search = im[180:447]
    mask = (search.min(2) > 160).astype(np.uint8)*255
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    panels = [(x, y+180, x+w, y+h+180, area)
              for x, y, w, h, area in stats[1:]
              if w >= 65 and h >= 35 and area >= 1000 and area >= w*h*.3 and y+180 >= 230]
    if not panels:
        return ''
    from view.digits import glyph_number
    font_values = set()
    for x1, y1, x2, y2, _ in panels:
        row = im[y1+2:min(y1+36, y2-3), x1+3:x2-3].astype(np.int16)
        votes = []
        for threshold in (20, 35, 50):
            blue = ((row[:,:,2]-row[:,:,0] > threshold) &
                    (row[:,:,2]-row[:,:,1] > threshold) & (row[:,:,2] > 120))
            groups, start = [], None
            for x, active in enumerate([*blue.any(0), False]):
                if active and start is None:
                    start = x
                if not active and start is not None:
                    ys = np.flatnonzero(blue[:,start:x].any(1))
                    groups.append((start, x, int(ys[-1]-ys[0]+1)))
                    start = None
            if not groups:
                continue
            tall = max(group[2] for group in groups)
            left, right, height = groups[0]
            # The short blue '+' precedes the tall numeric chip glyphs. It is
            # not a digit, and coloured words/odds must not become stat values.
            if not (4 <= height < tall*.8 and .6 <= (right-left)/height <= 1.6):
                continue
            for left, right, height in groups:
                if height < tall*.8:
                    blue[:,left:right] = False
            value = glyph_number(np.repeat((blue.astype(np.uint8)*255)[:,:,None], 3, axis=2))
            if value is not None:
                votes.append(value)
        counted = Counter(votes).most_common()
        if counted and counted[0][1] >= 2 and (len(counted) == 1 or counted[0][1] > counted[1][1]):
            font_values.add(counted[0][0])
    if len(font_values) == 1:
        return '+'+str(font_values.pop())+' chips'
    if len(font_values) > 1:
        return ''  # Main chips and an edition bonus need separate interpretation.
    x1, y1, x2, y2, _ = max(panels, key=lambda row: row[4])
    width, height = x2-x1, y2-y1
    if height >= 60:
        top, bottom = y1+3, min(y1+28, y2-4)
    else:
        top, bottom = max(y1+12, y2-36), y2-8
    crop = im[max(top, 180):min(bottom, 447),
              max(0, x1+round(width*.18)):min(im.shape[1], x1+round(width*.52))]
    if crop.size == 0:
        return ''
    values = []
    probes = [(0, threshold, psm) for threshold in (190, 215, 220, 235) for psm in (7, 10)]
    probes += [(1, threshold, psm) for threshold in (190, 220) for psm in (7, 10)]
    for channel, threshold, psm in probes:
        mask = cv2.threshold(crop[:, :, channel], threshold, 255, cv2.THRESH_BINARY_INV)[1]
        mask = cv2.resize(mask, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)
        mask = cv2.copyMakeBorder(mask, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255)
        ok, encoded = cv2.imencode('.png', mask)
        if not ok:
            continue
        result = subprocess.run(['tesseract', 'stdin', 'stdout', '-l', 'eng', '--psm', str(psm),
                                 '-c', 'tessedit_char_whitelist=0123456789'],
                                input=encoded.tobytes(), capture_output=True, timeout=5, check=True)
        value = result.stdout.decode().strip()
        if re.fullmatch(r'\d{1,3}', value):
            values.append(value)
    votes = Counter(values).most_common()
    if not votes or votes[0][1] < 3 or (len(votes) > 1 and votes[0][1] < 1.5*votes[1][1]):
        return ''
    return '+'+votes[0][0]+' chips'


def tooltip_header_rank(image):
    """Read the rank from the mouse tooltip's narrow title strip, not the full panel."""
    im = normalized(image)
    search = im[180:447]
    mask = (search.min(2) > 160).astype(np.uint8)*255
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    components = [(int(x), int(y+180), int(x+w), int(y+h+180), int(area))
                  for x, y, w, h, area in stats[1:]
                  if w >= 65 and h >= 14 and area >= 500 and area >= w*h*.3]
    bodies = [box for box in components if box[3]-box[1] >= 45]
    if not bodies:
        return None
    body = max(bodies, key=lambda box: box[4])
    headers = [box for box in components
               if 14 <= box[3]-box[1] <= 36 and box[4] >= 1000
               and abs(box[0]-body[0]) <= 14 and abs(box[2]-body[2]) <= 22
               and 0 < body[1]-box[3] <= 18]
    if not headers:
        return None
    x1, y1, x2, y2, _ = min(headers, key=lambda box: body[1]-box[3])
    readings = []
    # The text is centred and its start moves with the rank's width. A fixed
    # fractional crop can remove the digit itself (notably 3/9 and face names).
    for threshold in (None, 0, 140):
        crop = im[y1+1:y2-1, x1+3:x2-3]
        if crop.size == 0:
            continue
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        if threshold is not None:
            gray = cv2.threshold(gray, threshold, 255,
                                 cv2.THRESH_BINARY+(cv2.THRESH_OTSU if threshold == 0 else 0))[1]
        gray = cv2.resize(gray, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
        gray = cv2.copyMakeBorder(gray, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
        ok, encoded = cv2.imencode('.png', gray)
        if not ok:
            continue
        for psm in (6, 7):
            try:
                result = subprocess.run(['tesseract', 'stdin', 'stdout', '-l', 'eng',
                                         '--psm', str(psm)], input=encoded.tobytes(),
                                        capture_output=True, timeout=5, check=True)
            except (OSError, subprocess.SubprocessError):
                continue
            rank_names = '|'.join(RANKS)
            match = re.search(r'(?<![a-z0-9])(10|[2-9]|'+rank_names+r')\s*(?=(?:of|de)\b)',
                              plain(result.stdout.decode()))
            if match:
                token = match.group(1)
                readings.append(int(token) if token.isdigit() else RANKS[token])
    votes = Counter(readings)
    if not votes:
        return None
    ranked = votes.most_common(2)
    rank, count = ranked[0]
    margin = count-ranked[1][1] if len(ranked) > 1 else count
    return rank if count >= 4 and margin >= 2 else None


def tooltip_mult_text(image, *, current=False):
    """Read a dynamic Joker's one stat row without cropping its context label."""
    im = normalized(image)
    mask = (im[180:447].min(2) > 160).astype(np.uint8)*255
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    panels = [(int(x), int(y+180), int(w), int(h), int(area))
              for x, y, w, h, area in stats[1:]
              if w >= 65 and h >= 35 and area >= 1000 and area >= w*h*.3]
    if not panels:
        return ''
    x, y, w, h, _ = max(panels, key=lambda panel: panel[4])
    top, bottom = (y+h-23, y+h-3) if current else (y+2, min(y+25, y+h-3))
    return text(im[top:bottom, x+3:x+w-3], 7)


def tooltip_has_modifiers(image):
    """Extra explanation panels or a coloured badge require modifier OCR."""
    im = normalized(image)
    mask = (im[180:447].min(2) > 160).astype(np.uint8)*255
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    bodies = [(int(x), int(y+180), int(w), int(h))
              for x, y, w, h, area in stats[1:]
              if w >= 65 and h >= 35 and area >= 1000 and area >= w*h*.3]
    if len(bodies) > 1:
        return True
    if not bodies:
        return False
    x, y, w, h = bodies[0]
    badge = im[y+h+4:min(447, y+h+42), x+4:x+w-4].astype(np.int16)
    if not badge.size:
        return False
    coloured = (badge.max(2) > 135) & (badge.max(2)-badge.min(2) > 35)
    return bool(coloured.mean() > .12)


def tooltip_has_side_panel(image):
    """Detect a distinct edition panel beside a Joker's main tooltip body."""
    im = normalized(image)
    mask = (im[180:447].min(2) > 160).astype(np.uint8)*255
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    panels = [(int(x), int(y+180), int(x+w), int(y+h+180), int(area))
              for x, y, w, h, area in stats[1:]
              if w >= 65 and h >= 35 and area >= 1000 and area >= w*h*.3]
    if len(panels) < 2:
        return False
    main = max(panels, key=lambda panel: panel[4])
    for x1, y1, x2, y2, _ in panels:
        vertical_overlap = min(main[3], y2)-max(main[1], y1)
        gap = main[0]-x2
        if 0 <= gap <= 140 and vertical_overlap >= 18:
            return True
    return False


def tooltip_text(image, *, thorough=False):
    """Read the hovered panel quickly; use multi-crop OCR only as fallback."""
    im = normalized(image)
    if thorough:
        return _verbose_tooltip_text(im)
    search = im[180:447]
    mask = (search.min(2) > 160).astype(np.uint8)*255
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    candidates = [(x, y+180, x+w, y+h+180, area)
                  for x, y, w, h, area in stats[1:]
                  if w >= 65 and h >= 14 and area >= 500 and area >= w*h*.3]
    if candidates:
        x1 = min(row[0] for row in candidates)
        y1 = min(row[1] for row in candidates)
        x2 = max(row[2] for row in candidates)
        y2 = max(row[3] for row in candidates)
        # Side explanations and bottom badges carry seals/enhancements. They
        # belong to the same hover and must be included even when chips parse.
        crop = im[max(180, y1-42):min(447, y2+42),
                  max(0, x1-16):min(im.shape[1], x2+16)]
        readings = [text(crop, psm) for psm in (6, 11)]
        if y1 >= 330:
            header = im[max(180, y1-39):max(181, y1-3),
                        max(0, x1-16):min(im.shape[1], x2+16)]
            readings.append(text(header, 11))
        fast = '\n'.join(dict.fromkeys(readings))
        if len(re.sub(r'[^a-z0-9]', '', plain(fast))) >= 8:
            return fast
    return _verbose_tooltip_text(im)


def digits(image):
    """Trim a single pixel-font count and vote across threshold/PSM variants."""
    from collections import Counter
    from view.digits import glyph_number
    number = glyph_number(image)
    if number is not None:
        return number
    values = []
    for threshold in (90, 130, 210):
        mask = (image.min(2) > threshold).astype(np.uint8)*255
        coords = cv2.findNonZero(mask)
        if coords is None:
            continue
        x, y, w, h = cv2.boundingRect(coords)
        mask = 255-cv2.resize(mask[y:y+h, x:x+w], None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
        mask = cv2.copyMakeBorder(mask, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
        _, encoded = cv2.imencode('.png', mask)
        for psm in (7, 13):
            process = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', str(psm),
                                      '-c', 'tessedit_char_whitelist=0123456789'],
                                     input=encoded.tobytes(), capture_output=True, timeout=5, check=True)
            value = process.stdout.decode().strip()
            if re.fullmatch(r'\d{1,2}', value):
                values.append(int(value))
    votes = Counter(values).most_common()
    if not votes or (len(votes) > 1 and votes[0][1] == votes[1][1]):
        return None
    return votes[0][0]


def label(image):
    """White HUD title on a coloured panel, with CRT scanlines removed."""
    variants = []
    for threshold in (140, 180):
        mask = (image.min(2) > threshold).astype(np.uint8)*255
        coords = cv2.findNonZero(mask)
        if coords is None:
            continue
        x, y, w, h = cv2.boundingRect(coords)
        glyphs = 255-mask[y:y+h, x:x+w]
        glyphs = cv2.copyMakeBorder(glyphs, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)
        variants.append(text(np.repeat(glyphs[:,:,None],3,axis=2),7))
    variants.append(text(image,7))
    return '\n'.join(dict.fromkeys(variants))


def joker_title(raw, names):
    """Resolve a catalog title from a complete OCR line, never a body substring."""
    normalize = lambda value: re.sub(r'[^a-z0-9]', '', plain(value))
    lines = {normalize(line) for line in raw.splitlines()}
    found = [name for name in names if normalize(name) in lines]
    if len(found) != 1:
        raise ValueError('Joker tooltip title unresolved or conflicting: '+repr(found))
    return found[0]
