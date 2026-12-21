"""Waveform access (VCD / FST / GHW) through pywellen, with graph-name mapping."""
from __future__ import annotations

import bisect
from collections import Counter
from pathlib import Path

from .graph import CausalGraph, norm

_UNIT = {"fs": 1e-15, "ps": 1e-12, "ns": 1e-9, "us": 1e-6, "ms": 1e-3, "s": 1.0}


def unit_seconds(u: str) -> float:
    u = str(u).lower().strip()
    if u in _UNIT:
        return _UNIT[u]
    for k in ("fs", "ps", "ns", "us", "ms"):
        if k in u or {"fs": "femto", "ps": "pico", "ns": "nano", "us": "micro", "ms": "milli"}[k] in u:
            return _UNIT[k]
    return 1.0


def is_unknown(v) -> bool:
    return isinstance(v, str) and any(ch in v.lower() for ch in "xz")


def fmt(v, width: int | None = None) -> str:
    if v is None:
        return "?"
    if isinstance(v, int):
        if width == 1:
            return str(v)
        return f"0x{v:0{max(1, ((width or 4) + 3) // 4)}x}"
    if isinstance(v, float):
        return repr(v)
    s = str(v)
    if width and width > 4 and set(s) <= set("01") and s:
        return f"0x{int(s, 2):x}"
    return s


class Wave:
    def __init__(self, path: str | Path, scope: str | None = None):
        import pywellen  # noqa: PLC0415  (optional dependency at import time)
        self.path = str(path)
        self.w = pywellen.Waveform(self.path)
        ts = self.w.timescale
        self.tick_s = float(ts.factor) * unit_seconds(ts.unit)
        self.timescale = f"{ts.factor}{ts.unit}"
        self._vars = None
        self._cache: dict = {}
        self.scope = scope

    # ------------------------------------------------------------ names
    @property
    def vars(self) -> dict:
        if self._vars is None:
            self._vars = {}
            for v in self.w.all_vars():
                self._vars.setdefault(norm(v.full_name), v)
        return self._vars

    def detect_scope(self, g: CausalGraph, sample: int = 400) -> str | None:
        """Find the TB hierarchy prefix under which the DUT top is dumped."""
        names = []
        for n, nd in list(g.nodes.items())[: sample * 3]:
            names += [n] + nd.get("aliases", [])
        names = [norm(n) for n in names if "." in n][:sample] or [norm(n) for n in names][:sample]
        cnt = Counter()
        suffix_index: dict[str, list[str]] = {}
        for full in self.vars:
            leaf = full.rsplit(".", 1)[-1]
            suffix_index.setdefault(leaf, []).append(full)
        for n in names:
            for full in suffix_index.get(n.rsplit(".", 1)[-1], []):
                if full.endswith("." + n):
                    cnt[full[: -len(n) - 1]] += 1
        if not cnt:
            return None
        self.scope = cnt.most_common(1)[0][0]
        return self.scope

    def find(self, name: str, g: CausalGraph | None = None):
        """Return pywellen Var for a graph node / alias / full waveform path."""
        n = norm(name)
        cands = [n]
        if self.scope:
            cands.insert(0, f"{norm(self.scope)}.{n}")
        if g is not None:
            node = g.resolve(name, self.scope)
            if node:
                for a in [node] + g.nodes[node].get("aliases", []):
                    if self.scope:
                        cands.append(f"{norm(self.scope)}.{norm(a)}")
                    cands.append(norm(a))
        for c in cands:
            if c in self.vars:
                return self.vars[c]
        return None

    # ------------------------------------------------------------ values
    def _changes(self, var):
        k = str(var.signal_ref)
        if k not in self._cache:
            ch = list(var.signal)
            self._cache[k] = ([t for t, _ in ch], [v for _, v in ch])
        return self._cache[k]

    def value_at(self, var, t: int):
        ts, vs = self._changes(var)
        i = bisect.bisect_right(ts, t) - 1
        return vs[i] if i >= 0 else None

    def last_change(self, var, t: int):
        """(time, value, prev_value) of the last change at or before t."""
        ts, vs = self._changes(var)
        i = bisect.bisect_right(ts, t) - 1
        if i < 0:
            return None, None, None
        return ts[i], vs[i], (vs[i - 1] if i > 0 else None)

    def changes(self, var, t0: int, t1: int, limit: int = 200):
        ts, vs = self._changes(var)
        i0 = max(0, bisect.bisect_right(ts, t0) - 1)  # include value in effect at t0
        i1 = bisect.bisect_right(ts, t1)
        out = list(zip(ts[i0:i1], vs[i0:i1]))
        return out[:limit], len(out) > limit

    def clock_edges_before(self, var, t: int, pol: int = 1, n: int = 1) -> list[int]:
        """Last n active edges at or before t (pol=1 rising)."""
        ts, vs = self._changes(var)
        i = bisect.bisect_right(ts, t) - 1
        out = []
        target = 1 if pol else 0
        while i > 0 and len(out) < n:
            v, pv = vs[i], vs[i - 1]
            if _bit(v) == target and _bit(pv) != target:
                out.append(ts[i])
            i -= 1
        return out

    def clock_period(self, var, around: int | None = None) -> int | None:
        ts, vs = self._changes(var)
        rises = [t for i, t in enumerate(ts) if i and _bit(vs[i]) == 1 and _bit(vs[i - 1]) != 1]
        if len(rises) < 3:
            return None
        if around is not None:
            j = bisect.bisect_right(rises, around)
            rises = rises[max(0, j - 50): j + 1] if j > 3 else rises[:50]
        d = Counter(b - a for a, b in zip(rises, rises[1:]))
        return d.most_common(1)[0][0] if d else None

    def end_time(self) -> int:
        best = 0
        for v in list(self.vars.values())[:50]:
            ts, _ = self._changes(v)
            if ts:
                best = max(best, ts[-1])
        return best

    def to_ticks(self, value: float, unit: str | None) -> int:
        if unit is None:
            return int(round(value))
        return int(round(value * unit_seconds(unit) / self.tick_s))


def _bit(v):
    if isinstance(v, int):
        return v & 1
    s = str(v)
    return int(s[-1]) if s and s[-1] in "01" else None
