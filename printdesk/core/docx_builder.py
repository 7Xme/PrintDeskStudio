"""Print-ready .docx generation with correct Arabic RTL typography."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt, RGBColor

from .models import TopicDoc

# --------------------------------------------------------------------------- #
# Typography presets
# --------------------------------------------------------------------------- #
FONT_ARABIC = "Arial"
FONT_LATIN = "Calibri"

ACCENT = RGBColor(0x1F, 0x3A, 0x5F)
MUTED = RGBColor(0x6B, 0x72, 0x80)
BODY = RGBColor(0x1A, 0x1A, 0x1A)
RULE = "C9D2DE"

ARABIC_MONTHS = (
    "يناير",
    "فبراير",
    "مارس",
    "أبريل",
    "مايو",
    "يونيو",
    "يوليو",
    "أغسطس",
    "سبتمبر",
    "أكتوبر",
    "نوفمبر",
    "ديسمبر",
)

LABELS = {
    "ar": {
        "introduction": "المقدمة",
        "conclusion": "الخاتمة",
        "page": "صفحة",
        "of": "من",
        "date_prefix": "",
        "generator": "أُنشئ بواسطة PrintDesk Studio",
    },
    "fr": {
        "introduction": "Introduction",
        "conclusion": "Conclusion",
        "page": "Page",
        "of": "sur",
        "date_prefix": "",
        "generator": "Généré par PrintDesk Studio",
    },
    "en": {
        "introduction": "Introduction",
        "conclusion": "Conclusion",
        "page": "Page",
        "of": "of",
        "date_prefix": "",
        "generator": "Generated with PrintDesk Studio",
    },
}

_INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


# --------------------------------------------------------------------------- #
# Low-level OOXML helpers
# --------------------------------------------------------------------------- #
def _set_paragraph_rtl(paragraph) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    for existing in pPr.findall(qn("w:bidi")):
        pPr.remove(existing)
    bidi = OxmlElement("w:bidi")
    bidi.set(qn("w:val"), "1")
    pPr.insert_element_before(
        bidi,
        "w:adjustRightInd",
        "w:snapToGrid",
        "w:spacing",
        "w:ind",
        "w:contextualSpacing",
        "w:mirrorIndents",
        "w:suppressOverlap",
        "w:jc",
        "w:textDirection",
        "w:textAlignment",
        "w:textboxTightWrap",
        "w:outlineLvl",
        "w:divId",
        "w:cnfStyle",
        "w:rPr",
        "w:sectPr",
        "w:pPrChange",
    )


def _set_run_rtl(run) -> None:
    rPr = run._element.get_or_add_rPr()
    for existing in rPr.findall(qn("w:rtl")):
        rPr.remove(existing)
    rtl = OxmlElement("w:rtl")
    rtl.set(qn("w:val"), "1")
    rPr.insert_element_before(
        rtl,
        "w:cs",
        "w:em",
        "w:lang",
        "w:eastAsianLayout",
        "w:specVanish",
        "w:oMath",
    )


def _set_run_font(
    run,
    name: str,
    size_pt: float,
    *,
    bold: bool = False,
    italic: bool = False,
    color: RGBColor | None = None,
) -> None:
    run.font.name = name
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.italic = italic
    if color is not None:
        run.font.color.rgb = color

    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rFonts.set(qn(attr), name)

    # Complex-script size must be set separately or Arabic falls back to 10pt.
    half_points = str(int(round(size_pt * 2)))
    sz_cs = rPr.find(qn("w:szCs"))
    if sz_cs is None:
        sz_cs = OxmlElement("w:szCs")
        rPr.insert_element_before(sz_cs, "w:highlight", "w:u", "w:effect", "w:bdr",
                                  "w:shd", "w:fitText", "w:vertAlign", "w:rtl",
                                  "w:cs", "w:em", "w:lang")
    sz_cs.set(qn("w:val"), half_points)
    if bold:
        b_cs = rPr.find(qn("w:bCs"))
        if b_cs is None:
            b_cs = OxmlElement("w:bCs")
            rPr.insert_element_before(b_cs, "w:i", "w:iCs", "w:caps", "w:smallCaps",
                                      "w:strike", "w:dstrike", "w:outline", "w:shadow",
                                      "w:emboss", "w:imprint", "w:noProof",
                                      "w:snapToGrid", "w:vanish", "w:webHidden",
                                      "w:color", "w:spacing", "w:w", "w:kern",
                                      "w:position", "w:sz", "w:szCs", "w:highlight",
                                      "w:u", "w:effect", "w:bdr", "w:shd",
                                      "w:fitText", "w:vertAlign", "w:rtl", "w:cs")
        b_cs.set(qn("w:val"), "1")


def _add_bottom_rule(paragraph, color: str = RULE, size: int = 8, space: int = 6) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), str(space))
    bottom.set(qn("w:color"), color)
    pBdr.append(bottom)
    pPr.insert_element_before(
        pBdr,
        "w:shd",
        "w:tabs",
        "w:suppressAutoHyphens",
        "w:kinsoku",
        "w:wordWrap",
        "w:overflowPunct",
        "w:topLinePunct",
        "w:autoSpaceDE",
        "w:autoSpaceDN",
        "w:bidi",
        "w:adjustRightInd",
        "w:snapToGrid",
        "w:spacing",
        "w:ind",
        "w:contextualSpacing",
        "w:mirrorIndents",
        "w:suppressOverlap",
        "w:jc",
        "w:textDirection",
        "w:textAlignment",
        "w:textboxTightWrap",
        "w:outlineLvl",
        "w:divId",
        "w:cnfStyle",
        "w:rPr",
        "w:sectPr",
        "w:pPrChange",
    )


def _add_field(paragraph, instruction: str, font_name: str, size_pt: float, rtl: bool) -> None:
    run = paragraph.add_run()
    _set_run_font(run, font_name, size_pt, color=MUTED)
    if rtl:
        _set_run_rtl(run)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instruction} "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    placeholder = OxmlElement("w:t")
    placeholder.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for element in (begin, instr, separate, placeholder, end):
        run._r.append(element)


def _set_document_defaults(doc: Document, font_name: str, size_pt: float) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = font_name
    normal.font.size = Pt(size_pt)
    rPr = normal.element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rFonts.set(qn(attr), font_name)
    sz_cs = rPr.find(qn("w:szCs"))
    if sz_cs is None:
        sz_cs = OxmlElement("w:szCs")
        rPr.append(sz_cs)
    sz_cs.set(qn("w:val"), str(int(round(size_pt * 2))))


def _section_rtl(doc: Document) -> None:
    sectPr = doc.sections[0]._sectPr
    for existing in sectPr.findall(qn("w:bidi")):
        sectPr.remove(existing)
    bidi = OxmlElement("w:bidi")
    sectPr.insert_element_before(
        bidi, "w:rtlGutter", "w:docGrid", "w:printerSettings", "w:sectPrChange"
    )


def _arabic_digits(text: str) -> str:
    table = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
    return text.translate(table)


def _localized_date(language: str, now: dt.date | None = None) -> str:
    now = now or dt.date.today()
    if language == "ar":
        return f"{_arabic_digits(str(now.day))} {ARABIC_MONTHS[now.month - 1]} {_arabic_digits(str(now.year))}"
    if language == "fr":
        months = (
            "janvier", "février", "mars", "avril", "mai", "juin",
            "juillet", "août", "septembre", "octobre", "novembre", "décembre",
        )
        return f"{now.day} {months[now.month - 1]} {now.year}"
    return now.strftime("%B %d, %Y")


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def safe_filename(text: str, fallback: str = "topic", max_length: int = 64) -> str:
    cleaned = _INVALID_FILENAME.sub(" ", text or "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = fallback
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip(" .")
    return cleaned


def unique_path(folder: Path, stem: str, suffix: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    candidate = folder / f"{stem}{suffix}"
    counter = 2
    while candidate.exists():
        candidate = folder / f"{stem} ({counter}){suffix}"
        counter += 1
    return candidate


def build_topic_docx(
    topic: TopicDoc,
    output_dir: str | Path,
    *,
    paper: str = "A4",
    body_size: float = 11.5,
    include_intro_heading: bool = True,
    numbered_sections: bool = True,
) -> Path:
    """Render ``topic`` to a formatted .docx and return its path."""
    language = topic.language if topic.language in LABELS else "en"
    labels = LABELS[language]
    rtl = language == "ar"
    font_name = FONT_ARABIC if rtl else FONT_LATIN

    doc = Document()
    _set_document_defaults(doc, font_name, body_size)

    section = doc.sections[0]
    page_w, page_h = (Mm(210), Mm(297)) if paper != "Letter" else (Mm(215.9), Mm(279.4))
    section.page_width = page_w
    section.page_height = page_h
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)
    section.header_distance = Cm(1.0)
    section.footer_distance = Cm(1.0)
    if rtl:
        _section_rtl(doc)

    # ---- title ---------------------------------------------------------- #
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_before = Pt(4)
    title_p.paragraph_format.space_after = Pt(2)
    title_p.paragraph_format.keep_with_next = True
    if rtl:
        _set_paragraph_rtl(title_p)
    title_run = title_p.add_run(topic.title)
    _set_run_font(title_run, font_name, 23 if len(topic.title) < 70 else 19, bold=True, color=ACCENT)
    if rtl:
        _set_run_rtl(title_run)

    meta_p = doc.add_paragraph()
    meta_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta_p.paragraph_format.space_after = Pt(16)
    meta_p.paragraph_format.keep_with_next = True
    if rtl:
        _set_paragraph_rtl(meta_p)
    meta_run = meta_p.add_run(_localized_date(language))
    _set_run_font(meta_run, font_name, 9.5, color=MUTED)
    if rtl:
        _set_run_rtl(meta_run)
    _add_bottom_rule(meta_p)

    # ---- introduction --------------------------------------------------- #
    if topic.introduction:
        if include_intro_heading:
            _add_heading(doc, labels["introduction"], font_name, rtl, 0)
        for paragraph_text in _split_paragraphs(topic.introduction):
            _add_body(doc, paragraph_text, font_name, rtl, body_size)

    # ---- sections ------------------------------------------------------- #
    for index, item in enumerate(topic.sections, start=1):
        heading = item.heading or ""
        if numbered_sections and heading:
            number = _arabic_digits(str(index)) if rtl else str(index)
            heading = f"{number}. {heading}"
        if heading:
            _add_heading(doc, heading, font_name, rtl, 0)
        for paragraph_text in item.paragraphs:
            _add_body(doc, paragraph_text, font_name, rtl, body_size)
        for bullet in item.bullet_points:
            _add_bullet(doc, bullet, font_name, rtl, body_size)

    # ---- conclusion ----------------------------------------------------- #
    if topic.conclusion:
        _add_heading(doc, labels["conclusion"], font_name, rtl, 0)
        for paragraph_text in _split_paragraphs(topic.conclusion):
            _add_body(doc, paragraph_text, font_name, rtl, body_size)

    # ---- footer --------------------------------------------------------- #
    footer = section.footer
    footer_p = footer.paragraphs[0]
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if rtl:
        _set_paragraph_rtl(footer_p)
    label_run = footer_p.add_run(f"{labels['page']} ")
    _set_run_font(label_run, font_name, 8.5, color=MUTED)
    if rtl:
        _set_run_rtl(label_run)
    _add_field(footer_p, "PAGE", font_name, 8.5, rtl)
    of_run = footer_p.add_run(f" {labels['of']} ")
    _set_run_font(of_run, font_name, 8.5, color=MUTED)
    if rtl:
        _set_run_rtl(of_run)
    _add_field(footer_p, "NUMPAGES", font_name, 8.5, rtl)

    # ---- properties ----------------------------------------------------- #
    props = doc.core_properties
    props.title = topic.title
    props.subject = topic.title
    props.author = "PrintDesk Studio"
    props.last_modified_by = "PrintDesk Studio"
    props.language = "ar-SA" if rtl else ("fr-FR" if language == "fr" else "en-US")
    props.keywords = "PrintDesk Studio; topic; " + language

    folder = Path(output_dir).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = f"{safe_filename(topic.title)}_{stamp}"
    path = unique_path(folder, stem, ".docx")
    doc.save(str(path))
    return path


def _split_paragraphs(text: str) -> list[str]:
    parts = [part.strip() for part in re.split(r"\n\s*\n|\n", text or "") if part.strip()]
    return parts or ([text.strip()] if text.strip() else [])


def _add_heading(doc: Document, text: str, font_name: str, rtl: bool, level: int) -> None:
    paragraph = doc.add_paragraph(style="Heading 1" if level == 0 else "Heading 2")
    paragraph.paragraph_format.space_before = Pt(14 if level == 0 else 10)
    paragraph.paragraph_format.space_after = Pt(5)
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.line_spacing = 1.15
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT if rtl else WD_ALIGN_PARAGRAPH.LEFT
    if rtl:
        _set_paragraph_rtl(paragraph)
    run = paragraph.add_run(text)
    _set_run_font(run, font_name, 14.5 if level == 0 else 12.5, bold=True, color=ACCENT)
    if rtl:
        _set_run_rtl(run)


def _add_body(doc: Document, text: str, font_name: str, rtl: bool, size_pt: float) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(8)
    paragraph.paragraph_format.line_spacing = 1.45
    paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if rtl else WD_ALIGN_PARAGRAPH.LEFT
    if rtl:
        _set_paragraph_rtl(paragraph)
        paragraph.paragraph_format.right_indent = Cm(0)
    run = paragraph.add_run(text)
    _set_run_font(run, font_name, size_pt, color=BODY)
    if rtl:
        _set_run_rtl(run)


def _add_bullet(doc: Document, text: str, font_name: str, rtl: bool, size_pt: float) -> None:
    try:
        paragraph = doc.add_paragraph(style="List Bullet")
    except KeyError:
        paragraph = doc.add_paragraph()
        text = f"• {text}"
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.paragraph_format.line_spacing = 1.3
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT if rtl else WD_ALIGN_PARAGRAPH.LEFT
    if rtl:
        _set_paragraph_rtl(paragraph)
    run = paragraph.add_run(text)
    _set_run_font(run, font_name, size_pt, color=BODY)
    if rtl:
        _set_run_rtl(run)
