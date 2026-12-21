import os
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from PIL import ImageFont


KOREAN_NAMES = {
    "Batang": "바탕", "BatangChe": "바탕체", "Dotum": "돋움", "DotumChe": "돋움체", "Gulim": "굴림", "GulimChe": "굴림체",
    "Gungsuh": "궁서", "GungsuhChe": "궁서체", "Hancom Gothic": "한컴 고딕", "HCR Batang": "함초롬바탕",
    "HCR Dotum": "함초롬돋움", "KoPubBatang": "KoPub 바탕", "KoPubDotum": "KoPub 돋움",
    "Malgun Gothic": "맑은 고딕", "New Gulim": "새굴림",
}


@dataclass(frozen=True)
class Face:
    path: Path
    index: int
    style: str


@dataclass(frozen=True)
class Family:
    label: str
    regular: Face
    bold: Face | None


def _font_dirs():
    if os.name == "nt":
        windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return (windows, local / "Microsoft" / "Windows" / "Fonts")
    return (Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path.home() / ".local" / "share" / "fonts",
            Path.home() / ".fonts", Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library" / "Fonts")


def _korean(font):
    missing = bytes(font.getmask("\uffff"))
    return all(bytes(mask) != missing and mask.getbbox() for mask in (font.getmask("한"), font.getmask("글")))


@lru_cache(maxsize=1)
def installed_fonts():
    families = {}
    files = {path for directory in _font_dirs() if directory.is_dir() for path in directory.rglob("*")
             if path.suffix.lower() in {".ttf", ".otf", ".ttc", ".otc"}}
    for path in sorted(files):
        count = 24 if path.suffix.lower() in {".ttc", ".otc"} else 1
        for index in range(count):
            try:
                font = ImageFont.truetype(str(path), 22, index=index)
                name, style = font.getname()
                if name.strip() and _korean(font):
                    family = families.setdefault(name.casefold(), (name, []))
                    family[1].append(Face(path, index, style.casefold()))
            except (OSError, ValueError):
                break

    result = {}
    for key, (label, faces) in sorted(families.items()):
        roman = [face for face in faces if "italic" not in face.style and "oblique" not in face.style] or faces
        regular = next((face for face in roman if face.style in {"regular", "normal", "roman", "book"}), roman[0])
        bold = next((face for face in roman if face.style == "bold"), None)
        if bold is None:
            bold = next((face for face in roman if "bold" in face.style), None)
        font_id = f"font-{sha256(key.encode()).hexdigest()[:16]}"
        result[font_id] = Family(KOREAN_NAMES.get(label, label), regular, bold)
    return result


def load_installed_font(font_id, size, bold):
    family = installed_fonts().get(font_id)
    if not family:
        return None
    face = (family.bold if bold else None) or family.regular
    needs_stroke = bold and family.bold is None and "bold" not in face.style
    try:
        return ImageFont.truetype(str(face.path), size, index=face.index), max(1, round(size / 85)) if needs_stroke else 0
    except (OSError, ValueError):
        return None
