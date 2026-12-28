"""Analytical Hidden Line Removal (HLR) Engine for AutoCAD 2D Sections & Elevations (v1.5.0).

Eliminates "X-ray" wireframe clutter in projected architectural sections and elevations:
any edge (stairs, furniture, rear walls) located behind an opaque wall, slab, or solid cabinet
is analytically clipped or removed using vectorized NumPy barycentric triangle depth testing.

Conventions:
  - 2D projected plane coordinates: (u, v) in meters.
  - Depth `d` in meters: distance AWAY from the viewing / section plane (smaller `d` = CLOSER).
  - Transparent faces (glass, alpha < 0.85) are excluded from `occluder_triangles` so views
    through windows remain crisp while solid walls & cabinets strictly hide what is behind them.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np


def apply_hlr_segments(
    segments_with_depth: list[list[Any] | tuple[Any, ...]],
    occluder_triangles: list[list[float] | tuple[float, ...]],
    samples_per_meter: float = 20.0,
    depth_eps: float = 0.025,
    min_visible_len: float = 0.015,
) -> tuple[list[list[Any]], dict[str, int]]:
    """Clip depth-tagged 2D segments against opaque 2D-projected triangles (smaller `d` = closer).

    Input segment format: `[u0, v0, d0, u1, v1, d1]` or `[u0, v0, d0, u1, v1, d1, layer]`.
    Input triangle format: `[u0, v0, d0, u1, v1, d1, u2, v2, d2]`.
    Returns `(visible_2d_segments, stats)` where each visible segment is `[u0, v0, u1, v1]` or `[u0, v0, u1, v1, layer]`.
    """
    n_in = len(segments_with_depth)
    if n_in == 0:
        return [], {"input_segments": 0, "visible_segments": 0, "hidden_removed": 0, "occluders_count": len(occluder_triangles)}

    # Build vectorized triangle arrays (filtering degenerate zero-area projected triangles)
    valid_tris: list[list[float]] = []
    for t in occluder_triangles:
        if len(t) < 9:
            continue
        u0, v0, d0, u1, v1, d1, u2, v2, d2 = (float(x) for x in t[:9])
        denom = (v1 - v2) * (u0 - u2) + (u2 - u1) * (v0 - v2)
        if abs(denom) < 1e-6:
            continue
        valid_tris.append([u0, v0, d0, u1, v1, d1, u2, v2, d2, denom])

    if not valid_tris:
        out_plain: list[list[Any]] = []
        for s in segments_with_depth:
            base = [round(float(s[0]), 3), round(float(s[1]), 3), round(float(s[3]), 3), round(float(s[4]), 3)]
            if len(s) >= 7:
                base.append(s[6])
            out_plain.append(base)
        return out_plain, {"input_segments": n_in, "visible_segments": len(out_plain), "hidden_removed": 0, "occluders_count": 0}

    T = np.asarray(valid_tris, dtype=np.float64)
    tu0, tv0, td0 = T[:, 0], T[:, 1], T[:, 2]
    tu1, tv1, td1 = T[:, 3], T[:, 4], T[:, 5]
    tu2, tv2, td2 = T[:, 6], T[:, 7], T[:, 8]
    inv_det = 1.0 / T[:, 9]

    tri_min_u = np.minimum(np.minimum(tu0, tu1), tu2)
    tri_max_u = np.maximum(np.maximum(tu0, tu1), tu2)
    tri_min_v = np.minimum(np.minimum(tv0, tv1), tv2)
    tri_max_v = np.maximum(np.maximum(tv0, tv1), tv2)
    tri_min_d = np.minimum(np.minimum(td0, td1), td2)

    visible_out: list[list[Any]] = []
    hidden_count = 0

    for seg in segments_with_depth:
        su0, sv0, sd0, su1, sv1, sd1 = (float(seg[0]), float(seg[1]), float(seg[2]), float(seg[3]), float(seg[4]), float(seg[5]))
        layer = seg[6] if len(seg) >= 7 else None
        seg_len = math.hypot(su1 - su0, sv1 - sv0)
        if seg_len < min_visible_len:
            hidden_count += 1
            continue

        s_min_u = min(su0, su1)
        s_max_u = max(su0, su1)
        s_min_v = min(sv0, sv1)
        s_max_v = max(sv0, sv1)
        s_max_d = max(sd0, sd1)

        # Fast spatial + depth AABB rejection
        cand = np.flatnonzero(
            (tri_max_u >= s_min_u - 1e-4)
            & (tri_min_u <= s_max_u + 1e-4)
            & (tri_max_v >= s_min_v - 1e-4)
            & (tri_min_v <= s_max_v + 1e-4)
            & (tri_min_d < s_max_d - depth_eps)
        )
        if cand.size == 0:
            item = [round(su0, 3), round(sv0, 3), round(su1, 3), round(sv1, 3)]
            if layer is not None:
                item.append(layer)
            visible_out.append(item)
            continue

        # Sample along segment and test against candidate occluder triangles in vectorized NumPy
        n_samples = max(3, min(64, int(math.ceil(seg_len * samples_per_meter)) + 1))
        ts = np.linspace(0.0, 1.0, n_samples)
        # Inset endpoints slightly by 1% so shared boundary edges don't self-occlude falsely
        ts_eval = np.clip(ts, 0.008, 0.992)
        pu = su0 + (su1 - su0) * ts_eval  # (S,)
        pv = sv0 + (sv1 - sv0) * ts_eval  # (S,)
        pd = sd0 + (sd1 - sd0) * ts_eval  # (S,)

        cu0, cv0, cd0 = tu0[cand][None, :], tv0[cand][None, :], td0[cand][None, :]
        cu1, cv1, cd1 = tu1[cand][None, :], tv1[cand][None, :], td1[cand][None, :]
        cu2, cv2, cd2 = tu2[cand][None, :], tv2[cand][None, :], td2[cand][None, :]
        cinv = inv_det[cand][None, :]

        pu_c = pu[:, None]
        pv_c = pv[:, None]
        w0 = ((cv1 - cv2) * (pu_c - cu2) + (cu2 - cu1) * (pv_c - cv2)) * cinv
        w1 = ((cv2 - cv0) * (pu_c - cu2) + (cu0 - cu2) * (pv_c - cv2)) * cinv
        w2 = 1.0 - w0 - w1

        inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        tri_d = w0 * cd0 + w1 * cd1 + w2 * cd2
        occluded_mask = np.any(inside & (tri_d < (pd[:, None] - depth_eps)), axis=1)

        if np.all(occluded_mask):
            hidden_count += 1
            continue
        if not np.any(occluded_mask):
            item = [round(su0, 3), round(sv0, 3), round(su1, 3), round(sv1, 3)]
            if layer is not None:
                item.append(layer)
            visible_out.append(item)
            continue

        # Extract contiguous visible runs along ts
        in_run = False
        run_start = 0
        emitted_any = False
        for i in range(n_samples):
            vis = not bool(occluded_mask[i])
            if vis and not in_run:
                run_start = i
                in_run = True
            elif not vis and in_run:
                t_a = ts[run_start]
                t_b = ts[i - 1]
                if (t_b - t_a) * seg_len >= min_visible_len:
                    au, av = su0 + (su1 - su0) * t_a, sv0 + (sv1 - sv0) * t_a
                    bu, bv = su0 + (su1 - su0) * t_b, sv0 + (sv1 - sv0) * t_b
                    item = [round(au, 3), round(av, 3), round(bu, 3), round(bv, 3)]
                    if layer is not None:
                        item.append(layer)
                    visible_out.append(item)
                    emitted_any = True
                in_run = False
        if in_run:
            t_a = ts[run_start]
            t_b = ts[-1]
            if (t_b - t_a) * seg_len >= min_visible_len:
                au, av = su0 + (su1 - su0) * t_a, sv0 + (sv1 - sv0) * t_a
                bu, bv = su0 + (su1 - su0) * t_b, sv0 + (sv1 - sv0) * t_b
                item = [round(au, 3), round(av, 3), round(bu, 3), round(bv, 3)]
                if layer is not None:
                    item.append(layer)
                visible_out.append(item)
                emitted_any = True
        if not emitted_any:
            hidden_count += 1

    return visible_out, {
        "input_segments": n_in,
        "visible_segments": len(visible_out),
        "hidden_removed": hidden_count,
        "occluders_count": len(valid_tris),
    }


def apply_hlr_to_view_data(view_data: dict[str, Any]) -> dict[str, Any]:
    """Run Hidden Line Removal on any SketchUp section/elevation payload (returns cleaned copy)."""
    if not isinstance(view_data, dict):
        return view_data

    out = dict(view_data)
    occluders = list(view_data.get("occluder_triangles") or [])

    # Mode 1: Direct SectionPlane parallel-projection payload with depth-tagged background_segments_3d
    bg_3d = view_data.get("background_segments_3d")
    if bg_3d:
        vis_bg, stats = apply_hlr_segments(bg_3d, occluders)
        out["background_segments_2d"] = vis_bg
        out["background_segments_count"] = len(vis_bg)
        out["hlr_stats"] = stats
        return out

    # Mode 2: Itemized section/elevation payload (`items`) with depth-tagged `segments_3d` or fallback structural box occluders
    items_in = view_data.get("items") or []
    if not items_in:
        return out

    has_3d_segs = any(it.get("segments_3d") for it in items_in)
    if has_3d_segs and occluders:
        total_in = 0
        total_vis = 0
        total_hid = 0
        cleaned_items: list[dict[str, Any]] = []
        for it in items_in:
            it_copy = dict(it)
            segs_3d = it.get("segments_3d")
            if segs_3d and not it.get("is_cut"):
                vis_2d, st = apply_hlr_segments(segs_3d, occluders)
                it_copy["segments_2d"] = vis_2d
                total_in += st["input_segments"]
                total_vis += st["visible_segments"]
                total_hid += st["hidden_removed"]
            cleaned_items.append(it_copy)
        out["items"] = cleaned_items
        out["hlr_stats"] = {
            "input_segments": total_in,
            "visible_segments": total_vis,
            "hidden_removed": total_hid,
            "occluders_count": len(occluders),
        }
        return out

    # Mode 3: Fallback box-occluder HLR when legacy items carry `depth_min_m` & `bbox_2d` (no explicit triangles)
    box_tris: list[list[float]] = []
    for it in items_in:
        bb = it.get("bbox_2d")
        d_front = it.get("depth_min_m")
        if bb is None or d_front is None:
            continue
        tag_up = str(it.get("tag", "")).upper()
        name_up = str(it.get("name", "")).upper()
        is_solid_blocker = bool(it.get("is_structural")) or "MURO" in tag_up or "MURO" in name_up or "TABIQUE" in name_up
        if not is_solid_blocker or "VIDRIO" in name_up or "VENTANA" in name_up:
            continue
        u0, u1 = float(bb["min_u"]), float(bb["max_u"])
        v0, v1 = float(bb["min_v"]), float(bb["max_v"])
        if (u1 - u0) > 0.35 and (v1 - v0) > 0.50:
            df = float(d_front)
            box_tris.append([u0, v0, df, u1, v0, df, u1, v1, df])
            box_tris.append([u0, v0, df, u1, v1, df, u0, v1, df])

    if box_tris:
        total_in = 0
        total_vis = 0
        total_hid = 0
        cleaned_items = []
        for it in items_in:
            it_copy = dict(it)
            d_item = it.get("depth_min_m")
            segs = it.get("segments_2d") or []
            if d_item is not None and segs and not it.get("is_cut"):
                df = float(d_item)
                segs_3d = [[s[0], s[1], df, s[2], s[3], df] for s in segs if len(s) >= 4]
                vis_2d, st = apply_hlr_segments(segs_3d, box_tris)
                it_copy["segments_2d"] = vis_2d
                total_in += st["input_segments"]
                total_vis += st["visible_segments"]
                total_hid += st["hidden_removed"]
            cleaned_items.append(it_copy)
        out["items"] = cleaned_items
        out["hlr_stats"] = {
            "input_segments": total_in,
            "visible_segments": total_vis,
            "hidden_removed": total_hid,
            "occluders_count": len(box_tris),
        }

    return out
