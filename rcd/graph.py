"""Query layer over the contracted causal graph."""
from __future__ import annotations

import difflib
import fnmatch
import json
import re
from collections import defaultdict, deque
from pathlib import Path

DEFAULT_SKIP_ROLES = ("clk",)


def norm(name: str) -> str:
    """Normalise hierarchical names between yosys / VCD / FST spellings."""
    n = name.strip().lstrip("\\")
    n = n.replace("(", "[").replace(")", "]").replace("\\", "").replace(" ", "")
    n = re.sub(r"\[\d+:\d+\]$", "", n)  # trailing bus range
    return n


class CausalGraph:
    def __init__(self, data: dict):
        self.data = data
        self.top = data["top"]
        self.nodes: dict[str, dict] = data["nodes"]
        self.edges: list[dict] = data["edges"]
        self.meta = data.get("meta", {})
        self.fanin: dict[str, list[dict]] = defaultdict(list)
        self.fanout: dict[str, list[dict]] = defaultdict(list)
        for e in self.edges:
            self.fanin[e["dst"]].append(e)
            self.fanout[e["src"]].append(e)
        self.alias: dict[str, str] = {}
        self.by_leaf: dict[str, list[str]] = defaultdict(list)
        for n, nd in self.nodes.items():
            for a in [n] + nd.get("aliases", []):
                self.alias[norm(a)] = n
                self.by_leaf[norm(a).rsplit(".", 1)[-1].lower()].append(n)
        self.base_dir = Path(self.meta.get("workdir", "."))

    @classmethod
    def load(cls, path: str | Path) -> "CausalGraph":
        return cls(json.loads(Path(path).read_text()))

    # ------------------------------------------------------------ lookup
    def resolve(self, name: str, scope: str | None = None) -> str | None:
        """Map any spelling (alias, waveform path with TB scope, unique leaf) to a node id."""
        n = norm(name)
        if n in self.alias:
            return self.alias[n]
        if scope and n.startswith(norm(scope) + "."):
            m = n[len(norm(scope)) + 1:]
            if m in self.alias:
                return self.alias[m]
        # strip leading hierarchy components until something matches (tb_top.u_dut.x.y -> x.y)
        parts = n.split(".")
        for i in range(1, len(parts)):
            m = ".".join(parts[i:])
            if m in self.alias:
                return self.alias[m]
        leaf = parts[-1].lower()
        c = sorted(set(self.by_leaf.get(leaf, [])))
        return c[0] if len(c) == 1 else None

    def search(self, pattern: str, limit: int = 50) -> list[dict]:
        """glob (*,?), /regex/, or fuzzy substring search over names and aliases."""
        out = []
        if pattern.startswith("/") and pattern.endswith("/") and len(pattern) > 2:
            rx = re.compile(pattern[1:-1], re.I)
            match = lambda s: bool(rx.search(s))
        elif any(ch in pattern for ch in "*?["):
            match = lambda s: fnmatch.fnmatch(s.lower(), pattern.lower())
        else:
            p = pattern.lower()
            match = lambda s: p in s.lower()
        for n, nd in self.nodes.items():
            names = [n] + nd.get("aliases", [])
            hit = next((a for a in names if match(a)), None)
            if hit:
                out.append(self.summary(n, matched=hit))
        if not out and not pattern.startswith("/"):
            allnames = {a: n for n, nd in self.nodes.items() for a in [n] + nd.get("aliases", [])}
            for a in difflib.get_close_matches(pattern, list(allnames), n=limit, cutoff=0.5):
                out.append(self.summary(allnames[a], matched=a))
        return out[:limit]

    def summary(self, n: str, **extra) -> dict:
        nd = self.nodes[n]
        d = {"node": n, "kind": nd["kind"], "width": nd["width"], "fsm": nd.get("fsm", False),
             "aliases": nd.get("aliases", [])[:6], "decl": nd.get("src", ""),
             "fanin": len({e["src"] for e in self.fanin[n]}),
             "fanout": len({e["dst"] for e in self.fanout[n]})}
        d.update(extra)
        return d

    def info(self, n: str) -> dict:
        d = self.summary(n)
        d["aliases"] = self.nodes[n].get("aliases", [])
        if "mem" in self.nodes[n]:
            d["mem"] = self.nodes[n]["mem"]
        d["drivers"] = [self.edge_view(e) for e in self.fanin[n]]
        d["loads"] = [self.edge_view(e) for e in self.fanout[n]][:200]
        return d

    @staticmethod
    def edge_view(e: dict) -> dict:
        return {k: e[k] for k in ("src", "dst", "roles", "lat", "clk", "kind", "locs") if e.get(k) is not None}

    def is_register(self, n: str) -> bool:
        ins = [e for e in self.fanin[n] if "clk" not in e["roles"]]
        return bool(ins) and all(e["lat"] > 0 or e["kind"] == "async" for e in ins) and \
            any(e["lat"] > 0 for e in ins)

    # ------------------------------------------------------------ cones
    def cone(self, start: str, direction: str = "in", depth: int = 4, comb_only: bool = False,
             skip_roles=DEFAULT_SKIP_ROLES, max_nodes: int = 400) -> dict:
        """BFS fan-in ('in') or fan-out ('out') cone.  comb_only stops at flops/memories."""
        adj = self.fanin if direction == "in" else self.fanout
        other = "src" if direction == "in" else "dst"
        seen = {start: 0}
        rows = []
        q = deque([start])
        truncated = False
        while q:
            n = q.popleft()
            d = seen[n]
            if d >= depth:
                continue
            for e in adj.get(n, []):
                if skip_roles and set(e["roles"]) <= set(skip_roles):
                    continue
                if comb_only and e["lat"] > 0:
                    continue
                m = e[other]
                rows.append({"from": n, "to": m, "depth": d + 1, "roles": e["roles"], "lat": e["lat"],
                             "clk": e.get("clk"), "kind": e["kind"], "locs": e["locs"][:3]})
                if m not in seen:
                    if len(seen) >= max_nodes:
                        truncated = True
                        continue
                    seen[m] = d + 1
                    q.append(m)
        nodes = [self.summary(n, depth=dd) for n, dd in sorted(seen.items(), key=lambda x: x[1])]
        return {"start": start, "direction": direction, "nodes": nodes, "edges": rows,
                "truncated": truncated}

    def paths(self, src: str, dst: str, max_len: int = 8, k: int = 5,
              skip_roles=DEFAULT_SKIP_ROLES) -> list[list[dict]]:
        """Up to k shortest dependency paths src -> ... -> dst."""
        res = []
        q = deque([(src, [])])
        best = {src: 0}
        while q and len(res) < k:
            n, path = q.popleft()
            if len(path) >= max_len:
                continue
            for e in self.fanout.get(n, []):
                if skip_roles and set(e["roles"]) <= set(skip_roles):
                    continue
                m = e["dst"]
                p2 = path + [self.edge_view(e)]
                if m == dst:
                    res.append(p2)
                    continue
                if best.get(m, 1e9) >= len(p2) and m != src:
                    best[m] = len(p2)
                    q.append((m, p2))
        return res

    # ------------------------------------------------------------ source code
    def source(self, loc: str, context: int = 3, max_lines: int = 40) -> dict:
        """loc = 'rtl/x.v:64.3-70.6' -> code lines."""
        m = re.match(r"(.+?):(\d+)(?:\.\d+)?(?:-(\d+)(?:\.\d+)?)?$", loc)
        if not m:
            return {"loc": loc, "error": "unparseable location"}
        f, l0, l1 = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
        p = Path(f)
        if not p.is_absolute():
            p = self.base_dir / p
        try:
            lines = p.read_text(errors="replace").splitlines()
        except OSError as ex:
            return {"loc": loc, "error": str(ex)}
        a = max(1, l0 - context)
        b = min(len(lines), max(l1, l0) + context, a + max_lines - 1)
        return {"loc": loc, "file": str(p), "start": a, "end": b,
                "code": "\n".join(f"{i:5d}{'>' if l0 <= i <= l1 else ' '} {lines[i - 1]}" for i in range(a, b + 1))}

    def assignment_sites(self, n: str, max_sites: int = 20) -> list[dict]:
        """All lines in the defining module that assign the signal (any alias leaf), with the
        enclosing case item / if condition when it is on a nearby line."""
        nd = self.nodes.get(n)
        if not nd:
            return []
        files = set()
        for e in self.fanin.get(n, []):
            for l in e["locs"]:
                files.add(l.split(":")[0])
        if nd.get("src"):
            files.add(nd["src"].split(":")[0])
        leaves = {norm(a).rsplit(".", 1)[-1] for a in [n] + nd.get("aliases", [])}
        out = []
        for f in sorted(files):
            p = Path(f) if Path(f).is_absolute() else self.base_dir / f
            try:
                lines = p.read_text(errors="replace").splitlines()
            except OSError:
                continue
            for leaf in leaves:
                rx = re.compile(rf"(?<![\w.]){re.escape(leaf)}\s*(\[[^\]]*\])?\s*(<=|=)(?!=)")
                ctx_rx = re.compile(r"^\s*(\w+)\s*:|\b(if|else if|case)\s*\(")
                for i, line in enumerate(lines, 1):
                    code = line.split("//")[0]
                    if not rx.search(code) or re.search(rf"\b(wire|reg|logic|input|output)\b[^;]*\b{re.escape(leaf)}\b", code) and "=" not in code.split(leaf, 1)[1][:3]:
                        continue
                    ctx = ""
                    for j in range(i - 1, max(0, i - 12), -1):
                        m = ctx_rx.search(lines[j - 1].split("//")[0])
                        if m:
                            ctx = f"{j}: {lines[j - 1].strip()[:100]}"
                            break
                    out.append({"file": f, "line": i, "code": line.strip()[:160], "context": ctx})
                    if len(out) >= max_sites:
                        return out
        return out

    def fsm_state_names(self, n: str) -> dict[int, list[str]]:
        """Best effort: map encoded values -> localparam names from the declaring file."""
        decl = self.nodes.get(n, {}).get("src", "")
        f = decl.split(":")[0] if decl else ""
        if not f:
            return {}
        p = Path(f) if Path(f).is_absolute() else self.base_dir / f
        try:
            txt = p.read_text(errors="replace")
        except OSError:
            return {}
        width = self.nodes[n]["width"]
        out: dict[int, list[str]] = defaultdict(list)
        sized: dict[int, list[str]] = defaultdict(list)
        for kw, blk in re.findall(r"\b(localparam|parameter)\b([^;]*);", txt):
            for name, val in re.findall(r"(\w+)\s*=\s*([0-9]*'[sS]?[bBhHdDoO][0-9a-fA-F_xzXZ]+|\d+)", blk):
                v = parse_verilog_int(val)
                if v is None or v >= (1 << width):
                    continue
                m = re.match(r"(\d+)'", val)
                if m and int(m.group(1)) == width:
                    sized[v].append(name)
                elif kw == "localparam":
                    out[v].append(name)
        if sized:
            return dict(sized)
        # typedef enum {A, B=3, C}
        for body in re.findall(r"enum\b[^{]*\{([^}]*)\}", txt):
            v = 0
            for item in body.split(","):
                item = item.strip()
                if not item:
                    continue
                if "=" in item:
                    nm, val = [x.strip() for x in item.split("=", 1)]
                    pv = parse_verilog_int(val)
                    v = pv if pv is not None else v
                else:
                    nm = item
                out[v].append(nm)
                v += 1
        return dict(out)


def parse_verilog_int(s: str) -> int | None:
    s = s.strip().replace("_", "")
    m = re.match(r"^(\d*)'[sS]?([bBhHdDoO])([0-9a-fA-F]+)$", s)
    if m:
        return int(m.group(3), {"b": 2, "h": 16, "d": 10, "o": 8}[m.group(2).lower()])
    if re.match(r"^0[xX][0-9a-fA-F]+$", s):
        return int(s, 16)
    if re.match(r"^0[bB][01]+$", s):
        return int(s, 2)
    if re.match(r"^-?\d+$", s):
        return int(s)
    return None
