"""Temporal causal back-trace: walk the fan-in cone *backwards in time*.

Rules
-----
* combinational edge (lat=0): source is evaluated at the same time.
* sequential edge (lat=n, clock C): source is evaluated just before the n-th
  active edge of C at/before the capture time.
* register re-anchoring: a register's value at t was established at its last
  change (<= t), so we jump there before stepping through its D/EN logic.  This
  skips "hold" cycles and lands on the cycle that actually produced the value.
* memory node: find the last write to the read address (heuristic, from the
  write-port signals in the waveform) and continue from that write.
"""
from __future__ import annotations

import bisect
from collections import Counter, deque

from .graph import CausalGraph
from .wave import Wave, fmt, is_unknown


def _truthy(v):
    if isinstance(v, int):
        return v != 0
    return None


def _find_last_write(g: CausalGraph, wave: Wave, mem: dict, addr_val, t: int, max_edges: int = 20000):
    clk = wave.find(mem.get("wr_clk") or "", g) if mem.get("wr_clk") else None
    if clk is None:
        return None, "write clock not in waveform"
    en_vars = [(n, wave.find(n, g)) for n in mem.get("wr_en", [])]
    abits = mem.get("abits")
    addr_nodes = [n for n in mem.get("wr_addr", []) if g.nodes.get(n, {}).get("width") == abits] or mem.get("wr_addr", [])
    addr_var = wave.find(addr_nodes[0], g) if addr_nodes else None
    ts, vs = wave._changes(clk)
    i = bisect.bisect_right(ts, t) - 1
    pol = mem.get("wr_pol", 1)
    n = 0
    while i > 0 and n < max_edges:
        if (vs[i] == pol or str(vs[i]) == str(pol)) and vs[i - 1] != vs[i]:
            n += 1
            e = ts[i]
            ens = [_truthy(wave.value_at(v, e - 1)) for _, v in en_vars if v is not None]
            if ens and all(ens):
                if addr_var is None or addr_val is None or wave.value_at(addr_var, e - 1) == addr_val:
                    return e, ("heuristic: enable = AND of " + ",".join(x for x, _ in en_vars))
        i -= 1
    return None, "no matching write found"


def backtrace(g: CausalGraph, wave: Wave, start: str, t: int, max_depth: int = 6,
              max_events: int = 300, include_reset: bool = False, anchor_start: bool = True,
              per_node_times: int = 3, t_floor: int | None = None, period: int | None = None,
              hold_cycles: int = 2) -> dict:
    """t_floor: do not expand events earlier than this (e.g. reset release).
    period/hold_cycles: a register that held its value for more than hold_cycles
    is expanded twice - at the change that set the value ("anchor") and at the
    last capture edge ("hold"), because RTL may re-assign the same (wrong) value."""
    events: list[dict] = []
    expanded: set = set()
    per_node = Counter()
    q = deque([(start, t, 0, None, None, "seed")])
    while q and len(events) < max_events:
        node, t_eval, depth, parent, edge, mode = q.popleft()
        nd = g.nodes.get(node, {})
        var = wave.find(node, g) if nd.get("kind") != "memory" else None
        val = wave.value_at(var, t_eval) if var is not None else None
        lc_t, lc_v, prev = wave.last_change(var, t_eval) if var is not None else (None, None, None)
        is_reg = g.is_register(node)
        ev = {
            "id": len(events), "node": node, "t": t_eval, "mode": mode,
            "value": fmt(val, nd.get("width")), "unknown": is_unknown(val),
            "prev_value": fmt(prev, nd.get("width")) if lc_t is not None else None,
            "last_change": lc_t, "depth": depth, "parent": parent,
            "kind": nd.get("kind"), "fsm": nd.get("fsm", False),
            "in_wave": var is not None or nd.get("kind") == "memory",
        }
        if edge is not None:
            ev["via"] = {"roles": edge["roles"], "lat": edge["lat"], "clk": edge.get("clk"),
                         "kind": edge["kind"], "locs": edge["locs"][:4]}
        if nd.get("fsm"):
            names = g.fsm_state_names(node)
            if isinstance(val, int) and val in names:
                ev["state_name"] = "/".join(names[val])
            if isinstance(prev, int) and prev in names:
                ev["prev_state_name"] = "/".join(names[prev])
        if t_floor is not None and depth > 0 and t_eval < t_floor:
            ev["pre_reset"] = True
        events.append(ev)
        if depth >= max_depth or ev.get("pre_reset"):
            continue

        # ---- choose the time(s) at which this node is explained
        anchors: list[tuple[str, int]] = []
        stable_since_reset = lc_t is not None and t_floor is not None and lc_t < t_floor
        if stable_since_reset:
            ev["stable_since_reset"] = True
        if is_reg or depth == 0:
            if anchor_start or depth > 0:
                if lc_t is not None and not stable_since_reset:
                    anchors.append(("anchor", lc_t))
            held_long = not anchors or (period and t_eval - anchors[0][1] > hold_cycles * period)
            if is_reg and depth > 0 and held_long:
                anchors.append(("hold", t_eval))
            if not anchors:
                anchors.append(("hold" if is_reg else "comb", t_eval))
        else:
            anchors.append(("comb", t_eval))
        ev["t_anchor"] = anchors[0][1]

        for amode, ta in anchors:
            key = (node, ta)
            if key in expanded:
                ev.setdefault("dup", []).append(amode)
                continue
            if per_node[node] >= per_node_times:
                ev["pruned"] = "node already expanded at other times"
                continue
            expanded.add(key)
            per_node[node] += 1

            if nd.get("kind") == "memory":
                mem = nd.get("mem", {})
                rd = [n for n in mem.get("rd_addr", []) if g.nodes.get(n, {}).get("width") == mem.get("abits")] \
                    or mem.get("rd_addr", [])
                rv = wave.find(rd[0], g) if rd else None
                addr_val = wave.value_at(rv, ta) if rv is not None else None
                tw, how = _find_last_write(g, wave, mem, addr_val, ta)
                ev["mem_read_addr"] = fmt(addr_val, mem.get("abits"))
                ev["last_write"] = tw
                ev["note"] = how
                if tw is not None:
                    for e in g.fanin[node]:
                        q.append((e["src"], tw - 1, depth + 1, ev["id"], e, "mem_write"))
                continue

            for e in g.fanin[node]:
                roles = set(e["roles"])
                if roles <= {"clk"}:
                    continue
                if roles <= {"rst"} and not include_reset:
                    continue
                if e["src"] == node and e["lat"] > 0:
                    continue  # hold loop: previous value is already in prev_value
                if e["lat"] == 0:
                    tc = ta
                else:
                    cv = wave.find(e["clk"], g) if e.get("clk") else None
                    if cv is None:
                        tc = ta - 1
                    else:
                        edges = wave.clock_edges_before(cv, ta, e.get("pol", 1), n=e["lat"])
                        if len(edges) < e["lat"]:
                            continue
                        tc = edges[-1] - 1
                if tc < 0:
                    continue
                q.append((e["src"], tc, depth + 1, ev["id"], e, amode))
    return {"start": start, "t": t, "events": events, "truncated": bool(q)}


def chain(events: list[dict], eid: int) -> list[dict]:
    """Seed -> ... -> event path (as list of events)."""
    by = {e["id"]: e for e in events}
    out = []
    cur = by.get(eid)
    while cur is not None:
        out.append(cur)
        cur = by.get(cur["parent"]) if cur["parent"] is not None else None
    return list(reversed(out))


def score_events(g: CausalGraph, events: list[dict], period: int | None, weight: float = 1.0) -> list[dict]:
    best: dict[str, dict] = {}
    for ev in events:
        if ev["depth"] == 0 or ev.get("pre_reset"):
            continue
        d = ev["depth"]
        s = 1.0 / (1 + 0.5 * d)
        why = []
        if ev["unknown"]:
            s += 2.0
            why.append("X/Z value after reset")
        if period and ev["last_change"] is not None and not ev.get("stable_since_reset"):
            dt = (ev["t"] - ev["last_change"]) / period
            if dt <= 2:
                s += (1 - dt / 3) / (1 + 0.3 * d)
                why.append(f"changed {dt:.1f} cycles before use")
        if ev.get("stable_since_reset"):
            why.append("unchanged since reset")
        if ev.get("mode") == "hold":
            why.append("held value re-captured (same-value assignment possible)")
        if ev.get("via") and set(ev["via"]["roles"]) & {"ctrl", "en"}:
            s += 0.3
            why.append("control/enable path")
        if ev["fsm"]:
            s += 0.5
            why.append("FSM state" + (f" = {ev['state_name']}" if ev.get("state_name") else ""))
        if ev.get("kind") == "memory":
            s += 0.4
            why.append("memory content")
        if not g.fanin.get(ev["node"]):
            s += 0.1
            why.append("primary input / boundary (stimulus?)")
        if not ev["in_wave"]:
            s -= 0.5
            why.append("not dumped in waveform")
        s *= weight
        cur = best.get(ev["node"])
        if cur is None or s > cur["score"]:
            best[ev["node"]] = {"node": ev["node"], "score": round(s, 3), "reasons": why,
                                "event_id": ev["id"], "t": ev["t"], "value": ev["value"],
                                "depth": ev["depth"], "mode": ev.get("mode")}
    return sorted(best.values(), key=lambda x: -x["score"])
