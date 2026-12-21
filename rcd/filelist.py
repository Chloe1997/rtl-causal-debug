"""Parse simulator-style filelists (.f): files, +incdir+, +define+, -f nesting, ${ENV}."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

_ENV = re.compile(r"\$\{?(\w+)\}?")
_SRC_EXT = {".v", ".sv", ".vh", ".svh", ".vlib"}


@dataclass
class FileList:
    files: list[str] = field(default_factory=list)
    incdirs: list[str] = field(default_factory=list)
    defines: list[str] = field(default_factory=list)  # "NAME" or "NAME=VAL"
    libfiles: list[str] = field(default_factory=list)  # -v files (read as -lib)


def _expand(s: str) -> str:
    return _ENV.sub(lambda m: os.environ.get(m.group(1), m.group(0)), s)


def parse_filelist(path: str | Path, fl: FileList | None = None, _depth: int = 0,
                   relative_to_filelist: bool = False, cwd: str | Path | None = None) -> FileList:
    """-f semantics: paths relative to cwd (VCS/Xcelium/Questa); -F: relative to the filelist.
    Falls back to the other base when the path does not exist."""
    fl = fl or FileList()
    path = Path(path)
    fdir = path.parent
    cwd = Path(cwd or Path.cwd())
    bases = [fdir, cwd] if relative_to_filelist else [cwd, fdir]
    if _depth > 16:
        raise RuntimeError(f"filelist nesting too deep at {path}")

    def rel(p: str) -> str:
        q = Path(_expand(p))
        if q.is_absolute():
            return str(q)
        for b in bases:
            if (b / q).exists():
                return str((b / q).resolve())
        return str((bases[0] / q).resolve())

    for raw in path.read_text(errors="replace").splitlines():
        line = raw.split("//", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        toks = line.split()
        i = 0
        while i < len(toks):
            t = toks[i]
            if t in ("-f", "-F", "-file") and i + 1 < len(toks):
                parse_filelist(rel(toks[i + 1]), fl, _depth + 1, relative_to_filelist=(t == "-F"), cwd=cwd)
                i += 2
                continue
            if t == "-v" and i + 1 < len(toks):
                fl.libfiles.append(rel(toks[i + 1]))
                i += 2
                continue
            if t in ("-y",) and i + 1 < len(toks):  # library dirs: not supported, skip
                i += 2
                continue
            if t.startswith("+incdir+"):
                fl.incdirs += [rel(d) for d in t[len("+incdir+"):].split("+") if d]
            elif t.startswith("-I"):
                fl.incdirs.append(rel(t[2:]))
            elif t.startswith("+define+"):
                fl.defines += [_expand(d) for d in t[len("+define+"):].split("+") if d]
            elif t.startswith("-D"):
                fl.defines.append(_expand(t[2:]))
            elif t.startswith(("+", "-")):
                pass  # simulator options (+libext+, -timescale ...) ignored
            else:
                p = rel(t)
                if Path(p).suffix.lower() in _SRC_EXT or Path(p).exists():
                    fl.files.append(p)
            i += 1
    return fl
