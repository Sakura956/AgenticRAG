"""一次性回填存量 Chroma 向量的 org_id=0（只改 metadata，不重新 embedding）。

升级组织多租户后，新检索按 `org_id=0` 过滤个人向量；历史向量缺少该字段会检索不到，
因此升级后、切换新代码前需要执行本脚本。脚本幂等，可重复运行。

用法（在 api/ 目录下）：
    python scripts/backfill_chroma_org_id.py
"""
import sys
from pathlib import Path

# 允许直接以脚本方式运行：把 api/ 加入模块搜索路径
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.repo.vector.vector_store import VectorStore  # noqa: E402


def main() -> None:
    """执行回填并输出更新条数。"""
    updated = VectorStore().backfill_missing_org_id()
    print(f"已回填 {updated} 条存量向量的 org_id=0")


if __name__ == "__main__":
    main()
