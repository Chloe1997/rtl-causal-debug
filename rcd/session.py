"""Stateful facade used by both the CLI and the MCP server.

Every public method returns JSON-serialisable dicts so an agent can consume
them directly.  State (graph/wave/log paths, TB scope, time unit) is persisted
in a small JSON file so stateless CLI calls can share it.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .backtrace import backtrace, chain, score_events
from .filelist import FileList, parse_filelist
from .graph import CausalGraph
from .mapper import map_hints
from .uvm_log import UvmMsg, parse_uvm_log
from .wave import Wave, fmt, is_unknown
from .yosys_graph import build_graph


@dataclass
class Config:
    graph: str | None = None
    wave: str | None = None
    log: str | None = None
    scope: str | None = None          # TB path of DUT top inside the waveform, e.g. tb_top.u_dut
    log_time_unit: str | None = None  # unit of '@ <time>' when the log prints none (default: wave unit)
    time_offset: int = 0              # added to log time (wave ticks)
    user_map: str | None = None       # JSON: {"id_map": {UVM_ID: [signals]}, "field_map": {field: signal}}
    workdir: str = "."
    severities: list[str] = field(default_factory=lambda: ["UVM_ERROR", "UVM_FATAL"])


class Session:
    def __init__(self, state_file: str | Path = ".rcd_session.json"):
        self.state_file = Path(state_file)
        self.cfg = Config()
        if self.state_file.exists():
            self.cfg = Config(**{**asdict(Config()), **json.loads(self.state_file.read_text())})
        self._g: CausalGraph | None = None
        self._w: Wave | None = None
        self._errs: list[UvmMsg] | None = None

    def save(self):
        self.state_file.write_text(json.dumps(asdict(self.cfg), indent=2))

    # ------------------------------------------------------------ loading
    @property
    def g(self) -> CausalGraph:
        if self._g is None:
            if not self.cfg.graph:
                raise RuntimeError("no design graph loaded: call build_graph / load_graph first")
            self._g = CausalGraph.load(self.cfg.graph)
        return self._g

    @property
    def w(self) -> Wave:
        if self._w is None:
            if not self.cfg.wave:
                raise RuntimeError("no waveform loaded: call load_wave first")
            self._w = Wave(self.cfg.wave, self.cfg.scope)
            if not self._w.scope and self.cfg.graph:
                self.cfg.scope = self._w.detect_scope(self.g)
                self.save()
        return self._w

    @property
    def errors(self) -> list[UvmMsg]:
        if self._errs is None:
            if not self.cfg.log:
                raise RuntimeError("no UVM log loaded: call load_log first")
            self._errs = parse_uvm_log(self.cfg.log, tuple(self.cfg.severities))
        return self._errs

    def user_map(self) -> dict:
        if self.cfg.user_map and Path(self.cfg.user_map).exists():
            return json.loads(Path(self.cfg.user_map).read_text())
        return {}

    def build_graph(self, top: str, filelist: str | None = None, files: list[str] | None = None,
                    defines: list[str] | None = None, incdirs: list[str] | None = None,
                    workdir: str | None = None, yosys: str | None = None, frontend: str = "verilog",
                    extra_pre: list[str] | None = None, use_cache: bool = True) -> dict:
        fl = parse_filelist(filelist) if filelist else FileList()
        fl.files += files or []
        fl.defines += defines or []
        fl.incdirs += incdirs or []
        if not fl.files:
            raise ValueError("no RTL files given")
        wd = workdir or self.cfg.workdir or "."
        gp = build_graph(fl, top, wd, yosys, frontend, extra_pre, use_cache)
        self.cfg.graph = str(gp)
        self.cfg.workdir = wd
        self._g = None
        self.save()
        return self.design_summary()

    def load_graph(self, path: str) -> dict:
        self.cfg.graph = str(Path(path).resolve())
        self._g = None
        self.save()
        return self.design_summary()

    def design_summary(self) -> dict:
        g = self.g
        kinds = {}
        for nd in g.nodes.values():
            kinds[nd["kind"]] = kinds.get(nd["kind"], 0) + 1
        clocks = {}
        for e in g.edges:
            if e.get("clk"):
                clocks[e["clk"]] = clocks.get(e["clk"], 0) + 1
        return {"graph": self.cfg.graph, "top": g.top, "nodes": len(g.nodes), "edges": len(g.edges),
                "kinds": kinds, "fsm_registers": [n for n, d in g.nodes.items() if d.get("fsm")],
                "memories": [n for n, d in g.nodes.items() if d["kind"] == "memory"],
                "clocks": dict(sorted(clocks.items(), key=lambda x: -x[1])[:8]),
                "warnings": g.data.get("warnings", [])[:20]}

    def load_wave(self, path: str, scope: str | None = None) -> dict:
        self.cfg.wave = str(Path(path).resolve())
        self.cfg.scope = scope
        self._w = None
        self.save()
        w = self.w
        found = sum(1 for n in list(self.g.nodes)[:300] if w.find(n, self.g) is not None) if self.cfg.graph else None
        return {"wave": self.cfg.wave, "timescale": w.timescale, "scope": w.scope,
                "vars": len(w.vars), "graph_nodes_found_in_wave(sample300)": found,
                "end_time": w.end_time()}

    def load_log(self, path: str, log_time_unit: str | None = None, time_offset: int = 0,
                 user_map: str | None = None) -> dict:
        self.cfg.log = str(Path(path).resolve())
        self.cfg.log_time_unit = log_time_unit
        self.cfg.time_offset = time_offset
        if user_map:
            self.cfg.user_map = str(Path(user_map).resolve())
        self._errs = None
        self.save()
        return self.list_errors()

    # ------------------------------------------------------------ queries
    def err_time(self, e: UvmMsg) -> int:
        unit = e.unit or self.cfg.log_time_unit
        return self.w.to_ticks(e.time, unit) + int(self.cfg.time_offset)

    def list_errors(self, limit: int = 50) -> dict:
        errs = self.errors
        rows = []
        for e in errs[:limit]:
            rows.append({"idx": e.idx, "sev": e.severity, "time": e.time, "unit": e.unit, "id": e.id,
                         "component": e.component, "count": e.count, "msg": e.msg[:300],
                         "first_line": e.log_line})
        return {"log": self.cfg.log, "unique_errors": len(errs), "total": sum(e.count for e in errs),
                "errors": rows, "note": "errors are folded by (id, component, message template); "
                                        "start from the earliest one — later ones are often consequences"}

    def find_signals(self, pattern: str, limit: int = 50) -> dict:
        return {"matches": self.g.search(pattern, limit)}

    def _node(self, name: str) -> str:
        n = self.g.resolve(name, self.cfg.scope)
        if n is None:
            sug = [m["node"] for m in self.g.search(name.rsplit(".", 1)[-1], 8)]
            raise KeyError(f"signal '{name}' not in graph; candidates: {sug}")
        return n

    def signal_info(self, name: str) -> dict:
        return self.g.info(self._node(name))

    def trace_cone(self, name: str, direction: str = "in", depth: int = 3, comb_only: bool = False,
                   include_clock: bool = False, max_nodes: int = 300) -> dict:
        skip = () if include_clock else ("clk",)
        return self.g.cone(self._node(name), direction, depth, comb_only, skip, max_nodes)

    def find_paths(self, src: str, dst: str, max_len: int = 8, k: int = 5) -> dict:
        return {"paths": self.g.paths(self._node(src), self._node(dst), max_len, k)}

    def rtl_source(self, loc: str, context: int = 3) -> dict:
        return self.g.source(loc, context)

    def wave_values(self, names: list[str], time: int) -> dict:
        out = {}
        for n in names:
            node = self.g.resolve(n, self.cfg.scope) if self.cfg.graph else None
            var = self.w.find(n, self.g if self.cfg.graph else None)
            if var is None:
                out[n] = {"error": "not in waveform"}
                continue
            width = var.bitwidth
            v = self.w.value_at(var, time)
            lc, lv, pv = self.w.last_change(var, time)
            out[n] = {"node": node, "wave_path": var.full_name, "value": fmt(v, width),
                      "unknown": is_unknown(v), "since": lc, "prev": fmt(pv, width)}
        return {"time": time, "values": out}

    def wave_changes(self, names: list[str], t_start: int, t_end: int, limit: int = 100) -> dict:
        out = {}
        for n in names:
            var = self.w.find(n, self.g if self.cfg.graph else None)
            if var is None:
                out[n] = {"error": "not in waveform"}
                continue
            ch, trunc = self.w.changes(var, t_start, t_end, limit)
            names_map = {}
            node = self.g.resolve(n, self.cfg.scope) if self.cfg.graph else None
            if node and self.g.nodes[node].get("fsm"):
                names_map = self.g.fsm_state_names(node)
            out[n] = {"wave_path": var.full_name, "truncated": trunc,
                      "changes": [[t, fmt(v, var.bitwidth)] + (["/".join(names_map[v])] if isinstance(v, int) and v in names_map else [])
                                  for t, v in ch]}
        return {"t_start": t_start, "t_end": t_end, "signals": out}

    def clock_info(self, clock: str | None = None, around: int | None = None) -> dict:
        clk = clock or next(iter(self.design_summary()["clocks"]), None)
        var = self.w.find(clk, self.g) if clk else None
        if var is None:
            return {"error": f"clock {clk} not in waveform"}
        return {"clock": clk, "period": self.w.clock_period(var, around), "timescale": self.w.timescale}

    def temporal_backtrace(self, name: str, time: int, depth: int = 6, max_events: int = 300,
                           include_reset: bool = False, anchor: bool = True) -> dict:
        node = self._node(name)
        floor = None if include_reset else self.reset_release(time)["release"]
        per = self._period(time)
        bt = backtrace(self.g, self.w, node, time, depth, max_events, include_reset, anchor,
                       t_floor=floor, period=per)
        bt["reset_release"] = floor
        bt["suspects"] = score_events(self.g, bt["events"], per)[:20]
        bt["clock_period"] = per
        return bt

    def reset_release(self, t: int) -> dict:
        """Last transition (<= t) of the signals that drive async/sync resets."""
        cnt = {}
        for e in self.g.edges:
            if "rst" in e["roles"]:
                cnt[e["src"]] = cnt.get(e["src"], 0) + 1
        best = None
        rows = []
        for n, c in sorted(cnt.items(), key=lambda x: -x[1])[:4]:
            if c < 2:
                continue
            var = self.w.find(n, self.g)
            if var is None:
                continue
            lc, lv, _ = self.w.last_change(var, t)
            rows.append({"reset": n, "loads": c, "last_change": lc, "value": fmt(lv, 1)})
            if lc is not None and (best is None or lc > best):
                best = lc
        return {"release": best, "resets": rows}

    def _period(self, around: int | None = None) -> int | None:
        try:
            return self.clock_info(None, around).get("period")
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------ main entry
    def analyze_error(self, idx: int = 0, extra_seeds: list[str] | None = None, depth: int = 6,
                      max_events: int = 300, seeds_k: int = 3, top_k: int = 12,
                      window_cycles: int = 16) -> dict:
        from .analyze import analyze
        return analyze(self, idx, extra_seeds or [], depth, max_events, seeds_k, top_k, window_cycles)

    def chain_for(self, bt: dict, eid: int) -> list[dict]:
        return chain(bt["events"], eid)

    # ------------------------------------------------------------ handoff
    def fix_report_schema(self) -> dict:
        from .fix_report import SCHEMA
        return SCHEMA

    def submit_fix_report(self, report: dict, out_dir: str | None = None, strict: bool = True) -> dict:
        from .fix_report import submit
        sess = self if (self.cfg.wave and self.cfg.graph) else None
        return submit(report, out_dir or str(Path(self.cfg.workdir) / "fix_reports"), sess, strict)
