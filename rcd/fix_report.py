"""Fix-report handoff contract: debug agent -> RTL/TB modify agent.

The debug agent fills this after interacting with the tools; `validate()` checks
that every claim is anchored to evidence (signal, time, value) and every action
points at a concrete file/line, then writes JSON + Markdown.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

SCHEMA = {
    "type": "object",
    "required": ["error_ref", "root_cause", "evidence", "fix_actions", "verification"],
    "properties": {
        "error_ref": {"type": "object", "description": "uvm id, idx, time, message of the error being explained",
                      "required": ["uvm_id", "time"]},
        "root_cause": {"type": "object", "required": ["summary", "category", "confidence", "location"],
                       "properties": {
                           "summary": {"type": "string"},
                           "category": {"enum": ["rtl_logic", "rtl_fsm", "rtl_timing_pipeline", "rtl_reset",
                                                 "rtl_cdc", "tb_stimulus", "tb_checker_model", "spec_ambiguity",
                                                 "unknown"]},
                           "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                           "location": {"type": "string", "description": "file:line (or range)"},
                           "mechanism": {"type": "string", "description": "how the wrong value propagates to the check"},
                       }},
        "evidence": {"type": "array", "minItems": 1, "items": {
            "type": "object", "required": ["signal", "time", "value", "meaning"],
            "properties": {"signal": {"type": "string"}, "time": {"type": "integer"},
                           "value": {"type": "string"}, "expected": {"type": "string"},
                           "meaning": {"type": "string"}}}},
        "fix_actions": {"type": "array", "minItems": 1, "items": {
            "type": "object", "required": ["file", "line_range", "change_type", "description"],
            "properties": {"file": {"type": "string"}, "line_range": {"type": "string"},
                           "change_type": {"enum": ["modify", "insert", "delete", "tb_change", "investigate"]},
                           "description": {"type": "string"},
                           "before": {"type": "string"}, "after": {"type": "string"},
                           "side_effects": {"type": "string"}}}},
        "verification": {"type": "object", "required": ["rerun"],
                         "properties": {"rerun": {"type": "string"},
                                        "expect": {"type": "string"},
                                        "signals_to_watch": {"type": "array", "items": {"type": "string"}},
                                        "regressions": {"type": "array", "items": {"type": "string"}}}},
        "alternatives": {"type": "array", "items": {"type": "object"},
                         "description": "other hypotheses considered and why rejected"},
        "open_questions": {"type": "array", "items": {"type": "string"}},
    },
}


def validate(rep: dict, sess=None) -> list[str]:
    errs = []
    for k in SCHEMA["required"]:
        if k not in rep:
            errs.append(f"missing '{k}'")
    if errs:
        return errs
    rc = rep["root_cause"]
    for k in ("summary", "category", "confidence", "location"):
        if k not in rc:
            errs.append(f"root_cause.{k} missing")
    cats = SCHEMA["properties"]["root_cause"]["properties"]["category"]["enum"]
    if rc.get("category") not in cats:
        errs.append(f"root_cause.category must be one of {cats}")
    if not isinstance(rc.get("confidence"), (int, float)) or not 0 <= rc["confidence"] <= 1:
        errs.append("root_cause.confidence must be 0..1")
    if not re.search(r":\d+", str(rc.get("location", ""))):
        errs.append("root_cause.location must be file:line")
    if not rep["evidence"]:
        errs.append("evidence must not be empty")
    for i, ev in enumerate(rep["evidence"]):
        for k in ("signal", "time", "value", "meaning"):
            if k not in ev:
                errs.append(f"evidence[{i}].{k} missing")
    if not rep["fix_actions"]:
        errs.append("fix_actions must not be empty")
    for i, a in enumerate(rep["fix_actions"]):
        for k in ("file", "line_range", "change_type", "description"):
            if k not in a:
                errs.append(f"fix_actions[{i}].{k} missing")
        if a.get("change_type") == "modify" and not a.get("after"):
            errs.append(f"fix_actions[{i}]: change_type=modify needs 'after' (proposed code)")
    if "rerun" not in rep.get("verification", {}):
        errs.append("verification.rerun missing")
    # cross-check evidence against the waveform when a session is available
    if sess is not None and not errs:
        try:
            for i, ev in enumerate(rep["evidence"]):
                r = sess.wave_values([ev["signal"]], int(ev["time"]))["values"][ev["signal"]]
                if "error" in r:
                    errs.append(f"evidence[{i}]: signal '{ev['signal']}' not in waveform")
                elif _norm_val(r["value"]) != _norm_val(ev["value"]):
                    errs.append(f"evidence[{i}]: waveform shows {ev['signal']}={r['value']} at {ev['time']}, "
                                f"report says {ev['value']}")
        except Exception as ex:  # noqa: BLE001
            errs.append(f"evidence cross-check failed: {ex}")
    return errs


def _norm_val(v: str) -> str:
    s = str(v).strip().lower().replace("_", "")
    try:
        if s.startswith("0x"):
            return str(int(s, 16))
        if re.match(r"^\d*'[bhd]", s):
            base = {"b": 2, "h": 16, "d": 10}[s.split("'")[1][0]]
            return str(int(s.split("'")[1][1:], base))
        if re.match(r"^\d+$", s):
            return str(int(s))
    except ValueError:
        pass
    return s


def render(rep: dict) -> str:
    rc = rep["root_cause"]
    e = rep["error_ref"]
    L = [f"# Fix report — [{e.get('uvm_id')}] @ {e.get('time')}", "",
         f"**Root cause** ({rc['category']}, confidence {rc['confidence']:.2f}) at `{rc['location']}`", "",
         rc["summary"], ""]
    if rc.get("mechanism"):
        L += [f"_Mechanism_: {rc['mechanism']}", ""]
    L += ["## Evidence", "| signal | time | value | expected | meaning |", "|---|---|---|---|---|"]
    for ev in rep["evidence"]:
        L.append(f"| `{ev['signal']}` | {ev['time']} | {ev['value']} | {ev.get('expected', '')} | {ev['meaning']} |")
    L += ["", "## Fix actions"]
    for i, a in enumerate(rep["fix_actions"], 1):
        L.append(f"{i}. **{a['change_type']}** `{a['file']}:{a['line_range']}` — {a['description']}")
        if a.get("before"):
            L += ["   ```verilog", "   // before", *["   " + x for x in a["before"].splitlines()], "   ```"]
        if a.get("after"):
            L += ["   ```verilog", "   // after", *["   " + x for x in a["after"].splitlines()], "   ```"]
        if a.get("side_effects"):
            L.append(f"   - side effects: {a['side_effects']}")
    v = rep["verification"]
    L += ["", "## Verification", f"- rerun: `{v['rerun']}`"]
    if v.get("expect"):
        L.append(f"- expect: {v['expect']}")
    if v.get("signals_to_watch"):
        L.append("- watch: " + ", ".join(f"`{s}`" for s in v["signals_to_watch"]))
    for alt in rep.get("alternatives", []):
        L.append(f"- alternative considered: {json.dumps(alt, ensure_ascii=False)}")
    for q in rep.get("open_questions", []):
        L.append(f"- open question: {q}")
    return "\n".join(L)


def submit(rep: dict, out_dir: str | Path = "fix_reports", sess=None, strict: bool = True) -> dict:
    errs = validate(rep, sess)
    if errs and strict:
        return {"accepted": False, "errors": errs, "schema": SCHEMA}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{rep['error_ref'].get('uvm_id', 'ERR')}_{rep['error_ref'].get('time', 0)}_{int(time.time())}"
    stem = re.sub(r"[^\w.-]", "_", stem)
    (out / f"{stem}.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False))
    (out / f"{stem}.md").write_text(render(rep))
    return {"accepted": True, "warnings": errs, "json": str(out / f"{stem}.json"), "md": str(out / f"{stem}.md")}
