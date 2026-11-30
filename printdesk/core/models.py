"""Plain data containers shared by workers, renderers and the UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PAPER_SIZES_MM: dict[str, tuple[float, float]] = {
    "A4": (210.0, 297.0),
    "Letter": (215.9, 279.4),
}


@dataclass
class ImageItem:
    index: int
    url: str
    path: str
    thumb: str
    width: int
    height: int
    source: str = ""
    size_bytes: int = 0

    @property
    def aspect(self) -> float:
        return (self.width / self.height) if self.height else 1.0

    @property
    def filename(self) -> str:
        return Path(self.path).name

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "url": self.url,
            "path": self.path,
            "thumb": self.thumb,
            "width": self.width,
            "height": self.height,
            "source": self.source,
            "size_bytes": self.size_bytes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ImageItem":
        return cls(
            index=int(data.get("index", 0)),
            url=str(data.get("url", "")),
            path=str(data.get("path", "")),
            thumb=str(data.get("thumb", "")),
            width=int(data.get("width", 0)),
            height=int(data.get("height", 0)),
            source=str(data.get("source", "")),
            size_bytes=int(data.get("size_bytes", 0)),
        )


@dataclass
class SheetOptions:
    """Layout of one printed sheet (all geometry in millimetres)."""

    per_sheet: int = 4
    paper: str = "A4"
    orientation: str = "portrait"
    fit: str = "contain"          # contain | cover
    margin_mm: float = 8.0
    gap_mm: float = 4.0
    cut_guides: bool = True
    color_mode: str = "color"     # color | mono
    printer: str = ""

    @property
    def is_mono(self) -> bool:
        return self.color_mode == "mono"

    @property
    def page_size_mm(self) -> tuple[float, float]:
        width, height = PAPER_SIZES_MM.get(self.paper, PAPER_SIZES_MM["A4"])
        if self.orientation == "landscape":
            return height, width
        return width, height

    def describe(self, lang: str = "en") -> str:
        orient = "Portrait" if self.orientation == "portrait" else "Landscape"
        fit = "Fit" if self.fit == "contain" else "Fill"
        color = "B&W" if self.is_mono else "Color"
        if lang == "ar":
            orient = "طولي" if self.orientation == "portrait" else "عرضي"
            fit = "احتواء" if self.fit == "contain" else "ملء"
            color = "أبيض وأسود" if self.is_mono else "ملون"
            return f"{self.paper} · {orient} · {self.per_sheet} لكل صفحة · {fit} · {color}"
        return f"{self.paper} · {orient} · {self.per_sheet} per sheet · {fit} · {color}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "per_sheet": self.per_sheet,
            "paper": self.paper,
            "orientation": self.orientation,
            "fit": self.fit,
            "margin_mm": self.margin_mm,
            "gap_mm": self.gap_mm,
            "cut_guides": self.cut_guides,
            "color_mode": self.color_mode,
            "printer": self.printer,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SheetOptions":
        return cls(
            per_sheet=int(data.get("per_sheet", 4)),
            paper=str(data.get("paper", "A4")),
            orientation=str(data.get("orientation", "portrait")),
            fit=str(data.get("fit", "contain")),
            margin_mm=float(data.get("margin_mm", 8.0)),
            gap_mm=float(data.get("gap_mm", 4.0)),
            cut_guides=bool(data.get("cut_guides", True)),
            color_mode=str(data.get("color_mode", "color")),
            printer=str(data.get("printer", "")),
        )


@dataclass
class Section:
    heading: str = ""
    paragraphs: list[str] = field(default_factory=list)
    bullet_points: list[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not (self.heading or self.paragraphs or self.bullet_points)


@dataclass
class TopicDoc:
    title: str = ""
    language: str = "ar"
    introduction: str = ""
    sections: list[Section] = field(default_factory=list)
    conclusion: str = ""
    raw_text: str = ""

    @property
    def is_rtl(self) -> bool:
        return self.language == "ar"

    @property
    def word_count(self) -> int:
        chunks = [self.title, self.introduction, self.conclusion]
        for section in self.sections:
            chunks.append(section.heading)
            chunks.extend(section.paragraphs)
            chunks.extend(section.bullet_points)
        return len(" ".join(chunks).split())

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "language": self.language,
            "introduction": self.introduction,
            "sections": [
                {
                    "heading": s.heading,
                    "paragraphs": list(s.paragraphs),
                    "bullet_points": list(s.bullet_points),
                }
                for s in self.sections
            ],
            "conclusion": self.conclusion,
        }

    def summary(self) -> str:
        return f"{self.title!r} · {len(self.sections)} sections · {self.word_count} words"
