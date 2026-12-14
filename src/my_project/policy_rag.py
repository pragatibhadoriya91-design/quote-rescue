from pathlib import Path
from typing import List, Dict, Any
import chromadb
from pypdf import PdfReader

CHROMA_DIR = Path("./local_policy_rag")
COLLECTION_NAME = "company_policies"


def _get_collection():
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return client.get_or_create_collection(name=COLLECTION_NAME)


def chunk_text(text: str, chunk_size: int = 400, overlap: int = 60) -> List[str]:
    """Split text into overlapping ~400-character chunks."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    chunks = []
    start = 0
    while start < len(cleaned):
        end = start + chunk_size
        chunks.append(cleaned[start:end])
        start += chunk_size - overlap
    return chunks


def index_policy_text(doc_name: str, pages_with_text: List[Dict[str, Any]]) -> int:
    """
    Index policy text into ChromaDB.
    Deletes any older chunks for `doc_name` so stale rules are never retrieved.
    `pages_with_text` format: [{"page_number": 1, "text": "..."}]
    """
    collection = _get_collection()

    # Delete previous version of this document if it exists
    existing = collection.get(where={"doc_name": doc_name})
    if existing and existing.get("ids"):
        collection.delete(ids=existing["ids"])

    ids, documents, metadatas = [], [], []
    chunk_counter = 0

    for page in pages_with_text:
        page_num = page.get("page_number", 1)
        for chunk in chunk_text(page.get("text", "")):
            chunk_counter += 1
            ids.append(f"{doc_name}_p{page_num}_c{chunk_counter}")
            documents.append(chunk)
            metadatas.append({
                "doc_name": doc_name,
                "page_number": int(page_num),
                "is_active": True,
            })

    if documents:
        collection.add(ids=ids, documents=documents, metadatas=metadatas)
    return len(documents)


def index_policy_file(file_path: Path) -> int:
    """Index a .pdf, .md, or .txt policy file into ChromaDB."""
    doc_name = file_path.name
    pages_with_text = []

    if file_path.suffix.lower() == ".pdf":
        reader = PdfReader(str(file_path))
        for idx, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                pages_with_text.append({"page_number": idx, "text": text})
    else:
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        pages_with_text.append({"page_number": 1, "text": text})

    return index_policy_text(doc_name, pages_with_text)


def archive_policy_doc(doc_name: str) -> None:
    """Mark all chunks of a policy document inactive."""
    collection = _get_collection()
    existing = collection.get(where={"doc_name": doc_name})
    if existing and existing.get("ids"):
        collection.delete(ids=existing["ids"])


def query_policies(query_text: str, n_results: int = 3) -> List[Dict[str, Any]]:
    """Retrieve the top 2-3 active policy chunks matching a buyer question."""
    collection = _get_collection()
    if collection.count() == 0:
        return []

    results = collection.query(
        query_texts=[query_text],
        n_results=min(n_results, collection.count()),
        where={"is_active": True},
    )

    matches = []
    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    for doc, meta in zip(docs, metas):
        matches.append({
            "text": doc,
            "doc_name": meta.get("doc_name", "unknown"),
            "page_number": meta.get("page_number", 1),
        })
    return matches