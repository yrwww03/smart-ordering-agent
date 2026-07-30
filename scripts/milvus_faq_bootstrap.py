#!/usr/bin/env python3
"""FAQ 向量库（Milvus）Bootstrap 脚本：建集合 -> 入库 -> 检索验证。"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Final

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from api.services.faq_data import FAQ_ITEMS
from api.services.faq_retriever import (
    FAQ_EMBEDDING_DIM,
    build_faq_text_for_embedding,
    _vector_for_milvus_query,
)

DEFAULT_DIMENSION: Final[int] = FAQ_EMBEDDING_DIM


def _read_env_int(name: str, default: int) -> int:
    """读取 int 环境变量，非法输入回退。"""

    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _read_env_bool(name: str, default: bool = False) -> bool:
    """读取 bool 环境变量，支持 1/true/yes/on。"""

    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _build_connection_args() -> dict[str, Any]:
    """把常用 Milvus 连接参数聚合到字典。"""

    host = os.getenv("MILVUS_HOST", "127.0.0.1").strip()
    if not host:
        raise RuntimeError("MILVUS_HOST 为空")

    return {
        "host": host,
        "port": _read_env_int("MILVUS_PORT", 19530),
        "user": os.getenv("MILVUS_USER"),
        "password": os.getenv("MILVUS_PASSWORD"),
        "token": os.getenv("MILVUS_TOKEN"),
        "secure": _read_env_bool("MILVUS_SECURE", False),
        "ca_cert_path": os.getenv("MILVUS_CA_CERT_PATH"),
        "timeout": float(os.getenv("MILVUS_TIMEOUT", "1.5")),
    }


def _normalize_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """过滤 None/空值，避免 Milvus 连接报异常。"""

    normalized = dict(kwargs)
    return {
        key: value
        for key, value in normalized.items()
        if value not in (None, "", 0)
    }


def _build_embeddings() -> list[list[float]]:
    """生成 FAQ 的 embedding 向量，维度与服务端保持一致。"""

    embeddings: list[list[float]] = []
    for item in FAQ_ITEMS:
        text = build_faq_text_for_embedding(item)
        embeddings.append(_vector_for_milvus_query(text, DEFAULT_DIMENSION))
    return embeddings


def _build_entities() -> dict[str, list[Any]]:
    """按 Milvus 字段名组装列式入库数据。"""

    embeddings = _build_embeddings()
    return {
        "id": [item.id for item in FAQ_ITEMS],
        "question": [item.question for item in FAQ_ITEMS],
        "answer": [item.answer for item in FAQ_ITEMS],
        "embedding": embeddings,
    }


def _build_hit_dump(hit: Any) -> dict[str, Any]:
    """从单条 hit 提取可读结果。"""

    output: dict[str, Any] = {}
    if hasattr(hit, "id"):
        output["id"] = getattr(hit, "id")
    if hasattr(hit, "score"):
        output["score"] = getattr(hit, "score")

    entity = getattr(hit, "entity", None)
    if isinstance(entity, dict):
        for key in ("id", "question", "answer", "score"):
            if key in entity and key not in output:
                output[key] = entity[key]
    return output


def bootstrap_milvus_collection(
    host: str,
    port: int,
    collection_name: str,
    id_field: str,
    question_field: str,
    answer_field: str,
    vector_field: str,
    dimension: int,
    recreate: bool,
    skip_create_index: bool = False,
) -> None:
    """创建并填充 FAQ collection，脚本模式下输出执行日志以便学习观察。"""

    try:
        from pymilvus import Collection, DataType, FieldSchema, CollectionSchema, connections, utility
    except ModuleNotFoundError as exc:
        raise RuntimeError("请先安装 pymilvus，再执行此脚本") from exc

    alias = "faq_bootstrap"
    connection_kwargs = _normalize_kwargs(
        {
            "host": host,
            "port": port,
            "alias": alias,
        }
    )
    connections.connect(**connection_kwargs)
    print(f"已连接 Milvus：{host}:{port} alias={alias}")

    try:
        if utility.has_collection(collection_name, using=alias):
            print(f"发现已存在集合：{collection_name}")
            if recreate:
                utility.drop_collection(collection_name, using=alias)
                print(f"已删除旧集合：{collection_name}")
            else:
                print("不重建集合，直接复用当前集合进行插入/检索验证")

        created_collection = False
        if not utility.has_collection(collection_name, using=alias):
            fields = [
                FieldSchema(
                    name=id_field,
                    dtype=DataType.INT64,
                    is_primary=True,
                    auto_id=False,
                ),
                FieldSchema(name=question_field, dtype=DataType.VARCHAR, max_length=512),
                FieldSchema(name=answer_field, dtype=DataType.VARCHAR, max_length=2048),
                FieldSchema(
                    name=vector_field,
                    dtype=DataType.FLOAT_VECTOR,
                    dim=dimension,
                ),
            ]
            schema = CollectionSchema(
                fields=fields,
                description="FAQ 语义检索集合（教学版）",
            )
            collection = Collection(name=collection_name, schema=schema, using=alias)
            created_collection = True
            print(f"已新建集合：{collection_name}, dimension={dimension}")
        else:
            collection = Collection(name=collection_name, using=alias)

        if len(collection.schema.fields) == 0:
            raise RuntimeError("集合 schema 为空，请重建集合")

        # 复用旧 collection 时先清理旧 FAQ；新建 collection 不需要执行空删除。
        if not created_collection:
            collection.delete(expr=f"{id_field} >= 0")
            collection.flush()
        entities = _build_entities()
        data = [entities[id_field], entities[question_field], entities[answer_field], entities[vector_field]]
        collection.insert(data)
        collection.flush()
        print(f"已插入 {len(FAQ_ITEMS)} 条 FAQ，状态={collection.num_entities}")

        if not skip_create_index:
            existing_index = {idx.field_name for idx in collection.indexes}
            if vector_field not in existing_index:
                collection.create_index(
                    field_name=vector_field,
                    index_params={
                        "index_type": "IVF_FLAT",
                        "metric_type": "COSINE",
                        "params": {"nlist": 16},
                    },
                )
                print(f"已为字段 {vector_field} 创建 IVF_FLAT 索引")

            else:
                print(f"字段 {vector_field} 已存在索引，跳过创建")

        collection.load()
        print("集合已 Load，可用于检索")
    finally:
        if connections.has_connection(alias):
            connections.disconnect(alias)


def verify_query(
    host: str,
    port: int,
    collection_name: str,
    vector_field: str,
    output_fields: list[str],
    query_text: str,
    limit: int,
) -> None:
    """用一个输入语句验证 Milvus 是否可检索到预期 FAQ。"""

    try:
        from pymilvus import Collection, connections
    except ModuleNotFoundError as exc:
        raise RuntimeError("请先安装 pymilvus，再执行此脚本") from exc

    alias = "faq_bootstrap_verify"
    connections.connect(
        host=host,
        port=port,
        alias=alias,
    )

    try:
        collection = Collection(name=collection_name, using=alias)
        collection.load()
        query_vector = _vector_for_milvus_query(query_text, DEFAULT_DIMENSION)
        results = collection.search(
            data=[query_vector],
            anns_field=vector_field,
            param={"metric_type": "COSINE", "params": {"nprobe": 10}},
            limit=limit,
            output_fields=output_fields,
        )
        hits = results[0] if results else []
        if not hits:
            print("检索结果为空，请检查 collection 与向量维度是否一致")
            return

        for idx, hit in enumerate(hits, start=1):
            payload = _build_hit_dump(hit)
            print(f"命中 #{idx}: {payload}")
    finally:
        if connections.has_connection(alias):
            connections.disconnect(alias)


def parse_args() -> argparse.Namespace:
    """解析脚本参数：是否重建集合、是否做 verify。"""

    parser = argparse.ArgumentParser(description="FAQ Milvus bootstrap")
    parser.add_argument("--recreate", action="store_true", help="是否重建集合")
    parser.add_argument(
        "--skip-create-index",
        action="store_true",
        help="是否跳过创建向量索引（教学调试可选）",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="插入后做一次检索验证",
    )
    parser.add_argument("--verify-query", default="营业", help="验证查询词")
    parser.add_argument("--verify-limit", type=int, default=3, help="验证返回条数")
    parser.add_argument("--host", default=os.getenv("MILVUS_HOST", "127.0.0.1"), help="Milvus Host")
    parser.add_argument("--port", type=int, default=_read_env_int("MILVUS_PORT", 19530), help="Milvus Port")
    parser.add_argument(
        "--collection",
        default=os.getenv("MILVUS_COLLECTION", "faq_embeddings"),
        help="Milvus collection 名",
    )
    parser.add_argument(
        "--id-field",
        default=os.getenv("MILVUS_ID_FIELD", "id"),
        help="主键字段名",
    )
    parser.add_argument(
        "--question-field",
        default=os.getenv("MILVUS_QUESTION_FIELD", "question"),
        help="问题字段名",
    )
    parser.add_argument(
        "--answer-field",
        default=os.getenv("MILVUS_ANSWER_FIELD", "answer"),
        help="回答字段名",
    )
    parser.add_argument(
        "--vector-field",
        default=os.getenv("MILVUS_VECTOR_FIELD", "embedding"),
        help="向量字段名",
    )
    parser.add_argument(
        "--dimension",
        type=int,
        default=DEFAULT_DIMENSION,
        help="向量维度",
    )
    return parser.parse_args()


def main() -> int:
    """脚本入口：创建/重建集合并可选执行检索验证。"""

    args = parse_args()

    print("=== FAQ Milvus bootstrap 开始 ===")
    print(f"FAQ 条数：{len(FAQ_ITEMS)}")
    print(f"embedding 维度：{args.dimension}")

    connection_kwargs = _build_connection_args()
    if args.host:
        connection_kwargs["host"] = args.host
    if args.port:
        connection_kwargs["port"] = args.port
    print(f"连接参数：{connection_kwargs.get('host')}:{connection_kwargs.get('port')}")

    try:
        bootstrap_milvus_collection(
            host=connection_kwargs["host"],
            port=int(connection_kwargs["port"]),
            collection_name=args.collection,
            id_field=args.id_field,
            question_field=args.question_field,
            answer_field=args.answer_field,
            vector_field=args.vector_field,
            dimension=args.dimension,
            recreate=args.recreate,
            skip_create_index=args.skip_create_index,
        )
    except Exception as exc:
        print(f"bootstrap 失败：{exc}")
        return 1

    if args.verify:
        output_fields = [
            args.id_field,
            args.question_field,
            args.answer_field,
        ]
        verify_query(
            host=connection_kwargs["host"],
            port=int(connection_kwargs["port"]),
            collection_name=args.collection,
            vector_field=args.vector_field,
            output_fields=output_fields,
            query_text=args.verify_query,
            limit=args.verify_limit,
        )

    print("=== FAQ Milvus bootstrap 完成 ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
