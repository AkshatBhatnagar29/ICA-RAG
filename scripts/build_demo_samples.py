"""Render the fictional fixture agreements to PDF for the demo workspace.

The parties and terms are invented; the text comes from tests/fixtures.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import fitz  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "phase8_contract.txt": "hosted-analytics-msa.pdf",
    "phase9_contract_a.txt": "acme-beta-msa-2025-draft.pdf",
    "phase9_contract_b.txt": "acme-beta-msa-2025-revised.pdf",
}


def paragraphs(text: str) -> list[str]:
    if "\n\n" in text.strip():
        parts = text.strip().split("\n\n")
    else:
        parts = text.strip().splitlines()
    return [re.sub(r"\s+", " ", part).strip() for part in parts if part.strip()]


def render(text: str, target: Path) -> None:
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    top = 64.0
    for index, paragraph in enumerate(paragraphs(text)):
        size = 15 if index == 0 else 10.5
        box = fitz.Rect(64, top, 531, 790)
        left = page.insert_textbox(box, paragraph, fontsize=size, fontname="helv", lineheight=1.35)
        if left < 0:
            page = document.new_page(width=595, height=842)
            top = 64.0
            box = fitz.Rect(64, top, 531, 790)
            left = page.insert_textbox(box, paragraph, fontsize=size, fontname="helv", lineheight=1.35)
        top = box.y1 - left + 16
    document.set_metadata({"title": paragraphs(text)[0]})
    document.save(target, garbage=4, deflate=True)
    document.close()


def main() -> int:
    for source, name in SOURCES.items():
        text = (ROOT / "tests/fixtures" / source).read_text(encoding="utf-8")
        for original, plain in {"’": "'", "“": '"', "”": '"', "—": "-"}.items():
            text = text.replace(original, plain)
        render(text, ROOT / "samples" / name)
        print(f"wrote samples/{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
