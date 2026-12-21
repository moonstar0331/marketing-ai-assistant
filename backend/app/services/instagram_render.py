import io
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.db.documents import Conflict
from app.ingestion.formats import oriented_image

WIDTH, HEIGHT = 1080, 1350
INK, MINT, PAPER = "#143831", "#12664c", "#f4f8f4"
LOGO = Path(__file__).resolve().parents[1] / "assets" / "press-request-logo.png"
LABELS = {"cover": "교재 소개", "comparison": "교재 비교", "example": "학습 예시", "supplement": "워크북·부록"}


@lru_cache(maxsize=32)
def _font(size, bold):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    filenames = [
        windows / ("malgunbd.ttf" if bold else "malgun.ttf"),
        Path("/usr/share/fonts/truetype/nanum") / ("NanumGothicBold.ttf" if bold else "NanumGothic.ttf"),
        Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
    ]
    for path in filenames:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    raise Conflict("카드에 한글을 표시할 글꼴이 없습니다. 맑은 고딕 또는 나눔고딕을 설치해 주세요.")


def _wrap(draw, text, font, width):
    lines = []
    for paragraph in text.splitlines() or [""]:
        current = ""
        for char in paragraph:
            if current and draw.textlength(current + char, font=font) > width:
                before, space, after = current.rpartition(" ")
                if space and len(after) < 12:
                    lines.append(before)
                    current = after
                else:
                    lines.append(current.rstrip())
                    current = ""
            current = (current + char).lstrip()
        lines.append(current.rstrip())
    return lines


def _write(draw, text, xy, width, height, size, bold=False, fill=INK):
    x, y = xy
    for step in range(size, 15, -2):
        font = _font(step, bold)
        lines = _wrap(draw, " ".join(text.split()), font, width)
        line_height = round(step * 1.37)
        if len(lines) * line_height <= height:
            for index, line in enumerate(lines):
                draw.text((x, y + index * line_height), line, font=font, fill=fill, anchor="lt")
            return
    raise Conflict("카드에 문구가 모두 들어가지 않습니다. 제목이나 설명을 조금 줄여 주세요.")


def _paste(canvas, fragment, rectangle):
    x, y, w, h = rectangle
    photo = ImageOps.contain(fragment, (w, h), Image.Resampling.LANCZOS)
    canvas.paste(photo, (x + (w - photo.width) // 2, y + (h - photo.height) // 2))


def _picture(canvas, source, crop, rectangle, *, spread=False):
    try:
        with oriented_image(source) as image:
            box = (round(image.width * crop.left / 100), round(image.height * crop.top / 100),
                   round(image.width * crop.right / 100), round(image.height * crop.bottom / 100))
            if box[2] <= box[0] or box[3] <= box[1]:
                raise Conflict("선택한 이미지 영역이 너무 작습니다. 더 넓은 영역을 선택해 주세요.")
            fragment = image.crop(box)
            if spread and fragment.height > fragment.width * 1.65:
                x, y, w, h = rectangle
                half_height, col_width = fragment.height // 2, (w - 18) // 2
                _paste(canvas, fragment.crop((0, 0, fragment.width, half_height)), (x, y, col_width, h))
                _paste(canvas, fragment.crop((0, half_height, fragment.width, fragment.height)),
                       (x + col_width + 18, y, col_width, h))
            else:
                _paste(canvas, fragment, rectangle)
    except OSError as error:
        raise Conflict("선택한 이미지를 열 수 없습니다. 원본 파일을 확인해 주세요.") from error


def _comparison(canvas, draw, books, path_for):
    columns = min(len(books), 3)
    if not columns:
        _write(draw, "비교할 교재를 선택해 주세요.", (90, 620), 900, 70, 32)
        return
    row_height = 438 if len(books) <= 3 else 348
    width = (906 - 18 * (columns - 1)) // columns
    offset = 385 if len(books) <= 3 else 340
    for index, book in enumerate(books):
        col, row = index % columns, index // columns
        x, y = 87 + col * (width + 18), offset + row * (row_height + 12)
        draw.rounded_rectangle((x, y, x + width, y + row_height), 24, fill="white", outline="#d6e6da", width=2)
        _picture(canvas, path_for(book.version_id), book.crop, (x + 13, y + 13, width - 26, row_height - 155))
        _write(draw, book.title, (x + 18, y + row_height - 127), width - 36, 60, 28, True)
        label = book.audience if book.reviewed else "교재 정보 확인 필요"
        if book.reviewed and book.count is not None:
            label = " · ".join(part for part in (book.audience, f"어휘 {book.count:,}개") if part)
        _write(draw, label, (x + 18, y + row_height - 58), width - 36, 46, 23, fill=MINT)


def render_card(layout, index, path_for):
    card = layout.cards[index]
    canvas = Image.new("RGB", (WIDTH, HEIGHT), PAPER)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, WIDTH, 17), fill=MINT)
    if card.title.strip() != LABELS[card.role]:
        _write(draw, LABELS[card.role], (78, 66), 900, 52, 33, True, MINT)
    _write(draw, card.title, (78, 139), 924, 138, 65, True)
    _write(draw, card.text, (79, 283), 924, 63 if card.role == "comparison" else 118, 32)
    if card.role == "comparison":
        _comparison(canvas, draw, layout.books, path_for)
        table_y = 859 if len(layout.books) <= 3 else 1085
        if layout.books:
            _picture(canvas, path_for(card.version_id), card.crop, (90, table_y, 900, 1179 - table_y))
    else:
        draw.rounded_rectangle((76, 429, 1004, 1159), 36, fill="white", outline="#d6e6da", width=3)
        _picture(canvas, path_for(card.version_id), card.crop, (103, 452, 874, 684), spread=card.role == "supplement")
    draw.line((80, 1210, 1000, 1210), fill="#b7cec0", width=2)
    if LOGO.is_file():
        with Image.open(LOGO) as source:
            logo = ImageOps.contain(source.convert("RGBA"), (184, 60), Image.Resampling.LANCZOS)
            canvas.paste(logo, (79, 1237), logo)
    _write(draw, f"{index + 1:02d} / {len(layout.cards):02d}", (858, 1242), 145, 42, 28, True, MINT)
    output = io.BytesIO()
    canvas.save(output, format="JPEG", quality=92, subsampling=0, optimize=True)
    return output.getvalue()
