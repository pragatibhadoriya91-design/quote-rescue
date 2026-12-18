"""Local ChromaDB Policy Vault (100% offline CPU embeddings via ONNX all-MiniLM-L6-v2)."""

from pathlib import Path
from typing import List, Dict, Any
import chromadb
from pypdf import PdfReader

PROJECT_DIR = Path(__file__).resolve().parent
CHROMA_DIR = PROJECT_DIR / "local_policy_rag"
COLLECTION_NAME = "company_policies"

_client = None


def _get_collection():
    global _client
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    if _client is None:
        _client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return _client.get_or_create_collection(name=COLLECTION_NAME)


def chunk_text(text: str, chunk_size: int = 400, overlap: int = 60) -> List[str]:
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return []
    safe_size = max(50, int(chunk_size))
    safe_overlap = max(0, min(int(overlap), safe_size - 1))
    step = safe_size - safe_overlap

    chunks: List[str] = []
    start = 0
    while start < len(cleaned):
        end = start + safe_size
        chunks.append(cleaned[start:end])
        if end >= len(cleaned):
            break
        start += step
    return chunks


def index_policy_text(doc_name: str, pages_with_text: List[Dict[str, Any]]) -> int:
    safe_doc_name = Path(doc_name or "policy.txt").name
    collection = _get_collection()
    existing = collection.get(where={"doc_name": safe_doc_name})
    if existing and existing.get("ids"):
        collection.delete(ids=existing["ids"])

    ids: List[str] = []
    documents: List[str] = []
    metadatas: List[Dict[str, Any]] = []
    chunk_counter = 0

    for page in pages_with_text:
        page_num = int(page.get("page_number", 1) or 1)
        for chunk in chunk_text(page.get("text", "")):
            chunk_counter += 1
            ids.append(f"{safe_doc_name}_p{page_num}_c{chunk_counter}")
            documents.append(chunk)
            metadatas.append({
                "doc_name": safe_doc_name,
                "page_number": page_num,
                "is_active": True,
            })

    if documents:
        collection.add(ids=ids, documents=documents, metadatas=metadatas)
    return len(documents)


def index_policy_file(file_path: Path) -> int:
    doc_name = Path(file_path).name
    pages_with_text: List[Dict[str, Any]] = []

    if file_path.suffix.lower() == ".pdf":
        reader = PdfReader(str(file_path))
        for idx, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                pages_with_text.append({"page_number": idx, "text": text})
    else:
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        if text.strip():
            pages_with_text.append({"page_number": 1, "text": text})

    return index_policy_text(doc_name, pages_with_text)


def list_indexed_docs() -> List[Dict[str, Any]]:
    collection = _get_collection()
    if collection.count() == 0:
        return []
    data = collection.get(where={"is_active": True})
    counts: Dict[str, int] = {}
    for meta in data.get("metadatas") or []:
        name = meta.get("doc_name", "unknown")
        counts[name] = counts.get(name, 0) + 1
    return [{"doc_name": k, "chunks": v} for k, v in sorted(counts.items())]


def archive_policy_doc(doc_name: str) -> None:
    safe_doc_name = Path(doc_name or "").name
    if not safe_doc_name:
        return
    collection = _get_collection()
    existing = collection.get(where={"doc_name": safe_doc_name})
    if existing and existing.get("ids"):
        collection.delete(ids=existing["ids"])


def query_policies(query_text: str, n_results: int = 3) -> List[Dict[str, Any]]:
    clean_query = (query_text or "").strip()
    if not clean_query:
        return []
    collection = _get_collection()
    if collection.count() == 0:
        return []

    active = collection.get(where={"is_active": True})
    active_count = len(active.get("ids") or [])
    if active_count == 0:
        return []

    results = collection.query(
        query_texts=[clean_query],
        n_results=min(n_results, active_count),
        where={"is_active": True},
    )

    matches: List[Dict[str, Any]] = []
    docs = (results.get("documents") or [[]])[0]
    metas = (results.get("metadatas") or [[]])[0]
    for doc, meta in zip(docs, metas):
        matches.append({
            "text": doc,
            "doc_name": meta.get("doc_name", "unknown"),
            "page_number": meta.get("page_number", 1),
        })
    return matches