"""Parse passive component nominal values without guessing an electrical dimension."""

from __future__ import annotations

from decimal import Decimal
import re


_SCALE = {"": 0, "R": 0, "p": -12, "n": -9, "u": -6, "m": -3, "k": 3, "M": 6, "G": 9}
_UNIT = r"(?P<unit>Ω|ohms?|[fFhH])?"
_STANDARD = re.compile(r"(?P<number>[0-9]+(?:\.[0-9]+)?|\.[0-9]+)\s*(?P<prefix>[pnumkMG]?)\s*" + _UNIT)
_COMPACT = re.compile(r"(?P<whole>[0-9]*)(?P<prefix>[RpnumkMG])(?P<frac>[0-9]+)\s*" + _UNIT)


def nominal_si(value: str, unit: str) -> Decimal | None:
    """Return a nominal quantity in ohms, farads or henries."""
    if unit not in ("ohm", "F", "H"):
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip().replace("µ", "u").replace("μ", "u").replace("Ω", "Ω").replace("K", "k")
    value = re.sub(r"(?i:ohms?)", lambda m: m.group(0).lower(), value)
    if unit == "ohm":
        value = value.replace("r", "R")
    if unit == "ohm" and re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)R", value):
        return Decimal(value[:-1])
    match = _STANDARD.fullmatch(value)
    if match:
        number = match["number"]
    else:
        match = _COMPACT.fullmatch(value)
        if not match:
            return None
        number = f"{match['whole'] or '0'}.{match['frac']}"
    prefix = match["prefix"]
    suffix = match["unit"]
    dimension = "ohm" if suffix in {"Ω", "ohm", "ohms"} else (suffix or "").upper()
    if dimension and dimension != unit:
        return None
    if unit != "ohm" and (prefix == "R" or not dimension):
        return None
    try:
        return Decimal(number).scaleb(_SCALE[prefix])
    except (ArithmeticError, KeyError, ValueError):
        return None
