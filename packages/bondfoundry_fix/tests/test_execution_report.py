"""ExecutionReport flowback shape tests."""

from __future__ import annotations

from decimal import Decimal

from bondfoundry_fix.execution_report import (
    build_business_message_reject,
    build_execution_report,
    build_heartbeat,
    build_logon_ack,
)
from bondfoundry_fix.fields import FixExecType, FixField
from bondfoundry_fix.order_router import RouterDecision


def _fields(msg) -> dict[int, str]:
    return {int(tag): val.decode("ascii") for tag, val in msg.pairs}


def test_execution_report_filled():
    decision = RouterDecision(accepted=True, pending=False, booked_trade_id="T-1")
    msg = build_execution_report(
        sender_comp_id="BONDFOUNDRY",
        target_comp_id="OMS01",
        seq_num=2,
        cl_ord_id="C-1",
        symbol="US912828N225",
        side="BUY",
        order_qty=Decimal("1000"),
        price=Decimal("99.5"),
        decision=decision,
    )
    pairs = _fields(msg)
    assert pairs[FixField.ExecType] == FixExecType.Filled
    assert pairs[FixField.CumQty] == "1000"
    assert "T-1" in pairs[FixField.Text]


def test_execution_report_pending_new():
    decision = RouterDecision(accepted=True, pending=True, approval_envelope={"approval_id": "A-9"})
    msg = build_execution_report(
        sender_comp_id="BONDFOUNDRY",
        target_comp_id="OMS01",
        seq_num=2,
        cl_ord_id="C-1",
        symbol="US912828N225",
        side="BUY",
        order_qty=Decimal("100000000"),
        price=Decimal("99.5"),
        decision=decision,
    )
    pairs = _fields(msg)
    assert pairs[FixField.ExecType] == FixExecType.PendingNew
    assert pairs[FixField.OrdStatus] == FixExecType.PendingNew
    assert "A-9" in pairs[FixField.Text]


def test_execution_report_rejected():
    decision = RouterDecision(accepted=False, pending=False, reject_reason="INSUFFICIENT_ROLE")
    msg = build_execution_report(
        sender_comp_id="BONDFOUNDRY",
        target_comp_id="OMS01",
        seq_num=2,
        cl_ord_id="C-1",
        symbol="US912828N225",
        side="SELL",
        order_qty=Decimal("1000"),
        price=None,
        decision=decision,
    )
    pairs = _fields(msg)
    assert pairs[FixField.ExecType] == FixExecType.Rejected
    assert "INSUFFICIENT_ROLE" in pairs[FixField.Text]


def test_business_message_reject_shape():
    msg = build_business_message_reject(
        sender_comp_id="BONDFOUNDRY",
        target_comp_id="OMS01",
        seq_num=3,
        ref_msg_type="D",
        reason="missing required tag 11",
    )
    pairs = _fields(msg)
    assert pairs[FixField.RefMsgType] == "D"
    assert "missing required tag" in pairs[FixField.Text]


def test_logon_ack_shape():
    msg = build_logon_ack(sender_comp_id="BONDFOUNDRY", target_comp_id="OMS01", seq_num=1)
    pairs = _fields(msg)
    assert pairs[FixField.MsgType] == "A"
    assert pairs[FixField.HeartBtInt] == "30"


def test_heartbeat_with_test_req_id():
    msg = build_heartbeat(
        sender_comp_id="BONDFOUNDRY",
        target_comp_id="OMS01",
        seq_num=4,
        test_req_id="ABC",
    )
    pairs = _fields(msg)
    assert pairs[FixField.MsgType] == "0"
    assert pairs[FixField.TestReqID] == "ABC"


def test_execution_report_formats_exponent_decimals_plain():
    filled_decision = RouterDecision(accepted=True, pending=False)
    filled = build_execution_report(
        sender_comp_id="B",
        target_comp_id="A",
        seq_num=2,
        cl_ord_id="C1",
        symbol="US912828XG55",
        side="BUY",
        order_qty=Decimal("1e6"),
        price=Decimal("1E+2"),
        decision=filled_decision,
    )
    filled_pairs = _fields(filled)
    assert filled_pairs[FixField.OrderQty] == "1000000"
    assert filled_pairs[FixField.Price] == "100"
    assert filled_pairs[FixField.CumQty] == "1000000"
    assert filled_pairs[FixField.AvgPx] == "100"
    assert filled_pairs[FixField.LeavesQty] == "0"

    pending_decision = RouterDecision(accepted=True, pending=True)
    pending = build_execution_report(
        sender_comp_id="B",
        target_comp_id="A",
        seq_num=3,
        cl_ord_id="C2",
        symbol="US912828XG55",
        side="BUY",
        order_qty=Decimal("1e6"),
        price=Decimal("1E+2"),
        decision=pending_decision,
    )
    pending_pairs = _fields(pending)
    assert pending_pairs[FixField.LeavesQty] == "1000000"

    decimal_tags = (
        FixField.OrderQty,
        FixField.Price,
        FixField.LeavesQty,
        FixField.CumQty,
        FixField.AvgPx,
    )
    for pairs in (filled_pairs, pending_pairs):
        for tag in decimal_tags:
            assert "E" not in pairs[tag]
            assert "e" not in pairs[tag]
