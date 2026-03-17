"""Chunking strategies: fixed-size and structural."""

import re
import uuid
from dataclasses import dataclass, field
from typing import List
from .loader import Document


@dataclass
class Chunk:
    chunk_id: str
    text: str
    metadata: dict = field(default_factory=dict)


# --------------- Fixed-size strategy ---------------

def chunk_fixed(doc: Document, chunk_size: int = 1000, overlap: int = 200) -> List[Chunk]:
    """Split document into fixed-size character chunks with overlap."""
    text = doc.text
    chunks = []
    start = 0

    while start < len(text):
        end = start + chunk_size
        chunk_text = text[start:end]

        chunks.append(Chunk(
            chunk_id=str(uuid.uuid4()),
            text=chunk_text,
            metadata={
                **doc.metadata,
                "strategy": "fixed",
                "char_count": len(chunk_text),
                "chunk_index": len(chunks),
            },
        ))

        start += chunk_size - overlap

    return chunks


# --------------- Structural strategy ---------------

def _split_markdown(text: str) -> List[tuple]:
    """Split markdown by headers, returns list of (section_title, section_text)."""
    pattern = r"^(#{1,4})\s+(.+)$"
    sections = []
    current_title = "intro"
    current_lines = []

    for line in text.split("\n"):
        match = re.match(pattern, line)
        if match:
            if current_lines:
                sections.append((current_title, "\n".join(current_lines).strip()))
            current_title = match.group(2).strip()
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_title, "\n".join(current_lines).strip()))

    return sections


def _split_python(text: str) -> List[tuple]:
    """Split python by top-level classes and functions."""
    pattern = r"^(class |def )"
    sections = []
    current_title = "module_header"
    current_lines = []

    for line in text.split("\n"):
        if re.match(pattern, line):
            if current_lines:
                sections.append((current_title, "\n".join(current_lines).strip()))
            # extract name
            name_match = re.match(r"^(?:class|def)\s+(\w+)", line)
            current_title = name_match.group(1) if name_match else "unknown"
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_title, "\n".join(current_lines).strip()))

    return sections


def _split_plain(text: str) -> List[tuple]:
    """Split plain text by double newlines (paragraphs)."""
    paragraphs = re.split(r"\n\s*\n", text)
    return [(f"paragraph_{i}", p.strip()) for i, p in enumerate(paragraphs) if p.strip()]


def chunk_structural(doc: Document) -> List[Chunk]:
    """Split document by structure: headers (md), functions (py), paragraphs (txt)."""
    file_type = doc.metadata.get("file_type", "")

    if file_type == ".md":
        sections = _split_markdown(doc.text)
    elif file_type == ".py":
        sections = _split_python(doc.text)
    else:
        sections = _split_plain(doc.text)

    chunks = []
    for i, (section_title, section_text) in enumerate(sections):
        if not section_text:
            continue
        chunks.append(Chunk(
            chunk_id=str(uuid.uuid4()),
            text=section_text,
            metadata={
                **doc.metadata,
                "strategy": "structural",
                "section": section_title,
                "char_count": len(section_text),
                "chunk_index": i,
            },
        ))

    return chunks


def chunk_documents(docs: List[Document], strategy: str = "fixed", **kwargs) -> List[Chunk]:
    """Chunk a list of documents using the specified strategy."""
    all_chunks = []
    for doc in docs:
        if strategy == "fixed":
            all_chunks.extend(chunk_fixed(doc, **kwargs))
        elif strategy == "structural":
            all_chunks.extend(chunk_structural(doc))
        else:
            raise ValueError(f"Unknown strategy: {strategy}")
    return all_chunks
