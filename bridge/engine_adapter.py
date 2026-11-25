"""Map only public Lua observations into Derisor's existing C FFI."""
from __future__ import annotations

import json
from copy import deepcopy
import math
import re
from pathlib import Path
import sys


class SnapshotError(ValueError):
    pass


POKER_HAND_SYMBOLS = {
    "High Card": "HIGH_CARD",
    "Pair": "PAIR",
    "Two Pair": "TWO_PAIR",
    "Three of a Kind": "THREE_OF_A_KIND",
    "Straight": "STRAIGHT",
    "Flush": "FLUSH",
    "Full House": "FULL_HOUSE",
    "Four of a Kind": "FOUR_OF_A_KIND",
    "Straight Flush": "STRAIGHT_FLUSH",
    "Royal Flush": "ROYAL_FLUSH",
    "Five of a Kind": "FIVE_OF_A_KIND",
    "Flush House": "FLUSH_HOUSE",
    "Flush Five": "FLUSH_FIVE",
}


def _catalogs(root: Path):
    try:
        jokers = json.loads((root / "human_data/jokers/jokers.json").read_text(encoding="utf-8"))
        consumables = json.loads((root / "human_data/consumables/consumables.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"não foi possível ler os catálogos públicos do Derisor: {exc}") from exc
    return ({entry["name"]: entry for entry in jokers},
            {entry["name"]: entry for rows in consumables.values() for entry in rows})


def _rank(card: dict) -> int:
    value = card.get("rank_id")
    if type(value) is not int or not 2 <= value <= 14:
        raise SnapshotError(f"rank sem mapeamento seguro para o motor C: {card.get('id')!r}")
    return value


def _mouth_forbidden(state):
    """Translate the publicly displayed locked type to existing C legality."""
    blind=state['blind']
    if blind.get('name')!='The Mouth' or blind.get('disabled'):
        return []
    count=state.get('hands_played')
    if type(count) is not int or count<0:
        raise SnapshotError('The Mouth requires the observed hands_played counter')
    if count==0:
        return []
    text=blind.get('debuff_text')
    match=re.search(r'\[([^\[\]]+)\]\s*$',text) if isinstance(text,str) else None
    required=match.group(1) if match else None
    if required not in POKER_HAND_SYMBOLS:
        raise SnapshotError('The Mouth: public locked hand type is missing or unsupported in blind.debuff_text')
    allowed={POKER_HAND_SYMBOLS[required]}
    if required in ('Royal Flush','Straight Flush'):
        allowed={'ROYAL_FLUSH','STRAIGHT_FLUSH'}
    return sorted(set(POKER_HAND_SYMBOLS.values())-allowed)


def _make_state(snapshot: dict, engine_root: Path, *, allow_hidden=False):
    sys.dont_write_bytecode = True
    if str(engine_root) not in sys.path:
        sys.path.insert(0, str(engine_root))
    try:
        import derrisor as drs
    except (ImportError, OSError) as exc:
        raise SnapshotError(f"não foi possível carregar a fachada FFI do Derisor: {exc}") from exc

    state = snapshot.get("state") or {}
    if not isinstance(state, dict):
        raise SnapshotError("state observado não é um objeto")
    if state.get("phase") != "SELECTING_HAND":
        raise SnapshotError("o motor C recebe decisões apenas durante SELECTING_HAND")
    joker_catalog, consumable_catalog = _catalogs(engine_root)
    # C's item enum uses this same stable suit order: Hearts, Clubs,
    # Diamonds, Spades. All four codes are explicit and independent of Lua IDs.
    suits = {"Hearts": 0, "Clubs": 1, "Diamonds": 2, "Spades": 3}
    enhancements = {
        "m_lucky": "ENCHANT_LUCKY", "m_bonus": "ENCHANT_BONUS",
        "m_mult": "ENCHANT_MULT", "m_wild": "ENCHANT_WILD",
        "m_glass": "ENCHANT_GLASS", "m_steel": "ENCHANT_STEEL",
        "m_stone": "ENCHANT_STONE", "m_gold": "ENCHANT_GOLD",
    }
    editions = {"foil": "EDIT_FOIL", "holo": "EDIT_HOLOGRAPHIC", "polychrome": "EDIT_POLYCHROME"}
    seals = {"Red": "SEAL_RED", "Gold": "SEAL_GOLD", "Blue": "SEAL_BLUE", "Purple": "SEAL_PURPLE"}

    def edition_from(value, *, joker=False):
        if value is None:
            return "EDIT_NONE"
        # Lua exposes edition.type ("foil", "negative") or a center key
        # ("e_holo", "e_polychrome"). Both identify the same public edition.
        key = value.removeprefix("e_") if isinstance(value, str) else None
        if key in editions:
            return editions[key]
        if joker and key == "negative":
            # Negative changes capacity, already observed in joker_limit.
            return "EDIT_NONE"
        kind = " de coringa" if joker else ""
        raise SnapshotError(f"edição{kind} sem suporte: {value!r}")

    def card_from(row: dict):
        if row.get("face_down") or row.get("hidden"):
            if allow_hidden:
                return drs.Card(id=row["id"],level=0,chips=0,nipe=255)
            raise SnapshotError(f"carta oculta não pode fornecer identidade ao motor C: {row.get('id')!r}")
        enhancement_key = row.get("enhancement_key")
        enhancement = enhancements.get(enhancement_key, "ENCHANT_NONE")
        if enhancement_key and enhancement == "ENCHANT_NONE":
            raise SnapshotError(f"aprimoramento sem mapeamento para o motor C: {enhancement_key!r}")
        stone = enhancement == "ENCHANT_STONE"
        properties = row.get("visible_properties", {})
        if not isinstance(properties, dict):
            raise SnapshotError(f"visible_properties inválido para {row.get('id')!r}")
        permanent = properties.get("perma_bonus", 0)
        if (type(permanent) not in (int, float) or not math.isfinite(permanent)
                or permanent < 0 or int(permanent) != permanent):
            raise SnapshotError(f"bônus permanente de fichas inválido para {row.get('id')!r}")
        if stone:
            rank = _rank(row) if row.get("rank_id") is not None or row.get("rank") is not None else 2
            suit = suits.get(row.get("suit"), 255)
            chips = int(permanent)
        else:
            rank = _rank(row)
            suit = suits.get(row.get("suit"))
            if suit is None:
                raise SnapshotError(f"naipe sem mapeamento para o motor C: {row.get('suit')!r}")
            chips = (11 if rank == 14 else 10 if rank > 10 else rank) + int(permanent)

        edition = edition_from(row.get("edition_key"))
        seal_name = row.get("seal")
        seal = seals.get(seal_name, "SEAL_NONE")
        if seal_name and seal == "SEAL_NONE":
            raise SnapshotError(f"selo sem mapeamento para o motor C: {seal_name!r}")
        debuffed = row.get("debuffed", False)
        if type(debuffed) is not bool:
            raise SnapshotError(f"debuff inválido para {row.get('id')!r}")
        return drs.Card(
            id=row["id"], level=rank, chips=chips, nipe=suit,
            enchant=enhancement, edit=edition, seal=seal,
            royal=bool(row.get("royal")), scored=False, debuffed=debuffed,
        )

    hand_rows = state.get("hand")
    if not isinstance(hand_rows, list) or not hand_rows or any(not isinstance(row, dict) for row in hand_rows):
        raise SnapshotError("a mão observada está vazia")
    hand = [card_from(row) for row in hand_rows]
    poker_hands = state.get("poker_hand_levels")
    required_levels = set(POKER_HAND_SYMBOLS) - {"Royal Flush"}
    if (not isinstance(poker_hands, dict) or not required_levels <= set(poker_hands)
            or any(type(value) is not int or value < 1 for key, value in poker_hands.items()
                   if key in POKER_HAND_SYMBOLS)):
        raise SnapshotError("poker_hand_levels observado está incompleto ou inválido")
    blind = state.get("blind") or {}
    if not isinstance(blind, dict):
        raise SnapshotError("blind observado não é um objeto")
    blind_name = blind.get("name")
    if not isinstance(blind_name, str) or not blind_name:
        raise SnapshotError("nome público da blind ausente")
    unmodeled = {
        "The Ox": "zerar dinheiro conforme o histórico de mãos",
        "The Eye": "histórico de tipos de mãos já jogados",
        "Amber Acorn": "ordem/identidade ocultas dos coringas",
    }
    if not blind.get("disabled") and blind_name in unmodeled:
        raise SnapshotError(f"{blind_name}: o contrato C ainda não representa {unmodeled[blind_name]}")
    leaf_active=blind_name=='Verdant Leaf' and not blind.get('disabled')
    sale_allowed=set()
    if leaf_active:
        if state.get('joker_sale_schema_version')!=1:
            raise SnapshotError('Verdant Leaf: salve e reabra Balatro para carregar a venda de coringas durante a blind')
        for entry in snapshot.get('actions_available',[]):
            if entry.get('type')=='sell_item':
                for value in entry.get('parameters',{}).get('id',{}).get('item_ids',[]):
                    identity=value.get('id') if isinstance(value,dict) else value
                    if isinstance(identity,str):sale_allowed.add(identity)
    if state.get("deck_key") == "b_plasma" or state.get("deck_name") == "Plasma Deck":
        raise SnapshotError("Plasma Deck: balanceamento final de Chips/Mult ainda não representado no contrato C")
    if blind.get("block_play"):
        raise SnapshotError("a blind está bloqueando a jogada atual")
    target, current_score = blind.get("target_score"), blind.get("score")
    if (type(target) not in (int, float) or not math.isfinite(target) or target <= 0
            or type(current_score) not in (int, float) or not math.isfinite(current_score)
            or current_score < 0):
        raise SnapshotError("pontuação atual ou alvo da blind não é um número válido")
    remaining_score = max(0, float(target) - float(current_score))
    deck_count = state.get("deck_count")
    if type(deck_count) is not int or deck_count < 0:
        raise SnapshotError("deck_count observado não é um inteiro não negativo")

    def counter(name, default=None):
        value = state.get(name, default)
        if type(value) is not int or (name != "money" and value < 0):
            raise SnapshotError(f"{name} observado não é um inteiro válido")
        return value

    remaining_deck = []
    histogram = state.get("remaining_deck_counts")
    if histogram is not None:
        if not isinstance(histogram, list):
            raise SnapshotError("remaining_deck_counts não é uma lista pública de contagens")
        seen = set()
        for entry in histogram:
            if (not isinstance(entry, dict) or not {"rank_id", "suit", "count"} <= set(entry)
                    or set(entry) - {"rank_id", "suit", "count", "stone_count"}):
                raise SnapshotError("histograma do baralho contém campos incompatíveis ou informação ordenada")
            rank, suit, count = entry["rank_id"], suits.get(entry["suit"]), entry["count"]
            stones = entry.get("stone_count", 0)
            if (type(rank) is not int or not 2 <= rank <= 14 or suit is None
                    or type(count) is not int or count <= 0 or (rank, suit) in seen
                    or type(stones) is not int or stones < 0 or stones > count):
                raise SnapshotError("contagem inválida ou duplicada no histograma público do baralho")
            seen.add((rank, suit))
            if len(remaining_deck) + count > deck_count:
                raise SnapshotError("histograma excede deck_count")
            for i in range(count):
                remaining_deck.append(drs.Card(f"public-count-{len(remaining_deck)}",
                    level=rank, chips=0 if i>=count-stones else 11 if rank==14 else min(rank,10), nipe=suit,
                    enchant="ENCHANT_STONE" if i >= count - stones else "ENCHANT_NONE"))
        if not blind.get('disabled'):
            suit_rule={'The Head':0,'The Club':1,'The Window':2,'The Goad':3}.get(blind_name)
            for card in remaining_deck:
                if card.enchant!='ENCHANT_STONE' and (card.nipe==suit_rule or blind_name=='The Plant' and 11<=card.level<=13):card.debuffed=True
        if len(remaining_deck) != deck_count:
            raise SnapshotError("histograma público não corresponde a deck_count")
    else:
        remaining_deck = [drs.Card(f"deck-unknown-{i}", level=0, chips=0) for i in range(deck_count)]

    joker_rows = state.get("jokers") or []
    if not isinstance(joker_rows, list) or any(not isinstance(row, dict) for row in joker_rows):
        raise SnapshotError("jokers observado não é uma lista de objetos")

    def sell_value(row):
        value = row.get("sell_value", 0)
        if type(value) is not int or value < 0:
            raise SnapshotError(f"valor de venda observado inválido: {row.get('id')!r}")
        return value

    def joker_effect_fields(index: int) -> dict:
        row = joker_rows[index]
        name = row.get("name")
        debuffed = row.get("debuffed", False)
        if type(debuffed) is not bool:
            raise SnapshotError(f"debuff inválido para Joker {name!r}")
        if debuffed:
            return {"effect": "JOCKER_NONE"}

        catalog_row = joker_catalog.get(name)
        spec = (catalog_row or {}).get("pairplay", {}).get("jocker")
        if not isinstance(spec, dict):
            from Buyer.model import bridge_joker_fields
            current = bridge_joker_fields(row, state)
            if current is not None:
                return current
            raise SnapshotError(f"joker fora do subconjunto do motor C: {name!r}")
        for key, expected in catalog_row.get("pairplay", {}).get("api_required_state", {}).items():
            if state.get(key) != expected:
                raise SnapshotError(f"{name}: a API precisa informar {key}={expected!r}; "
                                    "reabra o jogo para carregar a ponte Lua atualizada")
        fields = dict(spec)
        ranks = fields.pop("ranks", None)
        if ranks is not None:
            if (not isinstance(ranks, list) or any(type(rank) is not int or not 2 <= rank <= 14 for rank in ranks)
                    or len(ranks) != len(set(ranks))):
                raise SnapshotError(f"ranks inválidos no catálogo para {name!r}")
            fields["rank_mask"] = sum(1 << rank for rank in ranks)
        properties = row.get("visible_properties") or {}
        if not isinstance(properties, dict):
            raise SnapshotError(f"visible_properties inválido para Joker {name!r}")
        for field, path in catalog_row.get("pairplay", {}).get("api_fields", {}).items():
            value = properties
            for key in path:
                value = value.get(key) if isinstance(value, dict) else None
            if (type(value) not in (int, float) or not math.isfinite(value) or value < 0
                    or (field == "xmult" and value == 0)):
                raise SnapshotError(f"valor atual {field} de {name} não está disponível ou é inválido na API")
            fields[field] = value
        return fields

    jockers = []
    for index, row in enumerate(joker_rows):
        if row.get("face_down") or row.get("hidden"):
            raise SnapshotError("coringa oculto: identidade e ordem não podem ser usadas pelo motor C")
        fields = joker_effect_fields(index)
        debuffed = row.get("debuffed", False)
        if debuffed:
            fields = {"effect": "JOCKER_NONE"}
        edition = edition_from(row.get("edition_key"), joker=True)
        fields.update({"id": row["id"], "sell_value": sell_value(row),
                       "eternal": bool(row.get("eternal")),
                       "edit": "EDIT_NONE" if debuffed else edition})
        jockers.append(drs.Jocker(**fields))

    held_effects = {"JOCKER_HELD_LEVEL_MULT", "JOCKER_HELD_LEVEL_XMULT",
                    "JOCKER_HELD_RETRIGGER", "JOCKER_RAISED_FIST", "JOCKER_BLACKBOARD_XMULT"}
    if (blind_name == "The Hook" and not blind.get("disabled") and
            (any(c.enchant in ("ENCHANT_STEEL", "ENCHANT_GOLD") for c in hand)
             or any(j.effect in held_effects for j in jockers))):
        raise SnapshotError("The Hook: remoção aleatória antes da pontuação torna os efeitos retidos não suportados")

    items = []
    consumables = state.get("consumables") or []
    if not isinstance(consumables, list) or any(not isinstance(row, dict) for row in consumables):
        raise SnapshotError("consumables observado não é uma lista de objetos")
    for row in consumables:
        name = row.get("name")
        catalog_row = consumable_catalog.get(name)
        spec = (catalog_row or {}).get("pairplay", {}).get("item")
        if not isinstance(spec, dict):
            if catalog_row is None:
                raise SnapshotError(f"consumível desconhecido: {name!r}")
            # Retain its occupied slot without inventing a use or score effect.
            spec={"effect":"ITEM_UNMODELED"}
        if spec.get('effect') in ('ITEM_GENERATE_TAROT','ITEM_GENERATE_PLANET','ITEM_RANDOM_EDITION') and 'actions_available' in snapshot:
            usable={r.get('id') if isinstance(r,dict) else r for entry in snapshot.get('actions_available',[]) if entry.get('type')=='use_consumable' for r in entry.get('parameters',{}).get('id',{}).get('item_ids',[])}
            if row['id'] not in usable:spec={'effect':'ITEM_UNMODELED'}
        items.append(drs.Item(id=row["id"], sell_value=sell_value(row),
                                    eternal=bool(row.get("eternal")), **spec))
    if blind_name == "The Arm" and not blind.get("disabled"):
        # debuff_hand lowers the played type before Space Joker/scoring.
        # This is a one-action projection; reobserve levels after the action.
        if any(item.effect == "ITEM_PLANET" for item in items):
            raise SnapshotError("The Arm: Planet preparation needs a post-use snapshot before scoring")
        poker_hands = {name: max(1, level - 1) for name, level in poker_hands.items()}
    if any(v.get("id") == "v_observatory" for v in state.get("vouchers", []) if isinstance(v, dict)):
        if any(item.effect == "ITEM_PLANET" for item in items):
            raise SnapshotError("Observatory: xMult dos planetas mantidos não está representado no contrato C")

    if leaf_active:
        # This native flag constrains sales only. No unadvertised sale may
        # enter the preparation search, even if the card is not Eternal.
        for j in jockers:j.eternal=j.eternal or j.id not in sale_allowed
    required_slots=[]
    if blind_name=='Cerulean Bell' and not blind.get('disabled'):
        _validate_cerulean_bell_selection(state,None)
        required_slots=[next(i for i,r in enumerate(hand_rows) if r['id']==state['selected_cards'][0])]
    game = drs.GameState(
        required_card_slots=required_slots,
        replacement_draw_count=3 if blind_name == "The Serpent" and not blind.get("disabled") else 0,
        played_card_cost=1 if blind_name=='The Tooth' and not blind.get('disabled') else 0,
        target_score=remaining_score, cards_in_hand=hand,
        hand_type_commitment=blind_name=="The Mouth" and not blind.get("disabled"),
        money=counter("money"), hands=counter("hands_left"),
        discard=counter("discards_left"),
        cards_in_hands_regular=counter("hand_limit", 8),
        max_items=counter("consumable_limit", 2),
        tarot_usage=(counter("tarot_usage") if state.get("tarot_usage_scope") == "run"
                     else counter("tarot_usage", 0)),
        jockers=jockers, items=items,
        poker_hands={POKER_HAND_SYMBOLS[key]: int(value) for key, value in poker_hands.items()
                     if key in POKER_HAND_SYMBOLS and type(value) is int and value >= 1},
        deck=remaining_deck,
        required_play_count=0 if blind.get("disabled") else counter("required_play_count", 0),
        max_jokers=counter("joker_limit", 5),
        forbidden_hands=_mouth_forbidden(state),
        lucky_money_denominator=15,
        joker_sale_clears_debuff=bool(leaf_active),
        halve_hand_base=blind_name == "The Flint" and not bool(blind.get("disabled")),
        # Deck identities come only from public unordered counts.
    )
    if "ROYAL_FLUSH" not in game.poker_hands:
        game.poker_hands["ROYAL_FLUSH"] = game.poker_hands.get("STRAIGHT_FLUSH", 1)
    return drs, game, hand_rows, consumables


def _validate_cerulean_bell_selection(state: dict, bridge_action: dict | None) -> None:
    blind = state.get("blind") or {}
    if not isinstance(blind, dict) or blind.get("name") != "Cerulean Bell" or blind.get("disabled"):
        return

    selected = state.get("selected_cards")
    if (not isinstance(selected, list) or len(selected) != 1
            or not isinstance(selected[0], str) or not selected[0]):
        raise SnapshotError("Cerulean Bell: não foi possível identificar exatamente uma carta forçada no snapshot")
    hand = state.get("hand") or []
    hand_ids = {row.get("id") for row in hand if isinstance(row, dict)}
    forced_id = selected[0]
    if forced_id not in hand_ids:
        raise SnapshotError("Cerulean Bell: a carta selecionada não pertence mais à mão observada")

    if not isinstance(bridge_action, dict) or bridge_action.get("type") not in ("play_cards", "discard_cards"):
        return
    action_cards = bridge_action.get("cards")
    if not isinstance(action_cards, list) or forced_id not in action_cards:
        raise SnapshotError(f"Cerulean Bell: a ação {bridge_action.get('type')} não inclui a carta forçada {forced_id!r}")


def choose(snapshot: dict, engine_root: Path, *, fewest_cards: bool = False,
           allow_discard: bool = True) -> dict:
    state = snapshot.get("state") or {}
    rows = state.get("hand") if isinstance(state, dict) else None
    valid_rows = isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
    hidden = [row for row in rows if row.get("face_down") or row.get("hidden")] if valid_rows else []
    observed = snapshot
    visibility = state.get("visibility")
    if visibility is not None and not isinstance(visibility,dict):
        raise SnapshotError("visibility observado não é um objeto")
    belief_mode = bool(hidden) and (visibility or {}).get("schema_version") == 1
    if hidden:
        # Execute only native choices among visible cards. Do not correlate
        # hidden IDs with past observations or subtract a draw-pile histogram.
        private_fields = ("rank_id","rank","suit","chips","enhancement_key","edition_key","seal","visible_properties")
        if any(any(row.get(key) is not None for key in private_fields) for row in hidden):
            raise SnapshotError("carta oculta contém identidade/propriedades que não podem ser usadas")
        observed = deepcopy(snapshot)
        if not belief_mode:
            observed["state"]["hand"] = [row for row in state.get("hand",[]) if not row.get("face_down") and not row.get("hidden")]
        observed["state"].pop("remaining_deck_counts",None)
        if not observed["state"]["hand"]:
            raise SnapshotError("mão sem cartas visíveis: nenhuma jogada determinada pelo contrato atual")
    drs, game, hand_rows, consumables = _make_state(observed, engine_root,allow_hidden=belief_mode)
    if hidden and not belief_mode:
        # These effects can get WORSE when an omitted held card is restored.
        # Other supported held effects must be nonnegative/multipliers >= 1.
        unsafe = {"JOCKER_RAISED_FIST","JOCKER_BLACKBOARD_XMULT"}
        if any(j.effect in unsafe or (j.effect == "JOCKER_HELD_LEVEL_MULT" and j.amount < 0)
                or (j.effect == "JOCKER_HELD_LEVEL_XMULT" and j.amount < 1) for j in game.jockers):
            raise SnapshotError("carta oculta impede limitar os efeitos das cartas retidas nesta configuração")
    if belief_mode:
        from pairplay.hidden import public_belief,flip_probabilities
        try:
            game.belief,model=public_belief(observed,engine_root,drs)
            result=drs.decide_hidden(game,fewest_cards=fewest_cards)
            result["uncertainty"]["public_model"]=model
            result["uncertainty"]["next_draw_face_down_probability"]=flip_probabilities(observed,game.belief,engine_root)
            result["uncertainty"]["discard_policy"]="normal native discard policy resumes when identities are observed"
        except (ValueError,TypeError,drs.Error) as error:
            raise SnapshotError(str(error)) from error
    else:
        result = drs.decide_blind(game, fewest_cards=fewest_cards, allow_discard=allow_discard and not hidden)
    if hidden and not belief_mode:
        stats = result["evaluation"]
        # Do not spend a hand that fails even the native per-hand score budget.
        # No hidden identity is assigned to make this check pass.
        if result["action"]["type"] != "PLAY_CARDS" or math.floor(stats["minimum_score"])*game.hands < game.target_score:
            raise SnapshotError("cartas visíveis insuficientes para a meta por mão; identidade oculta continua desconhecida")
        for key in ("expected_score","expected_awarded_score","maximum_score","expected_money","held_queens"):
            stats["visible_cards_"+key] = stats[key]
            stats[key] = None
        stats["score_components_scope"] = "visible_cards_only; minimum_score_is_a_lower_bound"
        result["evaluation_scope"] = "visible_cards_only_lower_bound"
        result["win_probability_scope"] = "lower_bound_from_visible_cards"
    action = result.get("action")
    if not isinstance(action, dict):
        raise SnapshotError("o motor C não retornou uma ação imediata")
    kind = action.get("type")
    bridge_action = None
    if kind in ("PLAY_CARDS", "DISCARD_CARDS"):
        targets = action.get("targets")
        if not isinstance(targets, list) or not targets:
            raise SnapshotError("a ação do motor C não contém cartas-alvo")
        ids = []
        for target in targets:
            slot = target.get("slot") if isinstance(target, dict) else None
            if type(slot) is not int or not 0 <= slot < len(hand_rows):
                raise SnapshotError("a ação do motor C referencia um slot de mão inválido")
            if target.get("id") != hand_rows[slot].get("id"):
                raise SnapshotError("a ação do motor C referencia um ID de carta desatualizado")
            if target["id"] in ids:
                raise SnapshotError("a ação do motor C duplica uma carta-alvo")
            ids.append(target["id"])
        if (kind == 'PLAY_CARDS' and state.get('play_order_schema_version') != 1
                and [r['slot'] for r in targets] != sorted(r['slot'] for r in targets)):
            raise SnapshotError('a ordem de pontuação exige a ponte Lua atualizada; salve e reabra Balatro')
        bridge_action = {"type": "play_cards" if kind == "PLAY_CARDS" else "discard_cards", "cards": ids}
    elif kind in ("USE_CONSUMABLE", "USE_PLANET"):
        slot = action.get("slot")
        if type(slot) is not int or not 0 <= slot < len(consumables):
            raise SnapshotError("a ação do motor C referencia um slot de consumível inválido")
        if action.get("id") != consumables[slot].get("id"):
            raise SnapshotError("a ação do motor C referencia um consumível desatualizado")
        cards = []
        for target in action.get("targets", []):
            at = target.get("slot") if isinstance(target, dict) else None
            if (type(at) is not int or not 0 <= at < len(hand_rows)
                    or target.get("id") != hand_rows[at].get("id") or target["id"] in cards):
                raise SnapshotError("alvo de consumível inválido ou desatualizado")
            cards.append(target["id"])
        bridge_action = {"type": "use_consumable", "id": action["id"], "cards": cards}
    elif kind == 'SELL_JOKER':
        slot=action.get('slot');rows=state.get('jokers') or []
        if (type(slot) is not int or not 0<=slot<len(rows) or action.get('id')!=rows[slot].get('id')
                or rows[slot].get('eternal') or game.jockers[slot].eternal):
            raise SnapshotError('venda nativa referencia um coringa indisponível ou protegido')
        bridge_action={'type':'sell_item','id':action['id']}
    elif kind == "REORDER_JOKERS":
        rows = state.get("jokers") or []
        order = action.get("order")
        if not isinstance(order, list) or len(order) != len(rows):
            raise SnapshotError("reordenação incompleta de coringas")
        ids = []
        for target in order:
            at = target.get("slot") if isinstance(target, dict) else None
            if (type(at) is not int or not 0 <= at < len(rows)
                    or target.get("id") != rows[at].get("id") or target["id"] in ids):
                raise SnapshotError("reordenação contém coringa inválido, duplicado ou desatualizado")
            ids.append(target["id"])
        bridge_action = {"type": "reorder_jokers", "order": ids}
    else:
        raise SnapshotError(f"ação do motor C sem tradução segura para a ponte: {kind!r}")
    _validate_cerulean_bell_selection(state, bridge_action)
    if hidden and not belief_mode:
        original_slots = {row["id"]:i for i,row in enumerate(state["hand"])}
        mapping = {i:original_slots[row["id"]] for i,row in enumerate(hand_rows)}
        for target in result["action"].get("targets",[]):
            target["slot"] = mapping[target["slot"]]
        for field in ("play_slots","scored_card_slots"):
            result["evaluation"][field] = [mapping[i] for i in result["evaluation"].get(field,[])]
        result["decision_context"]["visible_hand_cards"] = len(hand_rows)
        result["decision_context"]["hidden_hand_cards"] = len(hidden)
    result.setdefault('decision_context',{})['hand_type_commitment']=game.hand_type_commitment
    result['decision_context']['replacement_draw_count']=game.replacement_draw_count
    if kind in ('USE_CONSUMABLE','USE_PLANET') and game.items[action['slot']].effect in ('ITEM_GENERATE_TAROT','ITEM_GENERATE_PLANET','ITEM_RANDOM_EDITION'):
        result['evaluation_scope']='known_effects_before_random_outcome'
        result['random_outcome_requires_observation']=True
    result['consumable_coverage']={'held_without_native_effect':[row['name'] for row,item in zip(consumables,game.items) if item.effect=='ITEM_UNMODELED']}
    return {**result, "bridge_action": bridge_action,
            "information_boundary": {"draw_pile_cards_read": False, "rng_or_seed_read": False,
                "public_deck_histogram_read": observed["state"].get("remaining_deck_counts") is not None,
                "hidden_card_identities_read": False, "hidden_cards_withheld": len(hidden),
                "public_full_deck_multiset_read": belief_mode,
                "known_face_up_unavailable_counts_read": belief_mode}}
