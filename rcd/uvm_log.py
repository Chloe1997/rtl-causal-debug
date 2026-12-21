"""UVM log parsing (VCS / Xcelium / Questa flavours) and hint extraction."""
from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .graph import parse_verilog_int

_RPT = re.compile(
    r"^(?:#\s*)?(?P<sev>UVM_(?:FATAL|ERROR|WARNING|INFO))\s+"
    r"(?:(?P<file>[^\s()]+)\((?P<line>\d+)\)\s+)?"
    r"@\s*(?P<time>[\d.]+)\s*(?P<unit>[fpnum]?s)?\s*:\s*"
    r"(?P<comp>\S+)\s+\[(?P<id>[^\]]+)\]\s*(?P<msg>.*)$"
)
_NUM = r"(?:\d*'[sS]?[bBhHdDoO][0-9a-fA-F_xzXZ]+|0[xX][0-9a-fA-F_]+|-?\d+(?:\.\d+)?)"
_KV = re.compile(rf"([A-Za-z_][\w.\[\]]*)\s*[=:]\s*({_NUM})")
_EXPACT = re.compile(
    rf"([A-Za-z_][\w.\[\]]*)\s*[:,]?\s*\(?\s*exp(?:ected)?\s*[=:]\s*({_NUM})\s*[,;]?\s*"
    rf"(?:act(?:ual)?|got|obs(?:erved)?|rcv|received)\s*[=:]\s*({_NUM})", re.I)
_HIER = re.compile(r"\b([A-Za-z_]\w*(?:\.[A-Za-z_]\w*(?:\[\d+\])?){1,})\b")
_IDENT = re.compile(r"\b([A-Za-z_]\w{2,})\b")
STOP = {"exp", "act", "expected", "actual", "got", "the", "and", "for", "with", "uvm", "mismatch",
        "error", "fatal", "warning", "info", "reported", "received", "value", "but", "not", "should",
        "observed", "compare", "from", "transaction", "item", "seq", "sequence", "while", "when"}


@dataclass
class UvmMsg:
    idx: int
    severity: str
    time: float
    unit: str | None
    component: str
    id: str
    msg: str
    file: str | None = None
    line: int | None = None
    log_line: int = 0
    extra: list[str] = field(default_factory=list)
    count: int = 1  # duplicates folded into this entry

    def to_dict(self) -> dict:
        return asdict(self)

    # ---------------------------------------------------- hints for the mapper
    def hints(self) -> dict:
        text = " ".join([self.msg] + self.extra)
        kv = {}
        for k, v in _KV.findall(text):
            if k.lower() in ("exp", "expected", "act", "actual", "got"):
                continue
            kv[k] = {"raw": v, "value": parse_verilog_int(v)}
        expact = []
        for name, e, a in _EXPACT.findall(text):
            expact.append({"field": name, "exp": parse_verilog_int(e), "act": parse_verilog_int(a),
                           "exp_raw": e, "act_raw": a})
        hier = [h for h in _HIER.findall(text) if not re.match(r"^\d", h)]
        words = [w for w in _IDENT.findall(text) if w.lower() not in STOP and not w.startswith("UVM")]
        return {"id": self.id, "id_tokens": [t.lower() for t in re.split(r"[_\W]+", self.id) if t],
                "kv": kv, "exp_act": expact, "hier": hier, "words": list(OrderedDict.fromkeys(words))}


def _template(msg: str) -> str:
    return re.sub(_NUM, "#", msg)


def parse_uvm_log(path: str | Path, severities=("UVM_ERROR", "UVM_FATAL"), fold: bool = True,
                  max_extra: int = 20) -> list[UvmMsg]:
    out: list[UvmMsg] = []
    seen: dict[tuple, UvmMsg] = {}
    cur: UvmMsg | None = None
    with open(path, errors="replace") as f:
        for ln, raw in enumerate(f, 1):
            line = raw.rstrip("\n")
            m = _RPT.match(line.strip())
            if m:
                cur = None
                if m.group("sev") not in severities:
                    continue
                # skip the end-of-test summary lines ("UVM_ERROR :    3")
                msg = UvmMsg(idx=len(out), severity=m.group("sev"), time=float(m.group("time")),
                             unit=m.group("unit"), component=m.group("comp"), id=m.group("id"),
                             msg=m.group("msg").strip(), file=m.group("file"),
                             line=int(m.group("line")) if m.group("line") else None, log_line=ln)
                key = (msg.severity, msg.id, msg.component, _template(msg.msg))
                if fold and key in seen:
                    seen[key].count += 1
                    continue
                seen[key] = msg
                out.append(msg)
                cur = msg
            elif cur is not None:
                s = line.strip().lstrip("#").strip()
                if not s or len(cur.extra) >= max_extra or re.match(r"^(UVM_|\*\*|---)", s):
                    cur = None if not s else cur
                    continue
                cur.extra.append(s)
    return out
