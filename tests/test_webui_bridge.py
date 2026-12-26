"""单批次 GUI 桥接层的处理模式测试。"""

import os
import threading
import time

import pytest

from service.pipeline import ProgressInfo
from webui import bridge


_REG_HEADER = (
    "账户状态\t账号\t注册姓名\t注册身份证号\t注册时间\t绑定手机\t绑定状态\t开户行信息\t银行账号"
)
_REG_ROW = "正常\tU001\t测试用户\tID001\t2020-01-01\tPHONE-001\t已绑定\t测试银行\tCARD001"


def _write_reg_file(root):
    batch_dir = root / "batch"
    batch_dir.mkdir()
    (batch_dir / "TenpayRegInfo.txt").write_text(
        f"{_REG_HEADER}\n{_REG_ROW}\n", encoding="utf-8"
    )


def _wait_for_completion(api, timeout=5):
    """等待后台线程退出，并返回最终状态。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = api.get_batch_status()
        if not api._thread or not api._thread.is_alive():
            return status
        time.sleep(0.01)
    pytest.fail("后台处理线程未在限定时间内结束")


def _stub_pipeline_class(events):
    class StubPipeline:
        def __init__(self, **_kwargs):
            self.progress = ProgressInfo()

        def run(self):
            events.append("trades")
            self.progress.status = "running"
            self.progress.result = {
                "output": "trade.xlsx",
                "rows": 1,
                "elapsed": 0.1,
                "parking_rows": 0,
            }
            self.progress.status = "done"
            return self.progress.result

    return StubPipeline


def test_reg_only_skips_trade_pipeline_and_only_writes_reg_excel(tmp_path, monkeypatch):
    """仅注册模式不构造交易管道，也不生成交易流水 Excel。"""
    _write_reg_file(tmp_path)

    def _unexpected_pipeline(**_kwargs):
        pytest.fail("仅注册模式不应构造交易流水管道")

    monkeypatch.setattr(bridge, "TenpayPipeline", _unexpected_pipeline)
    api = bridge.Api()

    assert api.start_batch_process(
        str(tmp_path), str(tmp_path), timestamp="0101_0101", process_mode="reg_only"
    ) == "started"
    status = _wait_for_completion(api)

    assert status["status"] == "done"
    assert "output" not in status["result"]
    assert status["result"]["reg_success"] == 1
    assert status["result"]["reg_files"] == 1
    assert (tmp_path / "TenpayRegInfo_merge_0101_0101.xlsx").is_file()
    assert not list(tmp_path.glob("Tenpay_merge*.xlsx"))


def test_reg_only_without_reg_file_reports_error(tmp_path):
    """仅注册模式找不到注册文件时，不能误报成功。"""
    api = bridge.Api()

    assert api.start_batch_process(str(tmp_path), str(tmp_path), process_mode="reg_only") == "started"
    status = _wait_for_completion(api)

    assert status["status"] == "error"
    assert status["total"] == 0
    assert any("TenpayRegInfo.txt" in line for line in status["logs"])


def test_reg_only_without_output_keeps_actual_file_statistics(tmp_path, monkeypatch):
    """注册服务有统计但未生成文件时，应保留统计并显示错误。"""
    def _no_output(*_args, **_kwargs):
        return {
            "output": "",
            "basic_rows": 0,
            "changes_rows": 0,
            "person_rows": 0,
            "files": 3,
            "success": 0,
            "fail": 1,
            "skipped": 2,
            "elapsed": 0.1,
        }

    monkeypatch.setattr(bridge, "run_reg_process", _no_output)
    api = bridge.Api()
    assert api.start_batch_process(str(tmp_path), str(tmp_path), process_mode="reg_only") == "started"
    status = _wait_for_completion(api)

    assert status["status"] == "error"
    assert (status["total"], status["current"]) == (3, 3)
    assert (status["success"], status["fail"], status["skipped"]) == (0, 1, 2)
    assert any("未生成输出文件" in line for line in status["logs"])


def test_invalid_process_mode_is_rejected_without_starting_thread(tmp_path):
    """非法模式在后台线程启动前被拒绝。"""
    api = bridge.Api()

    result = api.start_batch_process(str(tmp_path), str(tmp_path), process_mode="unknown")

    assert "不支持" in result
    assert api._thread is None


def test_trades_mode_does_not_call_registration_service(tmp_path, monkeypatch):
    """仅交易模式保留原有交易流程，且不会调用注册服务。"""
    events = []
    monkeypatch.setattr(bridge, "TenpayPipeline", _stub_pipeline_class(events))

    def _unexpected_registration(*_args, **_kwargs):
        pytest.fail("仅交易模式不应调用注册信息服务")

    monkeypatch.setattr(bridge, "run_reg_process", _unexpected_registration)
    api = bridge.Api()

    assert api.start_batch_process(str(tmp_path), str(tmp_path), process_mode="trades") == "started"
    status = _wait_for_completion(api)

    assert status["status"] == "done"
    assert events == ["trades"]
    assert status["result"]["output"] == "trade.xlsx"
    assert "reg_output" not in status["result"]


def test_trades_and_reg_runs_in_order_and_keeps_both_results(tmp_path, monkeypatch):
    """联合模式先完成交易，再执行注册，并同时保留两个输出。"""
    events = []
    monkeypatch.setattr(bridge, "TenpayPipeline", _stub_pipeline_class(events))

    def _registration(source, output, timestamp, progress_callback):
        events.append("reg")
        progress_callback("注册测试日志")
        return {
            "output": os.path.join(output, f"TenpayRegInfo_merge_{timestamp}.xlsx"),
            "basic_rows": 2,
            "changes_rows": 1,
            "person_rows": 2,
            "files": 1,
            "success": 1,
            "fail": 0,
            "skipped": 0,
            "elapsed": 0.1,
        }

    monkeypatch.setattr(bridge, "run_reg_process", _registration)
    api = bridge.Api()

    assert api.start_batch_process(
        str(tmp_path), str(tmp_path), timestamp="0101_0102", process_mode="trades_and_reg"
    ) == "started"
    status = _wait_for_completion(api)

    assert status["status"] == "done"
    assert events == ["trades", "reg"]
    assert status["result"]["output"] == "trade.xlsx"
    assert status["result"]["reg_basic_rows"] == 2
    assert status["result"]["reg_output"].endswith("TenpayRegInfo_merge_0101_0102.xlsx")


def test_joint_mode_does_not_report_done_before_registration_finishes(tmp_path, monkeypatch):
    """交易完成与注册开始之间，轮询仍应保持运行状态。"""
    events = []
    registration_started = threading.Event()
    allow_registration_to_finish = threading.Event()
    monkeypatch.setattr(bridge, "TenpayPipeline", _stub_pipeline_class(events))

    def _registration(*_args, **_kwargs):
        events.append("reg")
        registration_started.set()
        assert allow_registration_to_finish.wait(timeout=2)
        return {
            "output": str(tmp_path / "TenpayRegInfo_merge.xlsx"),
            "basic_rows": 1,
            "changes_rows": 0,
            "person_rows": 1,
            "files": 1,
            "success": 1,
            "fail": 0,
            "skipped": 0,
            "elapsed": 0.1,
        }

    monkeypatch.setattr(bridge, "run_reg_process", _registration)
    api = bridge.Api()
    assert api.start_batch_process(str(tmp_path), str(tmp_path), process_mode="trades_and_reg") == "started"
    assert registration_started.wait(timeout=2)

    assert api.get_batch_status()["status"] == "running"
    allow_registration_to_finish.set()
    assert _wait_for_completion(api)["status"] == "done"
