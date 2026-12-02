"""US net quantity statement (21 CFR 101.105), deterministic.

Kept out of the LLM on purpose: unit conversion and regulatory rounding are
exactly the kind of thing a model gets subtly wrong (21.16 -> "21.2 OZ" would
overstate the contents, which is not allowed).

Rules implemented:
  * convert grams to avoirdupois ounces (1 oz = 28.349523125 g, exact)
  * round DOWN to 1 decimal place, never up (no overstatement)
  * < 1 lb:        NET WT 12.3 OZ (350g)
  * 1 lb to < 4 lb: dual declaration NET WT 21.1 OZ (1 LB 5.1 OZ) 600g
  * >= 4 lb:       NET WT 4.4 LB (2kg)
"""
from __future__ import annotations

from decimal import ROUND_DOWN, Decimal

from pydantic import BaseModel

GRAMS_PER_OZ = Decimal("28.349523125")


class NetQuantity(BaseModel):
    grams: float
    ounces_exact: float
    ounces_declared: str  # rounded down, 1 dp
    statement: str
    rule: str


def _down(d: Decimal) -> Decimal:
    return d.quantize(Decimal("0.1"), rounding=ROUND_DOWN)


def _metric(grams: Decimal) -> str:
    if grams >= 1000:
        kg = (grams / 1000).normalize()
        return f"{kg}kg"
    return f"{grams.normalize():f}g"


def convert_net_quantity(grams: float) -> NetQuantity:
    if grams <= 0:
        raise ValueError("grams must be positive")
    g = Decimal(str(grams))
    oz = g / GRAMS_PER_OZ
    oz_d = _down(oz)
    if oz < 16:
        stmt = f"NET WT {oz_d} OZ ({_metric(g)})"
        rule = "Under 1 lb: ounces plus metric."
    elif oz < 64:
        lb = int(oz_d // 16)
        rem = _down(oz_d - 16 * lb)
        stmt = f"NET WT {oz_d} OZ ({lb} LB {rem} OZ) {_metric(g)}"
        rule = "1 lb to under 4 lb: total ounces AND pounds + ounces (dual declaration), plus metric."
    else:
        lb_d = _down(oz / 16)
        stmt = f"NET WT {lb_d} LB ({_metric(g)})"
        rule = "4 lb or more: pounds with decimal fraction, plus metric."
    return NetQuantity(grams=float(g), ounces_exact=round(float(oz), 3), ounces_declared=str(oz_d), statement=stmt, rule=rule)
