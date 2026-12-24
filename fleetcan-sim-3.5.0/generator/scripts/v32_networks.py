"""Generator 3.2 roads: six irregular networks with mixed speed limits, curves, priority and signalled junctions (Stage 2).
The 3.0 and 3.1 grids are unchanged. Geometry comes only from the seed and the table below: no real map is used.
Usage: .venv/bin/python scripts/v32_networks.py OUT_DIR [--signals 0.4] [--radius 4] [--limit 1.6]"""
from __future__ import annotations

import argparse
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

# name: columns, rows, block length range [m], speed limits by class [km/h], share of lines by class (main, collector, local), outer ring limit or None
NETS = {
    "U1_town_centre": (7, 6, (90, 220), (50, 40, 30), (.3, .3, .4), None),
    "U2_suburb": (6, 6, (140, 380), (60, 50, 30), (.3, .4, .3), None),
    "U3_mixed_town": (6, 5, (120, 450), (60, 50, 40), (.4, .3, .3), None),
    "U4_ring_road": (6, 5, (180, 420), (60, 50, 30), (.4, .3, .3), 100),
    "U5_outskirts": (5, 5, (300, 800), (80, 60, 50), (.5, .3, .2), None),
    "U6_expressway": (5, 4, (250, 600), (70, 60, 40), (.5, .3, .2), 110),
}


def connected(nodes, edges) -> bool:
    adj = {n: set() for n in nodes}
    for a, b in edges:
        adj[a].add(b), adj[b].add(a)
    seen, st = set(), [next(iter(nodes))]
    while st:
        x = st.pop()
        if x not in seen:
            seen.add(x), st.extend(adj[x] - seen)
    return len(seen) == len(nodes)


YELLOW_S = {"U5_outskirts": 6, "U6_expressway": 6}             # 5 s elsewhere: enough to clear or stop gently at the local limits
CURVE_MPS2 = 2.0                                          # advisory speed of a curve: sideways acceleration at the posted limit


def bulge(rng) -> float:
    """Sideways offset of the middle of a street, as a share of its length; a little under half of all streets are curved."""
    return float(rng.uniform(.04, .14) * rng.choice([-1, 1])) if rng.random() < .45 else 0.0


def curve(p, q, tp, tq, off: float) -> np.ndarray:
    """Cubic Hermite curve with given end directions plus a smooth sideways bulge that leaves both ends unchanged."""
    p, q = np.array(p), np.array(q)
    L = float(np.hypot(*(q - p)))
    n = max(4, int(L / 8))
    s = np.linspace(0, 1, 3 * (n // 3) + 1)[:, None]
    c = (2 * s ** 3 - 3 * s ** 2 + 1) * p + (s ** 3 - 2 * s ** 2 + s) * L * tp + (3 * s ** 2 - 2 * s ** 3) * q + (s ** 3 - s ** 2) * L * tq
    nrm = np.array([-(q - p)[1], (q - p)[0]]) / L
    return c + off * L * np.sin(math.pi * s) ** 2 * nrm


def plain(name: str, signals: float, seed: int = 32, allway: float = 0.0, round_corners: bool = False) -> tuple[str, str]:
    nx, ny, (lo, hi), limits, mix, ring = NETS[name]
    rng = np.random.default_rng([seed, sorted(NETS).index(name)])
    gap = lambda n: np.r_[0, np.cumsum(np.exp(rng.uniform(math.log(lo), math.log(hi), n - 1)))]                      # noqa: E731
    xs, ys = gap(nx), gap(ny)
    jit = .12 * lo
    pos = {(i, j): (xs[i] + rng.uniform(-jit, jit), ys[j] + rng.uniform(-jit, jit)) for i in range(nx) for j in range(ny)}
    cls = {("h", j): int(rng.choice(3, p=mix)) for j in range(ny)} | {("v", i): int(rng.choice(3, p=mix)) for i in range(nx)}
    links = [((i, j), (i + 1, j), ("h", j)) for j in range(ny) for i in range(nx - 1)] + [((i, j), (i, j + 1), ("v", i)) for i in range(nx) for j in range(ny - 1)]
    outer = lambda a, b: (a[1] == b[1] and a[1] in (0, ny - 1)) or (a[0] == b[0] and a[0] in (0, nx - 1))             # noqa: E731
    for k in rng.permutation(len(links))[:round(.18 * len(links))]:                                                     # missing links give T-junctions
        l_ = links[k]
        if l_ is None or outer(l_[0], l_[1]):
            continue
        rest = [x for x in links if x is not None and x is not l_]
        deg = {n: sum(n in x[:2] for x in rest) for n in l_[:2]}
        if min(deg.values()) >= 2 and connected(pos, [x[:2] for x in rest]):
            links[k] = None
    links = [x for x in links if x]
    rank = {n: sorted(cls[x[2]] for x in links if n in x[:2]) for n in pos}
    deg = {n: len(rank[n]) for n in pos}
    onring = lambda n: ring and (n[0] in (0, nx - 1) or n[1] in (0, ny - 1))                                            # noqa: E731
    cross = sorted((n for n in pos if deg[n] >= 3 and not onring(n)), key=lambda n: (sum(rank[n][:2]), rng.random()))                    # busiest crossings get signals first
    lights = set(cross[:round(signals * len(cross))])
    rest_ = cross[round(signals * len(cross)):]                                                                          # 3.3: quietest crossings become all-way stops
    stops = set(rest_[len(rest_) - round(allway * len(rest_)):]) if allway else set()
    tangent = {}
    for line in cls:
        kind, k = line
        pts = [(i, k) for i in range(nx)] if kind == "h" else [(k, j) for j in range(ny)]
        for q, n in enumerate(pts):
            u, w = pos[pts[max(0, q - 1)]], pos[pts[min(len(pts) - 1, q + 1)]]
            d = np.array([w[0] - u[0], w[1] - u[1]])
            tangent[line, n] = d / np.hypot(*d)
    if round_corners:                                                                                                  # 3.3: the outer road runs through its four corners as one curve
        for i, j in ((0, 0), (nx - 1, 0), (0, ny - 1), (nx - 1, ny - 1)):
            if deg[i, j] == 2:
                same = (i == 0) == (j == 0)
                tangent[("h", j), (i, j)] = np.array([1, -1 if same else 1]) / math.sqrt(2)
                tangent[("v", i), (i, j)] = np.array([-1 if same else 1, 1]) / math.sqrt(2)
    nid = lambda n: f"n{n[0]}x{n[1]}"                                                                                  # noqa: E731
    N = [f'<node id="{nid(n)}" x="{x:.1f}" y="{y:.1f}" type="{"traffic_light" if n in lights else "allway_stop" if n in stops else "priority"}"/>' for n, (x, y) in pos.items()]
    E = []
    for a, b, line in links:
        o = outer(a, b) and ring
        lim, lanes, pri = (ring, 2, 9) if o else (limits[cls[line]], 1, 5 - cls[line])
        # every street is one smooth curve through its crossings, so that driving straight on never needs a sudden change of heading
        P = curve(pos[a], pos[b], tangent[line, a], tangent[line, b], 0.0 if o else bulge(rng))
        seg = np.hypot(*np.diff(P, axis=0).T)
        head = np.unwrap(np.arctan2(*np.diff(P, axis=0).T[::-1]))
        kap = np.r_[0, np.abs(np.diff(head)) / (.5 * (seg[1:] + seg[:-1])), 0]                                             # curvature at the points
        kap = np.convolve(np.pad(kap, 2, mode="edge"), np.ones(5) / 5, "valid")
        cut = [0, len(P) // 3, 2 * len(P) // 3, len(P) - 1]
        safe = [10 * math.floor(3.6 * math.sqrt(CURVE_MPS2 / max(kap[i:j + 1].max(), 1e-6)) / 10) for i, j in zip(cut, cut[1:])]
        speeds = [max(20, min(lim, s)) for s in safe]
        if round_corners and o:                                                                                        # 3.3: at most 80 km/h next to a junction on a fast road
            speeds = [min(x, 80) if (q == 0 and deg[a] > 2) or (q == 2 and deg[b] > 2) else x for q, x in enumerate(speeds)]
        if len(set(speeds)) == 1 or seg.sum() < 90:
            cut, speeds = [0, len(P) - 1], [min(speeds)]
        mids = [f"{nid(a)}_{nid(b)}_{q}" for q in range(len(cut) - 2)]
        N += [f'<node id="{m}" x="{P[c][0]:.1f}" y="{P[c][1]:.1f}" type="priority"/>' for m, c in zip(mids, cut[1:-1])]
        chain = [nid(a), *mids, nid(b)]
        parts = [P[i:j + 1] for i, j in zip(cut, cut[1:])]
        for seq, sp, sh in ((chain, speeds, parts), (chain[::-1], speeds[::-1], [q[::-1] for q in parts[::-1]])):
            for u, v, s, q in zip(seq, seq[1:], sp, sh):
                shape = " ".join(f"{X:.2f},{Y:.2f}" for X, Y in q)
                E.append(f'<edge id="{u}--{v}" from="{u}" to="{v}" priority="{pri}" numLanes="{lanes}" speed="{s / 3.6:.3f}" shape="{shape}"/>')
    return "<nodes>\n" + "\n".join(N) + "\n</nodes>\n", "<edges>\n" + "\n".join(E) + "\n</edges>\n"


def build(out: Path, signals: float, radius: float, limit: float, allway: float = 0.0, tls: str = "actuated", cycle: int = 90, round_corners: bool = False) -> None:
    import sumo
    out.mkdir(parents=True, exist_ok=True)
    nc = os.path.join(sumo.SUMO_HOME, "bin", "netconvert")
    for name in NETS:
        n, e = plain(name, signals, allway=allway, round_corners=round_corners)
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "n.xml").write_text(n), (Path(t) / "e.xml").write_text(e)
            f = out / f"{name}.net.xml"
            r = subprocess.run([nc, "-n", f"{t}/n.xml", "-e", f"{t}/e.xml", "-o", str(f), "--no-turnarounds", "true", "--default.junctions.radius", str(radius),
                                "--junctions.corner-detail", "20", "--junctions.internal-link-detail", "20", "--junctions.limit-turn-speed", str(limit),
                                "--tls.default-type", tls, *(["--tls.cycle.time", str(cycle)] if tls == "static" else []), "--tls.yellow.time", str(YELLOW_S.get(name, 5)), "--seed", "42"], capture_output=True, text=True)
            if r.returncode:
                sys.exit(r.stderr)
            # the header comment holds the date and temporary paths: drop it so that the file depends only on the settings
            x = f.read_text()
            a, b = x.index("<!--"), x.index("-->") + 3
            f.write_text(x[:a] + f"<!-- scripts/v32_networks.py {name} signals={signals} radius={radius} limit={limit}" + (f" allway={allway} tls={tls} cycle={cycle}" if allway or tls != "actuated" else "") + (" round_corners" if round_corners else "") + " -->" + x[b:])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--signals", type=float, default=.4)
    ap.add_argument("--radius", type=float, default=4.0)
    ap.add_argument("--limit", type=float, default=1.6)
    ap.add_argument("--allway", type=float, default=0.0)
    ap.add_argument("--tls", choices=["actuated", "static"], default="actuated")
    ap.add_argument("--round-corners", action="store_true")
    ap.add_argument("--cycle", type=int, default=90)
    a = ap.parse_args()
    build(Path(a.out), a.signals, a.radius, a.limit, a.allway, a.tls, a.cycle, a.round_corners)
