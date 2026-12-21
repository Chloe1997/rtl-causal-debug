"""End-to-end test on examples/mram_bist (needs yosys or yowasp-yosys, and pywellen)."""
import json
import shutil
from pathlib import Path

import pytest

from rcd.session import Session
from rcd.uvm_log import parse_uvm_log

EX = Path(__file__).resolve().parents[1] / "examples" / "mram_bist"
HAVE_YOSYS = shutil.which("yosys") or shutil.which("yowasp-yosys")


def test_uvm_log_parse():
    errs = parse_uvm_log(EX / "sim_uvm.log")
    assert [e.id for e in errs] == ["BIST_FAIL", "STATUS_MISMATCH"]
    h = errs[1].hints()
    assert h["exp_act"][0]["field"] == "tmc_status" and h["exp_act"][0]["act"] == 3


@pytest.fixture(scope="module")
def sess(tmp_path_factory):
    if not HAVE_YOSYS:
        pytest.skip("yosys not installed")
    s = Session(tmp_path_factory.mktemp("st") / "s.json")
    import os
    cwd = os.getcwd()
    os.chdir(EX)
    try:
        s.build_graph("mram_ss_top", filelist="rtl/filelist.f", workdir=str(EX))
    finally:
        os.chdir(cwd)
    s.load_wave(str(EX / "sim.vcd"))
    s.load_log(str(EX / "sim_uvm.log"))
    return s


def test_graph(sess):
    g = sess.g
    assert "u_mbist.state" in g.nodes and g.nodes["u_mbist.state"]["fsm"]
    assert g.nodes["u_mram.mem"]["kind"] == "memory"
    srcs = {e["src"] for e in g.fanin["u_mbist.fail"]}
    assert {"u_mbist.exp_q", "u_mram.rdata", "u_mbist.rd_pend"} <= srcs
    assert sess.w.scope == "tb_top.u_dut"


def test_analyze_finds_bug(sess):
    p = sess.analyze_error(0)
    assert p["seeds"][0]["node"] == "u_mbist.fail"
    top2 = {s["node"] for s in p["suspects"][:2]}
    assert top2 == {"u_mram.rdata", "u_mbist.exp_q"}
    rel = p["traces"][0]["operand_relations"]
    assert any(r["relation"] == "inverted" for r in rel)
    tree = "\n".join(p["traces"][0]["evidence_tree"])
    assert "u_mbist.cmd_exp = 0xa5" in tree and "(S_R1)" in tree
    sites = p["assignment_sites"]["u_mbist.cmd_exp"]
    assert any(x["line"] == 50 for x in sites)


def test_fix_report_crosscheck(sess, tmp_path):
    rep = {"error_ref": {"uvm_id": "BIST_FAIL", "time": 746000},
           "root_cause": {"summary": "x", "category": "rtl_fsm", "confidence": 0.9, "location": "rtl/mbist.v:50"},
           "evidence": [{"signal": "u_mbist.exp_q", "time": 594999, "value": "0x5a", "meaning": "wrong"}],
           "fix_actions": [{"file": "rtl/mbist.v", "line_range": "50", "change_type": "modify",
                            "description": "d", "after": "cmd_exp <= ~pattern;"}],
           "verification": {"rerun": "make sim"}}
    r = sess.submit_fix_report(rep, str(tmp_path))
    assert not r["accepted"] and "0xa5" in r["errors"][0]
    rep["evidence"][0]["value"] = "0xa5"
    assert sess.submit_fix_report(rep, str(tmp_path))["accepted"]
