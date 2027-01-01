"""Resolve the physical drill span and copper contact layers from the PCB source."""

from __future__ import annotations

from dataclasses import dataclass

from ..intent_params import layer_span
from .pcb import BOTTOM_LAYER_ID, TOP_LAYER_ID, PcbBoard, PcbVia

OUTER_LAYERS = (TOP_LAYER_ID, BOTTOM_LAYER_ID)


@dataclass
class ViaLayers:
    active: set[int]
    ordered: tuple[int, ...]
    blind_rules: dict[str, tuple[int, int]]

    def drill_span(self, via: PcbVia) -> tuple[int, int] | None:
        via_type = getattr(via, "via_type", None)
        rule_name = getattr(via, "rule_name", None)
        if via_type == "NORMAL" and rule_name == "" and set(OUTER_LAYERS).issubset(self.active):
            return OUTER_LAYERS
        if via_type == "BLIND" and isinstance(rule_name, str) and rule_name:
            return self.blind_rules.get(rule_name)
        return None

    def contact_layers(self, via: PcbVia) -> set[int] | None:
        span = self.drill_span(via)
        unused_raw = getattr(via, "unused_inner_layers", None)
        if span is None or unused_raw is None:
            return None
        if not isinstance(unused_raw, (list, tuple, set, frozenset)):
            return None
        if any(type(layer) is not int or layer <= 0 for layer in unused_raw):
            return None
        unused = set(unused_raw)
        if span == OUTER_LAYERS:
            return self.active.difference(unused)
        if not self.ordered:
            return None
        try:
            first, last = sorted(self.ordered.index(endpoint) for endpoint in span)
        except (TypeError, ValueError):
            return None
        return set(self.ordered[first:last + 1]).difference(unused)


def load_via_layers(board: PcbBoard) -> ViaLayers:
    raw_active = getattr(board, "copper_layer_ids", None)
    if isinstance(raw_active, (list, tuple, set, frozenset)) and all(
        type(layer) is int and layer > 0 for layer in raw_active
    ):
        active = set(raw_active)
    else:
        active = set()
    inner = active - set(OUTER_LAYERS)
    ordered = ()
    raw_order = getattr(board, "inner_copper_order", None)
    if raw_order is None:
        raw_order = ()
    # The format stores the physical order in the sequence of enabled inner LAYER records.
    if (
        isinstance(raw_order, (list, tuple))
        and all(type(layer) is int and layer > 0 for layer in raw_order)
        and set(OUTER_LAYERS).issubset(active)
        and len(raw_order) == len(inner)
        and set(raw_order) == inner
    ):
        ordered = (TOP_LAYER_ID, *raw_order, BOTTOM_LAYER_ID)

    entries: dict[str, list[tuple[int, int] | None]] = {}
    parse_stats = getattr(board, "parse_stats", None)
    bad_records = (
        parse_stats.get("bad_records", 0)
        if isinstance(parse_stats, dict)
        else getattr(parse_stats, "bad_records", 0)
    )
    incomplete = bool(bad_records)
    rules_raw = getattr(board, "rules", None)
    if not isinstance(rules_raw, dict):
        incomplete = True
        rules_raw = {}
    for key, rule in rules_raw.items():
        if not isinstance(key, str) or not key.startswith("BLIND:"):
            continue
        if not isinstance(rule, dict):
            incomplete = True
            continue
        context = rule.get("ruleContext")
        blinds = context.get("blinds") if isinstance(context, dict) else None
        rows = blinds.get("content") if isinstance(blinds, dict) else None
        if not isinstance(rows, list):
            incomplete = True
            continue
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                incomplete = True
                continue
            span = layer_span([row.get("staLayerId"), row.get("endLayerId")])
            entries.setdefault(row["name"], []).append(span)
    rules = {
        name: values[0] for name, values in entries.items()
        if len(values) == 1 and values[0] is not None and set(values[0]).issubset(active)
    } if not incomplete else {}
    return ViaLayers(active, ordered, rules)
