"""Bounded arithmetic for user-authored strategy formulas."""
import math
import operator

OPERATORS = {"+": (2, operator.add), "-": (2, operator.sub), "*": (2, operator.mul),
             "/": (2, operator.truediv), "min": (2, min), "max": (2, max),
             "clamp": (3, lambda value, low, high: max(low, min(high, value))),
             "<": (2, operator.lt), ">": (2, operator.gt), ">=": (2, operator.ge),
             "<=": (2, operator.le), "==": (2, operator.eq), "if": (3, None)}


def validate_formulas(formulas, fields):
    if not isinstance(formulas, dict) or len(formulas) > 64:
        raise ValueError("Use até 64 fórmulas nomeadas.")
    if any(not isinstance(name, str) or not name.strip() or len(name) > 64 for name in formulas):
        raise ValueError("Nome de fórmula inválido.")
    for name, tree in formulas.items():
        remaining = 256

        def visit(node, stack, depth):
            nonlocal remaining
            remaining -= 1
            if remaining < 0 or depth > 16:
                raise ValueError(f"Fórmula excede o limite de avaliação: {name}")
            if type(node) in (int, float) and -1e12 <= node <= 1e12:
                return
            if not isinstance(node, dict):
                raise ValueError(f"Operando inválido na fórmula {name}.")
            if set(node) == {"field"} and isinstance(node["field"], str) and node["field"] in fields:
                return
            if set(node) == {"formula"} and isinstance(node["formula"], str):
                ref = node["formula"]
                if ref not in formulas or ref in stack:
                    raise ValueError(f"Referência ausente ou circular na fórmula {name}.")
                visit(formulas[ref], stack | {ref}, depth + 1)
                return
            if set(node) == {"op", "args"} and isinstance(node["op"], str) and node["op"] in OPERATORS:
                args = node["args"]
                if isinstance(args, list) and len(args) == OPERATORS[node["op"]][0]:
                    for child in args:
                        visit(child, stack, depth + 1)
                    return
            raise ValueError(f"Expressão inválida na fórmula {name}.")
        visit(tree, {name}, 0)


def evaluate(name, formulas, facts):
    def resolve(node):
        if type(node) in (int, float):
            return node
        if "field" in node:
            return facts[node["field"]]
        if "formula" in node:
            return resolve(formulas[node["formula"]])
        if node["op"] == "if":
            condition, yes, no = node["args"]
            return resolve(yes if resolve(condition) else no)
        return OPERATORS[node["op"]][1](*(resolve(arg) for arg in node["args"]))
    try:
        value = resolve(formulas[name])
        return value if math.isfinite(value) and abs(value) <= 1e12 else None
    except (KeyError, TypeError, ArithmeticError):
        return None
