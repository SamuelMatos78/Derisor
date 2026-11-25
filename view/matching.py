"""Local sprite matching; scores are similarities, not calibrated probabilities."""
from pathlib import Path
import hashlib
import re
import cv2
import numpy as np
from PIL import Image


def sprite_rgb(path):
    with Image.open(path) as im:
        tile = im.convert('RGBA')
        background = Image.new('RGBA', tile.size, 'white')
        background.alpha_composite(tile)
        return np.asarray(background.convert('RGB'))


def negative_rgb(rgb):
    """Static colour part of the supplied negative.fs; excludes shine/animation."""
    hls = cv2.cvtColor(rgb.astype(np.float32) / 255, cv2.COLOR_RGB2HLS)
    hls[:, :, 0] = (72 - hls[:, :, 0]) % 360
    hls[:, :, 1] = 1 - hls[:, :, 1]
    out = cv2.cvtColor(hls, cv2.COLOR_HLS2RGB)
    out += np.array([79, 99, 103], np.float32) * (.8 / 255)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


def similarity(a, b):
    a = cv2.resize(a, (40, 60)).astype(float)
    b = cv2.resize(b, (40, 60)).astype(float)
    a -= a.mean()
    b -= b.mean()
    return float(np.sum(a * b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


class JokerMatcher:
    def __init__(self, directory):
        self.sift = cv2.SIFT_create(nfeatures=2500, contrastThreshold=.02)
        self.matcher = cv2.BFMatcher()
        self.templates = []
        seen = set()
        paths = sorted(Path(directory).glob('*.png'), key=lambda p: (len(p.stem), p.stem))
        if not paths:
            raise FileNotFoundError(f'No joker sprites in {directory}')
        for path in paths:
            rgb = sprite_rgb(path)
            digest = hashlib.sha256(rgb.tobytes()).digest()
            if digest in seen:
                continue
            seen.add(digest)
            name = re.sub(r' \(\d+\)$', '', path.stem)
            for edition, image in [('normal', rgb), ('negative', negative_rgb(rgb))]:
                image = cv2.resize(image, (142, 190))
                gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
                mask = np.zeros_like(gray)
                mask[20:170, 28:130] = 255  # Art, excluding shared JOKER lettering.
                points, descriptors = self.sift.detectAndCompute(gray, mask)
                if descriptors is not None and len(descriptors) >= 2:
                    self.templates.append((name, edition, image, points, descriptors))

    def read(self, image, region):
        x0, y0, x1, y1 = region
        scene = image[y0:y1, x0:x1]
        points, descriptors = self.sift.detectAndCompute(cv2.cvtColor(scene, cv2.COLOR_RGB2GRAY), None)
        if descriptors is None or len(descriptors) < 8:
            return []
        candidates = []
        cv2.setRNGSeed(0)
        for name, edition, template, keys, desc in self.templates:
            matches = [pair[0] for pair in self.matcher.knnMatch(descriptors, desc, k=2)
                       if len(pair) == 2 and pair[0].distance < .72 * pair[1].distance]
            # A reference can appear more than once. Bound iterations by scene width.
            for _ in range(max(1, (x1-x0)//50)):
                if len(matches) < 8:
                    break
                src = np.float32([keys[m.trainIdx].pt for m in matches])
                dst = np.float32([points[m.queryIdx].pt for m in matches])
                transform, inliers = cv2.findHomography(src, dst, cv2.RANSAC, 3)
                if transform is None or inliers is None:
                    break
                inliers = inliers.ravel().astype(bool)
                count = int(inliers.sum())
                matches = [m for m, yes in zip(matches, inliers) if not yes]
                quad = cv2.perspectiveTransform(np.float32([[[0, 0], [142, 0], [142, 190], [0, 190]]]), transform)[0]
                if not np.isfinite(quad).all() or not cv2.isContourConvex(quad):
                    continue
                x, y, w, h = cv2.boundingRect(quad)
                if not (count >= 8 and 65 < w < 155 and 110 < h < 200 and -15 < x < scene.shape[1] and -15 < y < scene.shape[0]):
                    continue
                try:
                    aligned = cv2.warpPerspective(scene, np.linalg.inv(transform), (142, 190))
                except np.linalg.LinAlgError:
                    continue
                score = similarity(aligned[25:165, 30:118], template[25:165, 30:118])
                if score < .60:
                    continue
                candidates.append({'name': name, 'edition': edition, 'score': round(score, 4),
                                   'inliers': count, 'box': [x+x0, y+y0, x+w+x0, y+h+y0]})
        groups = []
        for candidate in sorted(candidates, key=lambda r: -r['score']):
            center = (candidate['box'][0] + candidate['box'][2]) / 2
            group = next((g for g in groups if abs(center-(g[0]['box'][0]+g[0]['box'][2])/2) < 50), None)
            if group is None:
                groups.append([candidate])
            else:
                group.append(candidate)
        result = []
        for group in groups:
            best = dict(group[0])
            alternatives = []
            seen = {(best['name'], best['edition'])}
            for c in group[1:]:
                identity = (c['name'], c['edition'])
                if identity not in seen:
                    alternatives.append({k: c[k] for k in ['name', 'edition', 'score']})
                    seen.add(identity)
            best['margin'] = round(best['score'] - alternatives[0]['score'], 4) if alternatives else None
            best['status'] = 'ambiguous' if best['margin'] is not None and best['margin'] < .03 else 'matched'
            best['alternatives'] = alternatives[:3]
            result.append(best)
        return sorted(result, key=lambda r: r['box'][0])


class CardMatcher:
    """Match visible rank/suit corners and known backs; never infer hidden ranks."""
    def __init__(self, atlas_directory):
        directory = Path(atlas_directory)
        with Image.open(directory/'8BitDeck.png') as im:
            atlas = im.convert('RGBA')
        with Image.open(directory/'Enhancers.png') as im:
            enhancers = im.convert('RGBA')
        ranks = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A']
        tiles = [('back', enhancers.crop((0, 0, 71, 95)))]
        tiles += [(rank+suit, atlas.crop((j*71, i*95, (j+1)*71, (i+1)*95)))
                  for i, suit in enumerate('HCDS') for j, rank in enumerate(ranks)]
        self.templates = []
        for name, tile in tiles:
            base = Image.new('RGBA', tile.size, 'white')
            base.alpha_composite(tile)
            image = cv2.resize(np.asarray(base.convert('RGB')), (114, 153), interpolation=cv2.INTER_CUBIC)
            for angle in [-6, -3, 0, 3, 6]:
                matrix = cv2.getRotationMatrix2D((57, 76), angle, 1)
                rotated = cv2.warpAffine(image, matrix, (114, 153), borderValue=(50, 80, 80))
                part = rotated[12:80, 8:56] if name == 'back' else rotated[4:40, 2:25]
                self.templates.append((name, part))

    def read(self, image, count, region):
        if count is None or not 1 <= count <= 16:
            return []
        x0, y0, x1, y1 = region
        hand = image[y0:min(y1, 630), x0:x1]
        white = (hand.min(2) > 160) & ((hand.max(2).astype(int)-hand.min(2)) < 90)
        columns = np.flatnonzero(white.sum(0) > 25)
        if len(columns) < 40:
            return []
        left, right = int(columns[0])+x0, int(columns[-1])+x0
        step = (right-left-114)/(count-1) if count > 1 else 0
        if count > 1 and step < 25:
            return []
        result = []
        for i in range(count):
            x = int(left+i*step)
            crop = image[443:626, max(0, x-8):min(image.shape[1], x+82)]
            scores = {}
            for name, template in self.templates:
                roi = crop if name == 'back' else crop[:62, :52]
                if roi.shape[0] < template.shape[0] or roi.shape[1] < template.shape[1]:
                    continue
                score = float(cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED).max())
                scores[name] = max(score, scores.get(name, -1))
            visible = sorted(((n, s) for n, s in scores.items() if n != 'back'), key=lambda v: -v[1])
            name, score = visible[0]
            back = scores.get('back', -1)
            state = 'face_down' if back >= .58 and back > score else 'face_up' if score >= .78 else 'unknown'
            result.append({'position': i+1, 'box': [x, 443, min(x+114, x1), 626],
                           'visibility': state, 'rank': name[:-1] if state == 'face_up' else None,
                           'suit': name[-1] if state == 'face_up' else None,
                           'score': round(back if state == 'face_down' else score, 4),
                           'back_score': round(back, 4),
                           'ambiguous_identity': state == 'face_up' and score-visible[1][1] < .03,
                           'alternatives': [{'rank': n[:-1], 'suit': n[-1], 'score': round(v, 4)} for n, v in visible[:3]] if state == 'face_up' else []})
        return result


class ConsumableMatcher:
    """Same geometric verification as jokers, using supplied Tarot/Planet/Spectral art."""
    def __init__(self, root):
        self.matchers = [(category, JokerMatcher(Path(root)/(category+'_img')))
                         for category in ('tarot', 'planet', 'spectral')]

    def read(self, image, region):
        candidates = []
        for category, matcher in self.matchers:
            for match in matcher.read(image, region):
                match['name'] = match['name'].replace('_', ' ')
                match['category'] = category
                candidates.append(match)
        result = []
        for candidate in sorted(candidates, key=lambda row: -row['score']):
            center = (candidate['box'][0]+candidate['box'][2])/2
            existing = next((row for row in result if abs(center-(row['box'][0]+row['box'][2])/2) < 50), None)
            if existing is None:
                result.append(candidate)
            elif existing['score']-candidate['score'] < .03 and existing['name'] != candidate['name']:
                existing['status'] = 'ambiguous'
                existing['alternatives'].append({k:candidate[k] for k in ('name','edition','score')})
        return sorted(result, key=lambda row: row['box'][0])
