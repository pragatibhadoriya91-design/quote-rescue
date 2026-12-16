"""RAG (Retrieval Augmented Generation) Policy Knowledge Base using ChromaDB.

Stores chunked company written rules (payment terms, discount limits, quote validity, FAQs)
with doc_name and is_active=True metadata for semantic search during follow-up drafting.
"""

import os
from pathlib import Path
from typing import Optional


def get_chroma_client(collection_name: str = "policies") -> chromadb.PersistentClient:
    """Get ChromaDB persistent client with built-in CPU all-MiniLM-L6-v2 ONNX embeddings."""
    from config import Paths, CHROMA_DB_PATH
    
    # Ensure directory exists
    Paths.CHROMADB_DIR.mkdir(parents=True, exist_ok=True)
    
    return chromadb.PersistentClient(path=CHROMA_DB_PATH)


def create_policy_collection(client: chromadb.PersistentClient, collection_name: str = "policies") -> chromadb.Collection:
    """Create or get a policy collection with metadata schema."""
    # Use built-in CPU all-MiniLM-L6-v2 ONNX embeddings (default for ChromaDB)
    return client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},  # Cosine similarity for semantic search
    )


def chunk_text(text: str, chunk_size: int = 300, overlap: int = 50) -> list[dict]:
    """Split text into overlapping character-based chunks with doc_name metadata.
    
    Args:
        text: Policy document text to chunk
        chunk_size: Maximum characters per chunk (default 300)
        overlap: Overlap between chunks in characters (default 50)
    
    Returns:
        List of dictionaries with 'text' and 'doc_name' keys
    """
    chunks = []
    start = 0
    
    while start < len(text):
        end = start + chunk_size
        
        # Extract chunk text
        chunk_text = text[start:end]
        
        # Create metadata for this chunk
        metadata = {
            "is_active": True,
        }
        
        chunks.append({
            "text": chunk_text.strip(),
            "metadata": metadata,
        })
        
        # Move start past overlap region
        if end >= len(text):
            break
        
        start += chunk_size - overlap
    
    return chunks


def add_policies(
    client: chromadb.PersistentClient, 
    policies: list[dict],
    doc_name: Optional[str] = None,
) -> int:
    """Add policy documents to ChromaDB.
    
    Args:
        client: ChromaDB persistent client instance
        policies: List of dictionaries with 'name' and 'content' keys
        doc_name: Optional document name prefix for metadata
    
    Returns:
        Number of chunks added
    """
    collection = create_policy_collection(client)
    
    ids = []
    texts = []
    metadatas = []
    
    chunk_count = 0
    
    for policy in policies:
        policy_name = policy.get("name", "Unnamed Policy")
        content = policy.get("content", "")
        
        if not content.strip():
            continue
        
        # Chunk the policy text
        chunks = chunk_text(content)
        
        for i, chunk in enumerate(chunks):
            chunk_id = f"{policy_name}_{i}"
            
            ids.append(chunk_id)
            texts.append(chunk["text"])
            
            metadata = dict(chunk["metadata"])
            if doc_name:
                metadata["doc_name"] = doc_name
            
            metadatas.append(metadata)
            
            chunk_count += 1
    
    # Add all chunks to ChromaDB in one batch
    if ids:
        collection.add(
            documents=texts,
            ids=ids,
            metadatas=metadatas,
        )
    
    return chunk_count


def query_policies(
    client: chromadb.PersistentClient, 
    query_text: str, 
    n_results: int = 3,
) -> list[dict]:
    """Query policy knowledge base for relevant excerpts.
    
    Args:
        client: ChromaDB persistent client instance
        query_text: Query text to search against policies
        n_results: Number of results to return (default 3)
    
    Returns:
        List of dictionaries with 'text', 'metadata' keys containing policy excerpts
    """
    collection = create_policy_collection(client)
    
    # Query using cosine similarity
    results = collection.query(
        query_texts=[query_text],
        n_results=n_results,
        where={"is_active": True},  # Only active policies
    )
    
    # Flatten results into list of dicts
    policy_excerpts = []
    
    if results and len(results[0]) > 0:
        for i in range(len(results[0])):
            policy_excerpts.append({
                "text": results[0][i],
                "metadata": results["metadatas"][0][i] if "metadatas" in results else {},
            })
    
    return policy_excerpts


def purge_old_policies(
    client: chromadb.PersistentClient, 
    doc_name: str,
) -> int:
    """Remove all chunks for a specific document before re-uploading.
    
    Args:
        client: ChromaDB persistent client instance
        doc_name: Document name to purge
    
    Returns:
        Number of chunks removed
    """
    collection = create_policy_collection(client)
    
    # Delete all chunks matching the doc_name metadata
    deleted_count = collection.delete(
        where={"doc_name": doc_name},
    )
    
    return deleted_count


def get_all_active_policies(client: chromadb.PersistentClient) -> list[dict]:
    """Get all active policy documents from ChromaDB.
    
    Args:
        client: ChromaDB persistent client instance
    
    Returns:
        List of unique policy names with their content
    """
    collection = create_policy_collection(client)
    
    # Get all metadata to find unique doc_names
    metadata_result = collection.get(include=["metadatas"])
    
    if not metadata_result or not metadata_result["metadatas"]:
        return []
    
    # Group chunks by doc_name and reconstruct policies
    policy_chunks: dict[str, list[str]] = {}
    
    for meta in metadata_result["metadatas"]:
        doc_name = meta.get("doc_name", "Unknown")
        
        if doc_name not in policy_chunks:
            policy_chunks[doc_name] = []
        
        # Get corresponding text at same index
        texts_result = collection.get(include=["documents"])
        if texts_result and texts_result["documents"]:
            policy_chunks[doc_name].append(texts_result["documents"][0])
    
    # Reconstruct policies from chunks
    policies = []
    for doc_name, chunks in policy_chunks.items():
        policies.append({
            "name": doc_name,
            "content": "\n\n".join(chunks),
        })
    
    return policies

    texts = []
    metadatas = []
    
    for policy in policies:
        text = policy.get("text", "")
        doc_name = policy.get("doc_name", "policy_document")
        
        if not text.strip():
            continue
        
        chunks = chunk_text(text)
        
        for i, chunk in enumerate(chunks):
            ids.append(f"{doc_name}_chunk_{i}")
            texts.append(chunk)
            metadatas.append({"doc_name": doc_name, "is_active": True})
    
    if ids:
        collection.add(
            documents=texts,
            ids=ids,
            metadatas=metadatas,
        )
    
    return len(ids)


def query_policies(
    client: chromadb.Client,
    query_text: str,
    n_results: int = 3,
    collection_name: str = "policies"
) -> list[dict]:
    """Query ChromaDB for relevant policy chunks.
    
    Args:
        client: ChromaDB client instance
        query_text: Text to search for (e.g., email excerpt or question)
        n_results: Number of results to return
        collection_name: Name of the collection
        
    Returns:
        List of dicts with 'text', 'doc_name', and 'score' keys
    """
    collection = create_policy_collection(client, collection_name)
    
    results = collection.query(
        query_texts=[query_text],
        n_results=n_results,
        where={"is_active": True},  # Only return active policies
    )
    
    if not results or not results["documents"]:
        return []
    
    output = []
    for i, doc in enumerate(results["documents"][0]):
        output.append({
            "text": doc,
            "doc_name": results["metadatas"][0][i],
            "score": results["distances"][0][i] if results["distances"] else 0.0,
        })
    
    return output


def purge_old_policies(
    client: chromadb.Client,
    collection_name: str = "policies"
) -> int:
    """Purge all old chunks from the policy collection before re-upload."""
    collection = create_policy_collection(client, collection_name)
    deleted_count = collection.count()
    
    if deleted_count > 0:
        collection.delete(where={"": ""})
    
    return deleted_count


def get_all_active_policies(
    client: chromadb.Client,
    collection_name: str = "policies"
) -> list[dict]:
    """Get all active policy chunks."""
    collection = create_policy_collection(client, collection_name)
    
    results = collection.get(where={"is_active": True})
    
    if not results or not results["documents"]:
        return []
    
    policies = []
    for i, doc in enumerate(results["documents"]):
        policies.append({
            "text": doc,
            "doc_name": results["metadatas"][0][i],
        })
    
    return policies
