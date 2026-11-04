"""检索评估脚本（阶段 7）：输出 Hit@1 / MRR，可对比「纯向量 vs 混合 + RRF」。

用法（在 api/ 目录下执行）：

    .\\.venv\\Scripts\\python.exe scripts\\eval_retrieval.py ^
        --dataset scripts\\eval_dataset.example.json --user-id 1

    # 同时跑纯向量与混合检索，输出对比表
    .\\.venv\\Scripts\\python.exe scripts\\eval_retrieval.py ^
        --dataset scripts\\eval_dataset.example.json --user-id 1 --compare

数据集格式（JSON 数组，15～20 条为宜）：
    [{"question": "问题", "relevant_document_id": 目标文档 id}, ...]

指标口径：
- Hit@1：排序第 1 的命中是否来自目标文档（1/0 均值）；
- MRR：首个命中目标文档的排名倒数（1/rank）的均值，未命中记 0。
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

# 让脚本能 import 项目内的 app 包（脚本位于 api/scripts/ 下）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.repo.db.database import SessionLocal  # noqa: E402
from app.repo.repositories.user_repo import UserRepo  # noqa: E402
from app.service.retrieval_service import RetrievalService  # noqa: E402


def load_dataset(path: str) -> list[dict]:
    """读取并校验评估数据集。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise SystemExit("数据集必须是非空 JSON 数组")

    dataset: list[dict] = []
    for idx, row in enumerate(data, start=1):
        if not isinstance(row, dict):
            raise SystemExit(f"第 {idx} 条不是对象")
        question = str(row.get("question") or "").strip()
        if not question:
            raise SystemExit(f"第 {idx} 条缺少 question")
        try:
            target = int(row.get("relevant_document_id"))
        except (TypeError, ValueError):
            raise SystemExit(f"第 {idx} 条 relevant_document_id 不是整数") from None
        dataset.append({"question": question, "relevant_document_id": target})

    if any(item["relevant_document_id"] <= 0 for item in dataset):
        print("提示：存在 relevant_document_id <= 0 的样本，请替换为真实文档 id 后再评估。")
    return dataset


async def resolve_user_id(user_id: int | None, email: str | None) -> int:
    """解析目标用户：优先显式 user_id，否则按邮箱查库。"""
    if user_id is not None:
        return user_id
    async with SessionLocal() as db:
        user = await UserRepo(db).get_by_email(email or "")
        if user is None:
            raise SystemExit(f"用户不存在：{email}")
        return user.id


async def evaluate(
    user_id: int,
    dataset: list[dict],
    folder_id: int | None,
    hybrid: bool,
    limit: int,
    verbose: bool,
) -> tuple[float, float, int]:
    """跑一遍检索并计算 Hit@1 / MRR。"""
    hit_at_1 = 0
    reciprocal_ranks = 0.0

    async with SessionLocal() as db:
        service = RetrievalService(db)
        for item in dataset:
            ranked = await service.rank_for_eval(
                user_id,
                item["question"],
                folder_id,
                hybrid=hybrid,
                limit=limit,
            )
            target = item["relevant_document_id"]
            rank = next(
                (i for i, hit in enumerate(ranked, start=1) if hit.document_id == target),
                None,
            )
            if rank is not None:
                if rank == 1:
                    hit_at_1 += 1
                reciprocal_ranks += 1.0 / rank

            if verbose:
                mark = f"rank={rank}" if rank is not None else "miss"
                print(f"  [{mark:>8}] {item['question']}")

    total = len(dataset)
    return hit_at_1 / total, reciprocal_ranks / total, total


def print_table(rows: list[tuple[str, float, float, int]]) -> None:
    """打印指标对比表。"""
    print()
    print(f"{'模式':<16}{'Hit@1':>8}{'MRR':>8}{'样本数':>8}")
    print("-" * 40)
    for name, hit1, mrr, total in rows:
        print(f"{name:<16}{hit1:>8.3f}{mrr:>8.3f}{total:>8d}")


async def main() -> None:
    parser = argparse.ArgumentParser(description="检索命中率评估（Hit@1 / MRR）")
    parser.add_argument("--dataset", required=True, help="评估数据集 JSON 路径")
    parser.add_argument("--user-id", type=int, default=None, help="检索所属用户 id")
    parser.add_argument("--email", default=None, help="按邮箱解析用户（与 --user-id 二选一）")
    parser.add_argument("--folder-id", type=int, default=None, help="限定文件夹（可选）")
    parser.add_argument("--compare", action="store_true", help="同时评估纯向量与混合检索")
    parser.add_argument("--limit", type=int, default=10, help="参与 MRR 计算的排序深度，默认 10")
    parser.add_argument("--verbose", action="store_true", help="逐条打印命中排名")
    args = parser.parse_args()

    if args.user_id is None and not args.email:
        parser.error("必须提供 --user-id 或 --email")

    dataset = load_dataset(args.dataset)
    user_id = await resolve_user_id(args.user_id, args.email)

    rows: list[tuple[str, float, float, int]] = []
    if args.compare:
        print("评估模式：纯向量")
        rows.append(
            ("纯向量", *await evaluate(user_id, dataset, args.folder_id, False, args.limit, args.verbose))
        )
        print("评估模式：混合 + RRF")
        rows.append(
            ("混合(RRF)", *await evaluate(user_id, dataset, args.folder_id, True, args.limit, args.verbose))
        )
    else:
        print("评估模式：混合 + RRF")
        rows.append(
            ("混合(RRF)", *await evaluate(user_id, dataset, args.folder_id, True, args.limit, args.verbose))
        )

    print_table(rows)


if __name__ == "__main__":
    asyncio.run(main())
