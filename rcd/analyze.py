"""One-shot analysis of a UVM error -> debug context package (JSON + Markdown)."""
from __future__ import annotations

import re

from .backtrace import backtrace, chain, score_events
from .mapper import map_hints
from .wave import fmt


def analyze(sess, idx: int, extra_seeds: list[str], depth: int, max_events: int, seeds_k: int,
            top_k: int, window_cycles: int) -> dict:
    g, w = sess.g, sess.w
    errs = sess.errors
    err = next((e for e in errs if e.idx == idx), None)
    if err is None:
        raise IndexError(f"error idx {idx} not found (0..{len(errs) - 1})")
    t = sess.err_time(err)
    hints = err.hints()
    seeds = map_hints(g, hints, w, t, sess.user_map(), k=8)
    chosen = [s for s in seeds if s["score"] >= 0.5][:seeds_k]
    for name in extra_seeds:
        n = sess._node(name)
        chosen.insert(0, {"node": n, "score": 99.0, "reasons": ["seed given by agent"]})
    if not chosen:
        return {"error": err.to_dict(), "time_ticks": t, "hints": hints, "seed_candidates": seeds,
                "status": "no_seed", "next_step": "call find_signals / signal_info and re-run with extra_seeds"}

    period = sess._period(t)
    rst = sess.reset_release(t)
    traces, all_events = [], []
    top_seed = max(c["score"] for c in chosen)
    for s in chosen:
        bt = backtrace(g, w, s["node"], t, depth, max_events, t_floor=rst["release"], period=period)
        weight = min(1.0, (s["score"] / top_seed) ** 0.5)
        sus = score_events(g, bt["events"], period, weight)
        for x in sus:
            x["seed"] = s["node"]
            x["chain"] = [_brief(e) for e in chain(bt["events"], x["event_id"])]
        ev0 = bt["events"][0] if bt["events"] else None
        imm_ev = [e for e in bt["events"] if e["parent"] == 0] if ev0 else []
        imm = [_brief(e) | {"prev": e.get("prev_value"), "since": e.get("last_change")} for e in imm_ev]
        rel = operand_relations(g, imm_ev)
        for r in rel:  # boost both operands of a mismatching compare
            for x in sus:
                if x["node"] in (r["a"], r["b"]) and r["relation"] != "equal":
                    x["score"] = round(x["score"] + 0.8 * weight, 3)
                    x["reasons"].append(f"compare operand: {r['text']}")
        sus.sort(key=lambda x: -x["score"])
        tree = evidence_tree(bt["events"], max_depth=min(depth, 4), max_lines=50)
        traces.append({"seed": s["node"], "seed_event": ev0, "immediate_causes": imm, "operand_relations": rel, "evidence_tree": tree,
                       "events": len(bt["events"]), "truncated": bt["truncated"], "suspects": sus})
        all_events += [(s["node"], e) for e in bt["events"]]

    merged: dict[str, dict] = {}
    for tr in traces:
        for x in tr["suspects"]:
            cur = merged.get(x["node"])
            if cur is None or x["score"] > cur["score"]:
                merged[x["node"]] = dict(x)
            if cur is not None:
                merged[x["node"]]["also_from_seeds"] = sorted({*cur.get("also_from_seeds", [cur["seed"]]), x["seed"]})
    suspects = sorted(merged.values(), key=lambda x: -x["score"])[:top_k]

    # RTL code that assigns each suspect (and the seed)
    snippets, seen = [], set()
    for n in [c["node"] for c in chosen] + [s["node"] for s in suspects[:8]]:
        locs = []
        for e in g.fanin.get(n, []):
            if set(e["roles"]) <= {"clk"}:
                continue
            locs += e["locs"]
        for loc in _outer_locs(locs)[:2]:
            src = g.source(loc, context=1, max_lines=30)
            k = (src.get("file"), src.get("start"), src.get("end"))
            if "code" in src and k not in seen:
                seen.add(k)
                snippets.append({"for": n, **src})
        if len(snippets) >= 12:
            break

    # every line that assigns the top suspects (lets the agent see same-value re-assignments)
    sites = {}
    for n in [s["node"] for s in suspects[:6]]:
        for x in g.fanin.get(n, []):
            pass
        st = g.assignment_sites(n, 12)
        if st:
            sites[n] = st
    # registers on the hold path of the top suspects (e.g. exp_q <- cmd_exp)
    for tr in traces[:1]:
        for line in tr.get("evidence_tree", [])[:20]:
            nm = line.strip().split(" = ")[0]
            if nm in g.nodes and nm not in sites and g.is_register(nm) and len(sites) < 10:
                st = g.assignment_sites(nm, 12)
                if st:
                    sites[nm] = st

    # FSM context and waveform window
    win = (period or 1) * window_cycles
    t0 = max(0, t - win)
    fsm = {}
    for _, e in all_events:
        if e["fsm"] and e["node"] not in fsm:
            fsm[e["node"]] = sess.wave_changes([e["node"]], t0, t, 64)["signals"][e["node"]]
    watch = [c["node"] for c in chosen] + [s["node"] for s in suspects[:8]]
    watch = list(dict.fromkeys(watch))
    win_tab = sess.wave_changes(watch, t0, t, 40)["signals"]

    pkg = {
        "status": "ok",
        "error": err.to_dict(),
        "time_ticks": t,
        "timescale": w.timescale,
        "clock_period": period,
        "hints": hints,
        "seeds": chosen,
        "seed_candidates": seeds,
        "reset": rst,
        "traces": [{k: v for k, v in tr.items() if k != "suspects"} for tr in traces],
        "suspects": suspects,
        "rtl_snippets": snippets,
        "assignment_sites": sites,
        "fsm": fsm,
        "wave_window": {"t_start": t0, "t_end": t, "signals": win_tab},
        "next_queries": _next_queries(suspects, t, period),
    }
    pkg["markdown"] = render_md(pkg)
    return pkg


def evidence_tree(events: list[dict], max_depth: int = 4, max_lines: int = 50) -> list[str]:
    """Indented text tree of the back-trace (value@time, FSM names, anchor/hold mode)."""
    kids: dict = {}
    for e in events:
        kids.setdefault(e["parent"], []).append(e)
    out: list[str] = []

    def walk(e, ind):
        if len(out) >= max_lines or e.get("pre_reset"):
            return
        st = f"({e['state_name']})" if e.get("state_name") else ""
        flags = []
        if e.get("mode") == "hold":
            flags.append("hold")
        if e.get("stable_since_reset"):
            flags.append("since-reset")
        if e.get("unknown"):
            flags.append("X")
        if e.get("last_write") is not None:
            flags.append(f"last_write@{e['last_write']}")
        via = e.get("via")
        vtxt = f" <{via['kind']}{'/lat' + str(via['lat']) if via['lat'] else ''} {','.join(via['roles'])}>" if via else ""
        out.append(f"{'  ' * ind}{e['node']} = {e['value']}{st} @{e['t']}{vtxt}"
                   + (f" [{' '.join(flags)}]" if flags else ""))
        if e["depth"] >= max_depth:
            return
        for c in sorted(kids.get(e["id"], []), key=lambda c: (c.get("mode") != "hold", c["node"])):
            walk(c, ind + 1)

    for root in kids.get(None, []):
        walk(root, 0)
    if len(out) >= max_lines:
        out.append("  ... (truncated; use temporal_backtrace for more)")
    return out


def operand_relations(g, evs: list[dict]) -> list[dict]:
    """Relations between same-width multi-bit operands feeding the seed in its cause cycle
    (typical compare / scoreboard signatures: inverted data, stuck bit, single flip)."""
    vals = []
    for e in evs:
        w = g.nodes.get(e["node"], {}).get("width", 0)
        v = e["value"]
        if w >= 2 and isinstance(v, str) and v.startswith("0x"):
            vals.append((e["node"], w, int(v, 16)))
    out = []
    for i in range(len(vals)):
        for j in range(i + 1, len(vals)):
            (a, wa, va), (b, wb, vb) = vals[i], vals[j]
            if wa != wb:
                continue
            mask = (1 << wa) - 1
            x = (va ^ vb) & mask
            if x == 0:
                rel, txt = "equal", f"{a} == {b} (0x{va:x})"
            elif x == mask:
                rel, txt = "inverted", f"{a}=0x{va:x} is bitwise ~{b}=0x{vb:x} (all {wa} bits differ)"
            elif bin(x).count("1") == 1:
                rel, txt = "single_bit", f"{a}=0x{va:x} vs {b}=0x{vb:x}: only bit {x.bit_length() - 1} differs"
            else:
                rel, txt = "differ", f"{a}=0x{va:x} vs {b}=0x{vb:x}: xor=0x{x:x} ({bin(x).count('1')} bits)"
            out.append({"a": a, "b": b, "relation": rel, "xor": f"0x{x:x}", "text": txt})
    return out


def _span(loc):
    m = re.match(r"(.+?):(\d+)(?:\.\d+)?(?:-(\d+))?", loc)
    if not m:
        return None
    return m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))


def _outer_locs(locs):
    """Keep the widest ranges; drop locations contained in an already kept one."""
    sp = [(l, _span(l)) for l in set(locs)]
    sp = [x for x in sp if x[1]]
    sp.sort(key=lambda x: -(x[1][2] - x[1][1]))
    kept = []
    for l, (f, a, b) in sp:
        if any(f == f2 and a2 <= a and b <= b2 for _, (f2, a2, b2) in kept):
            continue
        kept.append((l, (f, a, b)))
    return [l for l, _ in kept]


def _brief(e: dict) -> dict:
    d = {"node": e["node"], "t": e["t"], "value": e["value"]}
    if e.get("state_name"):
        d["state"] = e["state_name"]
    if e.get("via"):
        d["via"] = f"{e['via']['kind']}{'/lat' + str(e['via']['lat']) if e['via']['lat'] else ''}" \
                   f"[{','.join(e['via']['roles'])}]"
    if e.get("mode"):
        d["mode"] = e["mode"]
    if e.get("last_write") is not None:
        d["last_write"] = e["last_write"]
    return d


def _next_queries(suspects, t, period):
    out = []
    for s in suspects[:3]:
        out.append({"tool": "temporal_backtrace", "args": {"name": s["node"], "time": s["t"], "depth": 4}})
        out.append({"tool": "trace_cone", "args": {"name": s["node"], "direction": "out", "depth": 2}})
    if period:
        out.append({"tool": "wave_changes", "args": {"names": [s["node"] for s in suspects[:5]],
                                                     "t_start": max(0, t - 64 * period), "t_end": t}})
    return out


def render_md(p: dict) -> str:
    e = p["error"]
    L = [f"# Debug context: {e['severity']} [{e['id']}] @ {e['time']}{e.get('unit') or ''}",
         "", f"- component: `{e['component']}`  (occurrences: {e['count']})",
         f"- message: {e['msg']}", f"- waveform time: {p['time_ticks']} ticks ({p['timescale']}), "
         f"clock period ≈ {p['clock_period']}", "", "## Seed signals (UVM message → RTL)"]
    for s in p["seeds"]:
        L.append(f"- `{s['node']}` score {s['score']:.2f} — {'; '.join(s['reasons'][:4])}")
    if p.get("reset", {}).get("release") is not None:
        L.append(f"\n_reset released at {p['reset']['release']} — events before it are not expanded_")
    for tr in p["traces"]:
        se = tr.get("seed_event") or {}
        head = (f"unchanged since reset (= {se.get('value')}); inputs at last edge before {se.get('t')}"
                if se.get("stable_since_reset") else
                f"{se.get('prev_value')} → {se.get('value')} @ {se.get('t_anchor')}")
        L += ["", f"## Immediate cause cycle of `{tr['seed']}`: {head}",
              "| input | value | prev | stable since | via |", "|---|---|---|---|---|"]
        for c in tr.get("immediate_causes", []):
            st = f" ({c['state']})" if c.get("state") else ""
            L.append(f"| `{c['node']}` | {c['value']}{st} | {c.get('prev')} | {c.get('since')} | {c.get('via', '')} |")
        for r in tr.get("operand_relations", []):
            if r["relation"] != "equal":
                L.append(f"\n> operand relation: **{r['relation']}** — {r['text']}")
    L += ["", "## Ranked suspects (temporal back-trace)",
          "| # | signal | value | time | depth | score | why |", "|---|---|---|---|---|---|---|"]
    for i, s in enumerate(p["suspects"], 1):
        L.append(f"| {i} | `{s['node']}` | {s['value']} | {s['t']} | {s['depth']} | {s['score']} | "
                 f"{'; '.join(s['reasons'])} |")
    L += ["", "## Causal chains (seed ← … ← suspect)"]
    for s in p["suspects"][:6]:
        parts = []
        for c in s["chain"]:
            st = f"({c['state']})" if c.get("state") else ""
            via = f" ⟵{c['via']}" if c.get("via") else ""
            if c.get("mode") == "hold":
                via += "(hold)"
            parts.append(f"{c['node']}={c['value']}{st}@{c['t']}{via}")
        L.append("- " + "  ←  ".join(parts))
    if p["traces"] and p["traces"][0].get("evidence_tree"):
        L += ["", f"## Evidence tree of `{p['traces'][0]['seed']}` (hold = value re-captured at last edge)",
              "```", *p["traces"][0]["evidence_tree"], "```"]
    if p["fsm"]:
        L += ["", "## FSM activity in window"]
        for n, d in p["fsm"].items():
            ch = ", ".join(f"{c[0]}:{c[2] if len(c) > 2 else c[1]}" for c in d.get("changes", [])[-16:])
            L.append(f"- `{n}`: {ch}")
    if p.get("assignment_sites"):
        L += ["", "## Assignment sites of suspects"]
        for n, st in p["assignment_sites"].items():
            L.append(f"- `{n}`")
            for x in st:
                c = f"   ⟸ {x['context']}" if x["context"] else ""
                L.append(f"    - {x['file']}:{x['line']}: `{x['code']}`{c}")
    L += ["", "## RTL that drives the seeds / suspects"]
    for sn in p["rtl_snippets"]:
        L += [f"**{sn['for']}** — `{sn['loc']}`", "```verilog", sn["code"], "```"]
    L += ["", f"## Waveform window [{p['wave_window']['t_start']}, {p['wave_window']['t_end']}]"]
    for n, d in p["wave_window"]["signals"].items():
        if "changes" in d:
            ch = ", ".join(f"{c[0]}:{c[-1] if len(c) > 2 else c[1]}" for c in d["changes"][-12:])
            L.append(f"- `{n}`: {ch}")
    return "\n".join(L)
