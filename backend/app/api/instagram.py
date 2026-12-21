from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.services.instagram import Instagram, Layout
from app.services.instagram_fonts import installed_fonts
from app.services.instagram_render import INK, PALETTES


class Edit(BaseModel):
    revision_id: int | None = Field(gt=0)
    layout: Layout
    reconfirm: bool = False
    from_suggestion: bool = False


class Generate(BaseModel):
    revision_id: int = Field(gt=0)
    provider: Literal["local", "openai"]
    source_ids: list[int] = Field(min_length=1, max_length=10)


class Export(BaseModel):
    revision_id: int = Field(gt=0)


def instagram_router(workspace: Instagram, access):
    router = APIRouter(prefix="/api/campaigns/{campaign_id}/instagram", dependencies=[Depends(access)])

    @router.get("")
    def inventory(campaign_id: str):
        return workspace.inventory(campaign_id)

    @router.get("/design-options")
    def design_options():
        return {
            "fonts": [{"id": font_id, "label": family.label} for font_id, family in installed_fonts().items()],
            "cover_colors": {name: {"title": palette.headline, "description": palette.text} for name, palette in PALETTES.items()},
            "interior_color": INK,
        }

    @router.put("")
    def save(campaign_id: str, data: Edit):
        return workspace.save(campaign_id, data.revision_id, data.layout, data.reconfirm, data.from_suggestion)

    @router.post("/generation", status_code=201)
    def preview(campaign_id: str, data: Generate):
        return workspace.preview(campaign_id, data.revision_id, data.provider, data.source_ids)

    @router.get("/cards/{revision_id}/{index}.jpg")
    def card(campaign_id: str, revision_id: int, index: int, download: bool = False):
        headers = {"Content-Disposition": f'attachment; filename="instagram-{index + 1:02d}.jpg"'} if download else {}
        return Response(workspace.card(campaign_id, revision_id, index), media_type="image/jpeg",
                        headers=headers)

    @router.get("/suggestions/{suggestion_id}/{index}.jpg")
    def suggestion_card(campaign_id: str, suggestion_id: str, index: int):
        return Response(workspace.suggestion_card(campaign_id, suggestion_id, index), media_type="image/jpeg")

    @router.post("/export")
    def export(campaign_id: str, data: Export):
        return Response(workspace.export(campaign_id, data.revision_id), media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="instagram-feed.zip"'})

    return router
