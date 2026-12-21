import io
import os
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageOps

from app.db.documents import Conflict
from app.ingestion.formats import oriented_image

WIDTH, HEIGHT = 1080, 1350
INK = "#13294c"
TABS = {"comparison": "교재별\n학습 구성", "example": "주제별\n본문 예시", "supplement": "워크북·미니북\n반복 학습"}
BOOK_COLORS = (("#e2eefb", "#bfd9f4", "#164984"), ("#f0e5f4", "#dbc0e9", "#66367c"),
               ("#fceae7", "#f6c9c6", "#9b293c"))
# The series' long detail sheet shares these physical cover edges across its editions and resolutions.
DETAIL_COVER = ((26.1, 4.24), (29.1, 4.12), (74.0, 4.47), (74.0, 9.41), (29.1, 9.89), (26.1, 9.65))


@dataclass(frozen=True)
class Palette:
    top: str
    bottom: str
    glow: str
    headline: str
    text: str
    accent: str
    pill: str
    ink: str
    tab: str
    paper: str


PALETTES = {
    "blue": Palette("#234eaa", "#193681", "#127a9d", "#fff1b4", "#ffffff", "#bde8ff", "#c4e7f8", "#183b73", "#0d2762", "#f0f7fe"),
    "purple": Palette("#613b78", "#35234f", "#765076", "#fff0cf", "#ffffff", "#efd6f9", "#f1d9ef", "#50275d", "#321941", "#f8f2fa"),
    "red": Palette("#983d55", "#602238", "#9b4d49", "#fff1d5", "#ffffff", "#ffdfdf", "#fbd9d6", "#632637", "#522031", "#fff6f4"),
    "green": Palette("#246351", "#163e37", "#28685c", "#fcf4cf", "#ffffff", "#d0f2dd", "#d9f0df", "#204d42", "#17362e", "#f1f8f3"),
    "sand": Palette("#eee5d3", "#d9c2a4", "#f7eee0", "#432c26", "#432c26", "#654930", "#fff5df", "#4e3625", "#e3cfb3", "#fffaf2"),
}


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


def _write(draw, text, xy, width, height, size, bold=False, fill=INK, *, center=False, minimum=16):
    if not text.strip():
        return
    x, y = xy
    for step in range(size, minimum - 1, -2):
        font = _font(step, bold)
        lines = _wrap(draw, "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip()), font, width)
        line_height = round(step * 1.23)
        if len(lines) * line_height <= height:
            for index, line in enumerate(lines):
                left = x + (width - draw.textlength(line, font=font)) / 2 if center else x
                draw.text((left, y + index * line_height), line, font=font, fill=fill, anchor="lt")
            return
    raise Conflict("카드에 문구가 모두 들어가지 않습니다. 제목이나 설명을 조금 줄여 주세요.")


def _paste(canvas, fragment, rectangle):
    x, y, w, h = rectangle
    photo = ImageOps.contain(fragment, (w, h), Image.Resampling.LANCZOS)
    xy = (x + (w - photo.width) // 2, y + (h - photo.height) // 2)
    canvas.paste(photo, xy, photo.getchannel("A") if photo.mode == "RGBA" else None)


def _fragment(source, crop, *, cutout=False):
    try:
        with oriented_image(source) as image:
            box = (round(image.width * crop.left / 100), round(image.height * crop.top / 100),
                   round(image.width * crop.right / 100), round(image.height * crop.bottom / 100))
            if box[2] <= box[0] or box[3] <= box[1]:
                raise Conflict("선택한 이미지 영역이 너무 작습니다. 더 넓은 영역을 선택해 주세요.")
            fragment = image.crop(box)
            if (cutout and image.height > image.width * 8
                    and all(crop.left <= x <= crop.right and crop.top <= y <= crop.bottom for x, y in DETAIL_COVER)):
                mask = Image.new("L", fragment.size)
                points = [(round(image.width * x / 100) - box[0], round(image.height * y / 100) - box[1])
                          for x, y in DETAIL_COVER]
                ImageDraw.Draw(mask).polygon(points, fill=255)
                bounds = mask.getbbox()
                fragment.putalpha(mask.filter(ImageFilter.GaussianBlur(.65)))
                fragment = fragment.crop(bounds)
            return fragment
    except OSError as error:
        raise Conflict("선택한 이미지를 열 수 없습니다. 원본 파일을 확인해 주세요.") from error


def suggest_background(source, crop, *, cutout=False):
    fragment = _fragment(source, crop, cutout=cutout)
    fragment.thumbnail((100, 100), Image.Resampling.LANCZOS)
    alpha = fragment.getchannel("A") if fragment.mode == "RGBA" else Image.new("L", fragment.size, 255)
    tones = Counter()
    for (hue, saturation, light), opacity in zip(fragment.convert("HSV").get_flattened_data(), alpha.get_flattened_data()):
        if opacity < 220 or saturation < 80 or light < 100:
            continue
        if hue < 14 or hue >= 232:
            theme = "red"
        elif hue < 56:
            theme = "sand"
        elif hue < 129:
            theme = "green"
        elif hue < 182:
            theme = "blue"
        else:
            theme = "purple"
        tones[theme] += saturation
    return tones.most_common(1)[0][0] if tones else "sand"


@lru_cache(maxsize=4)
def _background(theme, hero):
    palette = PALETTES[theme]
    canvas = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(canvas)
    top, bottom = ImageColor.getrgb(palette.top), ImageColor.getrgb(palette.bottom)
    for y in range(HEIGHT):
        t = y / (HEIGHT - 1)
        draw.line((0, y, WIDTH, y), fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    if hero:
        glow = Image.new("L", (WIDTH, HEIGHT))
        ImageDraw.Draw(glow).ellipse((-780, 235, 560, 1710), fill=242)
        canvas.paste(palette.glow, (0, 0, WIDTH, HEIGHT), glow.filter(ImageFilter.GaussianBlur(190)))
    return canvas


def _hero(canvas, draw, layout, card, path_for, palette):
    book = next((item for item in layout.books if item.version_id == card.version_id), None)
    if layout.kicker:
        draw.rounded_rectangle((287, 72, 793, 148), radius=38, fill=palette.pill)
        _write(draw, layout.kicker, (303, 92), 474, 48, 37, True, palette.ink, center=True)
    _write(draw, card.title, (56, 208), 968, 290, 111, True, palette.headline, center=True)
    _write(draw, card.text, (85, 523), 910, 96, 34, True, palette.text, center=True)
    photo = _fragment(path_for(card.version_id), card.crop, cutout=bool(book and book.cutout))
    if photo.mode == "RGBA":
        _paste(canvas, photo, (146, 630, 788, 870))
    else:
        _paste(canvas, photo, (108, 640, 864, 690))


def _comparison(canvas, draw, layout, path_for):
    books = layout.books
    columns = min(len(books), 3)
    if not columns:
        _write(draw, "비교할 교재를 선택해 주세요.", (100, 640), 880, 70, 32, center=True)
        return
    compact = len(books) > 3
    row_height = 319 if compact else 641
    width = (878 - 24 * (columns - 1)) // columns
    for index, book in enumerate(books):
        col, row = index % columns, index // columns
        x, y = 101 + col * (width + 24), (578 if compact else 582) + row * row_height
        wash, band, ink = BOOK_COLORS[index % len(BOOK_COLORS)]
        photo_height = 149 if compact else 295
        _paste(canvas, _fragment(path_for(book.version_id), book.crop, cutout=book.cutout),
               (x + 16, y, width - 32, photo_height))
        display_name = book.title
        prefix = layout.series_title.strip()
        if prefix and display_name.startswith(prefix) and display_name[len(prefix):].strip():
            display_name = display_name[len(prefix):].strip()
        _write(draw, display_name, (x + 6, y + photo_height + 19), width - 12, 56 if compact else 75,
               33 if compact else 37, True, ink, center=True)
        count = book.count if book.reviewed else None
        audience = book.audience if book.reviewed else ""
        description = book.description.strip()
        if count is not None or audience or description:
            label_y = y + photo_height + (77 if compact else 102)
            draw.rounded_rectangle((x + 5, label_y, x + width - 5, label_y + (89 if compact else 171)), 16, fill=wash)
            if count is not None:
                draw.rounded_rectangle((x + 5, label_y, x + width - 5, label_y + (31 if compact else 58)), 12, fill=band)
                _write(draw, f"{count:,}개", (x + 9, label_y + 6), width - 18, 33 if compact else 52,
                       24 if compact else 36, True, ink, center=True)
            detail = audience or description
            if audience and description and not compact:
                detail += f"\n{description}"
            detail_y = label_y + ((35 if compact else 72) if count is not None else (13 if compact else 44))
            _write(draw, detail, (x + 13, detail_y), width - 26, 65 if compact else 94,
                   20 if compact else 26, False, ink, center=True, minimum=12)


def _interior(canvas, draw, layout, card, path_for, palette):
    if layout.series_title == "필 국어 어휘" and any(book.cutout for book in layout.books):
        _write(draw, "필", (221, 69), 168, 193, 162, True, palette.accent)
        _write(draw, layout.kicker, (386, 87), 460, 47, 35, False, palette.accent)
        _write(draw, "국어어휘", (381, 140), 482, 136, 112, True, palette.text)
    else:
        _write(draw, layout.kicker, (75, 84), 930, 55, 30, False, palette.accent, center=True)
        _write(draw, layout.series_title or (layout.books[0].title if layout.books else card.title),
               (60, 141), 960, 140, 104, True, palette.text, center=True)
    roles = [role for role in TABS if any(item.role == role for item in layout.cards)]
    width = 924 // len(roles)
    for position, role in enumerate(roles):
        x = 78 + position * width
        active = role == card.role
        y = 307 if active else 332
        draw.rounded_rectangle((x, y, x + width - 3, 469), 30, fill=palette.paper if active else palette.tab)
        _write(draw, TABS[role], (x + 11, y + 19), width - 24, 88, 32, active,
               palette.ink if active else palette.text, center=True)
    draw.rounded_rectangle((78, 441, 1002, 1220), 34, fill=palette.paper)
    _write(draw, card.title, (105, 472), 870, 67, 50, True, center=True)
    _write(draw, card.text, (118, 542 if card.role != "comparison" else 530), 844,
           75 if card.role != "comparison" else 53, 32, center=True)
    if card.role == "comparison":
        _comparison(canvas, draw, layout, path_for)
    else:
        source = path_for(card.version_id)
        fragment = _fragment(source, card.crop)
        if card.role == "supplement" and card.secondary_crop:
            for idx, (photo, label, description, ink) in enumerate((
                (fragment, "워크북", "배운 어휘를 다시 확인해 보세요.", "#6552b5"),
                (_fragment(source, card.secondary_crop), "미니북", "뜻과 예문을 펼쳐 복습해 보세요.", "#2379b7"),
            )):
                y = 621 + idx * 293
                _paste(canvas, photo, (105, y, 462, 270))
                _write(draw, label, (599, y + 67), 345, 58, 43, True, ink)
                draw.line((599, y + 131, 933, y + 131), fill="#c9dbef", width=2)
                _write(draw, description, (599, y + 147), 332, 90, 29)
        else:
            draw.rounded_rectangle((104, 621, 976, 1186), 24, fill="white")
            if card.role == "supplement" and fragment.height > fragment.width * 1.65:
                split = fragment.height // 2
                _paste(canvas, fragment.crop((0, 0, fragment.width, split)), (117, 632, 410, 543))
                _paste(canvas, fragment.crop((0, split, fragment.width, fragment.height)), (553, 632, 410, 543))
            else:
                _paste(canvas, fragment, (117, 632, 846, 543))
    _write(draw, layout.publisher, (110, 1264), 860, 51, 33, True, palette.text, center=True)


def render_card(layout, index, path_for):
    card = layout.cards[index]
    theme = layout.suggested_background if layout.background == "auto" else layout.background
    palette = PALETTES[theme]
    canvas = _background(theme, card.role == "cover").copy()
    draw = ImageDraw.Draw(canvas)
    if card.role == "cover":
        _hero(canvas, draw, layout, card, path_for, palette)
    else:
        _interior(canvas, draw, layout, card, path_for, palette)
    output = io.BytesIO()
    canvas.save(output, format="JPEG", quality=92, subsampling=0, optimize=True)
    return output.getvalue()
