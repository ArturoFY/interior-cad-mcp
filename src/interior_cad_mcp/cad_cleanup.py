"""Analytical CAD Overkill & Auto-Join Cleanup Engine (v1.8.0).

Mirrors AutoCAD's `OVERKILL` + `PEDIT/JOIN` deterministically before saving a DXF/DWG:
  1. `overkill_segments`: removes zero-length/duplicate lines and merges overlapping or
     collinear contiguous segments (within `tol=2 mm` and `angle_tol_deg=0.5°`) on the
     same `(layer, linetype)`.
  2. `join_segments_to_polylines`: stitches endpoint-connected segments into clean
     `LWPOLYLINE` chains and closed loops (`close=True`), stopping cleanly at T-junctions.
  3. `cleanup_modelspace_lines`: runs Overkill + Join across geometric modelspace layers
     while preserving annotation/axis/section/dimension layers untouched.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

DEFAULT_SKIP_CLEANUP_LAYERS = frozenset(
    {
        "A-EJES",
        "A-CORTES",
        "A-COTAS",
        "A-NIVELES",
        "A-VIEWPORTS",
        "A-TEXTO",
        "A-HATCH",
        "A-MUROS-POCHE",
    }
)


def _canonical_line(
    x0: float, y0: float, x1: float, y1: float
) -> tuple[float, float, float, float, float, float, float] | None:
    """Return `(angle_rad, ux, uy, rho, t_min, t_max, length)` in canonical [0, pi) orientation."""
    dx = x1 - x0
    dy = y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return None
    ux = dx / length
    uy = dy / length
    # Canonical half-plane: ux > 0, or ux ~ 0 and uy > 0
    if ux < -1e-9 or (abs(ux) <= 1e-9 and uy < 0.0):
        ux = -ux
        uy = -uy
    angle = math.atan2(uy, ux)
    if angle < 0.0:
        angle += math.pi
    if angle >= math.pi - 1e-9:
        angle = 0.0
        ux, uy = 1.0, 0.0
    # Signed perpendicular distance from origin along normal (-uy, ux)
    rho = -uy * x0 + ux * y0
    t0 = ux * x0 + uy * y0
    t1 = ux * x1 + uy * y1
    return (angle, ux, uy, rho, min(t0, t1), max(t0, t1), length)


def _angle_diff_rad(a: float, b: float) -> float:
    """Smallest angular difference between two undirected lines in [0, pi)."""
    d = abs(a - b) % math.pi
    return min(d, math.pi - d)


def overkill_segments(
    segments: list[tuple[float, float, float, float]],
    tol: float = 0.002,
    angle_tol_deg: float = 0.5,
) -> tuple[list[tuple[float, float, float, float]], dict[str, int]]:
    """Eliminate duplicate/overlapping lines and merge collinear touching segments (AutoCAD OVERKILL)."""
    angle_tol = math.radians(max(0.05, angle_tol_deg))
    n_in = len(segments)
    if n_in == 0:
        return [], {"input_segments": 0, "output_segments": 0, "merged_or_removed": 0}

    # Bucket by coarse 2-degree angle bins for fast collinearity clustering
    bin_deg = max(1.0, angle_tol_deg * 2.0)
    n_bins = max(1, int(math.ceil(180.0 / bin_deg)))
    # Each cluster: [ref_angle, ref_ux, ref_uy, ref_rho, list_of_intervals]
    clusters: list[list[Any]] = []
    bucket_to_clusters: dict[int, list[int]] = defaultdict(list)

    for seg in segments:
        x0, y0, x1, y1 = float(seg[0]), float(seg[1]), float(seg[2]), float(seg[3])
        if math.hypot(x1 - x0, y1 - y0) < tol:
            continue
        info = _canonical_line(x0, y0, x1, y1)
        if info is None:
            continue
        ang, ux, uy, rho, t_min, t_max, _ = info
        b = int(math.degrees(ang) / bin_deg) % n_bins
        cand_bins = {(b - 1) % n_bins, b, (b + 1) % n_bins}

        matched_idx: int | None = None
        for cb in cand_bins:
            for c_idx in bucket_to_clusters.get(cb, ()):
                c_ang, c_ux, c_uy, c_rho, _ = clusters[c_idx]
                if _angle_diff_rad(ang, c_ang) > angle_tol:
                    continue
                # Project both endpoints of candidate onto cluster normal (-c_uy, c_ux)
                p0_perp = abs((-c_uy * x0 + c_ux * y0) - c_rho)
                p1_perp = abs((-c_uy * x1 + c_ux * y1) - c_rho)
                if p0_perp <= tol and p1_perp <= tol:
                    matched_idx = c_idx
                    break
            if matched_idx is not None:
                break

        if matched_idx is not None:
            _, c_ux, c_uy, _, intervals = clusters[matched_idx]
            pt0 = c_ux * x0 + c_uy * y0
            pt1 = c_ux * x1 + c_uy * y1
            intervals.append((min(pt0, pt1), max(pt0, pt1)))
        else:
            c_idx = len(clusters)
            clusters.append([ang, ux, uy, rho, [(t_min, t_max)]])
            bucket_to_clusters[b].append(c_idx)

    merged_out: list[tuple[float, float, float, float]] = []
    for _, ux, uy, rho, intervals in clusters:
        intervals.sort(key=lambda iv: (iv[0], iv[1]))
        cur_a, cur_b = intervals[0]
        merged_ivs: list[tuple[float, float]] = []
        for a, b in intervals[1:]:
            if a <= cur_b + tol:
                if b > cur_b:
                    cur_b = b
            else:
                merged_ivs.append((cur_a, cur_b))
                cur_a, cur_b = a, b
        merged_ivs.append((cur_a, cur_b))

        # Reconstruct 2D points: P(t) = t*(ux, uy) + rho*(-uy, ux)
        nx, ny = -uy, ux
        for ta, tb in merged_ivs:
            if tb - ta < tol:
                continue
            ax = round(ta * ux + rho * nx, 4)
            ay = round(ta * uy + rho * ny, 4)
            bx = round(tb * ux + rho * nx, 4)
            by = round(tb * uy + rho * ny, 4)
            merged_out.append((ax, ay, bx, by))

    return merged_out, {
        "input_segments": n_in,
        "output_segments": len(merged_out),
        "merged_or_removed": max(0, n_in - len(merged_out)),
    }


def _simplify_collinear_vertices(
    pts: list[tuple[float, float]], is_closed: bool, tol: float = 0.001
) -> list[tuple[float, float]]:
    """Remove redundant intermediate vertices that lie collinearly between neighbors."""
    if len(pts) < 3:
        return pts
    work = list(pts)
    changed = True
    while changed and len(work) >= 3:
        changed = False
        out: list[tuple[float, float]] = []
        n = len(work)
        for i in range(n):
            if not is_closed and (i == 0 or i == n - 1):
                out.append(work[i])
                continue
            prev_p = work[(i - 1) % n]
            cur_p = work[i]
            next_p = work[(i + 1) % n]
            dx = next_p[0] - prev_p[0]
            dy = next_p[1] - prev_p[1]
            seg_len = math.hypot(dx, dy)
            if seg_len < 1e-6:
                changed = True
                continue
            # Perpendicular distance from cur_p to line (prev_p -> next_p)
            dist = abs(dx * (prev_p[1] - cur_p[1]) - (prev_p[0] - cur_p[0]) * dy) / seg_len
            # Also confirm cur_p lies between prev_p and next_p (not a 180-deg spike)
            dot = (cur_p[0] - prev_p[0]) * (next_p[0] - cur_p[0]) + (cur_p[1] - prev_p[1]) * (next_p[1] - cur_p[1])
            if dist <= tol and dot >= -tol * seg_len:
                changed = True
                continue
            out.append(cur_p)
        work = out
    return work


def join_segments_to_polylines(
    segments: list[tuple[float, float, float, float]],
    tol: float = 0.003,
) -> tuple[list[tuple[list[tuple[float, float]], bool]], list[tuple[float, float, float, float]]]:
    """Join connected 2D segments into `LWPOLYLINE` chains & closed loops (AutoCAD JOIN).

    Stops cleanly at T-junctions (degree >= 3) so intersecting walls/elements do not
    tangle into arbitrary paths. Single isolated edges stay as `LINE`s.
    """
    if not segments:
        return [], []

    def qkey(x: float, y: float) -> tuple[int, int]:
        return (int(round(x / tol)), int(round(y / tol)))

    edges: list[tuple[tuple[int, int], tuple[int, int], tuple[float, float], tuple[float, float]]] = []
    adj: dict[tuple[int, int], list[int]] = defaultdict(list)
    node_coords: dict[tuple[int, int], tuple[float, float]] = {}

    for seg in segments:
        p0 = (float(seg[0]), float(seg[1]))
        p1 = (float(seg[2]), float(seg[3]))
        k0 = qkey(*p0)
        k1 = qkey(*p1)
        if k0 == k1:
            continue
        eid = len(edges)
        edges.append((k0, k1, p0, p1))
        adj[k0].append(eid)
        adj[k1].append(eid)
        node_coords.setdefault(k0, p0)
        node_coords.setdefault(k1, p1)

    visited = [False] * len(edges)
    polylines: list[tuple[list[tuple[float, float]], bool]] = []
    single_lines: list[tuple[float, float, float, float]] = []

    def other_node(eid: int, cur_k: tuple[int, int]) -> tuple[int, int]:
        k0, k1, _, _ = edges[eid]
        return k1 if cur_k == k0 else k0

    # Pass 1: Trace open chains starting at every non-degree-2 vertex (endpoints & junctions)
    for start_k, inc in adj.items():
        if len(inc) == 2:
            continue
        for first_eid in inc:
            if visited[first_eid]:
                continue
            visited[first_eid] = True
            cur_k = other_node(first_eid, start_k)
            chain_keys = [start_k, cur_k]
            while len(adj[cur_k]) == 2:
                next_eids = [e for e in adj[cur_k] if not visited[e]]
                if not next_eids:
                    break
                ne = next_eids[0]
                visited[ne] = True
                cur_k = other_node(ne, cur_k)
                chain_keys.append(cur_k)

            is_closed = len(chain_keys) >= 4 and chain_keys[0] == chain_keys[-1]
            raw_pts = [node_coords[k] for k in (chain_keys[:-1] if is_closed else chain_keys)]
            simp = _simplify_collinear_vertices(raw_pts, is_closed=is_closed)
            if is_closed and len(simp) >= 3:
                polylines.append((simp, True))
            elif len(simp) >= 3:
                polylines.append((simp, False))
            elif len(simp) == 2:
                single_lines.append((simp[0][0], simp[0][1], simp[1][0], simp[1][1]))

    # Pass 2: Any remaining unvisited edges form pure closed loops (every vertex has degree 2)
    for eid in range(len(edges)):
        if visited[eid]:
            continue
        k0, k1, _, _ = edges[eid]
        visited[eid] = True
        chain_keys = [k0, k1]
        cur_k = k1
        while True:
            next_eids = [e for e in adj[cur_k] if not visited[e]]
            if not next_eids:
                break
            ne = next_eids[0]
            visited[ne] = True
            cur_k = other_node(ne, cur_k)
            if cur_k == k0:
                break
            chain_keys.append(cur_k)
        is_closed = cur_k == k0 and len(chain_keys) >= 3
        raw_pts = [node_coords[k] for k in chain_keys]
        simp = _simplify_collinear_vertices(raw_pts, is_closed=is_closed)
        if is_closed and len(simp) >= 3:
            polylines.append((simp, True))
        elif len(simp) >= 3:
            polylines.append((simp, False))
        elif len(simp) == 2:
            single_lines.append((simp[0][0], simp[0][1], simp[1][0], simp[1][1]))

    return polylines, single_lines


def cleanup_modelspace_lines(
    msp: Any,
    skip_layers: frozenset[str] | set[str] | None = None,
    tol: float = 0.002,
    join: bool = True,
) -> dict[str, int]:
    """Run analytical OVERKILL + JOIN on geometric `LINE` entities in an `ezdxf` modelspace."""
    skip = {s.upper() for s in (skip_layers if skip_layers is not None else DEFAULT_SKIP_CLEANUP_LAYERS)}
    groups: dict[tuple[str, str | None], list[Any]] = defaultdict(list)

    for ent in list(msp.query("LINE")):
        layer = str(ent.dxf.get("layer", "0"))
        if layer.upper() in skip:
            continue
        ltype = ent.dxf.get("linetype", None)
        groups[(layer, ltype)].append(ent)

    total_in = 0
    total_after_overkill = 0
    total_merged = 0
    total_polylines = 0
    total_closed = 0
    total_lines_left = 0

    for (layer, ltype), ents in groups.items():
        raw_segs: list[tuple[float, float, float, float]] = []
        for e in ents:
            st = e.dxf.start
            en = e.dxf.end
            raw_segs.append((float(st.x), float(st.y), float(en.x), float(en.y)))

        cleaned, ov_stats = overkill_segments(raw_segs, tol=tol)
        total_in += ov_stats["input_segments"]
        total_after_overkill += ov_stats["output_segments"]
        total_merged += ov_stats["merged_or_removed"]

        # Remove old raw LINE entities for this (layer, linetype) group
        for e in ents:
            msp.delete_entity(e)

        dxfattribs: dict[str, Any] = {"layer": layer}
        if ltype:
            dxfattribs["linetype"] = ltype

        if join:
            polys, singles = join_segments_to_polylines(cleaned, tol=max(tol, 0.003))
            for pts, is_closed in polys:
                msp.add_lwpolyline(pts, close=is_closed, dxfattribs=dxfattribs)
                total_polylines += 1
                if is_closed:
                    total_closed += 1
            for ax, ay, bx, by in singles:
                msp.add_line((ax, ay), (bx, by), dxfattribs=dxfattribs)
                total_lines_left += 1
        else:
            for ax, ay, bx, by in cleaned:
                msp.add_line((ax, ay), (bx, by), dxfattribs=dxfattribs)
                total_lines_left += 1

    return {
        "input_lines": total_in,
        "after_overkill": total_after_overkill,
        "duplicates_merged": total_merged,
        "polylines_created": total_polylines,
        "closed_polylines": total_closed,
        "remaining_lines": total_lines_left,
    }
