"""rcd — RTL causal debug CLI.  Every command prints JSON (or Markdown with --md)."""
from __future__ import annotations

import argparse
import json
import sys

from .session import Session


def _out(obj, md: bool = False):
    if md and isinstance(obj, dict) and "markdown" in obj:
        print(obj["markdown"])
    else:
        print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="rcd", description=__doc__)
    ap.add_argument("--state", default=".rcd_session.json", help="session state file")
    sp = ap.add_subparsers(dest="cmd", required=True)

    b = sp.add_parser("build", help="yosys -> causal graph")
    b.add_argument("--top", required=True)
    b.add_argument("-f", "--filelist")
    b.add_argument("files", nargs="*")
    b.add_argument("-D", "--define", action="append", default=[])
    b.add_argument("-I", "--incdir", action="append", default=[])
    b.add_argument("--yosys")
    b.add_argument("--frontend", choices=["verilog", "slang"], default="verilog")
    b.add_argument("--pre", action="append", default=[], help="extra yosys cmd before hierarchy (repeatable)")
    b.add_argument("--workdir", default=".")
    b.add_argument("--no-cache", action="store_true")

    w = sp.add_parser("wave", help="load VCD/FST")
    w.add_argument("path")
    w.add_argument("--scope", help="TB path of DUT top, e.g. tb_top.u_dut (auto-detected)")

    lg = sp.add_parser("log", help="load UVM log")
    lg.add_argument("path")
    lg.add_argument("--time-unit", help="unit of '@ time' if the log prints none (e.g. ps, ns)")
    lg.add_argument("--time-offset", type=int, default=0)
    lg.add_argument("--map", help="user map JSON (id_map / field_map)")

    sp.add_parser("errors", help="list folded UVM errors")
    sp.add_parser("summary", help="design summary")

    f = sp.add_parser("find", help="search signals (glob, /regex/, substring)")
    f.add_argument("pattern")

    i = sp.add_parser("info", help="signal drivers / loads")
    i.add_argument("name")

    c = sp.add_parser("cone", help="fan-in / fan-out cone")
    c.add_argument("name")
    c.add_argument("--dir", choices=["in", "out"], default="in")
    c.add_argument("--depth", type=int, default=3)
    c.add_argument("--comb-only", action="store_true")
    c.add_argument("--with-clock", action="store_true")

    pa = sp.add_parser("paths", help="dependency paths src -> dst")
    pa.add_argument("src")
    pa.add_argument("dst")

    v = sp.add_parser("values", help="signal values at a time")
    v.add_argument("time", type=int)
    v.add_argument("names", nargs="+")

    ch = sp.add_parser("changes", help="value changes in a window")
    ch.add_argument("t0", type=int)
    ch.add_argument("t1", type=int)
    ch.add_argument("names", nargs="+")

    bt = sp.add_parser("backtrace", help="temporal causal back-trace")
    bt.add_argument("name")
    bt.add_argument("time", type=int)
    bt.add_argument("--depth", type=int, default=6)
    bt.add_argument("--max-events", type=int, default=300)
    bt.add_argument("--include-reset", action="store_true")

    an = sp.add_parser("analyze", help="UVM error -> debug context package")
    an.add_argument("idx", type=int, nargs="?", default=0)
    an.add_argument("--seed", action="append", default=[])
    an.add_argument("--depth", type=int, default=6)
    an.add_argument("--md", action="store_true", help="print Markdown only")

    src = sp.add_parser("src", help="show RTL for a yosys src location")
    src.add_argument("loc")

    fx = sp.add_parser("fix-report", help="validate + write a fix report JSON")
    fx.add_argument("json_file")
    fx.add_argument("--out", default=None)
    fx.add_argument("--no-strict", action="store_true")

    sp.add_parser("schema", help="print fix-report JSON schema")

    sv = sp.add_parser("serve", help="run MCP server")
    sv.add_argument("--transport", choices=["stdio", "http", "sse"], default="stdio")
    sv.add_argument("--host", default="0.0.0.0")
    sv.add_argument("--port", type=int, default=8765)

    a = ap.parse_args(argv)
    s = Session(a.state)
    try:
        if a.cmd == "build":
            _out(s.build_graph(a.top, a.filelist, a.files, a.define, a.incdir, a.workdir, a.yosys,
                               a.frontend, a.pre, not a.no_cache))
        elif a.cmd == "wave":
            _out(s.load_wave(a.path, a.scope))
        elif a.cmd == "log":
            _out(s.load_log(a.path, a.time_unit, a.time_offset, a.map))
        elif a.cmd == "errors":
            _out(s.list_errors())
        elif a.cmd == "summary":
            _out(s.design_summary())
        elif a.cmd == "find":
            _out(s.find_signals(a.pattern))
        elif a.cmd == "info":
            _out(s.signal_info(a.name))
        elif a.cmd == "cone":
            _out(s.trace_cone(a.name, a.dir, a.depth, a.comb_only, a.with_clock))
        elif a.cmd == "paths":
            _out(s.find_paths(a.src, a.dst))
        elif a.cmd == "values":
            _out(s.wave_values(a.names, a.time))
        elif a.cmd == "changes":
            _out(s.wave_changes(a.names, a.t0, a.t1))
        elif a.cmd == "backtrace":
            _out(s.temporal_backtrace(a.name, a.time, a.depth, a.max_events, a.include_reset))
        elif a.cmd == "analyze":
            _out(s.analyze_error(a.idx, a.seed, a.depth), md=a.md)
        elif a.cmd == "src":
            r = s.rtl_source(a.loc)
            print(r.get("code", r))
        elif a.cmd == "fix-report":
            with open(a.json_file) as fh:
                _out(s.submit_fix_report(json.load(fh), a.out, not a.no_strict))
        elif a.cmd == "schema":
            _out(s.fix_report_schema())
        elif a.cmd == "serve":
            from .mcp_server import run
            run(a.transport, a.host, a.port, a.state)
    except (KeyError, ValueError, RuntimeError, IndexError, FileNotFoundError) as ex:
        _out({"error": type(ex).__name__, "detail": str(ex)})
        sys.exit(2)


if __name__ == "__main__":
    main()
