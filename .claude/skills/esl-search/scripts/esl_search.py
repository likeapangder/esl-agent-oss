#!/usr/bin/env python3
"""
ESL Search — local RAG over teaching materials.

Self-contained. Does not import from or touch any other skill.

Subcommands:
  index <path> [--collection NAME]   Index a file or directory (recursive).
  search <query> [--collection NAME] [--k N]   Retrieve top-k passages.
  status [--collection NAME]         Show stats about the index.
  reset  [--collection NAME] [--yes] Drop the collection.

Defaults:
  - DB path:       .rag/chroma/        (project root)
  - Collection:    esl_materials
  - Embedder:      BAAI/bge-small-en-v1.5  (downloaded once on first run)
  - Chunk size:    ~900 tokens, ~120 overlap (rough char-based approximation)

Supported file types: .pdf .txt .md .vtt .srt
Everything else is skipped with a warning.

Run from the project root so the .rag/ folder lands beside the rest of the project.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path
from typing import Iterable

# Resolve project root: this script lives at .claude/skills/esl-search/scripts/
PROJECT_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_DB_DIR = PROJECT_ROOT / ".rag" / "chroma"
DEFAULT_COLLECTION = "esl_materials"
EMBED_MODEL_NAME = "BAAI/bge-small-en-v1.5"

# Char-based chunking. ~4 chars/token avg English → 900 tokens ≈ 3600 chars.
CHUNK_CHARS = 3600
CHUNK_OVERLAP = 480

SUPPORTED_EXTS = {".pdf", ".txt", ".md", ".vtt", ".srt"}


def _eprint(*args, **kwargs):
    print(*args, file=sys.stderr, **kwargs)


def _lazy_imports():
    """Import heavy deps only when needed so --help stays fast."""
    try:
        import chromadb  # noqa: F401
        from sentence_transformers import SentenceTransformer  # noqa: F401
    except ImportError as e:
        _eprint(
            f"Missing dependency: {e.name}\n"
            "Install with:\n"
            "    python3 -m pip install chromadb sentence-transformers pypdf"
        )
        sys.exit(2)


def _read_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        _eprint("Missing dependency: pypdf. Install with: python3 -m pip install pypdf")
        sys.exit(2)
    reader = PdfReader(str(path))
    return "\n".join((p.extract_text() or "") for p in reader.pages)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _extract(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return _read_pdf(path)
    if ext in {".txt", ".md", ".vtt", ".srt"}:
        return _read_text(path)
    raise ValueError(f"Unsupported extension: {ext}")


def _chunk(text: str) -> list[str]:
    """Naive but effective char-window chunking with overlap."""
    text = text.strip()
    if not text:
        return []
    chunks: list[str] = []
    step = CHUNK_CHARS - CHUNK_OVERLAP
    for i in range(0, len(text), step):
        piece = text[i : i + CHUNK_CHARS].strip()
        if piece:
            chunks.append(piece)
    return chunks


def _iter_files(root: Path) -> Iterable[Path]:
    if root.is_file():
        yield root
        return
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            yield p


def _file_id(path: Path, chunk_idx: int) -> str:
    h = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:10]
    return f"{h}:{chunk_idx}"


def _get_collection(db_dir: Path, name: str, create: bool = True):
    import chromadb
    db_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(db_dir))
    if create:
        return client.get_or_create_collection(name=name)
    return client.get_collection(name=name)


def _get_embedder():
    from sentence_transformers import SentenceTransformer
    # Cached in ~/.cache/huggingface after first download (~130 MB).
    return SentenceTransformer(EMBED_MODEL_NAME)


def cmd_index(args: argparse.Namespace) -> int:
    _lazy_imports()
    root = Path(args.path).expanduser().resolve()
    if not root.exists():
        _eprint(f"Path does not exist: {root}")
        return 1

    # Optional: map local staging file -> external source label (e.g. gdrive://<id>)
    # Format: one "filename<TAB>label" pair per line.
    source_map: dict[str, str] = {}
    if args.source_map:
        smap_path = Path(args.source_map).expanduser().resolve()
        if not smap_path.exists():
            _eprint(f"--source-map file not found: {smap_path}")
            return 1
        for line in smap_path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or "\t" not in line:
                continue
            name, label = line.split("\t", 1)
            source_map[name.strip()] = label.strip()

    collection = _get_collection(Path(args.db), args.collection)
    embedder = _get_embedder()

    total_files = 0
    total_chunks = 0
    skipped: list[Path] = []

    for fp in _iter_files(root):
        try:
            text = _extract(fp)
        except Exception as e:
            _eprint(f"  ! skip {fp}: {e}")
            skipped.append(fp)
            continue
        chunks = _chunk(text)
        if not chunks:
            _eprint(f"  ! skip {fp}: no extractable text")
            skipped.append(fp)
            continue

        # Resolve the externally-meaningful source label
        source_label = source_map.get(fp.name, str(fp))

        ids = [_file_id(Path(source_label), i) for i in range(len(chunks))]
        metadatas = [
            {
                "source": source_label,
                "filename": fp.name,
                "chunk": i,
                "n_chunks": len(chunks),
            }
            for i in range(len(chunks))
        ]
        embeddings = embedder.encode(chunks, show_progress_bar=False).tolist()
        # upsert so re-indexing the same file replaces its chunks
        collection.upsert(
            ids=ids,
            documents=chunks,
            embeddings=embeddings,
            metadatas=metadatas,
        )
        print(f"  + {fp.name}  ({len(chunks)} chunks)")
        total_files += 1
        total_chunks += len(chunks)

    print(
        f"\nIndexed {total_files} file(s), {total_chunks} chunk(s) into "
        f"'{args.collection}' at {args.db}"
    )
    if skipped:
        print(f"Skipped {len(skipped)} file(s).")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    _lazy_imports()
    try:
        collection = _get_collection(Path(args.db), args.collection, create=False)
    except Exception:
        _eprint(
            f"No index found for collection '{args.collection}' at {args.db}.\n"
            "Run: /esl-search index <path>"
        )
        return 1

    embedder = _get_embedder()
    q_emb = embedder.encode([args.query], show_progress_bar=False).tolist()
    res = collection.query(query_embeddings=q_emb, n_results=args.k)

    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    dists = res.get("distances", [[]])[0]

    if not docs:
        print("No results.")
        return 0

    for rank, (doc, meta, dist) in enumerate(zip(docs, metas, dists), 1):
        # cosine-ish distance → similarity for readability
        sim = max(0.0, 1.0 - float(dist))
        src = meta.get("source", "?")
        chunk_i = meta.get("chunk", "?")
        n_chunks = meta.get("n_chunks", "?")
        snippet = doc.strip().replace("\n", " ")
        if len(snippet) > 600:
            snippet = snippet[:600] + " …"
        print(f"\n— Result {rank}  (similarity {sim:.3f})")
        print(f"  source: {src}")
        print(f"  chunk:  {chunk_i}/{n_chunks}")
        print(f"  text:   {snippet}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    _lazy_imports()
    db_dir = Path(args.db)
    if not db_dir.exists():
        print(f"No DB at {db_dir}. Nothing indexed yet.")
        return 0
    try:
        collection = _get_collection(db_dir, args.collection, create=False)
    except Exception:
        print(f"Collection '{args.collection}' does not exist at {db_dir}.")
        return 0
    count = collection.count()
    print(f"Collection: {args.collection}")
    print(f"DB path:    {db_dir}")
    print(f"Chunks:     {count}")
    if count > 0:
        # Peek at unique sources via a metadata-only fetch
        sample = collection.get(include=["metadatas"], limit=min(count, 10000))
        sources = sorted({m.get("source", "?") for m in sample.get("metadatas", [])})
        print(f"Sources:    {len(sources)}")
        for s in sources[:20]:
            print(f"  - {s}")
        if len(sources) > 20:
            print(f"  … and {len(sources) - 20} more")
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    _lazy_imports()
    import chromadb
    if not args.yes:
        _eprint("Refusing to reset without --yes")
        return 1
    db_dir = Path(args.db)
    if not db_dir.exists():
        print("Nothing to reset.")
        return 0
    client = chromadb.PersistentClient(path=str(db_dir))
    try:
        client.delete_collection(args.collection)
        print(f"Deleted collection '{args.collection}'.")
    except Exception as e:
        _eprint(f"Could not delete collection: {e}")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="esl-search")
    parser.add_argument(
        "--db",
        default=str(DEFAULT_DB_DIR),
        help=f"Chroma DB path (default: {DEFAULT_DB_DIR})",
    )
    parser.add_argument(
        "--collection",
        default=DEFAULT_COLLECTION,
        help=f"Collection name (default: {DEFAULT_COLLECTION})",
    )

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_index = sub.add_parser("index", help="Index a file or directory")
    p_index.add_argument("path")
    p_index.add_argument(
        "--source-map",
        help="Path to a TSV file mapping local filename -> external source label "
        "(e.g. 'unit5.pdf<TAB>gdrive://abc123'). Used when staging Drive downloads.",
    )
    p_index.set_defaults(func=cmd_index)

    p_search = sub.add_parser("search", help="Search the index")
    p_search.add_argument("query")
    p_search.add_argument("--k", type=int, default=5)
    p_search.set_defaults(func=cmd_search)

    p_status = sub.add_parser("status", help="Show index stats")
    p_status.set_defaults(func=cmd_status)

    p_reset = sub.add_parser("reset", help="Delete the collection")
    p_reset.add_argument("--yes", action="store_true")
    p_reset.set_defaults(func=cmd_reset)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
