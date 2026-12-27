"""单批次内收集身份，仅在所有输出流程结束后改动原始目录。"""

import os
import re
import stat
from pathlib import Path

TRADES = "TenpayTrades.txt"
REG = "TenpayRegInfo.txt"
_LABELS = {TRADES: "交易记录", REG: "注册信息"}
_INVALID = re.compile(r'[<>:"/\\|?*｜\x00-\x1f]')


def _linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _stamp(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


class SourceRename:
    def __init__(self, source, output):
        self.root = Path(source).absolute()
        self.output = Path(output).absolute()
        self.files = {}
        self.identities = {}
        self.outputs = {}

    def track(self, filepath):
        path = Path(filepath).absolute()
        try:
            stamp = _stamp(path)
        except OSError:
            stamp = None
        self.files.setdefault(path.parent, {})[path.name] = stamp

    def trade_identity(self, filepath, df):
        fields = ["用户ID", "用户侧账号名称"]
        if any(list(df.columns).count(field) != 1 for field in fields):
            return
        values = df[fields].fillna("").drop_duplicates()
        if len(values) == 1:
            self.identities[Path(filepath).absolute()] = tuple(str(v).strip() for v in values.iloc[0])

    def reg_identity(self, filepath, records):
        if len(records) != 1:
            return
        record = records[0]
        primary = record["primary"]
        if len(record.get("source_names", ())) == 1:
            self.identities[Path(filepath).absolute()] = primary["账号"], primary["注册姓名"]

    def written(self, kind, result_path):
        # 主表失败时交易写入器可能返回备选 CSV，不能视为 Excel 成功。
        if result_path and Path(result_path).suffix.lower() == ".xlsx":
            self.outputs[kind] = Path(result_path).absolute()

    def _check(self, folder, files):
        if folder == self.root or self.root not in folder.parents:
            return "数据源根目录或超出范围"
        if "｜" in folder.name:
            return "已命名"
        current = folder
        while True:
            if _linked(current):
                return "链接或重解析点"
            if current == self.root:
                break
            current = current.parent
        resolved = folder.resolve(strict=True)
        if self.root.resolve(strict=True) not in resolved.parents:
            return "超出数据源范围"
        for output in (self.output, *self.outputs.values()):
            if output.is_relative_to(folder) or output.resolve().is_relative_to(resolved):
                return "目录内包含输出路径"

        # 不移动未参与本次清洗的另一类文件，或嵌套的账号目录。
        for item in folder.iterdir():
            if _linked(item):
                return "含链接或重解析点"
            if item.is_dir():
                return "含下级目录"
            if item.name.casefold() in (TRADES.casefold(), REG.casefold()) and item.name not in files:
                return "同目录两类文件需一起清洗"
        for kind, stamp in files.items():
            if kind not in self.outputs or not self.outputs[kind].is_file():
                return "对应 Excel 未成功写出"
            path = folder / kind
            if not stamp or _stamp(path) != stamp:
                return "原始文件已变化"
            if path not in self.identities:
                return "清洗未成功或账号、姓名不唯一"

        identities = {self.identities[folder / kind] for kind in files}
        if len(identities) != 1:
            return "交易与注册身份不一致"
        account, name = identities.pop()
        if not name or account != folder.name:
            return "姓名为空或账号与目录名不一致"
        if _INVALID.search(account + name):
            return "含非法字符或分隔符"
        return None

    def apply(self, log):
        counts = {"success": 0, "skipped": 0, "fail": 0}
        for folder, files in self.files.items():
            try:
                reason = self._check(folder, files)
                if reason:
                    counts["skipped"] += 1
                    log(f"改名跳过 {folder}：{reason}")
                    continue
                account, name = self.identities[folder / next(iter(files))]
                label = "及".join(label for key, label in _LABELS.items() if key in files)
                base = f"{account}｜{name}｜{label}"
                target = folder.with_name(base)
                index = 2
                while os.path.lexists(target):
                    target = folder.with_name(f"{base}({index})")
                    index += 1
                # Windows 的 rename 在目标被并发创建时会失败，不使用 replace。
                folder.rename(target)
                counts["success"] += 1
                log(f"改名成功 {folder} → {target.name}")
            except (OSError, ValueError, RuntimeError) as exc:
                counts["fail"] += 1
                log(f"改名失败 {folder}：{exc}")
        log(f"原始文件夹改名：成功 {counts['success']}，跳过 {counts['skipped']}，失败 {counts['fail']}")
        return counts
