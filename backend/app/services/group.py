"""初赛分组领域服务：按参赛资格和所属单位核对分组确认单。

业务规则：
  1. 只有审核状态为「资格通过」的队伍才能进入正式抽签名单，资料仍待核验的报名
     不能越级进入分组名单。
  2. 同一赛事同一轮次内，两支所属单位相同的队伍即使各自审核通过，初赛也必须分到
     不同组；把同单位队伍放进同一组会被直接拒绝。
  3. 分组确认单按「一场对阵一条记录」登记，下发后由裁判逐场签认；未下发的分组
     不能用于赛程确认，也不能在事后补入队伍。
  4. 每条分组记录都保存登记时的队伍资格和分组依据，供赛程确认后回查。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

PRELIMINARY_KEYWORDS = ("初赛", "预赛", "资格赛", "小组赛", "第1轮", "第一轮")

GROUP_STATUS_DRAFT = "草稿"
GROUP_STATUS_ISSUED = "已下发"
GROUP_STATUS_SIGNED = "已签认"
GROUP_STATUS_VOID = "已作废"
SHEET_CLOSED_STATUSES = (GROUP_STATUS_ISSUED, GROUP_STATUS_SIGNED)


def is_preliminary_round(round_name: Any) -> bool:
    """判断轮次是否属于需要分组确认的初赛阶段。"""
    text = str(round_name or "")
    return any(keyword in text for keyword in PRELIMINARY_KEYWORDS)


def parse_matchup(text: Any) -> list[str]:
    """把「队伍A vs 队伍B」拆成两支队伍名称，兼容大小写分隔符。"""
    raw = str(text or "").strip()
    for separator in (" vs ", " VS ", " Vs ", "vs", "VS", "对阵"):
        if separator in raw:
            parts = [part.strip() for part in raw.split(separator, 1)]
            if len(parts) == 2 and all(parts):
                return parts
    return []


def find_team(team_name: str) -> dict[str, Any] | None:
    """按队伍名称查找参赛队伍，先精确匹配，再退回唯一包含匹配。"""
    name = str(team_name or "").strip()
    if not name:
        return None
    teams = store.rows("team")
    for team in teams:
        if str(team.get("队伍名称", "")).strip() == name:
            return team
    lowered = name.casefold()
    matches = [
        team for team in teams
        if lowered in str(team.get("队伍名称", "")).casefold()
        or str(team.get("队伍名称", "")).casefold() in lowered
    ]
    return matches[0] if len(matches) == 1 else None


def team_qualification(team_name: str) -> tuple[dict[str, Any] | None, str]:
    """返回队伍记录和当前审核状态。"""
    team = find_team(team_name)
    if team is None:
        return None, "未报名"
    return team, str(team.get("审核状态") or team.get("status") or "")


def is_qualified(team_name: str) -> bool:
    _, status = team_qualification(team_name)
    return status == "资格通过"


def _row_teams(row: dict[str, Any]) -> list[str]:
    team_a = str(row.get("队伍A", "")).strip()
    team_b = str(row.get("队伍B", "")).strip()
    if team_a and team_b:
        return [team_a, team_b]
    return parse_matchup(row.get("对阵", ""))


def grouping_sheet_name(row: dict[str, Any]) -> str:
    """分组确认单的展示名称。"""
    event = str(row.get("关联赛事", "")).strip()
    round_name = str(row.get("轮次", "")).strip()
    group_name = str(row.get("组别", "")).strip()
    return f"{event} {round_name} {group_name}分组确认单".strip()


def active_group_rows(event: str = "", round_name: str = "") -> list[dict[str, Any]]:
    """返回未作废的分组记录，可按赛事和轮次筛选。"""
    rows: list[dict[str, Any]] = []
    for row in store.rows("group"):
        if str(row.get("status", "")) == GROUP_STATUS_VOID:
            continue
        if event and str(row.get("关联赛事", "")) != event:
            continue
        if round_name and str(row.get("轮次", "")) != round_name:
            continue
        rows.append(row)
    return rows


def issued_group_rows(event: str = "", round_name: str = "") -> list[dict[str, Any]]:
    """返回已经下发（或已签认）的分组记录，即正式抽签名单。"""
    return [
        row for row in active_group_rows(event, round_name)
        if str(row.get("发榜状态", "")) in SHEET_CLOSED_STATUSES
    ]


def matchup_row(
    event: str,
    round_name: str,
    group_name: str,
    teams: list[str],
    *,
    issued_only: bool = False,
    exclude_id: int | None = None,
) -> dict[str, Any] | None:
    """在分组确认单中查找一场对阵，队伍顺序不敏感。"""
    wanted = {str(team).strip().casefold() for team in teams if str(team).strip()}
    if len(wanted) != 2:
        return None
    rows = issued_group_rows(event, round_name) if issued_only else active_group_rows(event, round_name)
    for row in rows:
        if exclude_id is not None and int(row.get("id", 0)) == exclude_id:
            continue
        if group_name and str(row.get("组别", "")) != group_name:
            continue
        row_teams = {str(team).strip().casefold() for team in _row_teams(row)}
        if row_teams == wanted:
            return row
    return None


def team_grouping(team_name: str, event: str = "") -> dict[str, Any] | None:
    """查询队伍当前所处的正式分组，返回赛事、轮次、组别和分组依据。"""
    wanted = str(team_name or "").strip().casefold()
    if not wanted:
        return None
    for row in issued_group_rows(event):
        if wanted in {str(team).strip().casefold() for team in _row_teams(row)}:
            return {
                "关联赛事": row.get("关联赛事", ""),
                "轮次": row.get("轮次", ""),
                "组别": row.get("组别", ""),
                "分组依据": row.get("分组依据", ""),
                "签认状态": row.get("签认状态", ""),
                "分组确认单": row.get("分组确认单") or grouping_sheet_name(row),
            }
    return None


def team_conflicts(
    group_name: str, event: str, round_name: str, team_name: str, unit: str,
    *, exclude_id: int | None = None,
) -> str:
    """检查把一支队伍放入某组是否违反同单位回避或重复编组。"""
    team_key = str(team_name or "").strip().casefold()
    for row in active_group_rows(event, round_name):
        if exclude_id is not None and int(row.get("id", 0)) == exclude_id:
            continue
        row_teams = {str(team).strip().casefold() for team in _row_teams(row)}
        if team_key in row_teams:
            return f"队伍「{team_name}」已列入「{row.get('组别', '')}」组，同一轮次不能重复编组"
        if str(row.get("组别", "")) != group_name:
            continue
        existing_units = {
            str(row.get("所属单位A", "")).strip(),
            str(row.get("所属单位B", "")).strip(),
        }
        if unit and unit in existing_units:
            other = str(row.get("对阵", "")).strip() or "同组对阵"
            return (
                f"所属单位「{unit}」已出现在「{group_name}」的{other}中，"
                "同单位队伍初赛须分到不同组"
            )
    return ""


def group_unit_conflict(
    event: str,
    round_name: str,
    group_name: str,
    candidates: list[tuple[str, str]],
    *,
    exclude_id: int | None = None,
) -> str:
    """同一组内出现同单位队伍时返回冲突说明。

    分组确认单按对阵逐条登记，同一组可能有多场对阵；只要组内（含本次拟编入的
    队伍）有两支同单位队伍，初赛就违反了同单位回避。
    """
    units: dict[str, str] = {}
    for other in active_group_rows(event, round_name):
        if exclude_id is not None and int(other.get("id", 0)) == exclude_id:
            continue
        if str(other.get("组别", "")) != group_name:
            continue
        for team_key, unit_key in (("队伍A", "所属单位A"), ("队伍B", "所属单位B")):
            team = str(other.get(team_key, "")).strip()
            unit = str(other.get(unit_key, "")).strip()
            if team and unit:
                units.setdefault(unit, team)
    for team, unit in candidates:
        team = str(team).strip()
        unit = str(unit).strip()
        if not team or not unit:
            continue
        if unit in units and units[unit].casefold() != team.casefold():
            return (
                f"「{group_name}」中「{units[unit]}」与「{team}」同属单位「{unit}」，"
                "同单位队伍初赛须分到不同组"
            )
        units.setdefault(unit, team)
    return ""


class GroupService(BaseModuleService):
    MODULE = "group"
    ENTITY = "分组确认单"
    OPERATION_TERM = "下发分组"
    LIST_FIELDS = [
        "关联赛事", "轮次", "组别", "对阵", "队伍A", "队伍B",
        "所属单位A", "所属单位B", "队伍A资格", "队伍B资格",
        "分组确认单", "签认状态", "发榜状态", "分组依据", "签认时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联赛事", "轮次", "组别"]
    STATUS_ORDER = ["草稿", "待下发", "已下发", "已签认", "已作废"]
    ACTION_RULES = {"下发分组": "已下发", "签认对阵": "已签认", "作废分组": "已作废"}
    NEGATIVE_ACTIONS = ["作废分组"]

    # ── 登记：先核对资格与同单位回避，再写入分组确认单 ──
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        prepared, error = self.prepare_values(values)
        if error:
            return None, [error]
        entry, missing = super().create_entry(prepared)
        if entry is None:
            return entry, missing
        entry["status"] = GROUP_STATUS_DRAFT
        entry["pending"] = True
        entry["abnormal"] = False
        return entry, []

    def prepare_values(
        self, values: dict[str, Any], *, exclude_id: int | None = None,
    ) -> tuple[dict[str, Any], str | None]:
        """校验分组规则并补全队伍资格、所属单位、对阵等派生字段。"""
        prepared = dict(values)
        event = str(prepared.get("关联赛事", "")).strip()
        round_name = str(prepared.get("轮次", "")).strip()
        group_name = str(prepared.get("组别", "")).strip()

        teams = [
            str(prepared.get("队伍A", "")).strip(),
            str(prepared.get("队伍B", "")).strip(),
        ]
        if not all(teams):
            teams = parse_matchup(prepared.get("对阵", ""))
        if len(teams) != 2 or not all(teams):
            return prepared, "对阵双方需列明两支队伍，格式如「队伍A vs 队伍B」"
        if teams[0] == teams[1]:
            return prepared, "同一支队伍不能与自己编入同一场初赛对阵"

        resolved: list[dict[str, Any]] = []
        for team_name in teams:
            team, status = team_qualification(team_name)
            if team is None:
                return prepared, f"队伍「{team_name}」尚未报名，不能进入正式抽签名单"
            if status != "资格通过":
                return prepared, (
                    f"队伍「{team.get('队伍名称', team_name)}」资料仍待核验"
                    f"（当前状态：{status or '未知'}），不能进入正式抽签名单"
                )
            resolved.append(team)

        units = [str(team.get("所属单位", "")).strip() for team in resolved]
        if units[0] and units[0] == units[1]:
            return prepared, (
                f"队伍「{resolved[0].get('队伍名称', teams[0])}」与"
                f"「{resolved[1].get('队伍名称', teams[1])}」同属单位「{units[0]}」，"
                "初赛须分到不同组，不能编入同一组"
            )

        if matchup_row(event, round_name, group_name, teams, exclude_id=exclude_id):
            return prepared, "分组确认单中已存在这场对阵，请勿重复登记"

        for team, unit in zip(resolved, units):
            conflict = team_conflicts(
                group_name, event, round_name, str(team.get("队伍名称", "")), unit,
                exclude_id=exclude_id)
            if conflict:
                return prepared, conflict

        prepared["队伍A"] = str(resolved[0].get("队伍名称", teams[0]))
        prepared["队伍B"] = str(resolved[1].get("队伍名称", teams[1]))
        prepared["对阵"] = f"{prepared['队伍A']} vs {prepared['队伍B']}"
        prepared["所属单位A"] = units[0]
        prepared["所属单位B"] = units[1]
        prepared["队伍A资格"] = "资格通过"
        prepared["队伍B资格"] = "资格通过"
        prepared["分组确认单"] = f"{event} {round_name} {group_name}分组确认单".strip()
        prepared["签认状态"] = "待签认"
        prepared["发榜状态"] = "未下发"
        if not str(prepared.get("分组依据", "")).strip():
            prepared["分组依据"] = (
                f"{round_name}分组表：按参赛资格和所属单位回避，"
                f"{prepared['队伍A']}（{units[0]}）与{prepared['队伍B']}（{units[1]}）"
                f"编入{group_name}"
            )
        prepared["签认时间"] = ""
        # 组内同单位兜底：登记的是对阵，一组多场时按全组核对同单位回避。
        conflict = group_unit_conflict(
            event, round_name, group_name,
            [(prepared["队伍A"], units[0]), (prepared["队伍B"], units[1])],
            exclude_id=exclude_id,
        )
        if conflict:
            return prepared, conflict
        return prepared, None

    # ── 动作：下发 / 签认 / 作废 ──
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        current = str(entry.get("status", ""))
        if current == GROUP_STATUS_VOID and action != "作废分组":
            return None, f"{self.ENTITY} {entry_id} 已作废，不能继续流转"

        if action == "下发分组":
            if current == GROUP_STATUS_SIGNED:
                return None, f"{self.ENTITY}已签认，无需重复下发"
            prepared, error = self.prepare_values(entry, exclude_id=int(entry.get("id", 0)))
            if error:
                return None, error
            entry.update(prepared)
            entry["status"] = GROUP_STATUS_ISSUED
            entry["发榜状态"] = GROUP_STATUS_ISSUED
            entry["签认状态"] = "待签认"
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, f"{self.ENTITY}已下发到领队，等待裁判逐场签认"

        if action == "签认对阵":
            if str(entry.get("发榜状态", "")) not in SHEET_CLOSED_STATUSES:
                return None, f"{self.ENTITY}尚未下发，不能签认对阵"
            prepared, error = self.prepare_values(entry, exclude_id=int(entry.get("id", 0)))
            if error:
                return None, error
            entry.update(prepared)
            entry["status"] = GROUP_STATUS_SIGNED
            entry["发榜状态"] = GROUP_STATUS_SIGNED
            entry["签认状态"] = "已签认"
            entry["签认时间"] = _now()
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, f"{self.ENTITY}对阵「{entry.get('对阵', '')}」已签认"

        if action == "作废分组":
            entry["status"] = GROUP_STATUS_VOID
            entry["发榜状态"] = GROUP_STATUS_VOID
            entry["pending"] = False
            entry["abnormal"] = True
            return entry, f"{self.ENTITY}已作废"

        return None, f"动作「{action}」暂不支持"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")
