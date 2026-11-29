"""赛程编排领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。
跨模块联动：
  - 确认初赛对阵前先读取关联的分组确认单，表上没有这场对阵不能变为已确认
  - 确认赛程后自动更新排名统计的参赛场次
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.group import (
    group_unit_conflict,
    is_preliminary_round,
    matchup_row,
    parse_matchup,
    team_grouping,
)
from app.store import store

# 赛程上固化分组依据的字段：确认后即使队伍资格或单位变动，也能回查当时的依据。
GROUP_EVIDENCE_FIELDS = (
    "分组确认单", "组别", "队伍A资格", "队伍B资格", "分组依据", "分组签认状态", "分组发榜状态",
)


class ScheduleService(BaseModuleService):
    MODULE = "schedule"
    ENTITY = "赛程单"
    OPERATION_TERM = "确认赛程"
    LIST_FIELDS = [
        "关联赛事", "轮次", "比赛日期", "比赛场地", "对阵双方", "裁判人员", "赛程状态",
        "分组确认单", "组别", "队伍A资格", "队伍B资格", "分组依据", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联赛事", "轮次", "比赛日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已结束"]
    ACTION_RULES = {"确认赛程": "已确认", "调整时间": "待确认", "标记结束": "已结束"}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 分组依据只能由分组确认单回填，登记时不允许客户端自带。
        cleaned = {
            key: value for key, value in values.items()
            if key not in GROUP_EVIDENCE_FIELDS
        }
        entry, missing = super().create_entry(cleaned)
        if entry is not None:
            for field in GROUP_EVIDENCE_FIELDS:
                entry.setdefault(field, "")
        return entry, missing

    def _group_check(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """读取关联分组确认单；初赛对阵必须在表上且已下发。"""
        round_name = entry.get("轮次", "")
        if not is_preliminary_round(round_name):
            return None, ""
        event = str(entry.get("关联赛事", ""))
        teams = parse_matchup(entry.get("对阵双方", ""))
        if len(teams) != 2:
            return None, (
                f"「{round_name}」为初赛轮次，赛程单需列明两支对阵队伍，"
                "才能核对分组确认单"
            )
        row = matchup_row(event, str(round_name), "", teams, issued_only=True)
        if row is None:
            return None, (
                f"分组确认单中没有「{entry.get('对阵双方', '')}」这场对阵，"
                "不能被确认为已确认"
            )
        # 同单位回避兜底：即便分组表填错，也不允许同单位两队在初赛同组。
        conflict = group_unit_conflict(
            event, str(round_name), str(row.get("组别", "")),
            [(str(row.get("队伍A", "")), str(row.get("所属单位A", ""))),
             (str(row.get("队伍B", "")), str(row.get("所属单位B", "")))],
        )
        if conflict:
            return None, conflict
        entry.update({
            "分组确认单": row.get("分组确认单") or _sheet_name(row),
            "组别": row.get("组别", ""),
            "队伍A资格": row.get("队伍A资格", ""),
            "队伍B资格": row.get("队伍B资格", ""),
            "分组依据": row.get("分组依据", ""),
            "分组签认状态": row.get("签认状态", ""),
            "分组发榜状态": row.get("发榜状态", ""),
        })
        return row, ""

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        group_row: dict[str, Any] | None = None
        if action == "确认赛程":
            group_row, error = self._group_check(entry)
            if error:
                return None, error
        entry, message = super().run_action(entry_id, action)
        if entry is None:
            return entry, message
        if group_row is not None:
            message += (
                f" | 已核对初赛分组：{entry.get('队伍A资格', '')}/"
                f"{entry.get('队伍B资格', '')}，组别「{entry.get('组别', '')}」"
            )
        # 跨模块联动：确认赛程 → 更新排名统计参赛场次
        if action == "确认赛程":
            from app.services.cross_module import on_schedule_confirmed
            cross_logs = on_schedule_confirmed(entry)
            if cross_logs:
                message += " | " + "；".join(cross_logs)
        return entry, message

    def _decorate(self, entry: dict[str, Any] | None) -> dict[str, Any] | None:
        """赛程详情附带两队当前分组，便于裁判回查分组依据。"""
        if entry is None or not is_preliminary_round(entry.get("轮次", "")):
            return entry
        teams = parse_matchup(entry.get("对阵双方", ""))
        for index, team in enumerate(teams, start=1):
            info = team_grouping(team, str(entry.get("关联赛事", "")))
            if info:
                entry.setdefault(f"队伍{index}资格", "资格通过")
                entry.setdefault(f"队伍{index}分组", f"{info['轮次']} {info['组别']}")
            else:
                entry.setdefault(f"队伍{index}分组", "未分组")
        return entry

    def list_entries(self, **kwargs: Any):
        for row in store.rows(self.MODULE):
            self._decorate(row)
        return super().list_entries(**kwargs)

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return self._decorate(store.find(self.MODULE, entry_id))


def _sheet_name(row: dict[str, Any]) -> str:
    return f"{row.get('关联赛事', '')} {row.get('轮次', '')} {row.get('组别', '')}分组确认单".strip()
