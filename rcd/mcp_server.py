"""FastMCP server exposing the debug tools to an agent (OpenCode / LangGraph / Claude)."""
from __future__ import annotations

import json
import traceback
from functools import wraps

try:
    from fastmcp import FastMCP
except ImportError:  # official SDK flavour
    from mcp.server.fastmcp import FastMCP

from .session import Session

INSTRUCTIONS = """RTL causal debug tools for UVM failures (Yosys netlist graph + VCD/FST via pywellen).
Typical loop:
 1. build_graph (once per RTL change), load_wave, load_log
 2. list_errors -> pick the EARLIEST unique error
 3. analyze_uvm_error(idx) -> seeds, immediate cause cycle, evidence tree, suspects, RTL snippets
 4. drill down: temporal_backtrace / wave_changes / signal_info / trace_cone / rtl_source
 5. submit_fix_report (schema: fix_report_schema) -> handoff to the RTL-modify agent
Times are waveform ticks (see timescale). 'hold' in a trace = the register kept its value; the
RTL may still have re-assigned the same wrong value at that edge - check assignment_sites."""

_sess: Session | None = None
mcp = FastMCP("rtl-causal-debug", instructions=INSTRUCTIONS)


def S() -> Session:
    global _sess
    if _sess is None:
        _sess = Session()
    return _sess


def safe(fn):
    @wraps(fn)
    def w(*a, **k):
        try:
            return fn(*a, **k)
        except Exception as ex:  # noqa: BLE001 - return errors to the agent instead of crashing
            return {"error": type(ex).__name__, "detail": str(ex), "trace": traceback.format_exc()[-800:]}
    return w


@mcp.tool()
@safe
def build_graph(top: str, filelist: str | None = None, files: list[str] | None = None,
                defines: list[str] | None = None, incdirs: list[str] | None = None,
                workdir: str = ".", frontend: str = "verilog", use_cache: bool = True) -> dict:
    """Run yosys (proc; flatten; memory -nomap; fsm_detect) on the subsystem RTL and build the
    signal-level causal graph. Cached by file hash. frontend: 'verilog' or 'slang' (yosys-slang plugin)."""
    return S().build_graph(top, filelist, files, defines, incdirs, workdir, None, frontend, None, use_cache)


@mcp.tool()
@safe
def load_wave(path: str, scope: str | None = None) -> dict:
    """Load a VCD/FST waveform. scope = TB hierarchy of the DUT top (auto-detected if omitted)."""
    return S().load_wave(path, scope)


@mcp.tool()
@safe
def load_log(path: str, log_time_unit: str | None = None, time_offset: int = 0,
             user_map: str | None = None) -> dict:
    """Parse a UVM log (UVM_ERROR/UVM_FATAL, duplicates folded). log_time_unit: unit of '@ t'
    when the log prints none. user_map: JSON {"id_map":{ID:[signals]}, "field_map":{field:signal}}."""
    return S().load_log(path, log_time_unit, time_offset, user_map)


@mcp.tool()
@safe
def list_errors(limit: int = 50) -> dict:
    """Folded UVM errors with first time and occurrence count."""
    return S().list_errors(limit)


@mcp.tool()
@safe
def design_summary() -> dict:
    """Node/edge counts, FSM registers, memories, clocks, opaque-macro warnings."""
    return S().design_summary()


@mcp.tool()
@safe
def analyze_uvm_error(idx: int = 0, extra_seeds: list[str] | None = None, depth: int = 6,
                      include_markdown: bool = True) -> dict:
    """Main entry: UVM error -> RTL seed signals -> temporal back-trace through the fan-in cone
    using waveform values -> ranked suspects, immediate cause cycle, operand relations,
    evidence tree, assignment sites, RTL snippets, FSM activity, next queries."""
    p = S().analyze_error(idx, extra_seeds, depth)
    if not include_markdown:
        p.pop("markdown", None)
    return p


@mcp.tool()
@safe
def find_signals(pattern: str, limit: int = 50) -> dict:
    """Search graph signals: glob (u_mbist.*fail*), /regex/, or substring; fuzzy fallback."""
    return S().find_signals(pattern, limit)


@mcp.tool()
@safe
def signal_info(name: str) -> dict:
    """Drivers (fan-in edges with roles/latency/clock/RTL locations) and loads of a signal."""
    return S().signal_info(name)


@mcp.tool()
@safe
def trace_cone(name: str, direction: str = "in", depth: int = 3, comb_only: bool = False,
               include_clock: bool = False, max_nodes: int = 300) -> dict:
    """Structural fan-in ('in') / fan-out ('out') cone. comb_only stops at flops."""
    return S().trace_cone(name, direction, depth, comb_only, include_clock, max_nodes)


@mcp.tool()
@safe
def find_paths(src: str, dst: str, max_len: int = 8, k: int = 5) -> dict:
    """Shortest dependency paths src -> dst (is A able to affect B, and through what)."""
    return S().find_paths(src, dst, max_len, k)


@mcp.tool()
@safe
def temporal_backtrace(name: str, time: int, depth: int = 6, max_events: int = 300,
                       include_reset: bool = False) -> dict:
    """Walk the fan-in cone backwards in time from (signal, time) with waveform values.
    Registers are explained at the edge that set their value ('anchor') and, if held long,
    also at the last capture edge ('hold'). Memories jump to the last write of the read address."""
    return S().temporal_backtrace(name, time, depth, max_events, include_reset)


@mcp.tool()
@safe
def wave_values(names: list[str], time: int) -> dict:
    """Values (and time of last change) of signals at a time. Accepts graph names or full wave paths."""
    return S().wave_values(names, time)


@mcp.tool()
@safe
def wave_changes(names: list[str], t_start: int, t_end: int, limit: int = 100) -> dict:
    """Value changes in [t_start, t_end] (FSM values decoded to state names when possible)."""
    return S().wave_changes(names, t_start, t_end, limit)


@mcp.tool()
@safe
def clock_info(clock: str | None = None, around: int | None = None) -> dict:
    """Clock period in ticks (default: the most used clock)."""
    return S().clock_info(clock, around)


@mcp.tool()
@safe
def rtl_source(loc: str, context: int = 3) -> dict:
    """RTL code for a yosys location 'file:line.col-line.col'."""
    return S().rtl_source(loc, context)


@mcp.tool()
@safe
def assignment_sites(name: str) -> dict:
    """Every RTL line that assigns the signal, with the enclosing case item / if condition."""
    s = S()
    return {"node": s._node(name), "sites": s.g.assignment_sites(s._node(name), 30)}


@mcp.tool()
@safe
def fix_report_schema() -> dict:
    """JSON schema of the fix report handed to the RTL-modify agent."""
    return S().fix_report_schema()


@mcp.tool()
@safe
def submit_fix_report(report: dict | str, strict: bool = True) -> dict:
    """Validate (incl. cross-checking evidence values against the waveform) and write the fix
    report (JSON + Markdown). Returns errors to correct when not accepted."""
    if isinstance(report, str):
        report = json.loads(report)
    return S().submit_fix_report(report, None, strict)


def run(transport: str = "stdio", host: str = "0.0.0.0", port: int = 8765,
        state: str = ".rcd_session.json"):
    global _sess
    _sess = Session(state)
    if transport == "stdio":
        mcp.run()
        return
    t = "sse" if transport == "sse" else "streamable-http"
    try:
        mcp.run(transport=t, host=host, port=port)          # fastmcp 2.x
    except TypeError:                                         # mcp SDK FastMCP
        mcp.settings.host, mcp.settings.port = host, port
        mcp.run(transport=t)


if __name__ == "__main__":
    run()
