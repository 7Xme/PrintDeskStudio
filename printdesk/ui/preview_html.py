"""HTML rendering of a TopicDoc for the in-app paper preview."""

from __future__ import annotations

import html

from ..core.docx_builder import LABELS, _arabic_digits, _localized_date
from ..core.models import TopicDoc


def _esc(text: str) -> str:
    return html.escape(text or "").replace("\n", "<br/>")


def topic_html(topic: TopicDoc, *, page_width: int = 760) -> str:
    language = topic.language if topic.language in LABELS else "en"
    rtl = language == "ar"
    labels = LABELS[language]
    direction = "rtl" if rtl else "ltr"
    align = "right" if rtl else "left"
    justify = "justify" if rtl else "left"
    font = "Arial" if rtl else "Calibri"
    date_text = _localized_date(language)

    parts: list[str] = [
        f'<div dir="{direction}" style="font-family:\'{font}\',\'Segoe UI\',sans-serif; '
        f'color:#1A1A1A; font-size:11.5pt;">',
        f'<h1 style="text-align:center; font-size:22pt; color:#1F3A5F; margin:0 0 4px 0; '
        f'font-weight:700;">{_esc(topic.title)}</h1>',
        f'<p style="text-align:center; color:#6B7280; font-size:9pt; margin:0 0 10px 0;">'
        f'{_esc(date_text)}</p>',
        '<hr style="border:none; border-top:1px solid #C9D2DE; margin:0 0 18px 0;"/>',
    ]

    def heading(text: str, first: bool = False) -> str:
        top = "0" if first else "16px"
        return (
            f'<h2 style="text-align:{align}; font-size:14.5pt; color:#1F3A5F; '
            f'margin:{top} 0 6px 0; font-weight:700;">{_esc(text)}</h2>'
        )

    def body(text: str) -> str:
        return (
            f'<p style="text-align:{justify}; font-size:11.5pt; line-height:150%; '
            f'margin:0 0 9px 0;">{_esc(text)}</p>'
        )

    def bullets(points: list[str]) -> str:
        items = "".join(
            f'<li style="margin:0 0 4px 0; font-size:11.5pt;">{_esc(point)}</li>'
            for point in points
        )
        side = "margin:0 18px 10px 0;" if rtl else "margin:0 0 10px 18px;"
        return f'<ul dir="{direction}" style="{side}">{items}</ul>'

    if topic.introduction:
        parts.append(heading(labels["introduction"], first=True))
        for paragraph in _split(topic.introduction):
            parts.append(body(paragraph))

    for index, section in enumerate(topic.sections, start=1):
        if section.heading:
            number = _arabic_digits(str(index)) if rtl else str(index)
            parts.append(heading(f"{number}. {section.heading}"))
        for paragraph in section.paragraphs:
            parts.append(body(paragraph))
        if section.bullet_points:
            parts.append(bullets(section.bullet_points))

    if topic.conclusion:
        parts.append(heading(labels["conclusion"]))
        for paragraph in _split(topic.conclusion):
            parts.append(body(paragraph))

    parts.append(
        f'<p style="text-align:center; color:#8A97A8; font-size:8.5pt; margin-top:22px;">'
        f'{html.escape(labels["generator"])}</p>'
    )
    parts.append("</div>")
    return f'<div style="width:{page_width}px; margin:0 auto;">' + "".join(parts) + "</div>"


def _split(text: str) -> list[str]:
    import re

    chunks = [part.strip() for part in re.split(r"\n\s*\n|\n", text or "") if part.strip()]
    return chunks or ([text.strip()] if text.strip() else [])


def plain_text(topic: TopicDoc) -> str:
    lines = [topic.title, "", topic.introduction, ""]
    for section in topic.sections:
        lines.append(section.heading)
        lines.extend(section.paragraphs)
        lines.extend(f"• {point}" for point in section.bullet_points)
        lines.append("")
    lines.append(topic.conclusion)
    return "\n".join(lines)
