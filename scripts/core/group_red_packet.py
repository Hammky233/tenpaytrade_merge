"""群红包事件、推定群组和统计表构建。"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fractions import Fraction
import logging

import pandas as pd

from utils.columns import find_column

logger = logging.getLogger("TenpayMerge")


PERSONAL_STATS_COLUMNS = [
    "用户侧账号名称",
    "对手方ID",
    "对手侧账户名称",
    "对手方收款次数",
    "对手方接收金额元累计",
    "涉及群组数",
    "各群领取次数",
]

GROUP_STATS_COLUMNS = [
    "群组编号",
    "用户ID",
    "用户侧账号名称",
    "群红包次数",
    "发包总金额(元)",
    "平均发包金额(元)",
    "最大单笔金额(元)",
    "首次发包时间",
    "末次发包时间",
    "活跃天数",
    "领取人数",
    "领取人及次数",
]


@dataclass
class _RedPacketEvent:
    """一笔红包及其可观察到的领取成员。"""

    key: str
    user_key: str
    user_id: str
    user_names: set[str]
    date: str
    time: str
    timestamp: pd.Timestamp | None
    transaction_no: str
    expense_cents: int
    row_positions: list[int]
    members: set[str]
    member_names: dict[str, set[str]]
    receipt_cents: dict[str, int | None]

    @property
    def time_display(self) -> str:
        return f"{self.date} {self.time}".strip()


@dataclass
class _InferredGroup:
    """同一发包人下由严格成员重合规则推定出的群组。"""

    group_no: str
    user_key: str
    events: list[_RedPacketEvent] = field(default_factory=list)


def _clean_text(value) -> str:
    """把空值标准化为空字符串，避免把 nan 当作身份或单号。"""
    if value is None or pd.isna(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"", "nan", "none", "<na>"} else text


def _to_cents(value) -> int | None:
    """将元金额转换为整数分，避免浮点边界影响事件键和金额统计。"""
    text = _clean_text(value)
    if not text:
        return None
    try:
        return int((Decimal(text) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None


def _identity(prefix: str, identifier: str, name: str, fallback: str = "") -> str:
    """优先用 ID 区分身份，缺失时才使用名称，未知身份不参与成员集合。"""
    if identifier:
        return f"{prefix}ID:{identifier}"
    if name:
        return f"{prefix}NAME:{name}"
    return fallback


def _display_names(names: set[str]) -> str:
    """以稳定顺序展示同一 ID 曾出现过的名称。"""
    return "/".join(sorted(name for name in names if name))


def _member_id_for_display(identity: str) -> str:
    """将内部领取人身份转换为统计表中的对手方 ID。"""
    marker = "MEMBERID:"
    return identity[len(marker):] if identity.startswith(marker) else ""


def _member_name_for_display(identity: str, names: set[str]) -> str:
    """展示姓名，并对只能按姓名识别的成员显式标记不确定性。"""
    display_name = _display_names(names) or _member_id_for_display(identity) or "未知名称"
    if identity.startswith("MEMBERNAME:"):
        return f"{display_name}（ID缺失）"
    return display_name


def _group_member_name_for_display(
    identity: str,
    names: set[str],
    duplicate_id_names: set[str],
) -> str:
    """仅在同群同名不同 ID 时补充 ID，其他姓名展示保持不变。"""
    display_name = _member_name_for_display(identity, names)
    if identity.startswith("MEMBERID:") and display_name in duplicate_id_names:
        return f"{display_name}[{_member_id_for_display(identity)}]"
    return display_name


def _event_sort_key(event: _RedPacketEvent) -> tuple:
    """确保输入明细换序后，事件建群顺序及编号保持不变。"""
    timestamp_key = event.timestamp.value if event.timestamp is not None else 2**63 - 1
    return (
        event.user_key,
        timestamp_key,
        event.date,
        event.time,
        event.transaction_no,
        event.key,
    )


def _event_similarity(left: _RedPacketEvent, right: _RedPacketEvent) -> Fraction | None:
    """返回严格群组规则下的成员重合比例，不满足时返回 None。"""
    shared_count = len(left.members & right.members)
    larger_size = max(len(left.members), len(right.members))
    if shared_count < 2 or shared_count * 5 < larger_size * 4:
        return None
    return Fraction(shared_count, larger_size)


def _assign_groups(events: list[_RedPacketEvent]) -> list[_InferredGroup]:
    """按发包人、全对匹配规则给每笔红包排他地分配推定群组。"""
    groups_by_user: dict[str, list[_InferredGroup]] = defaultdict(list)
    all_groups: list[_InferredGroup] = []

    for event in sorted(events, key=_event_sort_key):
        candidates: list[tuple[_InferredGroup, Fraction]] = []
        for group in groups_by_user[event.user_key]:
            scores = [_event_similarity(event, previous) for previous in group.events]
            if all(score is not None for score in scores):
                # 候选群的匹配程度取与群内所有红包相比时的最低重合比例。
                candidates.append((group, min(score for score in scores if score is not None)))

        if candidates:
            highest_score = max(score for _, score in candidates)
            winners = [group for group, score in candidates if score == highest_score]
        else:
            winners = []

        if len(winners) == 1:
            winners[0].events.append(event)
            continue

        # 没有候选群，或最高重合比例并列时，都新建群以避免误合并。
        group = _InferredGroup(
            group_no=f"G{len(all_groups) + 1:03d}",
            user_key=event.user_key,
            events=[event],
        )
        groups_by_user[event.user_key].append(group)
        all_groups.append(group)

    return all_groups


def _build_events(
    df_candidate: pd.DataFrame,
    col_user_id: str | None,
    col_user_name: str | None,
    col_trade_no: str | None,
    col_date: str,
    col_time: str,
    col_expense: str,
    col_opponent_id: str | None,
    col_opponent_name: str | None,
    col_opponent_amount: str,
) -> list[_RedPacketEvent]:
    """用交易单号优先、时间金额回退的双键构造红包事件。"""
    work = df_candidate.copy()
    work["_row_position"] = range(len(work))
    work["_user_id"] = work[col_user_id].map(_clean_text) if col_user_id else ""
    work["_user_name"] = work[col_user_name].map(_clean_text) if col_user_name else ""
    work["_user_key"] = [
        _identity("USER", user_id, user_name, fallback=f"USERROW:{row_position}")
        for user_id, user_name, row_position in zip(
            work["_user_id"], work["_user_name"], work["_row_position"]
        )
    ]
    work["_date"] = work[col_date].map(_clean_text)
    work["_time"] = work[col_time].map(_clean_text)
    work["_expense_cents"] = work[col_expense].map(_to_cents)
    work["_trade_no"] = work[col_trade_no].map(_clean_text) if col_trade_no else ""
    work["_opponent_id"] = work[col_opponent_id].map(_clean_text) if col_opponent_id else ""
    work["_opponent_name"] = work[col_opponent_name].map(_clean_text) if col_opponent_name else ""
    work["_member_identity"] = [
        _identity("MEMBER", opponent_id, opponent_name)
        for opponent_id, opponent_name in zip(work["_opponent_id"], work["_opponent_name"])
    ]
    work["_receipt_cents"] = work[col_opponent_amount].map(_to_cents)
    work["_fallback_key"] = [
        f"{user_key}\x1f{date}\x1f{time}\x1f{expense_cents}"
        for user_key, date, time, expense_cents in zip(
            work["_user_key"], work["_date"], work["_time"], work["_expense_cents"]
        )
    ]

    has_trade_no = work["_trade_no"] != ""
    tx_to_fallback_count = (
        work.loc[has_trade_no]
        .groupby(["_user_key", "_trade_no"], dropna=False)["_fallback_key"]
        .nunique()
    )
    inconsistent_tx = tx_to_fallback_count[tx_to_fallback_count > 1]
    if not inconsistent_tx.empty:
        logger.warning(
            "群红包识别: %s 个发包人和交易单号组合对应多个时间或金额，已保守拆分处理",
            len(inconsistent_tx),
        )

    fallback_to_trade_count = (
        work.loc[has_trade_no]
        .groupby("_fallback_key", dropna=False)["_trade_no"]
        .nunique()
    )
    known_transactions_by_fallback = {
        fallback_key: sorted(set(transaction_nos))
        for fallback_key, transaction_nos in (
            work.loc[has_trade_no]
            .groupby("_fallback_key", dropna=False)["_trade_no"]
            .agg(list)
            .items()
        )
    }
    conflicting_fallback = fallback_to_trade_count[fallback_to_trade_count > 1]
    if not conflicting_fallback.empty:
        logger.warning(
            "群红包识别: %s 个时间金额组合对应多个交易单号，已按交易单号拆分处理",
            len(conflicting_fallback),
        )

    event_keys: list[str] = []
    merged_missing_trade_no = 0
    ambiguous_missing_trade_no = set()
    for _, row in work.iterrows():
        tx_key = (row["_user_key"], row["_trade_no"])
        if row["_trade_no"]:
            if tx_to_fallback_count.loc[tx_key] > 1:
                event_keys.append(
                    f"TXSPLIT\x1f{row['_user_key']}\x1f{row['_trade_no']}\x1f{row['_fallback_key']}"
                )
            else:
                event_keys.append(f"TX\x1f{row['_user_key']}\x1f{row['_trade_no']}")
        else:
            known_transaction_nos = known_transactions_by_fallback.get(row["_fallback_key"], [])
            if len(known_transaction_nos) == 1:
                # 同一发包人、同秒、同额只有一个已知单号时，缺号明细应归入该笔红包。
                known_trade_no = known_transaction_nos[0]
                known_tx_key = (row["_user_key"], known_trade_no)
                if tx_to_fallback_count.loc[known_tx_key] > 1:
                    event_keys.append(
                        f"TXSPLIT\x1f{row['_user_key']}\x1f{known_trade_no}\x1f{row['_fallback_key']}"
                    )
                else:
                    event_keys.append(f"TX\x1f{row['_user_key']}\x1f{known_trade_no}")
                merged_missing_trade_no += 1
            elif len(known_transaction_nos) > 1:
                # 多个单号都可能对应缺号明细时，逐条隔离，避免把不同红包的人为拼成一笔。
                event_keys.append(f"FALLBACK_AMBIGUOUS\x1f{row['_fallback_key']}\x1f{row['_row_position']}")
                ambiguous_missing_trade_no.add(row["_fallback_key"])
            else:
                event_keys.append(f"FALLBACK\x1f{row['_fallback_key']}")
    work["_event_key"] = event_keys
    if merged_missing_trade_no:
        logger.warning(
            "群红包识别: %s 条缺少交易单号的明细已归入唯一匹配的时间金额事件",
            merged_missing_trade_no,
        )
    if ambiguous_missing_trade_no:
        logger.warning(
            "群红包识别: %s 个时间金额组合存在缺号且多个交易单号，已逐条隔离待核查",
            len(ambiguous_missing_trade_no),
        )

    events: list[_RedPacketEvent] = []
    for event_key, event_rows in work.groupby("_event_key", sort=False, dropna=False):
        first = event_rows.iloc[0]
        transaction_nos = sorted({trade_no for trade_no in event_rows["_trade_no"] if trade_no})
        members: set[str] = set()
        member_names: dict[str, set[str]] = defaultdict(set)
        receipt_values: dict[str, list[int]] = defaultdict(list)
        for _, row in event_rows.iterrows():
            member = row["_member_identity"]
            if not member:
                continue
            members.add(member)
            if row["_opponent_name"]:
                member_names[member].add(row["_opponent_name"])
            if row["_receipt_cents"] is not None:
                receipt_values[member].append(row["_receipt_cents"])

        # 同一成员在同一笔红包中出现多条明细时只计一次。取较大金额以避免导入重复导致金额翻倍。
        receipt_cents = {
            member: max(values) if values else None
            for member, values in receipt_values.items()
        }
        if len(event_rows) > len(members) and members:
            logger.warning(
                "群红包识别: 交易 %s 中存在重复或缺失身份的领取明细，成员统计按去重身份处理",
                event_key,
            )

        timestamp = pd.to_datetime(
            f"{first['_date']} {first['_time']}", errors="coerce"
        )
        events.append(
            _RedPacketEvent(
                key=str(event_key),
                user_key=first["_user_key"],
                user_id=first["_user_id"],
                user_names={name for name in event_rows["_user_name"] if name},
                date=first["_date"],
                time=first["_time"],
                timestamp=None if pd.isna(timestamp) else timestamp,
                transaction_no=transaction_nos[0] if len(transaction_nos) == 1 else "",
                expense_cents=int(first["_expense_cents"]),
                row_positions=event_rows["_row_position"].tolist(),
                members=members,
                member_names={member: set(names) for member, names in member_names.items()},
                receipt_cents=receipt_cents,
            )
        )
    return events


def _build_personal_stats(groups: list[_InferredGroup]) -> pd.DataFrame:
    """按发包人和领取人汇总，并附上涉及群组及各群领取次数。"""
    summaries: dict[tuple[str, str], dict] = {}
    for group in groups:
        for event in group.events:
            for member in event.members:
                summary = summaries.setdefault(
                    (event.user_key, member),
                    {
                        "user_names": set(),
                        "member_names": set(),
                        "group_counts": defaultdict(int),
                        "receipt_cents": 0,
                    },
                )
                summary["user_names"].update(event.user_names)
                summary["member_names"].update(event.member_names.get(member, set()))
                summary["group_counts"][group.group_no] += 1
                receipt_cents = event.receipt_cents.get(member)
                if receipt_cents is not None:
                    summary["receipt_cents"] += receipt_cents

    rows = []
    for (_, member), summary in summaries.items():
        group_counts = summary["group_counts"]
        rows.append(
            {
                "用户侧账号名称": _display_names(summary["user_names"]),
                "对手方ID": _member_id_for_display(member),
                "对手侧账户名称": _member_name_for_display(member, summary["member_names"]),
                "对手方收款次数": sum(group_counts.values()),
                "对手方接收金额元累计": round(summary["receipt_cents"] / 100, 2),
                "涉及群组数": len(group_counts),
                "各群领取次数": "、".join(
                    f"{group_no}({count})" for group_no, count in sorted(group_counts.items())
                ),
            }
        )
    if not rows:
        return pd.DataFrame(columns=PERSONAL_STATS_COLUMNS)
    return (
        pd.DataFrame(rows, columns=PERSONAL_STATS_COLUMNS)
        .sort_values(
            ["用户侧账号名称", "对手方收款次数", "对手方接收金额元累计", "对手方ID", "对手侧账户名称"],
            ascending=[True, False, False, True, True],
            kind="stable",
        )
        .reset_index(drop=True)
    )


def _build_group_stats(groups: list[_InferredGroup]) -> pd.DataFrame:
    """按推定群组汇总事件频次、发包金额和可观察成员。"""
    rows = []
    for group in groups:
        first_event = group.events[0]
        member_counts: dict[str, int] = defaultdict(int)
        member_names: dict[str, set[str]] = defaultdict(set)
        user_names: set[str] = set()
        dates: set[str] = set()
        total_cents = 0
        for event in group.events:
            user_names.update(event.user_names)
            dates.add(event.date)
            total_cents += event.expense_cents
            for member in event.members:
                member_counts[member] += 1
                member_names[member].update(event.member_names.get(member, set()))

        member_display_names = {
            member: _member_name_for_display(member, member_names[member])
            for member in member_counts
        }
        id_members_by_name: dict[str, set[str]] = defaultdict(set)
        for member, display_name in member_display_names.items():
            if member.startswith("MEMBERID:"):
                id_members_by_name[display_name].add(_member_id_for_display(member))
        duplicate_id_names = {
            display_name
            for display_name, member_ids in id_members_by_name.items()
            if len(member_ids) > 1
        }
        member_details = "；".join(
            f"{_group_member_name_for_display(member, member_names[member], duplicate_id_names)}({member_counts[member]})"
            for member in sorted(
                member_counts,
                key=lambda identity: (
                    _group_member_name_for_display(identity, member_names[identity], duplicate_id_names),
                    identity,
                ),
            )
        )
        ordered_events = sorted(group.events, key=_event_sort_key)
        total_yuan = round(total_cents / 100, 2)
        rows.append(
            {
                "群组编号": group.group_no,
                "用户ID": first_event.user_id,
                "用户侧账号名称": _display_names(user_names),
                "群红包次数": len(group.events),
                "发包总金额(元)": total_yuan,
                "平均发包金额(元)": round(total_yuan / len(group.events), 2),
                "最大单笔金额(元)": round(max(event.expense_cents for event in group.events) / 100, 2),
                "首次发包时间": ordered_events[0].time_display,
                "末次发包时间": ordered_events[-1].time_display,
                "活跃天数": len(dates),
                "领取人数": len(member_counts),
                "领取人及次数": member_details,
            }
        )
    if not rows:
        return pd.DataFrame(columns=GROUP_STATS_COLUMNS)
    return (
        pd.DataFrame(rows, columns=GROUP_STATS_COLUMNS)
        .sort_values(["群红包次数", "发包总金额(元)", "群组编号"], ascending=[False, False, True], kind="stable")
        .reset_index(drop=True)
    )


def detect_group_red_packet_records(
    df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """从去重后的流水识别群红包事件、推定群组和两类统计表。"""
    empty_result = (
        pd.DataFrame(),
        pd.DataFrame(columns=PERSONAL_STATS_COLUMNS),
        pd.DataFrame(columns=GROUP_STATS_COLUMNS),
    )
    if df.empty:
        return empty_result

    col_note1 = find_column(df.columns, ["备注1"])
    col_expense = find_column(df.columns, ["出账", "金额"])
    if col_expense is None and "出账金额" in df.columns:
        col_expense = "出账金额"
    col_date = find_column(df.columns, ["日期"])
    col_time = find_column(df.columns, ["时间"])
    col_opponent_amount = find_column(df.columns, ["对手", "接收", "金额", "元"])
    col_user_id = find_column(df.columns, ["用户ID"])
    col_user_name = find_column(df.columns, ["用户", "账号", "名称"])
    col_trade_no = find_column(df.columns, ["交易单号"])
    col_opponent_id = find_column(df.columns, ["对手方ID"])
    col_opponent_name = find_column(df.columns, ["对手", "账户", "名称"])

    required = {
        "备注1": col_note1,
        "出账金额": col_expense,
        "日期": col_date,
        "时间": col_time,
        "对手方接收金额(元)": col_opponent_amount,
    }
    missing = [name for name, column in required.items() if column is None]
    if missing or (col_user_id is None and col_user_name is None) or (col_opponent_id is None and col_opponent_name is None):
        if col_user_id is None and col_user_name is None:
            missing.append("用户ID或用户侧账号名称")
        if col_opponent_id is None and col_opponent_name is None:
            missing.append("对手方ID或对手侧账户名称")
        raise ValueError(f"群红包识别缺少必要列: {missing}")

    note1 = df[col_note1].map(_clean_text)
    expense_cents = df[col_expense].map(_to_cents)
    received_cents = df[col_opponent_amount].map(_to_cents)
    # 保留原有群红包筛选边界，后续再按可区分领取人数形成事件。
    mask = (note1 == "微信红包") & expense_cents.notna() & (expense_cents > 0) & received_cents.notna() & (received_cents < expense_cents)
    if not mask.any():
        logger.info("群红包识别: 无满足基础条件的交易记录")
        return empty_result

    df_candidate = df.loc[mask].copy().reset_index(drop=True)
    events = _build_events(
        df_candidate,
        col_user_id,
        col_user_name,
        col_trade_no,
        col_date,
        col_time,
        col_expense,
        col_opponent_id,
        col_opponent_name,
        col_opponent_amount,
    )
    qualifying_events = [event for event in events if len(event.members) >= 2]
    if not qualifying_events:
        logger.info("群红包识别: 无至少两名可区分领取人的红包事件")
        return empty_result

    groups = _assign_groups(qualifying_events)
    event_to_group = {
        event.key: group.group_no
        for group in groups
        for event in group.events
    }
    row_to_group = {
        row_position: event_to_group[event.key]
        for event in qualifying_events
        for row_position in event.row_positions
    }
    output_rows = sorted(row_to_group)
    detail_df = df_candidate.loc[output_rows, list(df.columns)].copy()
    detail_df["群组编号"] = [row_to_group[row_position] for row_position in output_rows]

    personal_stats_df = _build_personal_stats(groups)
    group_stats_df = _build_group_stats(groups)
    logger.info(
        "群红包识别完成: %s 条明细, %s 笔红包, %s 个推定群组, %s 个领取人",
        len(detail_df),
        len(qualifying_events),
        len(group_stats_df),
        len(personal_stats_df),
    )
    return detail_df, personal_stats_df, group_stats_df
