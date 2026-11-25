"""Recognize Balatro's numeric HUD using local m6x11plus glyph shapes.

Reference outlines were rendered from the installed game's font, not from
known screenshot answers. Confidence is shape agreement, not probability.
"""
from collections import Counter
from pathlib import Path
import json
import re
import cv2
import numpy as np

_GLYPHS = {char: np.asarray([[int(v) for v in row] for row in rows], np.float32)
           for char, rows in json.loads(Path(__file__).with_name('digit_glyphs.json').read_text()).items()}


def _variant(image, threshold, mode, alphabet):
    rgb = image.astype(np.float32)
    if mode == 'red':
        # Boss themes use orange frames around the red discard counter. The
        # digit is red (G ~= B); the frame is orange (G much greater than B).
        mask = ((rgb[:,:,0]-rgb[:,:,1] > 30) & (rgb[:,:,0] > threshold) &
                (rgb[:,:,1] <= 1.5*rgb[:,:,2]))
    elif mode == 'blue':
        mask = (rgb[:,:,2]-rgb[:,:,1] > 30) & (rgb[:,:,2] > threshold)
    elif mode == 'gold':
        mask = (rgb[:,:,0]-rgb[:,:,2] > 60) & (rgb[:,:,1]-rgb[:,:,2] > 30) & (rgb[:,:,0] > threshold)
    elif mode == 'dark':
        mask = rgb.max(2) < threshold
    else:
        mask = rgb.min(2) > threshold
    columns = np.any(mask, axis=0)
    ranges, start = [], None
    for x, visible in enumerate([*columns, False]):
        if visible and start is None:
            start = x
        if not visible and start is not None:
            ranges.append((start,x)); start = None
    result, errors = [], []
    for left, right in ranges:
        ys = np.flatnonzero(mask[:,left:right].any(1))
        if len(ys) < 4 or right-left < 2:
            continue
        sample = mask[ys[0]:ys[-1]+1,left:right].astype(np.float32)
        height, width = sample.shape
        scores = []
        for char in alphabet:
            glyph = _GLYPHS[char]
            fitted = cv2.resize(glyph,(width,height),interpolation=cv2.INTER_AREA)
            error = float(np.mean(np.abs(sample-fitted))) + .18*abs(np.log((width/height)/(glyph.shape[1]/glyph.shape[0])))
            scores.append((error,char))
        scores.sort()
        if scores[0][0] > .34:
            return None
        result.append(scores[0][1]); errors.append(scores[0][0])
    return (''.join(result), float(np.mean(errors))) if result else None


def glyph_text(image, mode='white', alphabet='0123456789/'):
    candidates = []
    for threshold in (80,100,110,120,130,140,150,170):
        result = _variant(image,threshold,mode,alphabet)
        if result is not None:
            candidates.append(result)
    votes = Counter(value for value,error in candidates).most_common()
    if not votes or votes[0][1] < 3 or (len(votes)>1 and votes[0][1] <= votes[1][1]*1.5):
        return None
    value,count = votes[0]
    error = float(np.mean([e for v,e in candidates if v == value]))
    if error > .29:
        return None
    return dict(text=value,votes=count,error=round(error,4),candidates=[v for v,e in candidates])


def glyph_number(image, mode='white'):
    result = glyph_text(image,mode,'0123456789')
    return int(result['text']) if result and re.fullmatch(r'\d{1,6}',result['text']) else None
