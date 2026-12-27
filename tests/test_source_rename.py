"""使用独立临时目录验证批量清洗后的原始目录改名。"""
from pathlib import Path

import pytest

from core import writer
from core.reg_reader import read_tenpay_reg_infos
from service import pipeline, source_rename
from service.source_rename import TRADES, REG, SourceRename
from webui.bridge import Api


def _reg(folder, rows="ABC\t张三"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REG).write_text(f"账号\t注册姓名\n{rows}\n", encoding="utf8")


def _trade(folder, df):
    folder.mkdir(parents=True, exist_ok=True)
    df.iloc[:1].assign(用户ID=folder.name, 用户侧账号名称="张三").to_csv(
        folder / TRADES, sep="\t", index=False, encoding="utf8")


def _run(root, mode, enabled=True, output=None):
    api = Api()
    options = {"rename_folders": True} if enabled else {}
    assert api.start_batch_process(str(root), str(output or root), process_mode=mode, **options) == "started"
    api._thread.join(15)
    assert not api._thread.is_alive()
    status = api.get_batch_status()
    assert status["status"] == "done", status["logs"]
    return status["result"]


@pytest.mark.parametrize("mode, label", [
    ("trades", "交易记录"), ("reg_only", "注册信息"), ("trades_and_reg", "交易记录及注册信息"),
])
def test_modes_and_repeat_run(tmp_path, sample_trades_df, mode, label):
    folder = tmp_path / "ABC"
    if mode != "reg_only":
        _trade(folder, sample_trades_df)
    if mode != "trades":
        _reg(folder)
    original = {f.name: f.read_bytes() for f in folder.iterdir()}
    assert "rename" not in _run(tmp_path, mode, enabled=False)
    assert folder.exists()
    assert _run(tmp_path, mode)["rename"] == {"success": 1, "skipped": 0, "fail": 0}
    assert _run(tmp_path, mode)["rename"]["skipped"] == 1
    target = tmp_path / f"ABC｜张三｜{label}"
    assert original == {f.name: f.read_bytes() for f in target.iterdir()}


def test_collision_missing_names_and_partial_success(tmp_path):
    _reg(tmp_path / "ABC")
    for suffix in ("", "(2)"):
        existing = tmp_path / f"ABC｜张三｜注册信息{suffix}"
        existing.mkdir()
        (existing / "data").write_text("safe")
    _reg(tmp_path / "DEF", "DEF\t")
    _reg(tmp_path / "GHI", "GHI\t张三\nXYZ\t李四")
    _reg(tmp_path / "JKL", "JKL\t张三\nJKL\t李四")
    _reg(tmp_path / "MNO", "MNO\t张/三")
    _reg(tmp_path / "PQR", "XYZ\t张三")
    _reg(tmp_path / "STU", "")
    assert "source_names" not in read_tenpay_reg_infos(str(tmp_path / "JKL" / REG))[0]
    assert _run(tmp_path, "reg_only")["rename"] == {"success": 1, "skipped": 6, "fail": 0}
    assert (tmp_path / "ABC｜张三｜注册信息(3)" / REG).exists()
    assert len(list(tmp_path.glob("*/data"))) == 2


def test_mixed_directory_needs_both_and_matching_names(tmp_path, sample_trades_df):
    folder = tmp_path / "ABC"
    _reg(folder, "ABC\t李四")
    _trade(folder, sample_trades_df)
    for mode in ("trades", "reg_only", "trades_and_reg"):
        assert _run(tmp_path, mode)["rename"]["skipped"] == 1
        assert folder.exists()


def test_partial_reg_failure_and_csv_fallback(tmp_path, sample_trades_df, monkeypatch):
    _trade(tmp_path / "ABC", sample_trades_df)
    _reg(tmp_path / "DEF", "DEF\t张三")
    monkeypatch.setattr(writer, "write_reg_excel", lambda *a, **kw: "")
    counts = _run(tmp_path, "trades_and_reg")["rename"]
    assert counts == {"success": 1, "skipped": 1, "fail": 0}
    assert (tmp_path / "DEF").exists()
    _trade(tmp_path / "GHI", sample_trades_df)
    fallback = tmp_path / "fallback.csv"
    fallback.touch()
    monkeypatch.setattr(pipeline, "write_excel", lambda *a, **kw: str(fallback))
    assert _run(tmp_path, "trades")["rename"]["success"] == 0
    assert (tmp_path / "GHI").exists()


def test_protected_paths_and_permission_failure(tmp_path, monkeypatch):
    root = tmp_path / "ABC"
    _reg(root)
    _reg(root / "DEF", "DEF\t张三")
    _reg(root / "GHI", "GHI\t张三")
    (root / "GHI" / "JKL").mkdir()
    _reg(root / "MNO", "MNO\t张三")
    output = root / "DEF" / "out"
    output.mkdir()

    def denied(*args):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "rename", denied)
    counts = _run(root, "reg_only", output=output)["rename"]
    assert counts == {"success": 0, "skipped": 3, "fail": 1}
    assert list(output.glob("*.xlsx"))


def test_multiple_trade_names_and_changed_file(tmp_path, sample_trades_df):
    rename = SourceRename(tmp_path, tmp_path)
    folder = tmp_path / "U001"
    folder.mkdir()
    path = folder / TRADES
    path.touch()
    result = tmp_path / "test.xlsx"
    result.touch()
    rename.track(path)
    rename.written(TRADES, result)
    rename.trade_identity(path, sample_trades_df.iloc[:2].assign(用户侧账号名称=["张三", "李四"]))
    assert rename.apply(print)["skipped"] == 1
    rename.trade_identity(path, sample_trades_df.iloc[:1])
    path.write_text("changed")
    assert rename.apply(print)["skipped"] == 1


def test_link_in_ancestor_blocks_rename(tmp_path, monkeypatch):
    # 不依赖 Windows 创建符号链接的权限。
    parent = tmp_path / "link"
    _reg(parent / "ABC")
    monkeypatch.setattr(source_rename, "_linked", lambda p: p == parent)
    assert _run(tmp_path, "reg_only")["rename"]["skipped"] == 1
    assert (parent / "ABC" / REG).exists()
