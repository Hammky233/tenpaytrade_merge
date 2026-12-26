"""注册信息字段别名、列序和多账号兼容性测试。"""

from core.reg_processor import process_reg_data
from core.reg_reader import read_tenpay_reg_info, read_tenpay_reg_infos


def _write_reg_file(tmp_path, headers, rows, extra_lines=None):
    """按给定表头写入测试用注册信息文件。"""
    lines = ["\t".join(headers)]
    lines.extend("\t".join(row.get(header, "") for header in headers) for row in rows)
    lines.extend(extra_lines or [])
    path = tmp_path / "TenpayRegInfo.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_legacy_headers_and_change_section_remain_supported(tmp_path):
    """旧表头和独立注销区仍应映射到既有标准字段。"""
    headers = ["注册姓名", "账号", "账户状态", "注册身份证号", "注册时间", "银行账号"]
    path = _write_reg_file(
        tmp_path,
        headers,
        [{
            "注册姓名": "测试甲",
            "账号": "legacy-001",
            "账户状态": "正常",
            "注册身份证号": "ID-001",
            "注册时间": "2020-01-01",
            "银行账号": "card-main",
        }],
        [
            "注销信息",
            "注销时间\t注册时间\t账号\t注册姓名\t注册身份证号",
            "2024-02-03\t2020-01-01\tlegacy-001\t测试甲\tID-001",
        ],
    )

    records = read_tenpay_reg_infos(str(path))
    assert len(records) == 1
    record = records[0]
    assert record["primary"]["账号"] == "legacy-001"
    assert record["primary"]["注册姓名"] == "测试甲"
    assert record["changes"][0]["注销时间"] == "2024-02-03"
    # 单记录 API 保持兼容。
    assert read_tenpay_reg_info(str(path))["primary"]["账号"] == "legacy-001"


def test_new_aliases_reordered_columns_and_bank_extensions(tmp_path):
    """新表头可重排并插入未知列，银行卡续行和同文件多账号均可识别。"""
    headers = [
        "主体类型", "未知字段", "账户状态", "支付账号", "姓名", "证件号",
        "联系方式", "注册时间", "注销时间", "银行卡所属银行名称", "银行卡卡号",
        "银行卡认证状态",
    ]
    rows = [
        {
            "主体类型": "个人", "账户状态": "正常", "支付账号": "pay-001",
            "姓名": "测试甲", "证件号": "ID-001", "联系方式": "PHONE-001",
            "注册时间": "2020-01-01", "银行卡所属银行名称": "主卡银行",
            "银行卡卡号": "main-card", "银行卡认证状态": "已认证",
        },
        # 该行以空列起始。读取器必须保留行首 Tab，且不能把它与主卡拼成一张卡。
        {
            "银行卡所属银行名称": "续卡银行", "银行卡卡号": "extension-card",
            "银行卡认证状态": "已认证",
        },
        {
            "主体类型": "个人", "账户状态": "注销", "支付账号": "pay-001",
            "姓名": "测试甲旧", "证件号": "ID-001-old", "联系方式": "PHONE-009",
            "注册时间": "2019-01-01", "注销时间": "2024-02-03",
            "银行卡所属银行名称": "历史卡银行", "银行卡卡号": "cancel-card",
            "银行卡认证状态": "已认证",
        },
        {
            "主体类型": "个人", "账户状态": "注销", "支付账号": "pay-002",
            "姓名": "测试乙", "证件号": "ID-002", "联系方式": "PHONE-002",
            "注册时间": "2021-01-01", "注销时间": "2024-03-04",
            "银行卡卡号": "only-cancel-card", "银行卡认证状态": "已认证",
        },
        # “非正常”不能因子串匹配被当作“正常”。
        {
            "主体类型": "个人", "账户状态": "非正常", "支付账号": "pay-003",
            "姓名": "旧状态", "证件号": "ID-003-old", "注册时间": "2021-02-01",
        },
        {
            "主体类型": "个人", "账户状态": "正常", "支付账号": "pay-003",
            "姓名": "当前状态", "证件号": "ID-003", "注册时间": "2022-02-01",
        },
    ]
    path = _write_reg_file(tmp_path, headers, rows)

    records = read_tenpay_reg_infos(str(path))
    by_account = {record["primary"]["账号"]: record for record in records}
    assert set(by_account) == {"pay-001", "pay-002", "pay-003"}

    current = by_account["pay-001"]
    assert current["primary"]["注册姓名"] == "测试甲"
    assert current["primary"]["注册身份证号"] == "ID-001"
    assert current["primary"]["绑定手机"] == "PHONE-001"
    assert current["primary"]["绑定状态"] == "已认证"
    assert current["primary"]["银行账号"] == "main-card"
    assert current["primary"]["开户行信息"] == "主卡银行"
    assert [card["银行账号"] for card in current["bank_cards"]] == ["extension-card"]
    assert len(current["changes"]) == 1
    assert current["changes"][0]["注销时间"] == "2024-02-03"
    assert by_account["pay-003"]["primary"]["注册姓名"] == "当前状态"

    basic_df, changes_df = process_reg_data(records)
    assert len(basic_df) == 3
    assert len(changes_df) == 2
    assert set(changes_df["变更类型"]) == {"账户注销"}


def test_missing_account_column_is_rejected(tmp_path):
    """没有账号语义的表不能猜测列含义。"""
    path = _write_reg_file(
        tmp_path,
        ["姓名", "证件号", "注册时间"],
        [{"姓名": "测试甲", "证件号": "ID-001", "注册时间": "2020-01-01"}],
    )

    assert read_tenpay_reg_infos(str(path)) == []
    assert read_tenpay_reg_info(str(path)) is None
