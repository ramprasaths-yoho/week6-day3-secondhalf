"""Task 1 - Metadata extraction.

Builds chunks (PDF / Word / TXT / Markdown) with metadata:
source, page, section, created_date, chunk_index, word_count, doc_type, ingested_at
"""
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import fitz  # PyMuPDF

MAX_WORDS = 150          # target chunk size
HEADING_DELTA = 1.0      # a block is a heading if its font is >= body size + 1pt
MAX_HEADING_WORDS = 15


# ----------------------------------------------------------------- helpers
def file_created_date(path):
    st = os.stat(path)
    ts = getattr(st, "st_birthtime", None) or st.st_ctime  # Windows: ctime = creation
    return datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def word_count(text):
    return len(text.split())


# ------------------------------------------------- extractors -> units
# A "unit" = (page, section_heading, paragraph_text)
def units_from_pdf(path):
    doc = fitz.open(path)

    # pass 1: body font size = most common size (weighted by characters)
    sizes = Counter()
    for page in doc:
        for b in page.get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                for sp in line["spans"]:
                    sizes[round(sp["size"], 1)] += len(sp["text"].strip())
    body_size = sizes.most_common(1)[0][0] if sizes else 11

    # pass 2: classify each block as heading or paragraph
    units, section = [], "Introduction"
    for page_no, page in enumerate(doc, start=1):
        for b in page.get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            text = " ".join(
                sp["text"] for line in b["lines"] for sp in line["spans"]
            ).strip()
            if not text:
                continue
            max_size = max(sp["size"] for line in b["lines"] for sp in line["spans"])
            if max_size >= body_size + HEADING_DELTA and word_count(text) <= MAX_HEADING_WORDS:
                section = text          # new heading, not content
            else:
                units.append((page_no, section, text))
    return units


def units_from_markdown(path):
    """Also used for .txt (txt simply has no '#' headings)."""
    text = Path(path).read_text(encoding="utf-8")
    units, section = [], "General"
    for para in [p.strip() for p in text.split("\n\n") if p.strip()]:
        if para.startswith("#"):
            section = para.lstrip("#").strip().split("\n")[0]
            rest = "\n".join(para.split("\n")[1:]).strip()
            if rest:
                units.append((1, section, rest))
        else:
            units.append((1, section, para))
    return units


def units_from_docx(path):
    import docx  # python-docx
    d = docx.Document(path)
    units, section = [], "General"
    for p in d.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        if p.style.name.lower().startswith(("heading", "title")):
            section = t
        else:
            units.append((1, section, t))  # Word has no fixed pages
    return units


EXTRACTORS = {
    ".pdf": ("PDF", units_from_pdf),
    ".docx": ("Word", units_from_docx),
    ".txt": ("TXT", units_from_markdown),
    ".md": ("TXT", units_from_markdown),
}


# ------------------------------------------------------------- chunking
def build_chunks(path, max_words=MAX_WORDS):
    path = Path(path)
    doc_type, extractor = EXTRACTORS[path.suffix.lower()]
    units = extractor(str(path))
    created = file_created_date(path)
    ingested = now_iso()

    chunks, buf, buf_key = [], [], None

    def flush():
        nonlocal buf
        if not buf:
            return
        text = "\n\n".join(buf)
        page, section = buf_key
        chunks.append({
            "source": path.name,
            "page": page,
            "section": section,
            "created_date": created,
            "chunk_index": len(chunks),
            "word_count": word_count(text),
            "doc_type": doc_type,
            "ingested_at": ingested,
            "text": text,
        })
        buf = []

    for page, section, para in units:
        key = (page, section)
        if buf and (key != buf_key or word_count(" ".join(buf)) + word_count(para) > max_words):
            flush()
        buf_key = key
        buf.append(para)
    flush()
    return chunks


# ------------------------------------------------------------ JSONL + cite
def save_jsonl(chunks, out_path):
    with open(out_path, "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")


def describe_chunk(chunk):
    """policy.pdf, page 4, Leave Policy"""
    return f"{chunk['source']}, page {chunk['page']}, {chunk['section']}"


if __name__ == "__main__":
    import sys
    path = sys.argv[1]
    chunks = build_chunks(path)
    save_jsonl(chunks, "chunks.jsonl")
    print(f"{len(chunks)} chunks written to chunks.jsonl\n")
    for c in chunks[:3]:
        print(json.dumps({**c, "text": c["text"][:80] + "..."}, indent=2, ensure_ascii=False))
        print("Citation:", describe_chunk(c), "\n")
