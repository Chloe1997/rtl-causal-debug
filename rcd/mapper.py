"""Map a UVM error message onto candidate RTL seed signals."""
from __future__ import annotations

import difflib
from collections import defaultdict

from .graph import CausalGraph, norm
from .wave import Wave


def _leaf_matches(g: CausalGraph, tok: str):
    """yield (node, factor, how)"""
    t = norm(tok).rsplit(".", 1)[-1].lower()
    if len(t) < 2:
        return
    for n in set(g.by_leaf.get(t, [])):
        yield n, 1.0, "exact"
    if len(t) < 3:
        return
    leaves = list(g.by_leaf)
    for leaf in leaves:
        if leaf == t:
            continue
        if leaf.endswith("_" + t) or leaf.startswith(t + "_") or t.endswith("_" + leaf) or t.startswith(leaf + "_"):
            for n in set(g.by_leaf[leaf]):
                yield n, 0.6, f"affix({leaf})"
        elif len(t) >= 4 and (t in leaf or (len(leaf) >= 4 and leaf in t)):
            for n in set(g.by_leaf[leaf]):
                yield n, 0.4, f"substr({leaf})"
    for leaf in difflib.get_close_matches(t, leaves, n=3, cutoff=0.82):
        if leaf != t:
            for n in set(g.by_leaf[leaf]):
                yield n, 0.3, f"fuzzy({leaf})"


def map_hints(g: CausalGraph, hints: dict, wave: Wave | None = None, t: int | None = None,
              user_map: dict | None = None, k: int = 8) -> list[dict]:
    cand: dict[str, dict] = defaultdict(lambda: {"score": 0.0, "reasons": []})

    def add(node, s, why):
        if node is None or node not in g.nodes:
            return
        c = cand[node]
        c["score"] += s
        if len(c["reasons"]) < 8:
            c["reasons"].append(f"{why} (+{s:.2f})")

    um = user_map or {}
    for name in um.get("id_map", {}).get(hints["id"], []):
        add(g.resolve(name, wave.scope if wave else None), 3.0, f"user id_map[{hints['id']}]")
    fmap = um.get("field_map", {})

    value_hints: dict[str, list[tuple[int, str]]] = defaultdict(list)  # token -> [(value, label)]
    for key, kv in hints["kv"].items():
        if key in fmap:
            add(g.resolve(fmap[key]), 2.0, f"user field_map[{key}]")
        for n, f, how in _leaf_matches(g, key):
            add(n, 1.0 * f, f"log field '{key}' {how}")
        if kv["value"] is not None:
            value_hints[key].append((kv["value"], f"{key}={kv['raw']}"))
    for ea in hints["exp_act"]:
        key = ea["field"]
        if key in fmap:
            add(g.resolve(fmap[key]), 2.0, f"user field_map[{key}]")
        for n, f, how in _leaf_matches(g, key):
            add(n, 1.2 * f, f"exp/act field '{key}' {how}")
        if ea["act"] is not None:
            value_hints[key].append((ea["act"], f"{key} act={ea['act_raw']}"))
    for h in hints["hier"]:
        n = g.resolve(h, wave.scope if wave else None)
        if n:
            add(n, 1.5, f"hier path '{h}'")
    idfull = hints["id"].lower()
    for n, f, how in _leaf_matches(g, idfull):
        add(n, 0.8 * f, f"uvm id '{hints['id']}' {how}")
    for w in hints["words"][:30]:
        for n, f, how in _leaf_matches(g, w):
            if f >= 0.6:
                add(n, 0.4 * f, f"word '{w}' {how}")

    # waveform value cross-check: the RTL signal really carried the logged value at that time
    if wave is not None and t is not None:
        for node, c in list(cand.items()):
            var = wave.find(node, g)
            if var is None:
                c["reasons"].append("not found in waveform")
                c["score"] -= 0.3
                continue
            v = wave.value_at(var, t)
            c["value_at_error"] = v
            leafs = {norm(a).rsplit(".", 1)[-1].lower() for a in [node] + g.nodes[node].get("aliases", [])}
            for tok, vals in value_hints.items():
                tl = norm(tok).rsplit(".", 1)[-1].lower()
                related = tl in leafs or any(l.endswith("_" + tl) or tl.endswith("_" + l) for l in leafs)
                for val, label in vals:
                    if isinstance(v, int) and v == val and related:
                        add(node, 1.5, f"waveform value matches log {label}")
    out = [{"node": n, **c} for n, c in cand.items()]
    out.sort(key=lambda x: -x["score"])
    return out[:k]
