from fastapi import APIRouter, Depends

from app.db.trash import Trash, TrashKind


def trash_router(trash: Trash, access) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(access)])

    @router.delete("/campaigns/{campaign_id}", status_code=204)
    def campaign(campaign_id: str):
        trash.move("campaign", campaign_id, campaign_id)

    @router.delete("/campaigns/{campaign_id}/documents/{document_id}", status_code=204)
    def document(campaign_id: str, document_id: str):
        trash.move("document", document_id, campaign_id)

    @router.delete("/campaigns/{campaign_id}/content/{draft_id}", status_code=204)
    def draft(campaign_id: str, draft_id: str):
        trash.move("draft", draft_id, campaign_id)

    @router.get("/trash")
    def removed():
        return trash.list()

    @router.post("/trash/{kind}/{item_id}/restore", status_code=204)
    def restore(kind: TrashKind, item_id: str):
        trash.restore(kind, item_id)

    return router
