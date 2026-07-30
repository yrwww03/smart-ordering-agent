"""FAQ 检索服务。

学习目标：先打通 Milvus 分支的数据流，再保留本地 fallback，保证联想功能在没有向量库时也稳定可用。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from collections import Counter
from math import sqrt
from typing import Any, Final

from api.schemas.faq import FaqSuggestion

logger = logging.getLogger(__name__)

FAQ_EMBEDDING_DIM: Final[int] = int(os.getenv("FAQ_EMBEDDING_DIM", "128"))
DEFAULT_MILVUS_TIMEOUT_SECONDS: Final[float] = 1.5


def _read_env_int(name: str, default: int) -> int:
    """读取整数配置，兼容非法值时回退默认值。"""

    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        logger.warning(
            "%s 配置非整数，已回退为默认值 %s",
            name,
            default,
        )
        return default


def _read_env_bool(name: str, default: bool = False) -> bool:
    """读取布尔配置，值可为 1/true/yes/on。"""

    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def build_faq_text_for_embedding(item: FaqSuggestion) -> str:
    """构建用于相似度计算的 FAQ 文本：question + answer。"""

    question = (item.question or "").strip()
    answer = (item.answer or "").strip()
    if not question and not answer:
        return ""
    if not question:
        return answer
    if not answer:
        return question
    return f"{question}\n\n{answer}"


def _tokenize(text: str) -> list[str]:
    """简单 tokenizer，兼容英文单词和中文单字。"""

    normalized = (text or "").strip().lower()
    if not normalized:
        return []
    word_tokens = re.findall(r"[a-zA-Z0-9]+", normalized)
    char_tokens = [ch for ch in normalized if "\u4e00" <= ch <= "\u9fff"]
    return [token for token in (*word_tokens, *char_tokens) if token]


def _vector_from_text(
    text: str,
    vocabulary: dict[str, int] | None = None,
) -> tuple[list[float], dict[str, int]]:
    """将文本转成归一化词频向量。"""

    tokens = Counter(_tokenize(text))
    if not tokens:
        return [], {}

    if vocabulary is None:
        vocabulary = {token: idx for idx, token in enumerate(tokens.keys())}

    raw = [0.0] * len(vocabulary)
    for token, cnt in tokens.items():
        idx = vocabulary.get(token)
        if idx is None:
            continue
        raw[idx] = float(cnt)

    length = sqrt(sum(item * item for item in raw))
    if length == 0:
        return [0.0] * len(raw), vocabulary
    return [value / length for value in raw], vocabulary


def _vector_for_milvus_query(text: str, dimension: int) -> list[float]:
    """学习阶段的哈希 embedding：固定长度、可复现、可用于 Milvus 测试搜索。"""

    tokens = _tokenize(text)
    if not tokens:
        return [0.0] * dimension
    if dimension <= 0:
        return []

    vector = [0.0] * dimension
    for token in tokens:
        digest = hashlib.md5(token.encode("utf-8")).hexdigest()
        idx = int(digest[:8], 16) % dimension
        vector[idx] += 1.0

    norm = sqrt(sum(item * item for item in vector))
    if norm == 0:
        return vector
    return [item / norm for item in vector]


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    """计算同空间余弦相似度。"""

    if not left or not right:
        return 0.0
    size = max(len(left), len(right))
    if len(left) < size:
        left = left + [0.0] * (size - len(left))
    if len(right) < size:
        right = right + [0.0] * (size - len(right))

    dot = sum(x * y for x, y in zip(left, right))
    if dot <= 0:
        return 0.0
    return dot


def recommend_faq_with_vector_similarity(
    query: str,
    limit: int,
    faq_items: list[FaqSuggestion],
) -> list[FaqSuggestion]:
    """本地向量相似度路径（学习阶段 fallback 主路径）。"""

    normalized_query = (query or "").strip().lower()
    if not normalized_query or not faq_items or limit < 1:
        return []

    corpus_texts = [build_faq_text_for_embedding(item) for item in faq_items]
    vocab: dict[str, int] = {}
    for text in corpus_texts:
        for token in _tokenize(text):
            if token not in vocab:
                vocab[token] = len(vocab)

    query_vector, _ = _vector_from_text(normalized_query, vocabulary=vocab)
    scored_items: list[tuple[float, int, FaqSuggestion]] = []
    for idx, item in enumerate(faq_items):
        doc_vector, _ = _vector_from_text(corpus_texts[idx], vocabulary=vocab)
        score = _cosine_similarity(query_vector, doc_vector)
        if score <= 0:
            continue
        scored_items.append((score, item.id, item))

    scored_items.sort(key=lambda item: (item[0], -item[1]), reverse=True)
    return [entry[2] for entry in scored_items[:limit]]


def _fallback_similarity(query: str, text: str) -> float:
    """保底字符级匹配，作为向量无结果时的补偿。"""

    from difflib import SequenceMatcher

    normalized_query = (query or "").strip().lower()
    normalized_text = (text or "").strip().lower()
    if not normalized_query or not normalized_text:
        return 0.0
    return SequenceMatcher(None, normalized_query, normalized_text).ratio()


def recommend_faq_with_fallback(
    query: str,
    limit: int,
    faq_items: list[FaqSuggestion],
) -> list[FaqSuggestion]:
    """兼容 fallback 入口。"""

    return recommend_faq_with_vector_similarity(query, limit, faq_items)


def _is_milvus_mode_enabled() -> bool:
    """判断当前调用是否进入 Milvus 主路径。"""

    return os.getenv("FAQ_RETRIEVAL_MODE", "fallback").strip().lower() == "milvus"


def _is_mock_mode() -> bool:
    """学习阶段的模拟 Milvus 开关。"""

    return _read_env_bool("FAQ_MOCK_MILVUS")


def _extract_faq_id(raw: Any) -> int | None:
    """从各种返回结构中提取 FAQ 的 id。"""

    if isinstance(raw, dict):
        for key in ("id", "faq_id", "pk", "question_id"):
            value = raw.get(key)
            if value is None:
                continue
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
        return None

    if isinstance(raw, (list, tuple)):
        if not raw:
            return None
        try:
            return int(raw[0])
        except (TypeError, ValueError):
            return None

    if hasattr(raw, "entity") and isinstance(raw.entity, dict):
        for key in ("id", "faq_id", "pk", "question_id"):
            if key in raw.entity:
                try:
                    return int(raw.entity.get(key))
                except (TypeError, ValueError):
                    pass

    for attr in ("id", "pk"):
        if hasattr(raw, attr):
            value = getattr(raw, attr)
            try:
                return int(value)
            except (TypeError, ValueError):
                pass

    return None


def _extract_faq_question_and_answer(raw: Any) -> tuple[str, str]:
    """从检索结果对象里提取 question/answer 字段。"""

    if isinstance(raw, dict):
        return str(raw.get("question", "") or ""), str(raw.get("answer", "") or "")

    if isinstance(raw, (list, tuple)):
        question = str(raw[2]) if len(raw) > 2 else ""
        answer = str(raw[3]) if len(raw) > 3 else ""
        return question, answer

    if hasattr(raw, "entity") and isinstance(raw.entity, dict):
        entity = raw.entity
        return str(entity.get("question", "") or ""), str(entity.get("answer", "") or "")

    return "", ""


def _extract_hit_score(raw: Any) -> float | None:
    """从结果结构里抽取相似度分数。"""

    if isinstance(raw, dict):
        for key in ("score", "distance", "similarity"):
            value = raw.get(key)
            if value is None:
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                pass
        return None

    if hasattr(raw, "score"):
        try:
            return float(getattr(raw, "score"))
        except (TypeError, ValueError):
            pass

    return None


def _normalize_faq_payload(
    faq_items: list[FaqSuggestion],
    raw_result: list[tuple[int, int]] | list[dict] | list[FaqSuggestion] | list[Any],
) -> list[FaqSuggestion]:
    """将 Milvus/模拟结果统一转成 FaqSuggestion。"""

    if not raw_result:
        return []

    normalized: list[FaqSuggestion] = []
    local_map: dict[int, FaqSuggestion] = {
        int(item.id): item for item in faq_items
    }

    for raw_item in raw_result:
        if isinstance(raw_item, FaqSuggestion):
            normalized.append(raw_item)
            continue

        item_id = _extract_faq_id(raw_item)
        if item_id is None:
            continue

        local_item = local_map.get(item_id)
        question, answer = _extract_faq_question_and_answer(raw_item)
        if local_item is not None:
            if not question and local_item.question:
                question = local_item.question
            if not answer and local_item.answer:
                answer = local_item.answer

        if not question and not answer:
            continue

        normalized.append(
            FaqSuggestion(
                id=item_id,
                question=question,
                answer=answer,
            )
        )

    return normalized


def _milvus_search_real(
    query: str,
    limit: int,
    faq_items: list[FaqSuggestion],
) -> list[dict[str, Any]]:
    """真实 Milvus 检索分支（学习环境可模拟安装后打通）。"""

    host = os.getenv("MILVUS_HOST", "127.0.0.1").strip()
    port = _read_env_int("MILVUS_PORT", 19530)
    collection_name = os.getenv("MILVUS_COLLECTION", "faq_embeddings").strip()
    vector_field = os.getenv("MILVUS_VECTOR_FIELD", "embedding").strip()
    id_field = os.getenv("MILVUS_ID_FIELD", "id").strip()
    output_fields = [
        field.strip()
        for field in os.getenv("MILVUS_OUTPUT_FIELDS", id_field)
        .split(",")
        if field.strip()
    ]
    metric_type = os.getenv("MILVUS_METRIC_TYPE", "COSINE").strip().upper()
    nprobe = _read_env_int("MILVUS_NPROBE", 10)
    timeout = float(os.getenv("MILVUS_TIMEOUT", DEFAULT_MILVUS_TIMEOUT_SECONDS))

    if not host:
        raise RuntimeError("Milvus 主机未配置：MILVUS_HOST 为空")
    if "://" in host:
        raise RuntimeError("Milvus 主机配置应为 IP 或主机名，不需要协议前缀")

    try:
        from pymilvus import Collection, connections, utility
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("未安装 pymilvus，无法进行真实 Milvus 检索") from exc

    alias = "faq_retriever"
    user = os.getenv("MILVUS_USER")
    password = os.getenv("MILVUS_PASSWORD")
    token = os.getenv("MILVUS_TOKEN")
    secure = _read_env_bool("MILVUS_SECURE", False)
    ca_cert_path = os.getenv("MILVUS_CA_CERT_PATH")
    kwargs = {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "token": token,
        "secure": secure,
        "ca_cert_path": ca_cert_path,
        "timeout": timeout,
    }
    kwargs = {k: v for k, v in kwargs.items() if v not in (None, "", 0)}

    try:
        if not connections.has_connection(alias):
            connections.connect(alias=alias, **kwargs)
        if not utility.has_collection(collection_name, using=alias):
            raise RuntimeError(f"Milvus 集合不存在: {collection_name}")

        collection = Collection(name=collection_name, using=alias)
        collection.load()

        query_vector = _vector_for_milvus_query(query, FAQ_EMBEDDING_DIM)
        search_params = {
            "metric_type": metric_type,
            "params": {
                "nprobe": nprobe,
            },
        }
        # 兼容不同搜索场景：如果 score 类型是 L2/Dot，后续统一为“越大越相关”。
        search_results = collection.search(
            data=[query_vector],
            anns_field=vector_field,
            param=search_params,
            limit=limit,
            output_fields=output_fields,
        )
        hits = search_results[0] if search_results else []
    finally:
        try:
            if connections.has_connection(alias):
                connections.disconnect(alias)
        except Exception:
            pass

    if not hits:
        return []

    raw: list[dict[str, Any]] = []
    for hit in hits:
        item_id = _extract_faq_id(hit)
        if item_id is None:
            continue
        score = _extract_hit_score(hit)
        question, answer = _extract_faq_question_and_answer(hit)
        payload: dict[str, Any] = {"id": item_id}
        if id_field != "id":
            payload[id_field] = item_id
        if score is not None:
            payload["score"] = score
        if question:
            payload["question"] = question
        if answer:
            payload["answer"] = answer
        raw.append(payload)

    return raw


def _milvus_search_placeholder(
    query: str,
    limit: int,
    faq_items: list[FaqSuggestion],
) -> list[FaqSuggestion]:
    """Milvus mock 分支：配置齐全且开关开启时，先用本地向量逻辑模拟。"""

    return recommend_faq_with_vector_similarity(query, limit, faq_items)


def _milvus_search(
    query: str,
    limit: int,
    faq_items: list[FaqSuggestion],
) -> list[FaqSuggestion]:
    """Milvus 路径主调度：mock 成功则先返回本地模拟，否则走真实检索。"""

    # 先通过开关确认是否进入学习 mock，避免在无服务环境误报。
    if _is_mock_mode():
        return _milvus_search_placeholder(query, limit, faq_items)

    # 实际 Milvus 检索，若连接/查询失败由上层决定是否 fallback。
    raw_result = _milvus_search_real(query, limit, faq_items)
    normalized = _normalize_faq_payload(faq_items, raw_result)
    if not normalized:
        # 没有命中时保留空结果，由上层决定是否二次回退。
        return []
    return normalized[:limit]


def recommend_faq(
    query: str,
    limit: int,
    faq_items: list[FaqSuggestion],
    *,
    enable_fallback: bool = True,
) -> list[FaqSuggestion]:
    """统一入口：优先 Milvus，失败则 fallback。"""

    if limit < 1:
        return []

    if _is_milvus_mode_enabled():
        try:
            # 模拟结果或真实 Milvus 结果均先返回。
            result = _milvus_search(query, limit, faq_items)
            if result:
                return result[:limit]
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Milvus 检索失败，自动降级到本地 fallback，原因: %s",
                exc,
            )
            if not enable_fallback:
                raise

    # 默认走本地向量相似度。
    fallback_result = recommend_faq_with_vector_similarity(query, limit, faq_items)
    if fallback_result:
        return fallback_result

    # 双保险：本地向量都没打中时，再用轻量字符相似度补偿一次。
    normalized_query = (query or "").strip().lower()
    if not normalized_query:
        return []

    recovered: list[tuple[float, int, FaqSuggestion]] = []
    for item in faq_items:
        text = build_faq_text_for_embedding(item).lower()
        score = _fallback_similarity(normalized_query, text)
        if score > 0:
            recovered.append((score, item.id, item))

    recovered.sort(key=lambda item: (item[0], -item[1]), reverse=True)
    return [entry[2] for entry in recovered[:limit]]
