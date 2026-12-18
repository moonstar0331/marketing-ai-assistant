import io
from zipfile import ZIP_DEFLATED, ZipFile

from app.services.channels import CHANNELS, PRESS_REQUEST

REQUEST_DETAILS = ("department", "contact", "press_schedule", "attachments", "asset_note")


def handoff_checklist(files, details, facts, questions=()):
    pending = [f"{row['label']} — {row['question']}" for row in facts if not row["confirmed"]]
    pending.extend(f"{CHANNELS[PRESS_REQUEST].fields[field]} 입력" for field in REQUEST_DETAILS[:-1] if not details.get(field))
    lines = ["출간 홍보 검토 전달", "", "묶음에 포함된 파일", *(f"- {name}" for name in files),
             "", "별도로 전달할 첨부 이미지·파일", details.get("attachments") or "확인 필요",
             "", "보도 희망일 및 당부사항", details.get("press_schedule") or "확인 필요",
             "", "확인이 남은 항목"]
    pending = list(dict.fromkeys([*pending, *questions]))
    lines.extend(f"- {item}" for item in pending or ["기록된 확인 항목 없음"])
    return ("\n".join(lines) + "\n").encode("utf-8-sig")


def zip_outputs(files):
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return output.getvalue()
