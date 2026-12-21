"""Run Yosys on the subsystem RTL and contract the flattened netlist into a
signal-level causal graph.

Graph semantics
---------------
node  = a *named* RTL signal (alias group of netnames that share identical bits
        after `flatten`), or a memory array.
edge  = src -> dst  "the value of dst depends on src", contracted through all
        anonymous Yosys cells / wires in between.  Attributes:
          roles : {"data","ctrl","addr","en","rst","clk"}  (how src influences dst)
          lat   : number of clocked elements on the path (0 = combinational)
          clk   : clock node of the (last) flop on the path, pol = 1 posedge / 0 negedge
          kind  : "comb" | "seq" | "async"
          locs  : RTL source locations (file:line) of the cells on the path
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from .filelist import FileList

# ---------------------------------------------------------------- cell tables
FF_TYPES = {
    "$dff", "$dffe", "$adff", "$adffe", "$sdff", "$sdffe", "$sdffce", "$aldff", "$aldffe",
    "$dffsr", "$dffsre", "$ff", "$_DFF_P_", "$_DFF_N_",
}
LATCH_TYPES = {"$dlatch", "$adlatch", "$dlatchsr", "$sr"}
MEM_TYPES = {"$mem", "$mem_v2"}
IGNORE_TYPES = {"$scopeinfo", "$print", "$check", "$assert", "$assume", "$cover", "$live", "$fair"}
BITWISE = {"$and", "$or", "$xor", "$xnor", "$not", "$pos", "$buf", "$bwmux", "$_AND_", "$_OR_",
           "$_XOR_", "$_NOT_", "$_BUF_", "$_MUX_"}
ROLE_PRIO = {"data": 0, "addr": 1, "ctrl": 2, "en": 3, "rst": 4, "clk": 5}


def _pint(v, default=0):
    """Yosys JSON params are binary strings (or ints)."""
    if isinstance(v, int):
        return v
    try:
        return int(str(v).replace("x", "0").replace("z", "0"), 2)
    except ValueError:
        return default


# ---------------------------------------------------------------- yosys runner
def find_yosys(explicit: str | None = None) -> str:
    for cand in [explicit, os.environ.get("YOSYS"), "yosys", "yowasp-yosys"]:
        if cand and shutil.which(cand):
            return shutil.which(cand)
    raise FileNotFoundError("yosys not found (set --yosys or $YOSYS)")


def yosys_script(fl: FileList, top: str, out_json: str, frontend: str = "verilog",
                 extra_pre: list[str] | None = None, keep_fsm: bool = True) -> str:
    q = lambda p: f'"{p}"'
    lines: list[str] = []
    if frontend == "slang":
        d = " ".join(f"-D {x}" for x in fl.defines)
        i = " ".join(f"-I {x}" for x in fl.incdirs)
        lines += ["plugin -i slang", f"read_slang {d} {i} --top {top} " + " ".join(map(q, fl.files))]
    else:
        d = " ".join(f"-D{x}" for x in fl.defines)
        i = " ".join(f"-I{q(x)}" for x in fl.incdirs)
        for lf in fl.libfiles:
            lines.append(f"read_verilog -sv -lib {d} {i} {q(lf)}")
        lines.append(f"read_verilog -sv {d} {i} " + " ".join(map(q, fl.files)))
    lines += list(extra_pre or [])
    lines += [
        f"hierarchy -top {top}",   # no -check: unknown macros (MRAM hard IP) stay as opaque cells
        "proc",
        "flatten",
        "memory -nomap",
    ]
    if keep_fsm:
        lines.append("fsm_detect")  # only annotates state registers (fsm_encoding attr)
    lines += ["opt_clean", f"write_json {q(out_json)}"]
    return "\n".join(lines) + "\n"


def run_yosys(fl: FileList, top: str, workdir: str | Path, yosys_bin: str | None = None,
              frontend: str = "verilog", extra_pre: list[str] | None = None,
              timeout: int = 3600) -> Path:
    workdir = Path(workdir)
    cache = workdir / ".rcd_cache"
    cache.mkdir(parents=True, exist_ok=True)
    out_json = cache / f"{top}.yosys.json"
    script = cache / f"{top}.ys"
    # relative paths keep sandboxed yosys builds (yowasp) happy
    def relp(p: str) -> str:
        try:
            return os.path.relpath(p, workdir)
        except ValueError:
            return p
    fl_rel = FileList([relp(f) for f in fl.files], [relp(d) for d in fl.incdirs], fl.defines,
                      [relp(f) for f in fl.libfiles])
    script.write_text(yosys_script(fl_rel, top, relp(str(out_json)), frontend, extra_pre))
    ybin = find_yosys(yosys_bin)
    log = cache / f"{top}.yosys.log"
    with open(log, "w") as lf:
        r = subprocess.run([ybin, "-q", "-l", relp(str(log)) + ".full", "-s", relp(str(script))],
                           cwd=workdir, stdout=lf, stderr=subprocess.STDOUT, timeout=timeout)
    if r.returncode != 0 or not out_json.exists():
        tail = log.read_text(errors="replace")[-3000:]
        raise RuntimeError(f"yosys failed (rc={r.returncode}); see {log}\n{tail}")
    return out_json


# ---------------------------------------------------------------- contraction
class _Builder:
    def __init__(self, ymod: dict, top: str):
        self.m = ymod
        self.top = top
        self.cells = {k: c for k, c in ymod["cells"].items() if c["type"] not in IGNORE_TYPES}
        self.nodes: dict[str, dict] = {}
        self.bit_nodes: dict[int, list[tuple[str, int]]] = defaultdict(list)
        self.driver: dict[int, tuple[str, str, int]] = {}
        self.edges: dict[tuple, dict] = {}
        self._memo: dict[int, list] = {}
        self._busy: set[int] = set()
        self.warnings: list[str] = []

    # -- helpers
    @staticmethod
    def hier_of_cell(cname: str) -> str:
        n = cname
        if n.startswith("$flatten\\"):
            n = n[len("$flatten\\"):]
        n = n.lstrip("\\")
        # "u_mbist.$procdff$180" -> "u_mbist"
        parts = n.split(".$", 1)[0] if ".$" in n else n.rsplit(".", 1)[0] if "." in n else ""
        return parts

    def port_dirs(self, cname: str, c: dict) -> dict:
        pd = dict(c.get("port_directions") or {})
        missing = [p for p in c["connections"] if p not in pd]
        if missing:
            c.setdefault("_opaque", True)
            for p in missing:
                bits = [b for b in c["connections"][p] if isinstance(b, int)]
                driven_elsewhere = any(b in self.driver or b in self.top_inputs for b in bits)
                pd[p] = "input" if driven_elsewhere else "output"
        return pd

    # -- phase 1: nodes, drivers
    def collect(self):
        m = self.m
        self.top_inputs = set()
        port_dir = {}
        for pname, p in m.get("ports", {}).items():
            port_dir[pname] = p["direction"]
            if p["direction"] == "input":
                self.top_inputs.update(b for b in p["bits"] if isinstance(b, int))
        # drivers of known-direction cells first, then infer opaque cells
        opaque = []
        for cname, c in self.cells.items():
            if not c.get("port_directions") or any(p not in c["port_directions"] for p in c["connections"]):
                opaque.append(cname)
                continue
            for port, bits in c["connections"].items():
                if c["port_directions"].get(port) == "output":
                    for i, b in enumerate(bits):
                        if isinstance(b, int):
                            self.driver[b] = (cname, port, i)
        for cname in opaque:
            c = self.cells[cname]
            pd = self.port_dirs(cname, c)
            c["port_directions"] = pd
            self.warnings.append(f"opaque cell {cname} ({c['type']}): port directions inferred")
            for port, bits in c["connections"].items():
                if pd[port] == "output":
                    for i, b in enumerate(bits):
                        if isinstance(b, int) and b not in self.driver:
                            self.driver[b] = (cname, port, i)

        groups: dict[tuple, list[str]] = defaultdict(list)
        attrs: dict[str, dict] = {}
        for name, nn in m["netnames"].items():
            if nn.get("hide_name"):
                continue
            bits = tuple(nn["bits"])
            if not any(isinstance(b, int) for b in bits):
                continue
            groups[bits].append(name)
            attrs[name] = nn.get("attributes", {})

        for bits, names in groups.items():
            drv = next((self.driver[b] for b in bits if isinstance(b, int) and b in self.driver), None)
            dh = self.hier_of_cell(drv[0]) if drv else ""
            def key(n):
                h = n.rsplit(".", 1)[0] if "." in n else ""
                return (0 if (drv and h == dh) else 1, n.count("."), len(n), n)
            names = sorted(names, key=key)
            canon = names[0]
            a = {}
            for n in names:
                a.update(attrs[n])
            kind = "wire"
            if canon in port_dir or any(n in port_dir for n in names):
                pn = next(n for n in names if n in port_dir)
                kind = port_dir[pn]
            elif drv and self.cells[drv[0]]["type"] in FF_TYPES | LATCH_TYPES:
                kind = "reg"
            elif drv and self.cells[drv[0]].get("_opaque"):
                kind = "macro_out"
            self.nodes[canon] = {
                "width": len(bits),
                "kind": kind,
                "aliases": names[1:],
                "fsm": "fsm_encoding" in a,
                "src": a.get("src", ""),
            }
            for i, b in enumerate(bits):
                if isinstance(b, int):
                    self.bit_nodes[b].append((canon, i))

        # memory arrays become nodes
        for cname, c in self.cells.items():
            if c["type"] in MEM_TYPES:
                name = cname.lstrip("\\").replace("$flatten\\", "")
                p = c["parameters"]
                self.nodes[name] = {
                    "width": _pint(p.get("WIDTH")), "kind": "memory", "aliases": [], "fsm": False,
                    "src": c.get("attributes", {}).get("src", ""),
                    "mem": {"size": _pint(p.get("SIZE")), "abits": _pint(p.get("ABITS")),
                            "wr_ports": _pint(p.get("WR_PORTS")), "rd_ports": _pint(p.get("RD_PORTS"))},
                }
                c["_memnode"] = name

    # -- per-cell dependency of one output bit
    def hop_inputs(self, cname: str, out_port: str, oi: int):
        """yield (input_bit_or_memnode, role, lat, clk_bits, pol, kind)"""
        c = self.cells[cname]
        t = c["type"]
        conn = c["connections"]
        p = c.get("parameters", {})
        if t in FF_TYPES:
            pol = _pint(p.get("CLK_POLARITY", "1"), 1)
            clk = conn.get("CLK", conn.get("C", []))
            for port, bits in conn.items():
                if c["port_directions"].get(port) != "input":
                    continue
                if port in ("D",):
                    sel = [bits[oi]] if oi < len(bits) else bits
                    for b in sel:
                        yield b, "data", 1, clk, pol, "seq"
                elif port in ("EN", "E", "CE"):
                    for b in bits:
                        yield b, "en", 1, clk, pol, "seq"
                elif port in ("SRST", "R") and t.startswith("$sdff"):
                    for b in bits:
                        yield b, "rst", 1, clk, pol, "seq"
                elif port in ("ARST", "CLR", "SET", "ALOAD", "AD", "R", "S"):
                    sel = [bits[oi]] if (port in ("CLR", "SET", "AD") and oi < len(bits)) else bits
                    for b in sel:
                        yield b, "rst", 0, None, pol, "async"
                elif port in ("CLK", "C"):
                    for b in bits:
                        yield b, "clk", 0, None, pol, "comb"
            return
        if t in LATCH_TYPES:
            for port, bits in conn.items():
                if c["port_directions"].get(port) != "input":
                    continue
                role = "data" if port == "D" else ("en" if port == "EN" else "rst")
                sel = [bits[oi]] if (port == "D" and oi < len(bits)) else bits
                for b in sel:
                    yield b, role, 0, None, 1, "async"
            return
        if t in MEM_TYPES:
            # RD_DATA depends on the array (+ read address / enable)
            if out_port == "RD_DATA":
                rd_clk_en = _pint(p.get("RD_CLK_ENABLE", "0"))
                lat = 1 if rd_clk_en else 0
                clk = conn.get("RD_CLK", []) if lat else None
                pol = _pint(p.get("RD_CLK_POLARITY", "1"), 1)
                yield ("MEM", c["_memnode"]), "data", lat, clk, pol, "seq" if lat else "comb"
                for port, role in (("RD_ADDR", "addr"), ("RD_EN", "en")):
                    for b in conn.get(port, []):
                        yield b, role, lat, clk, pol, "seq" if lat else "comb"
            return
        if c.get("_opaque"):
            for port, bits in conn.items():
                if c["port_directions"].get(port) == "input":
                    for b in bits:
                        yield b, "data", 0, None, 1, "comb"
            return
        # combinational cells
        width_ok = t in BITWISE
        for port, bits in conn.items():
            if c["port_directions"].get(port) != "input":
                continue
            if t in ("$mux", "$pmux", "$_MUX_", "$bmux", "$demux", "$bwmux") and port == "S":
                role = "ctrl"
                sel = bits
            elif t in ("$mux", "$_MUX_") or width_ok:
                role = "data"
                sel = [bits[oi]] if oi < len(bits) else []
            elif t == "$pmux" and port == "B":
                w = len(conn["Y"])
                role = "data"
                sel = bits[oi::w]
            elif t == "$pmux" and port == "A":
                role = "data"
                sel = [bits[oi]] if oi < len(bits) else []
            else:
                role = "data"
                sel = bits
            for b in sel:
                yield b, role, 0, None, 1, "comb"

    # -- recursive source resolution through anonymous bits
    def sources(self, bit) -> list:
        """Named sources of a bit: list of (node, role, lat, clknode, pol, kind, locs)."""
        if isinstance(bit, tuple) and bit[0] == "MEM":
            return [(bit[1], "data", 0, None, 1, "comb", frozenset())]
        if not isinstance(bit, int):
            return []
        if bit in self.bit_nodes:
            return [(n, "data", 0, None, 1, "comb", frozenset()) for n, _ in self.bit_nodes[bit]]
        return self.driven_sources(bit)

    def driven_sources(self, bit: int) -> list:
        if bit in self._memo:
            return self._memo[bit]
        if bit in self._busy or bit not in self.driver:
            return []
        self._busy.add(bit)
        cname, port, oi = self.driver[bit]
        res = self._hop(cname, port, oi)
        self._busy.discard(bit)
        self._memo[bit] = res
        return res

    def _hop(self, cname, port, oi):
        c = self.cells[cname]
        loc = c.get("attributes", {}).get("src", "")
        out = {}
        for ib, role, lat, clkbits, pol, kind in self.hop_inputs(cname, port, oi):
            clknode = self.clock_node(clkbits) if clkbits else None
            for (n, r2, l2, ck2, p2, k2, locs) in self.sources(ib):
                r = max(role, r2, key=ROLE_PRIO.get)
                L = lat + l2
                ck, pp = (clknode, pol) if lat else (ck2, p2)
                k = "seq" if L else ("async" if "async" in (kind, k2) else "comb")
                key = (n, r, L, ck, pp, k)
                out.setdefault(key, set()).update(locs | ({loc} if loc else set()))
        return [(n, r, L, ck, pp, k, frozenset(sorted(lc)[:6])) for (n, r, L, ck, pp, k), lc in out.items()]

    def clock_node(self, clkbits):
        if not clkbits:
            return None
        b = clkbits[0]
        if isinstance(b, int) and b in self.bit_nodes:
            return self.bit_nodes[b][0][0]
        for (n, r, L, ck, pp, k, _) in self.sources(b):
            if L == 0:
                return n
        return None

    # -- phase 2: edges
    def add_edge(self, src, dst, role, lat, clk, pol, kind, locs):
        key = (src, dst, lat, clk, pol, kind)
        e = self.edges.get(key)
        if e is None:
            e = self.edges[key] = {"src": src, "dst": dst, "roles": set(), "lat": lat, "clk": clk,
                                   "pol": pol, "kind": kind, "locs": set()}
        e["roles"].add(role)
        e["locs"].update(locs)

    def build_edges(self):
        sys.setrecursionlimit(max(sys.getrecursionlimit(), 100000))
        done_bits = set()
        for bit, lst in self.bit_nodes.items():
            if bit in done_bits or bit not in self.driver:
                continue
            done_bits.add(bit)
            cname, port, oi = self.driver[bit]
            for (src, r, L, ck, pp, k, locs) in self._hop(cname, port, oi):
                for dst, _ in lst:
                    self.add_edge(src, dst, r, L, ck, pp, k, locs)
        # memory write side
        for cname, c in self.cells.items():
            if c["type"] not in MEM_TYPES:
                continue
            mn = c["_memnode"]
            p = c["parameters"]
            conn = c["connections"]
            clknode = self.clock_node(conn.get("WR_CLK", []))
            pol = _pint(p.get("WR_CLK_POLARITY", "1"), 1)
            meta = self.nodes[mn]["mem"]
            meta.update({"wr_clk": clknode, "wr_pol": pol})
            loc = c.get("attributes", {}).get("src", "")
            for port, role in (("WR_DATA", "data"), ("WR_ADDR", "addr"), ("WR_EN", "en"), ("RD_ADDR", None)):
                srcs = set()
                for b in conn.get(port, []):
                    for (n, r, L, ck, pp, k, locs) in self.sources(b):
                        srcs.add(n)
                        if role:
                            self.add_edge(n, mn, max(role, r, key=ROLE_PRIO.get), 1 + L, clknode, pol,
                                          "seq", locs | {loc})
                meta[port.lower()] = sorted(srcs)

    def result(self) -> dict:
        edges = []
        for e in self.edges.values():
            e = dict(e)
            e["roles"] = sorted(e["roles"], key=ROLE_PRIO.get)
            locs = set()
            for l in e["locs"]:
                locs.update(x for x in l.split("|") if x)
            e["locs"] = sorted(locs)[:8]
            edges.append(e)
        return {"top": self.top, "nodes": self.nodes, "edges": edges, "warnings": self.warnings[:200]}


def contract(yosys_json: dict, top: str) -> dict:
    mods = yosys_json["modules"]
    if top not in mods:
        cands = [k for k, v in mods.items() if v.get("attributes", {}).get("top")]
        if not cands:
            raise KeyError(f"top {top} not in yosys json ({list(mods)[:10]})")
        top = cands[0]
    b = _Builder(mods[top], top)
    # deep anonymous mux chains recurse deeply -> run in a thread with a big stack
    import threading
    err: list = []
    def work():
        try:
            b.collect()
            b.build_edges()
        except BaseException as ex:  # noqa: BLE001
            err.append(ex)
    old = threading.stack_size()
    threading.stack_size(512 * 1024 * 1024)
    try:
        th = threading.Thread(target=work)
        th.start()
        th.join()
    finally:
        threading.stack_size(old)
    if err:
        raise err[0]
    return b.result()


def build_graph(fl: FileList, top: str, workdir: str | Path = ".", yosys_bin: str | None = None,
                frontend: str = "verilog", extra_pre: list[str] | None = None,
                use_cache: bool = True) -> Path:
    """Run yosys (cached by file content hash) and write <workdir>/.rcd_cache/<top>.graph.json."""
    workdir = Path(workdir).resolve()
    h = hashlib.sha1()
    for f in sorted(fl.files + fl.libfiles):
        h.update(f.encode())
        try:
            h.update(Path(f).read_bytes())
        except OSError:
            pass
    h.update(json.dumps([top, fl.defines, fl.incdirs, frontend, extra_pre]).encode())
    digest = h.hexdigest()[:16]
    gpath = workdir / ".rcd_cache" / f"{top}.graph.json"
    if use_cache and gpath.exists():
        try:
            if json.loads(gpath.read_text()).get("meta", {}).get("hash") == digest:
                return gpath
        except (OSError, ValueError):
            pass
    yj = run_yosys(fl, top, workdir, yosys_bin, frontend, extra_pre)
    g = contract(json.loads(yj.read_text()), top)
    g["meta"] = {"hash": digest, "workdir": str(workdir), "files": fl.files, "top": top}
    gpath.write_text(json.dumps(g))
    return gpath
