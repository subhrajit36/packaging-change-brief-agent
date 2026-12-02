from pathlib import Path

import pytest

from backend.netqty import convert_net_quantity
from backend.parser import parse_artwork

ART = Path(__file__).resolve().parents[1] / "data" / "artwork.pdf"


@pytest.fixture(scope="module")
def art():
    return parse_artwork(ART)


def test_curved_text_is_deduplicated_and_joined(art):
    # the front arc is drawn 5x (fill + strokes) one glyph at a time
    arcs = [e for e in art.elements if e.text == "PACKED WITH GOODNESS"]
    assert [e.panel for e in arcs] == ["front", "back"] or sorted(e.panel for e in arcs) == ["back", "front"]
    granola = [e for e in art.elements if e.text == "GRANOLA"]
    assert len(granola) == 3  # front wordmark, back wordmark, "Produced by" lockup


def test_letter_spaced_text_collapsed(art):
    texts = {e.text for e in art.elements}
    assert "PACKAGING POWERED BY" in texts


def test_guide_text_dropped(art):
    texts = {e.text for e in art.elements}
    for guide in ("Front panel", "Principal Display Panel", "Copy free", "gl1", "Orientation"):
        assert guide not in texts
    assert "Back panel" in art.dropped


def test_hidden_eu_table_flagged(art):
    hidden = [e for e in art.elements if e.hidden]
    assert len(hidden) == 1 and hidden[0].id == "left.eu_nutrition_hidden"
    assert "Typical Values per 100g" in hidden[0].text


def test_key_elements_located(art):
    el = {e.id: e for e in art.elements}
    assert el["back.net_weight"].text == "480g"
    assert el["back.tagline"].text == "Start tapping, swishing & shaking your tail fins!"
    assert len(el["back.tagline"].lines) == 3
    assert "Honey (1%)" in el["back.ingredients"].text
    assert el["left.nutrition_facts.added_sugars"].text == "Incl. 0g Added Sugars 0%"
    assert el["front.berry_crunch_badge"].panel == "front"


@pytest.mark.parametrize(
    "grams,expected",
    [
        (600, "NET WT 21.1 OZ (1 LB 5.1 OZ) 600g"),  # 21.164 oz -> rounded DOWN
        (480, "NET WT 16.9 OZ (1 LB 0.9 OZ) 480g"),  # 16.93 oz is already over 1 lb
        (350, "NET WT 12.3 OZ (350g)"),
        (2000, "NET WT 4.4 LB (2kg)"),
    ],
)
def test_net_quantity(grams, expected):
    assert convert_net_quantity(grams).statement == expected


def test_net_quantity_never_rounds_up():
    # 21.164 oz must never be declared as 21.2
    assert convert_net_quantity(600).ounces_declared == "21.1"
