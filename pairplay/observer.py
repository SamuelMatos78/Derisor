"""Collect visible current facts. Ambiguous identities stop the action boundary."""
from dataclasses import asdict
import re
import cv2
import numpy as np
import derrisor as drs
from view.reader import ScreenReader
from . import catalog
from .vision import (normalized, phase, text, plain, tooltip_text, tooltip_chip_text,
                     tooltip_header_rank, tooltip_mult_text, tooltip_has_modifiers,
                     tooltip_has_side_panel, card_tooltip, EDITIONS, label, joker_title)


class Unreadable(RuntimeError):
    pass


def _spare_trousers_mult(tooltip):
    """Read the accumulated value; never silently use the Joker's base zero."""
    matches = re.findall(
        r'\bcurrent(?:ly|iy|1y|y|i|l)?\s*\+?\s*(\d+(?:[.,]\d+)?)\s*mul(?:t)?\b',
        plain(tooltip))
    values = {float(value.replace(',', '.')) for value in matches}
    if not values:
        raise Unreadable('Spare Trousers current Mult unreadable; refusing to use its stale base value')
    if len(values) > 1:
        raise Unreadable('Spare Trousers current Mult OCR conflicts; refusing to use an uncertain value')
    return values.pop()


def _popcorn_mult(tooltip):
    values = {float(value) for value in re.findall(r'\+\s*(\d+)\s*mul(?:t)?\b', plain(tooltip))}
    if len(values) != 1:
        raise Unreadable('Popcorn current Mult unreadable or conflicting; refusing to use its stale base value')
    return values.pop()


def _ice_cream_chips(tooltip):
    """Read Ice Cream's displayed current chips, not its starting +100."""
    values = {int(value) for value in re.findall(r'\+\s*(\d+)\s*chips\b', plain(tooltip))}
    if len(values) != 1:
        raise Unreadable('Ice Cream current Chips unreadable or conflicting; refusing to use its stale starting value')
    return values.pop()


def _joker_edition(tooltip):
    editions = {edition for name, edition in EDITIONS.items()
                if re.search(r'\b'+re.escape(name)+r'\b', plain(tooltip))}
    if len(editions) > 1:
        raise Unreadable('Joker edition OCR conflicts; refusing to omit or guess its bonus')
    return 'EDIT_'+next(iter(editions), 'NONE')


def blind_play_rules(blind):
    hook = blind in ('the hook', 'o gancho')
    return dict(required_play_count=5 if blind in ('the psychic', 'o psiquico') else 0,
                forced_discard_count=2 if hook else 0,
                forced_discard_uses_charge=False,
                forced_discard_timing='before_scoring' if hook else None)


def _validate_hook_scoring(cards, jokers):
    # Current scoring is exact when removing held cards cannot change a scoring
    # or income effect. Never pass random held effects to the scalar evaluator.
    sensitive = [card.id for card in cards if not card.debuffed and
                 card.enchant in ('ENCHANT_STEEL', 'ENCHANT_GOLD')]
    held_effects = {'JOCKER_HELD_LEVEL_MULT', 'JOCKER_HELD_LEVEL_XMULT',
                    'JOCKER_HELD_RETRIGGER', 'JOCKER_RAISED_FIST', 'JOCKER_BLACKBOARD_XMULT'}
    sensitive += [joker.id for joker in jokers if joker.effect in held_effects]
    if sensitive:
        raise Unreadable('The Hook can remove held-card effects before scoring; '
                         'exact random-removal aggregation is not supported for: '+', '.join(sensitive))


class Observer:
    def __init__(self, window, recorder, config=None):
        self.window, self.record = window, recorder
        self.config = config or {}
        self.reader = ScreenReader()
        self.levels = None
        self.level_round = None
        self.last_hover_image = None

    def shot(self, label):
        image = self.window.capture()
        self.record.image(label, image)
        return image

    def hud(self):
        self.window.neutral()
        image = self.shot('screen')
        current_phase, evidence = phase(image)
        if current_phase != 'play':
            result = {'phase': current_phase, 'phase_text': evidence}
            if current_phase == 'round_end':
                # Reward overlay hides the blind target, but leaves the round
                # score visible. Keep the observed score separate from C's estimate.
                im = normalized(image)
                x, y, x2, y2 = self.reader.layout['regions']['round_score']
                result['counters'] = {'round_score': self.reader.ocr.read(im[y:y2, x:x2], 'round_score')['value']}
            return image, result
        reading = self.reader.read(image)
        required = ['hands_left', 'discards_left', 'money', 'round', 'hand_count',
                    'joker_count', 'consumable_count', 'deck_count']
        for attempt in range(2):
            bad = [name for name in required if reading['counters'][name] is None]
            if reading['play_layout_confirmed'] and not bad:
                break
            self.record.event('ocr_retry', attempt=attempt+1, unresolved=bad,
                              readings=reading['readings'])
            image = self.shot('screen-retry')
            reading = self.reader.read(image)
        reading.update(phase=current_phase, phase_text=evidence)
        return image, reading

    def hover(self, box, label, hand=False):
        x, y, x2, y2 = box
        # Hand slots overlap. The exposed left portion belongs to this card.
        px = x+min(35*self.window.size[0]/1366, (x2-x)/2) if hand else (x+x2)/2
        self.window.move(px, (y+y2)/2, delay=.65)
        self.last_hover_image = self.shot(label)
        raw = tooltip_text(self.last_hover_image)
        self.record.event('tooltip', label=label, text=raw)
        return raw

    def card_facts(self, raw, observed, slot):
        """Require tooltip chip evidence; retry detailed OCR on any missing fact."""
        fast_raw = raw
        modifier_probe = (self.last_hover_image is not None and
                          tooltip_has_modifiers(self.last_hover_image))
        try:
            fast_identity = card_tooltip(fast_raw, observed, require_chips=False)
        except ValueError:
            fast_identity = None
        if fast_identity and fast_identity.get('identity_resolution') == 'tooltip_plus_visual_completion':
            fast_identity = None

        def require_hover_agreement(facts, source, rank_hint=None):
            if rank_hint is not None and facts['level'] != rank_hint:
                raise ValueError(f'Focused mouse rank {rank_hint} disagrees with {source} identity')
            if rank_hint is None and fast_identity and (facts['level'], facts['nipe']) != (
                    fast_identity['level'], fast_identity['nipe']):
                raise ValueError(
                    f'Fast and {source} mouse OCR disagree on card identity: '
                    f'{(fast_identity["level"], fast_identity["nipe"])} vs '
                    f'{(facts["level"], facts["nipe"])}')

        try:
            facts = card_tooltip(raw, observed, require_chips=True)
        except ValueError as error:
            facts = None
            fast_error = str(error)
        else:
            fast_error = None
        rank = {'A':14, 'K':13, 'Q':12, 'J':11}.get(observed.get('rank'))
        if rank is None and str(observed.get('rank', '')).isdigit():
            rank = int(observed['rank'])
        suit = 'HCDS'.find(observed.get('suit') or '?')
        visual = (rank, suit) if rank is not None and suit >= 0 else None
        conflict = facts is not None and visual is not None and (facts['level'], facts['nipe']) != visual
        if facts is None and self.last_hover_image is not None:
            chip_line = tooltip_chip_text(self.last_hover_image)
            if chip_line:
                fast = raw
                focused = fast+'\n'+chip_line
                try:
                    facts = card_tooltip(focused, observed, require_chips=True)
                except ValueError:
                    pass
                else:
                    try:
                        require_hover_agreement(facts, 'focused-chip')
                    except ValueError as error:
                        self.record.event('card_hover_read_conflict', slot=slot,
                                          fast=fast, focused=focused, reason=str(error))
                        facts = None
                    else:
                        raw = focused
                        self.record.event('card_chip_retry', slot=slot, fast=fast, focused=chip_line)
        rank = {'A':14, 'K':13, 'Q':12, 'J':11}.get(observed.get('rank'))
        if rank is None and str(observed.get('rank', '')).isdigit():
            rank = int(observed['rank'])
        suit = 'HCDS'.find(observed.get('suit') or '?')
        visual = (rank, suit) if rank is not None and suit >= 0 else None
        conflict = facts is not None and visual is not None and (facts['level'], facts['nipe']) != visual
        if (facts is None or conflict or modifier_probe) and self.last_hover_image is not None:
            detailed = tooltip_text(self.last_hover_image, thorough=True)
            if modifier_probe:
                detailed += '\n'+raw  # Preserve a badge read by either crop.
            rank_hint = tooltip_header_rank(self.last_hover_image)
            self.record.event('card_tooltip_retry', slot=slot, fast=raw, detailed=detailed,
                              reason=('unreadable' if facts is None else
                                      'identity_divergence' if conflict else 'modifier_panels'),
                              focused_mouse_rank=rank_hint,
                              fast_error=fast_error)
            try:
                detailed_facts = card_tooltip(detailed, observed, require_chips=True,
                                              rank_hint=rank_hint)
            except ValueError as error:
                if facts is None or conflict or modifier_probe:
                    try:
                        rule_facts = card_tooltip(detailed, observed, require_chips=False,
                                                  rank_hint=rank_hint)
                    except ValueError:
                        raise ValueError(str(error)) from error
                    if not rule_facts.get('chip_evidence') or rule_facts['displayed_chips'] is not None:
                        raise ValueError(str(error)) from error
                    if rank_hint is None and visual != (rule_facts['level'], rule_facts['nipe']):
                        raise ValueError('Conflicting rank/chips need an independent mouse title or '
                                         'matching visible identity; refusing to infer chips from a disputed rank')
                    require_hover_agreement(rule_facts, 'rule-fallback', rank_hint)
                    rule_facts['chip_source'] = 'rank_and_modifier_rules_after_ocr_conflict'
                    raw, facts = detailed, rule_facts
                    self.record.event('card_chip_rule_fallback', slot=slot,
                                      candidates=rule_facts['chip_candidates'],
                                      resolved_total=rule_facts['total_chips'],
                                      rank=rule_facts['level'], enchant=rule_facts['enchant'],
                                      edit=rule_facts['edit'])
            else:
                require_hover_agreement(detailed_facts, 'detailed', rank_hint)
                raw, facts = detailed, detailed_facts
        if facts is None:
            raise ValueError(fast_error or 'Card tooltip could not be parsed')
        return raw, facts

    def hand_levels(self):
        supplied = self.config.get('state', {}).get('poker_hands')
        if supplied is not None:
            return supplied
        self.window.click(*self.window.point(105, 555), settle=.8)
        try:
            im = normalized(self.shot('poker-hands'))
            title = plain(text(im[82:145, 440:610], 7))
            if 'poker' not in title:
                raise Unreadable('Run Info/Poker Hands did not open')
            names = ['STRAIGHT_FLUSH', 'FOUR_OF_A_KIND', 'FULL_HOUSE', 'FLUSH', 'STRAIGHT',
                     'THREE_OF_A_KIND', 'TWO_PAIR', 'PAIR', 'HIGH_CARD']
            levels = {}
            for i, name in enumerate(names):
                y = round(207+i*40.6)
                from view.digits import glyph_number
                value = glyph_number(im[y:y+32, 428:454], 'dark')
                if value is None:
                    value = self.reader.ocr.read(im[y:y+32, 428:454], 'level')['value']
                if value is None:
                    from .vision import digits
                    value = digits(im[y:y+32, 428:454])
                if value is None or not 1 <= value <= 99:
                    raise Unreadable('Hand level unreadable: '+name+'; supply config.state.poker_hands')
                levels[name] = value
            levels['ROYAL_FLUSH'] = levels['STRAIGHT_FLUSH']
            self.record.event('hand_levels', levels=levels)
            return levels
        finally:
            self.window.click(*self.window.point(683, 665), settle=.7)
            self.window.neutral()

    def deck(self, expected):
        if not self.config.get('inspect_deck', True):
            return [drs.Card(f'deck-unknown-{i}', 0, 0) for i in range(expected)]
        self.window.click(*self.window.point(1190, 625), settle=.8)
        counts = {}
        try:
            im = normalized(self.shot('remaining-deck'))
            title = plain(text(im[70:130, 520:855], 7))
            if 'remaining' not in title and 'restantes' not in title:
                raise Unreadable('Remaining deck view did not open')
            from .vision import digits
            for i, rank in enumerate(range(14, 1, -1)):
                y = round(150+i*32.6)
                value = digits(im[y:y+28, 379:408])
                if value is not None and not 0 <= value <= 99:
                    raise Unreadable('Remaining rank count invalid: '+str(rank))
                counts[rank] = value
            unknown = [rank for rank, count in counts.items() if count is None]
            if len(unknown) == 1:
                remainder = expected-sum(value for value in counts.values() if value is not None)
                if not 0 <= remainder <= expected:
                    raise Unreadable('Remaining rank counts contradict HUD total')
                counts[unknown[0]] = remainder
                self.record.event('deck_count_inference', rank=unknown[0], count=remainder,
                                  rule='observed total minus all other observed rank counts')
            elif unknown:
                raise Unreadable('Multiple remaining rank counts unresolved: '+str(unknown))
            if sum(counts.values()) != expected:
                raise Unreadable(f'Remaining rank total {sum(counts.values())} differs from HUD {expected}')
            self.record.event('deck_histogram', ranks=counts, total=expected,
                              provenance='visible remaining-deck rank histogram; suits/modifiers unknown')
            return [drs.Card(f'deck-{rank}-{i}', rank, 11 if rank == 14 else min(rank, 10))
                    for rank, count in counts.items() for i in range(count)]
        except (Unreadable, ValueError) as error:
            # Count remains observed, but no guessed rank distribution enters C.
            self.record.event('deck_unresolved', reason=str(error))
            return [drs.Card(f'deck-unknown-{i}', 0, 0) for i in range(expected)]
        finally:
            self.window.click(*self.window.point(683, 682), settle=.7)
            self.window.neutral()

    def observe(self):
        image, reading = self.hud()
        if reading['phase'] != 'play':
            return reading, None
        if not reading['play_layout_confirmed']:
            raise Unreadable('Play counters are not confirmed')
        counters = reading['counters']
        for name in ['hands_left', 'discards_left', 'money', 'round', 'hand_count', 'joker_count', 'consumable_count', 'deck_count']:
            if counters[name] is None:
                raise Unreadable('Counter unreadable: '+name)
        if len(reading['cards']) != counters['hand_count']['current']:
            raise Unreadable('Hand segmentation/count mismatch')
        im = normalized(image)
        blind_text = plain(label(im[58:105, 65:350])).strip()
        known_blinds = ['small blind', 'big blind', 'pingo pequeno', 'pingo grande',
                        'the wall', 'the water', 'the needle', 'the manacle', 'violet vessel',
                        'a parede', 'a agua', 'a agulha', 'a algema', 'the psychic', 'o psiquico',
                        'the club', 'the goad', 'the window', 'the head', 'the plant', 'the wheel',
                        'the hook', 'o gancho']
        matches = [name for name in known_blinds if name in blind_text]
        blind = matches[0] if len(matches) == 1 else blind_text
        reading['blind_text'] = blind_text
        reading['blind'] = blind
        rules = blind_play_rules(blind)
        reading.update(rules)
        required_play_count = rules['required_play_count']
        self.record.event('blind_rules', blind=blind, **rules)
        # These blinds do not change poker classification/scoring rules.
        ordinary = ['small blind', 'big blind', 'pingo pequeno', 'pingo grande',
                    'the wall', 'the water', 'the needle', 'the manacle', 'violet vessel',
                    'a parede', 'a agua', 'a agulha', 'a algema', 'the psychic', 'o psiquico', 'the wheel',
                    'the hook', 'o gancho']
        suit_blinds = {'the club': 1, 'the goad': 3, 'the window': 2, 'the head': 0}
        if not any(name in blind for name in ordinary) and blind not in suit_blinds and blind != 'the plant':
            raise Unreadable('Blind rules not mapped: '+repr(blind))
        cards = []
        unresolved_card_slots = []
        for i, observed in enumerate(reading['cards']):
            # Pixel matching is the fast first pass. Hover only after that pass
            # so it can confirm modifiers and resolve uncertain or conflicting
            # identities before they reach the scoring engine.
            raw = self.hover(observed['box'], f'card-{i+1}', hand=True)
            try:
                if observed['visibility'] == 'face_down' and not raw.strip():
                    raise ValueError('Face-down card exposes no identity or tooltip facts')
                raw, facts = self.card_facts(raw, observed, i)
            except ValueError as error:
                if observed['visibility'] == 'face_down':
                    unresolved_card_slots.append(i)
                    observed['tooltip'] = raw
                    observed['facts'] = None
                    observed['identity_source'] = 'unresolved_face_down'
                    observed['modifiers_source'] = 'unreadable'
                    self.record.event('card_unresolved', slot=i, visibility=observed['visibility'],
                                      reason=str(error), recovery='discard_and_reread')
                    cards.append(drs.Card(id=f'hand-{i}-opaque', level=0, chips=0, nipe=255))
                    continue
                self.record.event('card_hover_recapture', slot=i, reason=str(error),
                                  visibility=observed['visibility'])
                self.window.neutral()
                raw = self.hover(observed['box'], f'card-{i+1}-retry', hand=True)
                try:
                    raw, facts = self.card_facts(raw, observed, i)
                except ValueError as retry_error:
                    raise Unreadable(str(retry_error)) from retry_error
            observed['tooltip'] = raw
            observed['facts'] = facts
            rank_value = {'A':14, 'K':13, 'Q':12, 'J':11}.get(observed.get('rank'))
            if rank_value is None and str(observed.get('rank', '')).isdigit():
                rank_value = int(observed['rank'])
            suit_value = 'HCDS'.find(observed.get('suit') or '?')
            visual_identity = (rank_value, suit_value) if rank_value is not None and suit_value >= 0 else None
            tooltip_identity = (facts['level'], facts['nipe'])
            uncertain = (observed['visibility'] != 'face_up' or observed.get('ambiguous_identity') or
                         observed.get('score', 0) < .84)
            if uncertain:
                self.record.event('card_visual_uncertain', slot=i, visibility=observed['visibility'],
                                  score=observed.get('score'), alternatives=observed.get('alternatives', []),
                                  resolution='mouse_tooltip', identity=tooltip_identity)
            if visual_identity is not None and visual_identity != tooltip_identity:
                self.record.event('card_identity_divergence', slot=i, visual=visual_identity,
                                  tooltip=tooltip_identity, chosen='mouse_tooltip')
            observed['identity_source'] = ('mouse_tooltip' if uncertain or
                                           visual_identity != tooltip_identity else 'sprite_and_tooltip')
            observed['modifiers_source'] = 'mouse_tooltip'
            if blind in suit_blinds and (facts['nipe'] == suit_blinds[blind] or facts['enchant'] == 'ENCHANT_WILD'):
                facts['debuffed'] = facts['enchant'] != 'ENCHANT_STONE'
            if blind == 'the plant' and facts['royal'] and facts['enchant'] != 'ENCHANT_STONE':
                facts['debuffed'] = True
            # A named per-position override is explicitly recorded, never inferred from IDs.
            override = self.config.get('cards', {}).get(str(i+1), {})
            if override:
                self.record.event('manual_card_parameters', slot=i, fields=override)
                facts.update(override)
            self.record.event('card_facts_confirmed', slot=i, rank=facts['level'], suit=facts['nipe'],
                              displayed_chips=facts.get('displayed_chips'),
                              chip_candidates=facts.get('chip_candidates', []),
                              chip_source=facts.get('chip_source'),
                              chip_evidence=facts.get('chip_evidence'),
                              modeled_chip_total=facts.get('total_chips'),
                              identity_resolution=facts.get('identity_resolution'),
                              enchant=facts['enchant'], edit=facts['edit'], seal=facts['seal'],
                              debuffed=facts['debuffed'])
            card_fields = {key: facts[key] for key in
                           ('level', 'nipe', 'chips', 'enchant', 'edit', 'seal', 'royal', 'scored', 'debuffed')
                           if key in facts}
            cards.append(drs.Card(id=f'hand-{i}-{facts["level"]}-{facts["nipe"]}', **card_fields))
        reading['unresolved_card_slots'] = unresolved_card_slots
        count = counters['joker_count']['current']
        if len(reading['jokers']) != count:
            reading['jokers'] = joker_slots(image, count, reading['jokers'])
        jokers = []
        for i, match in enumerate(reading['jokers']):
            raw = self.hover(match['box'], f'joker-{i+1}')
            match['tooltip'] = raw
            try:
                title = joker_title(raw, catalog.JOKERS)
            except ValueError as error:
                if self.last_hover_image is None:
                    raise Unreadable(str(error)) from error
                detailed = tooltip_text(self.last_hover_image, thorough=True)
                self.record.event('joker_tooltip_retry', slot=i, fast=raw, detailed=detailed)
                raw = detailed
                match['tooltip'] = raw
                try:
                    title = joker_title(raw, catalog.JOKERS)
                except ValueError as detailed_error:
                    raise Unreadable(str(detailed_error)) from detailed_error
            sprite_name = match['name'] if match.get('status') == 'matched' else None
            if sprite_name and joker_title(sprite_name, catalog.JOKERS) != title:
                detailed = tooltip_text(self.last_hover_image, thorough=True)
                self.record.event('joker_tooltip_retry', slot=i, fast=raw, detailed=detailed,
                                  reason='identity_divergence')
                try:
                    detailed_title = joker_title(detailed, catalog.JOKERS)
                except ValueError:
                    pass
                else:
                    raw, title = detailed, detailed_title
                    match['tooltip'] = raw
                if sprite_name != title:
                    self.record.event('joker_identity_divergence', slot=i, sprite=sprite_name,
                                      tooltip=title, chosen='mouse_tooltip')
            match['sprite_name'] = sprite_name
            match['name'] = title
            match['status'] = 'matched'
            match['identity_source'] = 'mouse_tooltip' if sprite_name != title else 'sprite_and_tooltip'
            j = catalog.joker(match['name'], f'joker-{i}-{match["name"]}', count=len(reading['jokers']),
                              money=counters['money'], override=self.config.get('jokers', {}).get(match['name']))
            normalized_text = plain(raw)
            if match['name'] in ('Popcorn', 'Spare Trousers', 'Ice Cream'):
                ice_cream = match['name'] == 'Ice Cream'
                parser = (_ice_cream_chips if ice_cream else
                          _spare_trousers_mult if match['name'] == 'Spare Trousers' else _popcorn_mult)
                focused = (tooltip_chip_text(self.last_hover_image) if ice_cream else
                           tooltip_mult_text(self.last_hover_image,
                                             current=match['name'] == 'Spare Trousers'))
                self.record.event('joker_value_probe', slot=i, name=match['name'],
                                  fast=raw, focused=focused)
                source = 'focused_mouse_tooltip'
                try:
                    value = parser(focused)
                except Unreadable:
                    detailed = tooltip_text(self.last_hover_image, thorough=True)
                    self.record.event('joker_value_retry', slot=i, name=match['name'], detailed=detailed)
                    value = parser(raw+'\n'+detailed)
                    source = 'mouse_tooltip'
                if ice_cream:
                    j.amount = value
                else:
                    j.mult = value
                self.record.event('dynamic_joker_value', slot=i, name=match['name'],
                                  field='chips' if ice_cream else 'mult', value=value, source=source)
            if _joker_edition(normalized_text) == 'EDIT_NONE' and tooltip_has_side_panel(self.last_hover_image):
                detailed = tooltip_text(self.last_hover_image, thorough=True)
                self.record.event('joker_edition_retry', slot=i, name=match['name'],
                                  fast=raw, detailed=detailed)
                normalized_text += '\n'+plain(detailed)
            j.edit = _joker_edition(normalized_text)
            jokers.append(j)
            self.record.event('joker_observed', slot=i, name=match['name'],
                              identity_source=match['identity_source'], edit=j.edit,
                              resource_effect=catalog.OBSERVED_JOKERS.get(match['name']))
        if rules['forced_discard_count']:
            _validate_hook_scoring(cards, jokers)
            self.record.event('forced_discard_scoring', blind=blind,
                              scope='current play; held removal does not change supported scoring effects')
        if len(reading['consumables']) != counters['consumable_count']['current']:
            raise Unreadable('Not every consumable was identified')
        items, item_slots = [], []
        for i, match in enumerate(reading['consumables']):
            if match['status'] != 'matched':
                raise Unreadable('Ambiguous consumable: '+match['name'])
            mapped = catalog.item(match['name'], f'item-{i}-{match["name"]}')
            if match['name'] == 'Temperance':
                missing = catalog.missing_sale_values([j['name'] for j in reading['jokers']],
                                                      self.config.get('jokers', {}))
                if missing:
                    self.record.event('manual_consumable', name='Temperance',
                                      reason='Current joker sell values are unknown; supply config.jokers sell_value',
                                      unresolved_jokers=missing)
                    continue
            if mapped is None:
                self.record.event('manual_consumable', name=match['name'], effect=catalog.CONSUMABLES[match['name']]['effect'])
            else:
                items.append(mapped); item_slots.append(i)
        reading['item_slots'] = item_slots
        if self.levels is None or self.level_round != counters['round']:
            self.levels = self.hand_levels()
            self.level_round = counters['round']
        if unresolved_card_slots:
            deck = [drs.Card(f'deck-unread-{i}', 0, 0) for i in range(counters['deck_count']['current'])]
            self.record.event('deck_inspection_skipped', reason='Opaque face-down cards need recovery first')
        else:
            deck = self.deck(counters['deck_count']['current'])
        self.window.neutral()
        values = dict(target_score=reading['chips_missing'], money=counters['money'], hands=counters['hands_left'],
                      discard=counters['discards_left'], cards_in_hands_regular=counters['hand_count']['capacity'],
                      max_items=counters['consumable_count']['capacity'], poker_hands=self.levels,
                      lucky_money_denominator=15)
        values.update(self.config.get('state', {}))
        if required_play_count:
            if values.get('required_play_count', required_play_count) != required_play_count:
                raise Unreadable('Configured play count contradicts the observed boss rule')
            values['required_play_count'] = required_play_count
        state = drs.GameState(cards_in_hand=cards, jockers=jokers, items=items, deck=deck, **values)
        return reading, state


def joker_slots(image, count, matches):
    """Propose hover boxes from card extents/count; identity requires a tooltip."""
    if not 1 <= count <= 10:
        raise Unreadable('Joker count outside tooltip geometry profile')
    im = normalized(image)
    region = im[20:200, 365:980]
    columns = np.flatnonzero((region.min(2) > 160).sum(0) > 25)
    if len(columns) < 40:
        raise Unreadable('Joker card extents unresolved')
    left, right = int(columns[0])+365, int(columns[-1])+365
    step = (right-left-114)/(count-1) if count > 1 else 0
    if count > 1 and step < 40:
        raise Unreadable('Jokers too dense for tooltip fallback')
    scale_x, scale_y = image.shape[1]/1366, image.shape[0]/768
    boxes = [[(left+i*step)*scale_x, 25*scale_y,
              (left+i*step+114)*scale_x, 195*scale_y] for i in range(count)]
    slots = [dict(box=box, status='unresolved') for box in boxes]
    for match in matches:
        center = (match['box'][0]+match['box'][2])/2
        index = min(range(count), key=lambda i: abs(center-(boxes[i][0]+boxes[i][2])/2))
        if abs(center-(boxes[index][0]+boxes[index][2])/2) > 22*scale_x or slots[index]['status'] != 'unresolved':
            raise Unreadable('Joker extents/count contradict identified sprites')
        slots[index] = match
    return slots
