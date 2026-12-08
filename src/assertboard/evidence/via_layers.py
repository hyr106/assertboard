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
        if via.via_type == "NORMAL" and via.rule_name == "" and set(OUTER_LAYERS).issubset(self.active):
            return OUTER_LAYERS
        if via.via_type == "BLIND" and via.rule_name:
            return self.blind_rules.get(via.rule_name)
        return None

    def contact_layers(self, via: PcbVia) -> set[int] | None:
        span = self.drill_span(via)
        if span is None or via.unused_inner_layers is None:
            return None
        if span == OUTER_LAYERS:
            return self.active.difference(via.unused_inner_layers)
        if not self.ordered:
            return None
        first, last = sorted(self.ordered.index(endpoint) for endpoint in span)
        return set(self.ordered[first:last + 1]).difference(via.unused_inner_layers)


def load_via_layers(board: PcbBoard) -> ViaLayers:
    active = board.copper_layer_ids
    inner = active - set(OUTER_LAYERS)
    ordered = ()
    # The format stores the physical order in the sequence of enabled inner LAYER records.
    if (set(OUTER_LAYERS).issubset(active) and len(board.inner_copper_order) == len(inner)
            and set(board.inner_copper_order) == inner):
        ordered = (TOP_LAYER_ID, *board.inner_copper_order, BOTTOM_LAYER_ID)

    entries: dict[str, list[tuple[int, int] | None]] = {}
    incomplete = bool(board.parse_stats.bad_records)
    for key, rule in board.rules.items():
        if not key.startswith("BLIND:"):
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
