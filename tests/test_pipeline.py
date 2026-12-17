from types import SimpleNamespace

import pytest

from indication.data_source import REFERENCE, JsonFolderSource
from indication.pipeline import build_view
from indication.schema import IndicationOutput, SourcedFact

SRC = JsonFolderSource()
IDS = SRC.list_ids()


def view(eid, **override):
    out = REFERENCE.output(eid)
    if override:
        out = out.model_copy(update=override)
    return build_view(SRC.get(eid), out, "reference")


def kinds(v):
    return {f.kind for f in v.flags}


def test_twenty_encounters_with_reference_outputs():
    assert len(IDS) == 20
    for eid in IDS:
        assert REFERENCE.output(eid) is not None, eid


@pytest.mark.parametrize("eid", IDS)
def test_reference_quotes_are_verbatim(eid):
    v = view(eid)
    assert all(f.verified for f in v.facts), [f.quote for f in v.facts if not f.verified]


@pytest.mark.parametrize("eid", IDS)
def test_context_panel_is_fixed_layout(eid):
    labels = [c.label for c in view(eid).context]
    assert labels == [
        "Prior relevant imaging", "Anticoagulants / antiplatelets", "Creatinine / eGFR", "WBC / lactate",
        "Pregnancy status", "Cancer history", "Relevant surgeries", "Contrast allergy",
    ]


def test_expected_flags():
    assert "differs_from_order" in kinds(view("ED-001"))  # AMS ordered as trauma
    assert "differs_from_order" in kinds(view("ED-012"))  # dissection ordered as PE
    assert "side_mismatch" in kinds(view("ED-003"))  # order LEFT, note RIGHT
    assert "side_mismatch" in kinds(view("UC-016"))
    assert "side_missing" in kinds(view("ED-009"))  # flank pain, no side anywhere
    assert "side_added" in kinds(view("ED-002"))  # renal colic, side only in note
    assert kinds(view("ED-010")) == set()  # true head trauma on warfarin: no flags


def test_fabricated_quote_is_caught():
    fake = [SourcedFact(role="side", fact="left", source="note", quote="severe left flank pain for 2 days")]
    v = view("ED-009", facts=fake)
    assert not v.facts[0].verified


def test_model_cannot_invent_prior_ids():
    v = view("ED-001", relevant_prior_imaging_ids=["PI-99"])
    assert v.context[0].lines[0].startswith("No relevant priors")


def test_context_values():
    ctx = {c.label: c for c in view("ED-001").context}
    assert ctx["Anticoagulants / antiplatelets"].alert and "Apixaban" in ctx["Anticoagulants / antiplatelets"].lines[0]
    ctx = {c.label: c for c in view("ED-018").context}
    assert ctx["Contrast allergy"].alert
    ctx = {c.label: c for c in view("ED-019").context}
    assert ctx["Pregnancy status"].lines[0].startswith("PREGNANT")
    ctx = {c.label: c for c in view("ED-007").context}
    assert ctx["Pregnancy status"].lines[0].startswith("Not applicable (s/p")
    assert ctx["Creatinine / eGFR"].alert  # eGFR 37


def test_generator_request_shape(monkeypatch):
    """No network: check the request we would send and that parsed output is returned."""
    from indication import generator

    ref = REFERENCE.output("ED-001")
    seen = {}

    def fake_parse(**kw):
        seen.update(kw)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=ref)

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=fake_parse)))
    out = generator.generate(SRC.get("ED-001"), client=client)
    assert out == ref
    assert seen["model"] == "claude-opus-5-5"
    assert seen["output_format"] is IndicationOutput
    assert "reference_output" not in seen["messages"][0]["content"]


def test_contrast_aware_context():
    ctx = {c.label: c for c in view("ED-001").context}  # non-contrast head CT
    assert ctx["Creatinine / eGFR"].muted and not ctx["Creatinine / eGFR"].alert
    ctx = {c.label: c for c in view("ED-009").context}  # stone CT w/o contrast, iodinated allergy on file
    assert ctx["Contrast allergy"].muted and not ctx["Contrast allergy"].alert
    ctx = {c.label: c for c in view("ED-014").context}  # MRI with gadolinium, gadolinium allergy
    assert ctx["Contrast allergy"].alert
    ctx = {c.label: c for c in view("UC-008").context}  # wrist radiograph, hCG not resulted
    assert not ctx["Pregnancy status"].alert
