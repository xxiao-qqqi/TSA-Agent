"""BM25 + 向量混合检索（RQ2 第一层）。

真实模式：bge 系列嵌入模型 + Chroma 向量库 + rank_bm25 稀疏通道。
离线模式：未安装模型或未建索引时自动退化为纯词法通道，保证骨架可跑通。
"""
from __future__ import annotations

import re
from typing import Any

from src.retrieval.structural_chunk import Chunk

try:
    import jieba
except ImportError:  # pragma: no cover
    jieba = None


def _tokenize(text: str) -> list[str]:
    if jieba is not None:
        return [t for t in jieba.lcut((text or "").lower()) if t.strip()]
    return re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", (text or "").lower())


def _clean_metadata(chunk: Chunk) -> dict[str, Any]:
    """Chroma 不接受 None 元数据，统一清洗成安全标量。"""
    return {
        "company": str(chunk.get("company") or ""),
        "year": int(chunk["year"]) if chunk.get("year") is not None else -1,
        "doc_type": str(chunk.get("doc_type") or "unknown"),
        "section": str(chunk.get("section") or ""),
        "page": int(chunk["page"]) if chunk.get("page") is not None else -1,
        "source": str(chunk.get("source") or "unknown"),
    }


def _normalize(scores: list[float]) -> list[float]:
    hi = max(scores) if scores else 0.0
    return [s / hi for s in scores] if hi > 0 else [0.0] * len(scores)


def build_chroma_where(
    company: str | None = None,
    years: list[int] | None = None,
    doc_types: list[str] | None = None,
) -> dict[str, Any] | None:
    """把元数据过滤条件转换成 Chroma 的 where 表达式。"""
    clauses: list[dict[str, Any]] = []
    if company:
        clauses.append({"company": company})
    if years:
        clauses.append({"year": {"$in": [int(y) for y in years]}})
    if doc_types:
        clauses.append({"doc_type": {"$in": doc_types}})
    if not clauses:
        return None
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


class HybridRetriever:
    """可插拔的混合检索器：BM25 稀疏通道 + bge/Chroma 稠密通道。"""

    def __init__(
        self,
        embedding_model: str = "BAAI/bge-small-zh-v1.5",
        device: str = "cuda",
        bm25_weight: float = 0.5,
        collection_name: str = "tsa_annual_reports",
        persist_dir: str | None = None,
    ) -> None:
        self.embedding_model = embedding_model
        self.device = device
        self.bm25_weight = bm25_weight
        self.collection_name = collection_name
        self.persist_dir = persist_dir
        self._chunks: list[Chunk] = []
        self._bm25: Any = None
        self._collection: Any = None
        self._encoder: Any = None

    def _get_encoder(self):
        if self._encoder is None:
            from sentence_transformers import SentenceTransformer

            self._encoder = SentenceTransformer(self.embedding_model, device=self.device)
        return self._encoder

    def _get_collection(self):
        if self._collection is None:
            import chromadb

            client = (
                chromadb.PersistentClient(path=self.persist_dir)
                if self.persist_dir
                else chromadb.Client()
            )
            self._collection = client.get_or_create_collection(self.collection_name)
        return self._collection

    def build(self, chunks: list[Chunk], rebuild: bool = False) -> None:
        """建索引：BM25 + Chroma。rebuild=True 时清空并重建向量集合。"""
        self._chunks = list(chunks)
        from rank_bm25 import BM25Okapi

        self._bm25 = BM25Okapi([_tokenize(c.get("text", "")) for c in self._chunks])

        collection = self._get_collection()
        if rebuild:
            try:
                client = (
                    chromadb.PersistentClient(path=self.persist_dir)
                    if self.persist_dir
                    else chromadb.Client()
                )
                client.delete_collection(self.collection_name)
            except Exception:
                pass
            collection = self._get_collection()
            existing = set(collection.get().get("ids", []))
            ids = [c.get("chunk_id", f"chunk-{i:04d}") for i, c in enumerate(self._chunks)]
            to_add = [i for i, cid in enumerate(ids) if cid not in existing]
        else:
            to_add = list(range(len(self._chunks)))
            ids = [c.get("chunk_id", f"chunk-{i:04d}") for i, c in enumerate(self._chunks)]

        if to_add:
            texts = [self._chunks[i].get("text", "") for i in to_add]
            embeddings = self._get_encoder().encode(texts, normalize_embeddings=True).tolist()
            collection.add(
                ids=[ids[i] for i in to_add],
                embeddings=embeddings,
                documents=texts,
                metadatas=[_clean_metadata(self._chunks[i]) for i in to_add],
            )

    def search(
        self,
        query: str,
        top_k: int = 8,
        use_hybrid: bool = True,
        company: str | None = None,
        years: list[int] | None = None,
        doc_types: list[str] | None = None,
    ) -> list[Chunk]:
        """返回融合排序后的 top_k 片段。"""
        if not self._chunks:
            return []
        n = min(len(self._chunks), max(top_k * 3, top_k))
        q_tokens = _tokenize(query)
        lexical = _normalize(list(self._bm25.get_scores(q_tokens)))

        dense = [0.0] * len(self._chunks)
        if self._collection is not None:
            where = build_chroma_where(company, years, doc_types)
            try:
                q_vec = self._get_encoder().encode([query], normalize_embeddings=True).tolist()
                res = self._collection.query(
                    query_embeddings=q_vec, n_results=n, where=where
                )
                id_to_idx = {
                    c.get("chunk_id", f"chunk-{i:04d}"): i
                    for i, c in enumerate(self._chunks)
                }
                for cid, sim in zip(res.get("ids", [[]])[0], res.get("distances", [[]])[0]):
                    if cid in id_to_idx:
                        dense[id_to_idx[cid]] = max(0.0, 1.0 - float(sim))
            except Exception:
                dense = [0.0] * len(self._chunks)
        dense = _normalize(dense)

        w = self.bm25_weight if use_hybrid else 0.0
        out: list[Chunk] = []
        for i, chunk in enumerate(self._chunks):
            if company and chunk.get("company") and chunk["company"] != company:
                continue
            if years and chunk.get("year") is not None and chunk["year"] not in years:
                continue
            if doc_types and chunk.get("doc_type") not in doc_types:
                continue
            item = Chunk(dict(chunk))
            item.update(
                {
                    "lexical_score": round(lexical[i], 6),
                    "dense_score": round(dense[i], 6),
                    "score": round((1 - w) * dense[i] + w * lexical[i], 6),
                }
            )
            out.append(item)
        out.sort(key=lambda d: d.get("score", 0.0), reverse=True)
        return out[:top_k]
