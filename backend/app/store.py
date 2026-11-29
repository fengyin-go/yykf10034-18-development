"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
"""
from __future__ import annotations

from typing import Any

from app.seed import SEED_ROWS
from app.seed_group import GROUP_SEED


def _merged_seed() -> dict[str, list[dict[str, Any]]]:
    """通用样例数据 + 初赛分组场景数据，按模块合并，id 不重复。"""
    merged: dict[str, list[dict[str, Any]]] = {
        name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
    }
    for name, rows in GROUP_SEED.items():
        table = merged.setdefault(name, [])
        used_ids = {int(row.get("id", 0)) for row in table}
        for row in rows:
            if int(row.get("id", 0)) in used_ids:
                raise ValueError(f"示例数据 {name}#{row.get('id')} 的 id 重复")
            used_ids.add(int(row.get("id", 0)))
            table.append(dict(row))
    return merged


class Store:
    def __init__(self) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = _merged_seed()

    def reset(self) -> None:
        """把内存数据恢复到示例数据初始状态（测试和本地演示用）。"""
        self._tables = _merged_seed()

    def module_names(self) -> list[str]:
        return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()
