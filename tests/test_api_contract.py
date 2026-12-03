from hsr_adapter.api_models import HSRStageOptionsData
from hsr_adapter.api_service import HSRApiReply
from pydantic import BaseModel


class StageOptionResponse(BaseModel):
    """Subset of the legacy host's stage option response."""

    value: str
    maxCount: int | None


class StageCategoryResponse(BaseModel):
    options: list[StageOptionResponse]


class LegacyStageResponse(BaseModel):
    engine: str
    categories: list[StageCategoryResponse]


def test_service_reply_revalidates_as_legacy_response():
    data = HSRStageOptionsData(
        engine="SRA",
        categories=[
            {
                "categoryKey": "calyx",
                "categoryLabel": "Calyx",
                "options": [
                    {
                        "label": "Credits",
                        "value": "credits",
                        "categoryKey": "calyx",
                        "categoryLabel": "Calyx",
                        "maxCount": 0,
                    }
                ],
            }
        ],
    )

    payload = HSRApiReply(data=data).out_fields()
    response = LegacyStageResponse.model_validate(payload["data"])

    assert response.engine == "SRA"
    assert response.categories[0].options == [
        StageOptionResponse(value="credits", maxCount=0)
    ]
