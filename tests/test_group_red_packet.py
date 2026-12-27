"""群红包事件、推定群组和统计表测试。"""

import pandas as pd
import pytest

from core.group_red_packet import (
    GROUP_STATS_COLUMNS,
    PERSONAL_STATS_COLUMNS,
    detect_group_red_packet_records,
)


def _event_rows(
    transaction_no: str,
    date: str,
    time: str,
    members: list[tuple[str, str]],
    *,
    user_id: str = "U001",
    user_name: str = "用户甲",
    expense: float = 100.0,
    received: float = 10.0,
) -> list[dict]:
    """构造一笔群红包的领取明细。"""
    return [
        {
            "备注1": "微信红包",
            "出账金额": expense,
            "日期": date,
            "时间": time,
            "对手方接收金额(元)": received,
            "用户ID": user_id,
            "用户侧账号名称": user_name,
            "交易单号": transaction_no,
            "对手方ID": member_id,
            "对手侧账户名称": member_name,
        }
        for member_id, member_name in members
    ]


def _detect(rows: list[dict]):
    return detect_group_red_packet_records(pd.DataFrame(rows))


class TestGroupRedPacketDetection:
    """群红包事件和群组归属。"""

    def test_transaction_no_distinguishes_same_second_same_amount(self):
        """同一发包人同秒同额但单号不同，应识别为两笔红包。"""
        rows = []
        rows += _event_rows("T001", "2026/1/1", "11:11:11", [("B", "乙"), ("C", "丙")])
        rows += _event_rows("T002", "2026/1/1", "11:11:11", [("D", "丁"), ("E", "戊")])

        detail, _, group_stats = _detect(rows)

        assert len(detail) == 4
        assert len(group_stats) == 2
        assert set(detail.groupby("交易单号")["群组编号"].nunique()) == {1}
        assert detail.groupby("交易单号")["群组编号"].first().nunique() == 2

    def test_missing_transaction_no_joins_unique_known_transaction(self):
        """同秒同额只有一个已知单号时，缺号领取明细应归入该笔。"""
        rows = _event_rows("T001", "2026/1/1", "11:11:11", [("B", "乙")])
        rows += _event_rows("", "2026/1/1", "11:11:11", [("C", "丙")])

        detail, personal_stats, group_stats = _detect(rows)

        assert len(detail) == 2
        assert len(personal_stats) == 2
        assert len(group_stats) == 1
        assert group_stats.iloc[0]["群红包次数"] == 1

    def test_missing_transaction_no_does_not_change_group_number_after_reordering(self):
        """缺号明细并入唯一单号事件后，反转输入不应交换群组编号。"""
        rows = []
        rows += _event_rows("", "2026/1/1", "11:11:11", [("B", "乙")], expense=100)
        rows += _event_rows("T001", "2026/1/1", "11:11:11", [("C", "丙")], expense=100)
        rows += _event_rows("A000", "2026/1/1", "11:11:11", [("D", "丁"), ("E", "戊")], expense=200)

        detail_a, _, _ = _detect(rows)
        detail_b, _, _ = _detect(list(reversed(rows)))
        groups_a = detail_a.groupby("交易单号")["群组编号"].first().to_dict()
        groups_b = detail_b.groupby("交易单号")["群组编号"].first().to_dict()
        assert groups_a["T001"] == groups_b["T001"]
        assert groups_a["A000"] == groups_b["A000"]
        assert groups_a["A000"] == "G001"
        assert groups_a["T001"] == "G002"

    def test_missing_transaction_no_falls_back_to_time_and_amount(self):
        """完全缺少单号时，同一发包人、同秒、同额仍可形成一笔红包。"""
        rows = _event_rows("", "2026/1/1", "11:11:11", [("B", "乙"), ("C", "丙")])

        detail, _, group_stats = _detect(rows)

        assert len(detail) == 2
        assert len(group_stats) == 1

    def test_missing_transaction_no_with_multiple_known_transactions_is_not_guessed(self):
        """同秒同额有多个已知单号时，缺号明细不能主观并入其中任一笔。"""
        rows = []
        rows += _event_rows("T001", "2026/1/1", "11:11:11", [("B", "乙"), ("C", "丙")])
        rows += _event_rows("T002", "2026/1/1", "11:11:11", [("D", "丁"), ("E", "戊")])
        rows += _event_rows("", "2026/1/1", "11:11:11", [("F", "己"), ("G", "庚")])

        detail, _, group_stats = _detect(rows)

        assert len(group_stats) == 2
        assert len(detail) == 4
        assert set(detail["交易单号"]) == {"T001", "T002"}

    def test_same_transaction_with_inconsistent_time_is_split_conservatively(self):
        """同一单号出现不同时间时，应拆为事件而非合并金额或成员。"""
        rows = []
        rows += _event_rows("T001", "2026/1/1", "11:11:11", [("B", "乙"), ("C", "丙")])
        rows += _event_rows("T001", "2026/1/1", "11:12:12", [("D", "丁"), ("E", "戊")])

        detail, _, group_stats = _detect(rows)

        assert len(detail) == 4
        assert len(group_stats) == 2

    def test_exact_eighty_percent_boundary_merges_events(self):
        """共同 4 人、较大名单 5 人正好为 80%，应归入同一群。"""
        rows = []
        rows += _event_rows("T001", "2026/1/2", "10:00:00", list(zip("ABCDE", "甲乙丙丁戊")), expense=100)
        rows += _event_rows("T002", "2026/1/10", "10:00:00", list(zip("ABCDF", "甲乙丙丁己")), expense=200)

        _, _, group_stats = _detect(rows)

        assert len(group_stats) == 1
        assert group_stats.iloc[0]["群红包次数"] == 2
        assert group_stats.iloc[0]["发包总金额(元)"] == 300.0
        assert group_stats.iloc[0]["平均发包金额(元)"] == 150.0
        assert group_stats.iloc[0]["首次发包时间"] == "2026/1/2 10:00:00"
        assert group_stats.iloc[0]["末次发包时间"] == "2026/1/10 10:00:00"

    def test_less_than_eighty_percent_does_not_merge(self):
        """共同 3 人、较大名单 4 人仅为 75%，不能归入同一群。"""
        rows = []
        rows += _event_rows("T001", "2026/1/1", "10:00:00", list(zip("ABCD", "甲乙丙丁")))
        rows += _event_rows("T002", "2026/1/2", "10:00:00", list(zip("ABCE", "甲乙丙戊")))

        _, _, group_stats = _detect(rows)

        assert len(group_stats) == 2
        assert set(group_stats["群红包次数"]) == {1}

    def test_group_requires_match_against_every_existing_event(self):
        """桥接事件不能仅凭与最近一笔相似就加入已有群。"""
        rows = []
        rows += _event_rows("T001", "2026/1/1", "10:00:00", list(zip("ABCDE", "甲乙丙丁戊")))
        rows += _event_rows("T002", "2026/1/2", "10:00:00", list(zip("ABCDF", "甲乙丙丁己")))
        rows += _event_rows("T003", "2026/1/3", "10:00:00", list(zip("ABCFG", "甲乙丙己庚")))

        _, _, group_stats = _detect(rows)

        assert sorted(group_stats["群红包次数"].tolist()) == [1, 2]

    def test_tied_candidate_groups_create_new_group(self):
        """与多个候选群的最高重合比例并列时，必须单独编号。"""
        rows = []
        rows += _event_rows("T001", "2026/1/1", "10:00:00", list(zip("ABCDE", "甲乙丙丁戊")))
        rows += _event_rows("T002", "2026/1/2", "10:00:00", list(zip("ABCFG", "甲乙丙己庚")))
        rows += _event_rows("T003", "2026/1/3", "10:00:00", list(zip("ABCDF", "甲乙丙丁己")))

        detail, _, group_stats = _detect(rows)

        assert len(group_stats) == 3
        assert set(group_stats["群红包次数"]) == {1}
        assert detail.groupby("交易单号")["群组编号"].first().nunique() == 3

    def test_different_senders_are_never_merged(self):
        """不同发包人的相同领取名单必须分别编号。"""
        members = [("B", "乙"), ("C", "丙")]
        rows = _event_rows("T001", "2026/1/1", "10:00:00", members, user_id="U001", user_name="用户甲")
        rows += _event_rows("T002", "2026/1/2", "10:00:00", members, user_id="U002", user_name="用户乙")

        _, _, group_stats = _detect(rows)

        assert len(group_stats) == 2
        assert set(group_stats["用户ID"]) == {"U001", "U002"}

    def test_same_member_id_with_different_names_is_merged(self):
        """相同领取人 ID 的不同姓名应合并计次并展示曾用名称。"""
        rows = []
        rows += _event_rows("T001", "2026/1/1", "10:00:00", [("B", "乙"), ("C", "丙")])
        rows += _event_rows("T002", "2026/1/2", "10:00:00", [("B", "乙某"), ("C", "丙")])

        _, personal_stats, group_stats = _detect(rows)

        member_b = personal_stats[personal_stats["对手方ID"] == "B"].iloc[0]
        assert member_b["对手方收款次数"] == 2
        assert member_b["涉及群组数"] == 1
        assert member_b["各群领取次数"] == "G001(2)"
        assert member_b["对手侧账户名称"] == "乙/乙某"
        assert "乙/乙某(2)" in group_stats.iloc[0]["领取人及次数"]

    def test_group_stats_add_ids_for_same_name_different_ids(self):
        """同群同名但不同 ID 的成员应在群表中用 ID 区分。"""
        rows = _event_rows("T001", "2026/1/1", "10:00:00", [("P001", "张三"), ("P002", "张三")])

        _, personal_stats, group_stats = _detect(rows)

        assert set(personal_stats["对手方ID"]) == {"P001", "P002"}
        member_details = group_stats.iloc[0]["领取人及次数"]
        assert "张三[P001](1)" in member_details
        assert "张三[P002](1)" in member_details

    def test_missing_member_ids_use_names_and_are_marked_uncertain(self):
        """缺少领取人 ID 时按姓名辅助识别，并在统计表中明确标记。"""
        rows = _event_rows("T001", "2026/1/1", "10:00:00", [("", "乙"), ("", "丙")])

        _, personal_stats, group_stats = _detect(rows)

        assert len(personal_stats) == 2
        assert set(personal_stats["对手方ID"]) == {""}
        assert set(personal_stats["对手侧账户名称"]) == {"乙（ID缺失）", "丙（ID缺失）"}
        assert "乙（ID缺失）(1)" in group_stats.iloc[0]["领取人及次数"]

    def test_input_order_does_not_change_group_numbers(self):
        """输入明细乱序后，同一交易单号应得到相同群组编号。"""
        rows = []
        rows += _event_rows("T001", "2026/1/1", "10:00:00", [("B", "乙"), ("C", "丙")])
        rows += _event_rows("T002", "2026/1/2", "10:00:00", [("B", "乙"), ("C", "丙")])
        rows += _event_rows("T003", "2026/1/3", "10:00:00", [("D", "丁"), ("E", "戊")])

        detail_a, _, _ = _detect(rows)
        detail_b, _, _ = _detect(list(reversed(rows)))
        groups_a = detail_a.groupby("交易单号")["群组编号"].first().to_dict()
        groups_b = detail_b.groupby("交易单号")["群组编号"].first().to_dict()
        assert groups_a == groups_b

    def test_group_stat_columns_and_personal_stat_columns(self):
        """两张统计表应包含约定字段，且个人表保留原有字段后追加群字段。"""
        rows = _event_rows("T001", "2026/1/1", "10:00:00", [("B", "乙"), ("C", "丙")])

        _, personal_stats, group_stats = _detect(rows)

        assert personal_stats.columns.tolist() == PERSONAL_STATS_COLUMNS
        assert group_stats.columns.tolist() == GROUP_STATS_COLUMNS

    def test_single_distinguishable_recipient_is_not_a_group_event(self):
        """同一 ID 的重复明细不应把单人红包误识别为群红包。"""
        rows = _event_rows("T001", "2026/1/1", "10:00:00", [("B", "乙"), ("B", "乙某")])

        detail, personal_stats, group_stats = _detect(rows)

        assert detail.empty
        assert personal_stats.empty
        assert group_stats.empty

    def test_missing_required_columns_raises_visible_error(self):
        """缺少群红包识别所需字段时应报错，不能伪装成无命中。"""
        with pytest.raises(ValueError, match="缺少必要列"):
            detect_group_red_packet_records(pd.DataFrame({"备注1": ["微信红包"]}))

    def test_pipeline_propagates_group_analysis_error(self, monkeypatch):
        """共享后处理入口必须把群红包分析异常暴露给调用方。"""
        import core.group_red_packet as group_red_packet
        from service.pipeline import post_merge_analysis

        def _raise_group_error(_df):
            raise ValueError("测试群红包异常")

        monkeypatch.setattr(group_red_packet, "detect_group_red_packet_records", _raise_group_error)
        with pytest.raises(RuntimeError, match="群红包识别失败"):
            post_merge_analysis(pd.DataFrame())
