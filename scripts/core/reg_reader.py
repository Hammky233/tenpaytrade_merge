"""财付通注册信息文件读取。"""

import logging
import os
import re

from utils.encoding import detect_and_read_lines
from utils.text_utils import normalize_row_parts

logger = logging.getLogger("TenpayMerge")

# 使用精确别名，避免将“银行卡卡号”误匹配成“账号”。别名顺序也是优先级。
STANDARD_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "账户状态": ("账户状态",),
    "账号": ("账号", "支付账号"),
    "注册姓名": ("注册姓名", "姓名"),
    "注册时间": ("注册时间",),
    "注册身份证号": ("注册身份证号", "身份证号", "证件号"),
    "绑定手机": ("绑定手机", "联系方式", "手机号码", "手机号"),
    "绑定状态": ("绑定状态", "银行卡认证状态"),
    "开户行信息": ("开户行信息", "银行卡所属银行名称", "开户行", "银行名称"),
    "银行账号": ("银行账号", "银行卡卡号", "银行卡号"),
    "注销时间": ("注销时间", "注销日期"),
}

_HEADER_CONTROL_CHARS = "\ufeff\u200b\u200e\u200f"
_BANK_FIELDS = ("开户行信息", "银行账号", "绑定状态")
_NORMAL_STATUSES = {"正常"}


def _detect_encoding_and_read(filepath: str) -> list[str] | None:
    """自动检测编码并读取文件所有行。"""
    return detect_and_read_lines(filepath)


def _normalize_header_name(value: str) -> str:
    """标准化表头，用于精确别名匹配。"""
    text = str(value).strip().translate(str.maketrans("", "", _HEADER_CONTROL_CHARS))
    text = text.replace("（", "(").replace("）", ")")
    return re.sub(r"\s+", "", text)


def _strip_line_ending(line: str) -> str:
    """只移除换行符，必须保留首尾制表符对应的空列。"""
    return line.rstrip("\r\n")


def _extract_case_number(filepath: str) -> str:
    """从文件路径提取调证编号。"""
    match = re.search(r"调证\[[^\]]*\](\d+号)", filepath)
    return match.group(1) if match else ""


def _try_parse_not_found(lines: list[str], filepath: str) -> dict | None:
    """解析单行“账号XXX不存在”格式。"""
    meaningful_lines = [line.strip() for line in lines if line.strip()]
    if len(meaningful_lines) != 1:
        return None
    line = meaningful_lines[0]
    if "账号" not in line or "不存在" not in line:
        return None
    match = re.search(r"账号(.+?)不存在", line)
    if not match:
        return None
    return {
        "primary": {
            "账户状态": "账号不存在",
            "账号": match.group(1).strip(),
            "注册姓名": "",
            "注册时间": "",
            "注册身份证号": "",
            "绑定手机": "",
            "绑定状态": "",
            "开户行信息": "",
            "银行账号": "",
        },
        "bank_cards": [],
        "changes": [],
        "source_file": filepath,
        "case_number": _extract_case_number(filepath),
    }


def _parse_tabular_section(lines: list[str]) -> dict:
    """读取一个制表符表格，保留空白列位置并跳过重复表头。"""
    result = {"header": [], "records": []}
    header_idx = next(
        (index for index, line in enumerate(lines) if _strip_line_ending(line).strip()),
        -1,
    )
    if header_idx < 0:
        return result

    header_line = _strip_line_ending(lines[header_idx]).lstrip("\ufeff")
    header = [column.strip().lstrip("\ufeff") for column in header_line.split("\t")]
    if not any(header):
        return result
    result["header"] = header
    expected_cols = len(header)

    for line in lines[header_idx + 1:]:
        raw_line = _strip_line_ending(line)
        if not raw_line.strip():
            continue
        parts = raw_line.split("\t")
        if len(parts) == expected_cols and [part.strip() for part in parts] == header:
            continue
        result["records"].append(normalize_row_parts(parts, expected_cols))
    return result


def _header_indices(header: list[str]) -> dict[str, int]:
    """返回标准字段对应的表头索引。"""
    by_name: dict[str, list[int]] = {}
    for index, name in enumerate(header):
        by_name.setdefault(_normalize_header_name(name), []).append(index)

    indices: dict[str, int] = {}
    for standard_name, aliases in STANDARD_FIELD_ALIASES.items():
        for alias in aliases:
            matches = by_name.get(_normalize_header_name(alias))
            if matches:
                indices[standard_name] = matches[0]
                break
    return indices


def _standardize_row(header: list[str], row: list[str], indices: dict[str, int]) -> dict:
    """保留原始列，并补齐供下游使用的标准字段。"""
    record = {
        name: (row[index].strip() if index < len(row) else "")
        for index, name in enumerate(header)
    }
    for standard_name in STANDARD_FIELD_ALIASES:
        index = indices.get(standard_name)
        record[standard_name] = row[index].strip() if index is not None and index < len(row) else ""
    return record


def _has_bank_data(record: dict) -> bool:
    """判断无账号行是否是银行卡扩展行。"""
    return any(record.get(field, "").strip() for field in _BANK_FIELDS)


def _split_sections(lines: list[str]) -> tuple[list[str], list[str]]:
    """按可选的“注销信息”标题切分基本信息和历史信息。"""
    for index, line in enumerate(lines):
        title = _strip_line_ending(line).strip()
        if title == "注销信息" or title.startswith("注销信息"):
            return lines[:index], lines[index + 1:]
    return lines, []


def read_tenpay_reg_infos(filepath: str, *, include_names: bool = False) -> list[dict]:
    """
    读取一个注册信息文件中的全部账号。

    新格式可在一个文件中包含多个支付账号及其银行卡扩展行。返回值中的每一项仍
    使用旧读取器的记录结构，方便现有处理和输出模块直接复用。
    """
    try:
        if os.path.getsize(filepath) < 20:
            logger.info("跳过空注册信息文件: %s", os.path.basename(filepath))
            return []
    except OSError:
        pass

    lines = _detect_encoding_and_read(filepath)
    if lines is None:
        logger.error("无法识别注册信息文件编码: %s", filepath)
        return []
    if not lines:
        logger.warning("注册信息文件为空: %s", filepath)
        return []

    cleaned_lines = [line[1:] if line.startswith("\ufeff") else line for line in lines]
    not_found = _try_parse_not_found(cleaned_lines, filepath)
    if not_found is not None:
        return [not_found]

    basic_lines, change_lines = _split_sections(cleaned_lines)
    basic_data = _parse_tabular_section(basic_lines)
    header = basic_data["header"]
    if not header:
        logger.warning("注册信息表头为空: %s", filepath)
        return []

    indices = _header_indices(header)
    if "账号" not in indices:
        logger.warning("注册信息表未找到账号或支付账号列: %s", filepath)
        return []

    # 每个账号只关联其紧随的银行卡扩展行，不能跨账号归属。
    groups: dict[str, dict] = {}
    current_entry: dict | None = None
    for row in basic_data["records"]:
        record = _standardize_row(header, row, indices)
        account = record["账号"]
        if account:
            group = groups.setdefault(account, {"entries": [], "changes": []})
            current_entry = {"record": record, "bank_cards": []}
            group["entries"].append(current_entry)
        elif _has_bank_data(record):
            if current_entry is None:
                logger.warning("跳过无法关联账号的银行卡扩展行: %s", filepath)
            else:
                current_entry["bank_cards"].append(record)
        elif any(value.strip() for value in record.values() if isinstance(value, str)):
            logger.warning("跳过缺少账号且不含银行卡字段的注册信息行: %s", filepath)

    if not groups:
        logger.warning("无有效账号记录: %s", filepath)
        return []

    # 新平表中的注销时间直接进入历史记录，供注册处理器输出变更表。
    for group in groups.values():
        for entry in group["entries"]:
            if entry["record"].get("注销时间", "").strip():
                group["changes"].append(entry["record"])

    # 旧格式的注销区有独立表头，也按别名规范化，只关联同一账号。
    change_data = _parse_tabular_section(change_lines)
    if change_data["header"]:
        change_indices = _header_indices(change_data["header"])
        for row in change_data["records"]:
            change = _standardize_row(change_data["header"], row, change_indices)
            account = change.get("账号", "")
            if account and account in groups:
                groups[account]["changes"].append(change)
            elif account:
                logger.warning("跳过无法关联当前账号的注销信息行: %s", filepath)

    case_number = _extract_case_number(filepath)
    records = []
    for group in groups.values():
        entries = group["entries"]
        selected = next(
            (entry for entry in entries
             if entry["record"].get("账户状态", "").strip() in _NORMAL_STATUSES),
            entries[0],
        )
        bank_cards = [
            card
            for entry in entries
            for card in entry["bank_cards"]
        ]
        records.append({
            # 主行仅透传自己的银行卡字段。续行单独保存在 bank_cards 中，不能把
            # 两张银行卡的字段拼接为一条主记录。
            "primary": dict(selected["record"]),
            "bank_cards": bank_cards,
            "changes": group["changes"],
            "source_file": filepath,
            "case_number": case_number,
        })
        if include_names:
            # 仅供原始目录改名核对，避免选择主记录时隐藏同账号的其他姓名。
            records[-1]["source_names"] = {e["record"]["注册姓名"] for e in entries}

    logger.debug("读取注册信息: 文件=%s, 账号数=%d", os.path.basename(filepath), len(records))
    return records


def read_tenpay_reg_info(filepath: str) -> dict | None:
    """兼容旧调用方的单账号入口，返回文件中的首条账号记录。"""
    records = read_tenpay_reg_infos(filepath)
    return records[0] if records else None
