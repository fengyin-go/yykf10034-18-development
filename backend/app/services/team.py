"""参赛队伍领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。
跨模块联动：列表和详情附带队伍当前所处的初赛分组，供赛事经理核对。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class TeamService(BaseModuleService):
    MODULE = "team"
    ENTITY = "队伍"
    OPERATION_TERM = "审核资格"
    LIST_FIELDS = [
        "队伍名称", "队长姓名", "成员数量", "所属单位", "报名日期",
        "审核状态", "资格等级", "当前分组", "分组确认单", "备注说明",
    ]
    REQUIRED_FIELDS = ["队伍名称", "队长姓名", "成员数量"]
    STATUS_ORDER = ["草稿", "待审核", "资格通过", "已淘汰"]
    ACTION_RULES = {"审核资格": "资格通过", "退回补充": "草稿", "标记淘汰": "已淘汰"}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is not None:
            # 新报名一律从草稿起算，资料待核验，不能直接带资格进入分组名单。
            entry["审核状态"] = entry.get("status", "草稿")
        return entry, missing

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is None:
            return entry, message
        # 审核状态与 status 保持同步，分组核对读取的是审核状态。
        entry["审核状态"] = entry.get("status", "")
        return entry, message

    def _decorate(self, team: dict[str, Any] | None) -> dict[str, Any] | None:
        """把队伍当前的分组信息补到记录上；待核验或未分组时给出明确提示。"""
        if team is None:
            return None
        from app.services.group import team_grouping

        info = team_grouping(str(team.get("队伍名称", "")))
        if info:
            team["当前分组"] = f"{info['关联赛事']} {info['轮次']} {info['组别']}"
            team["分组确认单"] = info["分组确认单"]
        else:
            status = str(team.get("审核状态") or team.get("status") or "")
            team["当前分组"] = "未进入正式抽签名单" if status != "资格通过" else "未分组"
            team["分组确认单"] = ""
        return team

    def list_entries(self, **kwargs: Any):
        for row in store.rows(self.MODULE):
            self._decorate(row)
        return super().list_entries(**kwargs)

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return self._decorate(store.find(self.MODULE, entry_id))
