"""PC consultation provider selection and survey input contracts."""

import pytest

from app.api.pc_sessions import GuestSession
from app.contracts.pc_consult import Survey
from app.domains.hardware.pc_consultation import intent


def test_pc_override():
    settings = {"BUILDWISE_CONSULTATION_PROVIDER": "openai", "BUILDWISE_PC_PROVIDER": "local-qlora"}
    assert intent.provider(settings) == "local-qlora"


def test_pc_default():
    settings = {"BUILDWISE_CONSULTATION_PROVIDER": "openai", "BUILDWISE_PC_PROVIDER": ""}
    assert intent.provider(settings) == "openai"


def test_pc_version_matches():
    intent._check_model("v5/pc-v5", {"BUILDWISE_PC_EXPECTED_RUN": "v5/pc-v5"})


def test_pc_version_differs():
    with pytest.raises(ValueError, match="모델 버전"):
        intent._check_model("other", {"BUILDWISE_PC_EXPECTED_RUN": "v5/pc-v5"})


@pytest.fixture
def survey():
    return Survey(
        mode="new",
        budget=1500000,
        purposes=["gaming"],
        resolution="qhd",
        frameRate="144",
        workScale="basic",
        problems=[],
        problemNote="",
        owned={},
    )


def test_no_conditions(survey):
    assert "_conditions" not in GuestSession(log=None).survey_inputs(survey)


def test_prior_conditions(survey):
    conditions = {"prefer": ["AMD"], "exclude": ["Intel"]}
    session = GuestSession(log=None, conditions=conditions)
    assert session.survey_inputs(survey)["_conditions"] == conditions


def test_conditions_isolated(survey):
    session = GuestSession(log=None, conditions={"prefer": ["AMD"]})
    session.survey_inputs(survey)["_conditions"]["prefer"] = []
    assert session.conditions == {"prefer": ["AMD"]}
