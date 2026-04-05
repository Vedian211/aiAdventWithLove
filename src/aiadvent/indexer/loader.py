"""Document loader: reads files from disk and returns structured documents."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


@dataclass
class Document:
    text: str
    metadata: dict = field(default_factory=dict)


SUPPORTED_EXTENSIONS = {".md", ".txt", ".py", ".pdf", ".toml"}


def load_pdf(path: str) -> str:
    try:
        import pdfplumber
        pages = []
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    pages.append(text)
        return "\n\n".join(pages)
    except ImportError:
        print(f"⚠️  pdfplumber not installed, skipping {path}")
        return ""


def load_file(path: str) -> Optional[Document]:
    p = Path(path)
    ext = p.suffix.lower()

    if ext not in SUPPORTED_EXTENSIONS:
        return None

    if ext == ".pdf":
        text = load_pdf(path)
    else:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()

    if not text.strip():
        return None

    return Document(
        text=text,
        metadata={
            "source": str(p),
            "title": p.name,
            "file_type": ext,
        },
    )


def load_directory(directory: str, extensions: set = None) -> List[Document]:
    extensions = extensions or SUPPORTED_EXTENSIONS
    docs = []

    for root, _, files in os.walk(directory):
        # skip hidden dirs and common non-content dirs
        if any(part.startswith(".") or part in ("__pycache__", "venv", ".venv", "node_modules")
               for part in Path(root).parts):
            continue

        for fname in sorted(files):
            if Path(fname).suffix.lower() in extensions:
                doc = load_file(os.path.join(root, fname))
                if doc:
                    docs.append(doc)

    return docs
