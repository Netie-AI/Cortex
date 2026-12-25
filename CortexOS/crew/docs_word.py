"""A doc as a Word file. Plain OOXML with the standard library: nothing in the image makes one.

It is a normal Word document: real headings, real lists, tables with a header row that repeats,
checkboxes that tick, links that open, page numbers. Fonts are named for Latin and for Chinese.
There is no PDF maker in the image that does this well, so a PDF is the browser's own print.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable, Iterable, Mapping
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from CortexOS.crew import docs_text

MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_ACCENT, _INK, _MUTE, _LINE = "0D6B5C", "10201C", "4C5D58", "C9D5D1"
WIDE = 9026  # the text width of an A4 page with these margins, in twentieths of a point

#: What a link to a record or a figure says. The caller looks figures up; ``None`` keeps the words.
Said = Callable[[str, str], str | None]


def _text(value: str) -> str:
    return escape(_BAD.sub("", value))


def _run(text: str, marks: Iterable[str], more: str = "") -> str:
    marks = set(marks)
    props = ('<w:rStyle w:val="Code"/>' if "c" in marks else "") + more
    props += "".join(f"<w:{tag}/>" for mark, tag in (("b", "b"), ("i", "i"), ("s", "strike")) if mark in marks)
    parts = []
    for n, line in enumerate(text.split("\n")):
        parts.append("<w:br/>" if n else "")
        for m, bit in enumerate(line.split("\t")):
            parts.append("<w:tab/>" if m else "")
            parts.append(f'<w:t xml:space="preserve">{_text(bit)}</w:t>' if bit else "")
    return f"<w:r>{f'<w:rPr>{props}</w:rPr>' if props else ''}{''.join(parts)}</w:r>"


class _Word:
    def __init__(self, said: Said | None) -> None:
        self.said = said
        self.links: dict[str, str] = {}
        self.lists = 1  # numbering 1 is the bullets; each numbered list after it starts at one again
        self.ticks = 0

    def inline(self, text: str, more: str = "") -> str:
        out = []
        for words, marks, to in docs_text.parse_inline(text):
            if to.startswith("netie:"):
                out.append(_run((self.said(to, words) if self.said else None) or words, marks, more))
            elif to and docs_text.safe_link(to):
                rid = self.links.setdefault(to, f"link{len(self.links) + 1}")
                out.append(f'<w:hyperlink r:id="{rid}">{_run(words, marks, "<w:rStyle w:val=" + chr(34) + "Hyperlink" + chr(34) + "/>" + more)}</w:hyperlink>')
            else:
                out.append(_run(words, marks, more))
        return "".join(out)

    def tick(self, on: bool) -> str:
        self.ticks += 1
        return (
            f'<w:sdt><w:sdtPr><w:id w:val="{1000 + self.ticks}"/><w14:checkbox><w14:checked w14:val="{int(on)}"/>'
            '<w14:checkedState w14:val="2612" w14:font="MS Gothic"/><w14:uncheckedState w14:val="2610" w14:font="MS Gothic"/></w14:checkbox></w:sdtPr>'
            '<w:sdtContent><w:r><w:rPr><w:rFonts w:ascii="MS Gothic" w:hAnsi="MS Gothic" w:eastAsia="MS Gothic" w:hint="eastAsia"/></w:rPr>'
            f"<w:t>{chr(0x2612 if on else 0x2610)}</w:t></w:r></w:sdtContent></w:sdt><w:r><w:tab/></w:r>"
        )

    def body(self, blocks: Iterable[Mapping[str, Any]]) -> str:
        out: list[str] = []
        number = 0
        blocks = list(blocks)
        for at, one in enumerate(blocks):
            k, text = one["k"], one.get("t", "")
            before = blocks[at - 1]["k"] if at else ""
            room = '<w:spacing w:before="180"/>' if before == "table" or before in docs_text.LISTS and k not in docs_text.LISTS else ""
            if one.get("also"):
                who = "in another window" if one["also"] == "person" else f"by {one['also']}"
                out.append(self.para("Note", _run(f"Written at the same time {who}:", "")))
            if k != "ol" and not (k in docs_text.LISTS and one["d"]):
                number = 0
            if k == "table":
                out.append(self.table(one["rows"]))
                if at + 1 == len(blocks) or blocks[at + 1]["k"] == "table":
                    out.append("<w:p/>")
            elif k == "hr":
                out.append(f'<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="{_LINE}"/></w:pBdr></w:pPr></w:p>')
            elif k == "code":
                out.append(self.para("CodeBlock", _run(text, ""), room))
            elif k == "check":
                left = 425 * (one["d"] + 1)
                props = f'<w:tabs><w:tab w:val="left" w:pos="{left}"/></w:tabs><w:ind w:left="{left}" w:hanging="425"/>'
                out.append(self.para("ListParagraph", self.tick(one["on"]) + self.inline(text), props))
            elif k in {"ul", "ol"}:
                if k == "ol" and not number:
                    self.lists += 1
                    number = self.lists
                use = number if k == "ol" else 1
                out.append(self.para("ListParagraph", self.inline(text), f'<w:numPr><w:ilvl w:val="{one["d"]}"/><w:numId w:val="{use}"/></w:numPr>'))
            else:
                style = {"h1": "Heading1", "h2": "Heading2", "h3": "Heading3", "quote": "Quote"}.get(k, "")
                out.append(self.para(style, self.inline(text), "" if k[0] == "h" else room))
        return "".join(out)

    @staticmethod
    def para(style: str, runs: str, more: str = "") -> str:
        props = (f'<w:pStyle w:val="{style}"/>' if style else "") + more
        return f"<w:p>{f'<w:pPr>{props}</w:pPr>' if props else ''}{runs}</w:p>"

    def table(self, rows: list[list[str]]) -> str:
        n = len(rows[0])
        # wider columns where there are more words, but none narrower than a third of its share
        size = [min(60, max(4, *(len(docs_text.plain(r[c])) for r in rows))) for c in range(n)]
        share = [max(s / sum(size), 1 / n / 3) for s in size]
        width = [int(WIDE * s / sum(share)) for s in share]
        out = ['<w:tbl><w:tblPr><w:tblStyle w:val="Plain"/>', f'<w:tblW w:w="{WIDE}" w:type="dxa"/><w:tblLayout w:type="fixed"/><w:tblLook w:val="0020" w:firstRow="1"/></w:tblPr><w:tblGrid>']
        out += [f'<w:gridCol w:w="{w}"/>' for w in width] + ["</w:tblGrid>"]
        figures = [all(re.fullmatch(r"\W{0,3}[A-Z$]{0,3}\s?-?[\d,.]*\d%?|", docs_text.plain(r[c]).strip()) for r in rows[1:]) and any(r[c].strip() for r in rows[1:]) for c in range(n)]
        for at, row in enumerate(rows):
            out.append("<w:tr>" + ('<w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>' if at == 0 else "<w:trPr><w:cantSplit/></w:trPr>"))
            for c, cell in enumerate(row):
                side = '<w:jc w:val="right"/>' if figures[c] else ""
                out.append(f'<w:tc><w:tcPr><w:tcW w:w="{width[c]}" w:type="dxa"/></w:tcPr>{self.para("Cell", self.inline(cell), side)}</w:tc>')
            out.append("</w:tr>")
        return "".join(out) + "</w:tbl>"


def _styles() -> str:
    def style(sid: str, name: str, kind: str = "paragraph", *, para: str = "", run: str = "", based: str = "Normal", after: str = "", more: str = "") -> str:
        return (
            f'<w:style w:type="{kind}" w:styleId="{sid}"{more}><w:name w:val="{name}"/>'
            + (f'<w:basedOn w:val="{based}"/>' if based else "") + (f'<w:next w:val="{after}"/>' if after else "") + '<w:qFormat/>'
            + (f"<w:pPr>{para}</w:pPr>" if para else "") + (f"<w:rPr>{run}</w:rPr>" if run else "") + "</w:style>"
        )  # fmt: skip

    def head(n: int, size: int, before: int, after: int) -> str:
        return style(
            f"Heading{n}", f"heading {n}", after="Normal", run=f'<w:b/><w:color w:val="{_INK}"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/>',
            para=f'<w:keepNext/><w:keepLines/><w:spacing w:before="{before}" w:after="{after}" w:line="264" w:lineRule="auto"/><w:outlineLvl w:val="{n - 1}"/>',
        )

    line = "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="{_LINE}"/>' for side in ("top", "bottom", "insideH"))
    return (
        f'<w:styles xmlns:w="{_W}"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei" w:cs="Calibri"/>'
        f'<w:color w:val="{_INK}"/><w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="en-GB" w:eastAsia="zh-CN"/></w:rPr></w:rPrDefault>'
        '<w:pPrDefault><w:pPr><w:spacing w:after="140" w:line="288" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
        + style("Normal", "Normal", based="", more=' w:default="1"')
        + style("Title", "Title", after="Normal", para='<w:keepNext/><w:spacing w:before="0" w:after="60" w:line="240" w:lineRule="auto"/>', run=f'<w:b/><w:color w:val="{_INK}"/><w:sz w:val="44"/><w:szCs w:val="44"/>')
        + style("Subtitle", "Subtitle", after="Normal", para='<w:spacing w:after="320"/>', run=f'<w:color w:val="{_MUTE}"/><w:sz w:val="19"/>')
        + head(1, 32, 360, 100) + head(2, 27, 300, 80) + head(3, 23, 240, 60)
        + style("ListParagraph", "List Paragraph", para='<w:spacing w:after="60"/>')
        + style("Quote", "Quote", para=f'<w:pBdr><w:left w:val="single" w:sz="18" w:space="12" w:color="{_ACCENT}"/></w:pBdr><w:ind w:left="340"/>', run=f'<w:color w:val="{_MUTE}"/>')
        + style("CodeBlock", "Code Block", para='<w:shd w:val="clear" w:color="auto" w:fill="F0F5F3"/><w:spacing w:line="252" w:lineRule="auto"/>', run='<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:sz w:val="19"/>')
        + style("Note", "Note", after="Normal", para='<w:keepNext/><w:spacing w:after="20"/>', run='<w:color w:val="7D4B00"/><w:sz w:val="19"/>')
        + style("Cell", "Cell", para='<w:spacing w:before="50" w:after="50" w:line="252" w:lineRule="auto"/>', run='<w:sz w:val="20"/>')
        + style("Code", "Code", "character", based="", run='<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:shd w:val="clear" w:color="auto" w:fill="F0F5F3"/>')
        + style("Hyperlink", "Hyperlink", "character", based="", run=f'<w:color w:val="{_ACCENT}"/><w:u w:val="single"/>')
        + '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:tblPr><w:tblCellMar><w:left w:w="108" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
        + f'<w:style w:type="table" w:styleId="Plain"><w:name w:val="Plain"/><w:basedOn w:val="TableNormal"/><w:tblPr><w:tblBorders>{line}</w:tblBorders></w:tblPr>'
        f'<w:tblStylePr w:type="firstRow"><w:rPr><w:b/></w:rPr><w:tcPr><w:tcBorders><w:bottom w:val="single" w:sz="8" w:space="0" w:color="{_MUTE}"/></w:tcBorders></w:tcPr></w:tblStylePr></w:style></w:styles>'
    )


def _numbering(lists: int) -> str:
    def levels(fmt: Callable[[int], tuple[str, str]]) -> str:
        return "".join(
            f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val="{fmt(n)[0]}"/><w:lvlText w:val="{fmt(n)[1]}"/><w:lvlJc w:val="left"/>'
            f'<w:pPr><w:ind w:left="{425 * (n + 1)}" w:hanging="425"/></w:pPr></w:lvl>'
            for n in range(docs_text.MAX_DEPTH + 1)
        )

    dots = levels(lambda n: ("bullet", chr((0x2022, 0x25E6, 0x25AA)[n % 3])))
    ones = levels(lambda n: (("decimal", "lowerLetter", "lowerRoman")[n % 3], f"%{n + 1}."))
    nums = "".join(f'<w:num w:numId="{n}"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>' for n in range(2, lists + 1))
    return (
        f'<w:numbering xmlns:w="{_W}"><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>{dots}</w:abstractNum>'
        f'<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="multilevel"/>{ones}</w:abstractNum>'
        f'<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>{nums}</w:numbering>'
    )


def build(title: str, blocks: Iterable[Mapping[str, Any]], *, under: str = "", said: Said | None = None) -> bytes:
    """The .docx. ``under`` is one small line below the title, such as the date."""
    word = _Word(said)
    inside = (word.para("Title", _run(title, "")) if title else "") + (word.para("Subtitle", _run(under, "")) if under else "") + word.body(blocks)
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    kinds = "application/vnd.openxmlformats-officedocument.wordprocessingml."
    rel = f"{_R}/"
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="{kinds}document.main+xml"/><Override PartName="/word/styles.xml" ContentType="{kinds}styles+xml"/>'
        f'<Override PartName="/word/numbering.xml" ContentType="{kinds}numbering+xml"/><Override PartName="/word/footer1.xml" ContentType="{kinds}footer+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>',
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="r1" Type="{rel}officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="r2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>',
        "docProps/core.xml": '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{_text(title)}</dc:title></cp:coreProperties>",
        "word/document.xml": f'<w:document xmlns:w="{_W}" xmlns:r="{_R}" xmlns:w14="{_W14}" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="w14"><w:body>{inside}'
        '<w:sectPr><w:footerReference w:type="default" r:id="foot"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1300" w:right="1440" w:bottom="1300" w:left="1440" w:header="700" w:footer="600" w:gutter="0"/></w:sectPr></w:body></w:document>',
        "word/footer1.xml": f'<w:ftr xmlns:w="{_W}"><w:p><w:pPr><w:jc w:val="right"/></w:pPr><w:r><w:rPr><w:color w:val="{_MUTE}"/><w:sz w:val="18"/></w:rPr><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:rPr><w:color w:val="{_MUTE}"/><w:sz w:val="18"/></w:rPr><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f'<w:r><w:rPr><w:color w:val="{_MUTE}"/><w:sz w:val="18"/></w:rPr><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>',
        "word/styles.xml": _styles(),
        "word/numbering.xml": _numbering(word.lists),
    }
    links = "".join(f'<Relationship Id="{rid}" Type="{rel}hyperlink" Target={quoteattr(to)} TargetMode="External"/>' for to, rid in word.links.items())
    parts["word/_rels/document.xml.rels"] = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="styles" Type="{rel}styles" Target="styles.xml"/><Relationship Id="numbers" Type="{rel}numbering" Target="numbering.xml"/>'
        f'<Relationship Id="foot" Type="{rel}footer" Target="footer1.xml"/>{links}</Relationships>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, text in parts.items():
            pack.writestr(name, head + text)
    return out.getvalue()
