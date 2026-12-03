"""The validator is the 'incorrect AI output' defence: test it directly."""
from datetime import datetime, timezone

import pytest

from backend import config
from backend.brief import upsert_row
from backend.context import Context
from backend.models import SessionState


@pytest.fixture()
def env():
    email = config.SAMPLE_EMAIL.read_text(encoding="utf-8")
    st = SessionState(id="t", created_at=datetime.now(timezone.utc).isoformat(), email=email,
                      artwork_path=str(config.SAMPLE_ARTWORK), spec_path=str(config.SAMPLE_SPEC))
    return st, Context.load(st.artwork_path, st.spec_path, email)


def propose(st, ctx, **kw):
    base = dict(reason="r", source="s", origin="agent", confidence="high")
    return upsert_row(st, ctx, **{**base, **kw})[0]


def test_verbatim_value_is_verified(env):
    st, ctx = env
    r = propose(st, ctx, element_id="back.net_weight", current_value="480g", new_value="600g")
    assert r.verification == "VERIFIED"
    assert r.status == "needs_review"  # agent-origin rows always need review


def test_hallucinated_value_is_unverified_with_hint(env):
    st, ctx = env
    r = propose(st, ctx, element_id="back.ingredients", current_value="Honey (9%)", new_value="Date Syrup")
    assert r.verification == "UNVERIFIED"
    assert "Honey (1%)" in r.verification_note  # tells the agent what is really there


def test_wrong_element_points_to_right_one(env):
    st, ctx = env
    r = propose(st, ctx, element_id="back.storage", current_value="your tail fins!", new_value="x")
    assert r.verification == "UNVERIFIED" and "back.tagline" in r.verification_note


def test_invented_nutrition_number_flagged(env):
    st, ctx = env
    r = propose(st, ctx, element_id="left.nutrition_facts.calories", current_value="Calories 166", new_value="Calories 172")
    assert any("fabrication" in w for w in r.warnings)


def test_barcode_checked_against_sheet(env):
    st, ctx = env
    r = propose(st, ctx, element_id="back.barcode", current_value="1 20000 00003 6", new_value="TBD from GS1")
    assert r.verification == "VERIFIED_SHEET"


def test_fake_email_quote_flagged(env):
    st, ctx = env
    r = propose(st, ctx, element_id="back.net_weight", current_value="480g", new_value="600g", origin="email",
                source="Please also change the weight to 650 g.")
    assert any("not found in the email" in w for w in r.warnings)


def test_email_row_filled_from_user_answer_not_flagged_as_fake_quote(env):
    # regression: the date-syrup % answer re-sources an email row as "User answer Q3";
    # that is not a misquote of the email and must not be warned about
    st, ctx = env
    r = propose(st, ctx, element_id="back.ingredients", current_value="Honey (1%)", new_value="Date Syrup (2%)",
                origin="email", source="User answer Q3")
    assert not any("not found in the email" in w for w in r.warnings)


def test_user_locked_row_not_overwritten(env):
    st, ctx = env
    r = propose(st, ctx, element_id="back.net_weight", current_value="480g", new_value="600g")
    r.status, r.edited, r.new_value = "accepted", True, "600 g"
    _, action = upsert_row(st, ctx, element_id="back.net_weight", current_value="480g", new_value="650g",
                           reason="r", source="s", origin="agent", confidence="high")
    assert action == "locked" and r.new_value == "600 g"
