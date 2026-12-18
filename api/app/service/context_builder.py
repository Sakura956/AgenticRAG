"""引用溯源与上下文拼装。

从 chat_service 抽出来，供 LCEL 链、LangGraph 节点和测试共用，
避免「图谱模块 import 会话服务」造成循环依赖。
"""
from app.types.chat import Source
from app.types.web import WebResult

# sources 中 excerpt 的最大字符数（截断避免引用面板过长）
_EXCERPT_LIMIT = 200


def build_kb_sources_and_context(hits) -> tuple[list[Source], str]:
    """把融合后的命中转成 sources 列表 + 拼给 LLM 的上下文块。"""
    sources: list[Source] = []
    lines: list[str] = []
    for i, hit in enumerate(hits, start=1):
        excerpt = hit.content.strip().replace("\n", " ")
        if len(excerpt) > _EXCERPT_LIMIT:
            excerpt = excerpt[:_EXCERPT_LIMIT] + "…"
        sources.append(
            Source(
                index=i,
                document_id=hit.document_id,
                filename=hit.filename,
                chunk_index=hit.chunk_index,
                excerpt=excerpt,
                score=round(hit.rrf_score, 6) if hit.rrf_score else None,
                scope=getattr(hit, "scope", "personal"),
                org_id=getattr(hit, "org_id", None),
            )
        )
        lines.append(f"[{i}] ({hit.filename} #{hit.chunk_index}) {excerpt}")
    return sources, "\n".join(lines)


def build_web_sources_and_context(
    results: list[WebResult],
) -> tuple[list[Source], str]:
    """把联网结果转成 sources 列表（source_type="web"）+ 拼给 LLM 的上下文块。"""
    sources: list[Source] = []
    lines: list[str] = []
    for i, item in enumerate(results, start=1):
        excerpt = item.content.strip().replace("\n", " ")
        if len(excerpt) > _EXCERPT_LIMIT:
            excerpt = excerpt[:_EXCERPT_LIMIT] + "…"
        sources.append(
            Source(
                index=i,
                source_type="web",
                filename=item.title,
                excerpt=excerpt,
                score=item.score,
                url=item.url,
            )
        )
        lines.append(f"[{i}] ({item.title} {item.url}) {excerpt}")
    return sources, "\n".join(lines)


def source_snapshot(sources: list[Source]) -> dict:
    """把 sources 转成落库快照（编号字符串 → 精简映射，JSON 存储）。"""
    return {
        str(s.index): {
            "source_type": s.source_type,
            "filename": s.filename,
            "document_id": s.document_id,
            "chunk_index": s.chunk_index,
            "excerpt": s.excerpt,
            "url": s.url,
            "scope": s.scope,
            "org_id": s.org_id,
        }
        for s in sources
    }
