"""初赛分组确认单规则测试。

覆盖：
  1. 资料仍待核验的报名不能进入正式抽签名单
  2. 同单位两队即使各自资格通过，也不能编入初赛同一组
  3. 未下发/未列入分组确认单的对阵不能被赛程确认
  4. 赛程确认后固化当时的队伍资格与分组依据，旧对阵仍可回查
"""
from __future__ import annotations

import pytest

from app.services import service_for
from app.store import store

EVENT = "2026城市篮球联赛"
ROUND = "初赛"


def qualify(team_name: str) -> None:
    team = next(row for row in store.rows("team") if row["队伍名称"] == team_name)
    service_for("team").run_action(int(team["id"]), "审核资格")


class TestGroupQualification:
    def test_pending_team_cannot_enter_draw(self):
        group = service_for("group")
        entry, missing = group.create_entry({
            "关联赛事": EVENT, "轮次": ROUND, "组别": "B组",
            "对阵": "红乙队 vs 青锋队",
        })
        assert entry is None
        assert any("待核验" in message for message in missing)

    def test_qualified_teams_can_be_grouped(self):
        group = service_for("group")
        # 青锋队、白鹭队尚未编组；先把白鹭队资格核验通过
        qualify("白鹭队")
        entry, missing = group.create_entry({
            "关联赛事": EVENT, "轮次": ROUND, "组别": "C组",
            "对阵": "青锋队 vs 白鹭队",
        })
        assert missing == []
        assert entry is not None
        assert entry["队伍A资格"] == "资格通过"
        assert entry["队伍B资格"] == "资格通过"
        # 登记后位于草稿，尚未进入正式发榜名单
        assert entry["发榜状态"] == "未下发"


class TestSameUnitSeparation:
    def test_same_unit_pair_rejected_even_if_qualified(self):
        qualify("红乙队")
        group = service_for("group")
        entry, missing = group.create_entry({
            "关联赛事": EVENT, "轮次": ROUND, "组别": "B组",
            "对阵": "红甲队 vs 红乙队",
        })
        assert entry is None
        assert any("同属单位" in message for message in missing)

    def test_same_unit_cannot_join_same_group_via_other_match(self):
        qualify("红乙队")
        group = service_for("group")
        # 红甲在 A 组，红乙即便换一个对手，也不能进入 A 组
        entry, missing = group.create_entry({
            "关联赛事": EVENT, "轮次": ROUND, "组别": "A组",
            "对阵": "红乙队 vs 青锋队",
        })
        assert entry is None
        assert any("同单位" in message for message in missing)

    def test_same_unit_teams_allowed_in_different_groups(self):
        qualify("红乙队")
        group = service_for("group")
        entry, missing = group.create_entry({
            "关联赛事": EVENT, "轮次": ROUND, "组别": "B组",
            "对阵": "红乙队 vs 青锋队",
        })
        assert missing == []
        assert entry is not None


class TestScheduleGroupConfirmation:
    def test_match_not_on_sheet_cannot_be_confirmed(self):
        schedule = service_for("schedule")
        # 赛程 13 是红甲 vs 红乙，不在分组确认单上
        entry, message = schedule.run_action(13, "确认赛程")
        assert entry is None
        assert "分组确认单中" in message

    def test_match_on_issued_sheet_can_be_confirmed(self):
        schedule = service_for("schedule")
        entry, message = schedule.run_action(11, "确认赛程")
        assert entry is not None
        assert entry["status"] == "已确认"
        assert entry["分组确认单"] == f"{EVENT} {ROUND} B组分组确认单"
        assert entry["队伍A资格"] == "资格通过"
        assert entry["队伍B资格"] == "资格通过"

    def test_old_confirmed_match_keeps_original_basis(self):
        schedule = store.find("schedule", 10)
        assert schedule is not None
        assert schedule["status"] == "已确认"
        assert schedule["组别"] == "A组"
        assert "红甲队（红星体校）" in schedule["分组依据"]

        # 赛后红乙补交材料并通过资格，旧对阵的分组依据仍保留当时记录
        qualify("红乙队")
        schedule_service = service_for("schedule")
        refreshed = schedule_service.get_entry(10)
        assert refreshed["分组依据"] == schedule["分组依据"]
        assert refreshed["组别"] == "A组"

    def test_team_sheet_cannot_be_forged_on_create(self):
        schedule = service_for("schedule")
        entry, _ = schedule.create_entry({
            "关联赛事": EVENT, "轮次": ROUND, "比赛日期": "2026-12-03",
            "对阵双方": "红甲队 vs 蓝海队", "分组依据": "伪造依据", "组别": "Z组",
        })
        assert entry is not None
        assert entry["分组依据"] is None
        assert entry["组别"] is None
        # 确认时以分组确认单为准回填
        confirmed, _ = schedule.run_action(int(entry["id"]), "确认赛程")
        assert confirmed is not None
        assert confirmed["组别"] == "A组"


class TestGroupApiSurface:
    def test_group_module_registered(self):
        assert service_for("group") is not None
        assert service_for("group").ENTITY == "分组确认单"

    def test_group_list_exposed(self):
        items, total = service_for("group").list_entries(page=1, size=50)
        assert total >= 2
        assert any(item["组别"] == "A组" for item in items)

    def test_team_list_shows_current_group(self):
        items, _ = service_for("team").list_entries(page=1, size=100)
        rows = {item["队伍名称"]: item for item in items}
        assert rows["红甲队"]["当前分组"].endswith("A组")
        assert rows["红乙队"]["当前分组"] == "未进入正式抽签名单"

    def test_creating_group_rejects_pending_team(self):
        entry, messages = service_for("group").create_entry({
            "关联赛事": EVENT, "轮次": ROUND, "组别": "B组",
            "对阵": "红乙队 vs 青锋队",
        })
        assert entry is None
        assert any("待核验" in message for message in messages)

    def test_confirming_bad_match_fails(self):
        entry, message = service_for("schedule").run_action(13, "确认赛程")
        assert entry is None
        assert "分组确认单中" in message
