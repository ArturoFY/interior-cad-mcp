"""External Plan Ingestion Engine (v0.6.0): DXF & Vector PDF -> Structured Walls -> SketchUp 3D.

Parses external architectural floorplans from:
  - AutoCAD / CAD `.dxf` files (via `ezdxf`), with automatic unit detection (`$INSUNITS` or heuristic),
    architectural wall-layer filtering, parallel-pair wall centerline detection (orthogonal + angled),
    door-swing `ARC` opening detection, and `TEXT`/`MTEXT` room label extraction.
  - Vector `.pdf` architectural sheets (via `pymupdf`), with automatic scale detection (`ESC 1/50`,
    `1:100`, etc.), optional Region-of-Interest (`roi_normalized`) cropping for multi-view sheets,
    solid-black wall poché extraction, and fast angle-bucketed parallel-pair wall detection.

Then lifts the extracted walls, floor slab, and detected door/window openings directly into
SketchUp 2025 as a clean, meter-accurate 3D architectural shell.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import ezdxf

try:
    import pymupdf  # PyMuPDF >= 1.24 (preferred modern import)
except ImportError:  # pragma: no cover - fallback for older installs
    pymupdf = None  # type: ignore[assignment]


PT_TO_METERS = 0.3527777778 / 1000.0  # 1 PDF point = 1/72 inch = 0.0003527778 m

INSUNITS_TO_METERS: dict[int, tuple[float, str]] = {
    1: (0.0254, "inches"),
    2: (0.3048, "feet"),
    4: (0.001, "mm"),
    5: (0.01, "cm"),
    6: (1.0, "m"),
}

UNIT_OVERRIDE_TO_METERS: dict[str, float] = {
    "m": 1.0,
    "meters": 1.0,
    "metros": 1.0,
    "cm": 0.01,
    "mm": 0.001,
    "in": 0.0254,
    "ft": 0.3048,
}

WALL_LAYER_KEYWORDS = (
    "MURO",
    "WALL",
    "A-WALL",
    "A-MURO",
    "TABIQ",
    "ESTRUCT",
    "ALBANIL",
    "ARQ_MURO",
    "ARQ-MURO",
)

OPENING_LAYER_KEYWORDS = ("PUERTA", "VENTANA", "DOOR", "WINDOW", "VANO", "CARPINT")

SCALE_REGEX = re.compile(
    r"(?:ESC(?:ALA)?\.?\s*[:=]?\s*)?1\s*[:/]\s*(\d{2,3})\b",
    re.IGNORECASE,
)


def _segment_len(s: tuple[float, float, float, float]) -> float:
    return math.hypot(s[2] - s[0], s[3] - s[1])


def _normalize_angle_deg(dx: float, dy: float) -> float:
    ang = math.degrees(math.atan2(dy, dx)) % 180.0
    if ang > 179.5:
        ang = 0.0
    return ang


def _project_interval(
    seg: tuple[float, float, float, float],
    ux: float,
    uy: float,
    nx: float,
    ny: float,
) -> tuple[float, float, float]:
    """Return (t_min, t_max, perp_coord) of segment along unit vector (ux, uy) and normal (nx, ny)."""
    t1 = seg[0] * ux + seg[1] * uy
    t2 = seg[2] * ux + seg[3] * uy
    n1 = seg[0] * nx + seg[1] * ny
    n2 = seg[2] * nx + seg[3] * ny
    return (min(t1, t2), max(t1, t2), (n1 + n2) / 2.0)


def _merge_collinear_walls(
    walls: list[dict[str, Any]],
    angle_tol_deg: float = 2.5,
    perp_tol_m: float = 0.06,
    gap_tol_m: float = 0.06,
) -> list[dict[str, Any]]:
    """Merge collinear overlapping or touching wall centerlines into clean single wall runs."""
    if not walls:
        return []

    buckets: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for w in walls:
        dx = w["x2"] - w["x1"]
        dy = w["y2"] - w["y1"]
        if math.hypot(dx, dy) < 0.05:
            continue
        ang = _normalize_angle_deg(dx, dy)
        b_key = int(round(ang / angle_tol_deg)) % int(round(180.0 / angle_tol_deg))
        buckets[b_key].append({**w, "_ang": ang})

    merged_out: list[dict[str, Any]] = []
    for group in buckets.values():
        # Average direction of bucket
        avg_rad = math.radians(sum(g["_ang"] for g in group) / len(group))
        ux, uy = math.cos(avg_rad), math.sin(avg_rad)
        nx, ny = -uy, ux

        projected = []
        for g in group:
            t0, t1, nc = _project_interval((g["x1"], g["y1"], g["x2"], g["y2"]), ux, uy, nx, ny)
            projected.append((nc, t0, t1, float(g.get("thickness", 0.15)), g.get("layer", "A-MUROS")))

        # Cluster by perpendicular offset
        projected.sort(key=lambda item: item[0])
        clusters: list[list[tuple[float, float, float, float, str]]] = []
        for item in projected:
            if clusters and abs(item[0] - clusters[-1][0][0]) <= perp_tol_m:
                clusters[-1].append(item)
            else:
                clusters.append([item])

        for cl in clusters:
            mean_n = sum(c[0] for c in cl) / len(cl)
            cl.sort(key=lambda c: c[1])
            cur_t0, cur_t1, cur_th, cur_lyr = cl[0][1], cl[0][2], [cl[0][3]], cl[0][4]
            for _, t0, t1, th, lyr in cl[1:]:
                if t0 <= cur_t1 + gap_tol_m:
                    cur_t1 = max(cur_t1, t1)
                    cur_th.append(th)
                else:
                    merged_out.append(_wall_from_basis(ux, uy, nx, ny, mean_n, cur_t0, cur_t1, cur_th, cur_lyr))
                    cur_t0, cur_t1, cur_th, cur_lyr = t0, t1, [th], lyr
            merged_out.append(_wall_from_basis(ux, uy, nx, ny, mean_n, cur_t0, cur_t1, cur_th, cur_lyr))

    return merged_out


def _wall_from_basis(
    ux: float,
    uy: float,
    nx: float,
    ny: float,
    n_coord: float,
    t0: float,
    t1: float,
    thicknesses: list[float],
    layer: str,
) -> dict[str, Any]:
    x1 = ux * t0 + nx * n_coord
    y1 = uy * t0 + ny * n_coord
    x2 = ux * t1 + nx * n_coord
    y2 = uy * t1 + ny * n_coord
    th = round(sum(thicknesses) / len(thicknesses), 3)
    th = max(0.08, min(0.45, th))
    return {
        "x1": round(x1, 4),
        "y1": round(y1, 4),
        "x2": round(x2, 4),
        "y2": round(y2, 4),
        "thickness": th,
        "length_m": round(abs(t1 - t0), 3),
        "layer": layer,
        "openings": [],
    }


def _detect_walls_from_segments(
    segments: list[tuple[float, float, float, float, str]],
    min_wall_length_m: float = 0.30,
    min_wall_thickness_m: float = 0.07,
    max_wall_thickness_m: float = 0.45,
) -> tuple[list[dict[str, Any]], str]:
    """Detect double-line parallel wall pairs from 2D segments, with single-line fallback."""
    # Filter short noise segments and cap very large inputs to longest segments
    filtered = [s for s in segments if _segment_len(s[:4]) >= max(0.15, min_wall_length_m * 0.5)]
    if len(filtered) > 2500:
        filtered.sort(key=lambda s: _segment_len(s[:4]), reverse=True)
        filtered = filtered[:2500]

    # Bucket by 2-degree angle bins
    angle_buckets: dict[int, list[tuple[float, float, float, float, str, float]]] = defaultdict(list)
    for x1, y1, x2, y2, lyr in filtered:
        ang = _normalize_angle_deg(x2 - x1, y2 - y1)
        b_key = int(round(ang / 2.0)) % 90
        angle_buckets[b_key].append((x1, y1, x2, y2, lyr, ang))

    raw_walls: list[dict[str, Any]] = []
    for b_segs in angle_buckets.values():
        if len(b_segs) < 2:
            continue
        avg_rad = math.radians(sum(s[5] for s in b_segs) / len(b_segs))
        ux, uy = math.cos(avg_rad), math.sin(avg_rad)
        nx, ny = -uy, ux

        proj = []
        for s in b_segs:
            t0, t1, nc = _project_interval(s[:4], ux, uy, nx, ny)
            proj.append((nc, t0, t1, s[4]))
        proj.sort(key=lambda p: p[0])

        n_items = len(proj)
        for i in range(n_items):
            ni, t0i, t1i, lyr_i = proj[i]
            for j in range(i + 1, n_items):
                nj, t0j, t1j, _ = proj[j]
                dist = nj - ni
                if dist > max_wall_thickness_m:
                    break
                if dist < min_wall_thickness_m:
                    continue
                ov0 = max(t0i, t0j)
                ov1 = min(t1i, t1j)
                if ov1 - ov0 >= min_wall_length_m:
                    mid_n = (ni + nj) / 2.0
                    raw_walls.append(
                        _wall_from_basis(ux, uy, nx, ny, mid_n, ov0, ov1, [dist], lyr_i)
                    )

    if raw_walls:
        merged = _merge_collinear_walls(raw_walls)
        merged = [w for w in merged if w["length_m"] >= min_wall_length_m]
        if merged:
            return merged, "double_line_pairs"

    # Fallback: treat long segments as single-line walls (default thickness 0.15 m)
    fallback = []
    for x1, y1, x2, y2, lyr in filtered:
        L = math.hypot(x2 - x1, y2 - y1)
        if L >= min_wall_length_m:
            fallback.append(
                {
                    "x1": round(x1, 4),
                    "y1": round(y1, 4),
                    "x2": round(x2, 4),
                    "y2": round(y2, 4),
                    "thickness": 0.15,
                    "length_m": round(L, 3),
                    "layer": lyr,
                    "openings": [],
                }
            )
    merged_fb = _merge_collinear_walls(fallback)
    return [w for w in merged_fb if w["length_m"] >= min_wall_length_m], "single_line_fallback"


def _attach_door_arcs_to_walls(
    walls: list[dict[str, Any]],
    door_arcs: list[dict[str, float]],
) -> int:
    """Match detected ~90-degree door swing arcs to nearest wall and record openings."""
    attached = 0
    for arc in door_arcs:
        cx, cy, r = arc["cx"], arc["cy"], arc["radius"]
        best_wall = None
        best_dist = 0.35
        best_offset = 0.0

        for w in walls:
            dx, dy = w["x2"] - w["x1"], w["y2"] - w["y1"]
            L = math.hypot(dx, dy)
            if L < r + 0.10:
                continue
            ux, uy = dx / L, dy / L
            # Project hinge onto wall centerline
            t = (cx - w["x1"]) * ux + (cy - w["y1"]) * uy
            if t < -0.15 or t > L + 0.15:
                continue
            perp = abs(-(cx - w["x1"]) * uy + (cy - w["y1"]) * ux)
            if perp <= w["thickness"] / 2.0 + 0.18 and perp < best_dist:
                best_dist = perp
                best_wall = w
                best_offset = max(0.05, min(L - r - 0.05, t))

        if best_wall is not None:
            # Avoid duplicate openings at same offset
            dup = any(abs(o["offset_m"] - best_offset) < 0.25 for o in best_wall["openings"])
            if not dup:
                best_wall["openings"].append(
                    {
                        "kind": "door",
                        "offset_m": round(best_offset, 3),
                        "width_m": round(r, 3),
                        "height_m": 2.10,
                        "sill_m": 0.0,
                    }
                )
                attached += 1
    return attached


def _normalize_plan_to_origin(
    walls: list[dict[str, Any]],
    labels: list[dict[str, Any]],
) -> tuple[dict[str, float], dict[str, float]]:
    """Shift walls & labels so min_x=0, min_y=0. Returns (origin_offset_m, overall_bounds_2d)."""
    xs: list[float] = []
    ys: list[float] = []
    for w in walls:
        xs.extend([w["x1"], w["x2"]])
        ys.extend([w["y1"], w["y2"]])
    if not xs:
        return (
            {"dx": 0.0, "dy": 0.0},
            {"min_x": 0.0, "min_y": 0.0, "max_x": 0.0, "max_y": 0.0, "width_m": 0.0, "depth_m": 0.0},
        )
    ox, oy = min(xs), min(ys)
    for w in walls:
        w["x1"] = round(w["x1"] - ox, 4)
        w["y1"] = round(w["y1"] - oy, 4)
        w["x2"] = round(w["x2"] - ox, 4)
        w["y2"] = round(w["y2"] - oy, 4)
    for lb in labels:
        lb["x"] = round(lb["x"] - ox, 3)
        lb["y"] = round(lb["y"] - oy, 3)

    max_x = max(xs) - ox
    max_y = max(ys) - oy
    return (
        {"dx": round(ox, 4), "dy": round(oy, 4)},
        {
            "min_x": 0.0,
            "min_y": 0.0,
            "max_x": round(max_x, 3),
            "max_y": round(max_y, 3),
            "width_m": round(max_x, 3),
            "depth_m": round(max_y, 3),
        },
    )


def _parse_dxf_plan(
    dxf_path: Path,
    wall_layers: list[str] | None = None,
    units_override: str | None = None,
    min_wall_length_m: float = 0.30,
    max_wall_thickness_m: float = 0.45,
) -> dict[str, Any]:
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()

    # Determine unit scale factor -> meters
    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    if units_override and units_override.lower().strip() in UNIT_OVERRIDE_TO_METERS:
        unit_scale = UNIT_OVERRIDE_TO_METERS[units_override.lower().strip()]
        unit_name = units_override.lower().strip()
        unit_source = "override"
    elif insunits in INSUNITS_TO_METERS:
        unit_scale, unit_name = INSUNITS_TO_METERS[insunits]
        unit_source = f"$INSUNITS={insunits}"
    else:
        # Heuristic from raw bounding coordinates
        raw_coords = []
        for e in msp:
            if e.dxftype() == "LINE":
                raw_coords.append(e.dxf.start.x)
                raw_coords.append(e.dxf.end.x)
            elif e.dxftype() == "LWPOLYLINE":
                for pt in e.get_points("xy"):
                    raw_coords.append(pt[0])
            if len(raw_coords) > 200:
                break
        span = (max(raw_coords) - min(raw_coords)) if len(raw_coords) >= 2 else 10.0
        if span > 1500.0:
            unit_scale, unit_name = 0.001, "mm"
        elif span > 150.0:
            unit_scale, unit_name = 0.01, "cm"
        else:
            unit_scale, unit_name = 1.0, "m"
        unit_source = f"heuristic(span={round(span, 1)})"

    all_segments: list[tuple[float, float, float, float, str]] = []
    door_arcs: list[dict[str, float]] = []
    labels: list[dict[str, Any]] = []
    layers_seen: set[str] = set()

    def _collect_entity(ent: Any) -> None:
        etype = ent.dxftype()
        lyr = str(getattr(ent.dxf, "layer", "0"))
        layers_seen.add(lyr)

        if etype == "LINE":
            p1, p2 = ent.dxf.start, ent.dxf.end
            all_segments.append(
                (p1.x * unit_scale, p1.y * unit_scale, p2.x * unit_scale, p2.y * unit_scale, lyr)
            )
        elif etype == "LWPOLYLINE":
            pts = list(ent.get_points("xy"))
            if len(pts) >= 2:
                pairs = list(zip(pts[:-1], pts[1:]))
                if ent.closed and len(pts) >= 3:
                    pairs.append((pts[-1], pts[0]))
                for a, b in pairs:
                    all_segments.append(
                        (a[0] * unit_scale, a[1] * unit_scale, b[0] * unit_scale, b[1] * unit_scale, lyr)
                    )
        elif etype == "POLYLINE":
            pts = [(v.dxf.location.x, v.dxf.location.y) for v in ent.vertices]
            if len(pts) >= 2:
                pairs = list(zip(pts[:-1], pts[1:]))
                if ent.is_closed and len(pts) >= 3:
                    pairs.append((pts[-1], pts[0]))
                for a, b in pairs:
                    all_segments.append(
                        (a[0] * unit_scale, a[1] * unit_scale, b[0] * unit_scale, b[1] * unit_scale, lyr)
                    )
        elif etype == "ARC":
            r = float(ent.dxf.radius) * unit_scale
            sweep = (float(ent.dxf.end_angle) - float(ent.dxf.start_angle)) % 360.0
            if 0.55 <= r <= 1.35 and 70.0 <= sweep <= 110.0:
                c = ent.dxf.center
                door_arcs.append({"cx": c.x * unit_scale, "cy": c.y * unit_scale, "radius": r})
        elif etype in ("TEXT", "MTEXT"):
            txt = ent.plain_text() if etype == "MTEXT" else str(ent.dxf.text)
            txt = " ".join(txt.split()).strip()
            if txt and len(txt) <= 60:
                ins = ent.dxf.insert
                labels.append({"text": txt, "x": ins.x * unit_scale, "y": ins.y * unit_scale, "layer": lyr})
        elif etype == "INSERT":
            try:
                for ve in ent.virtual_entities():
                    if ve.dxftype() in ("LINE", "LWPOLYLINE", "ARC"):
                        _collect_entity(ve)
            except Exception:
                pass

    for entity in msp:
        _collect_entity(entity)

    # Filter segments by explicit wall_layers or architectural wall-layer keywords if present
    selected_layers: list[str] = []
    if wall_layers:
        wl_set = {w.strip().upper() for w in wall_layers}
        wall_segs = [s for s in all_segments if s[4].upper() in wl_set]
        selected_layers = sorted({s[4] for s in wall_segs})
    else:
        matched_wall_layers = {
            lyr for lyr in layers_seen if any(kw in lyr.upper() for kw in WALL_LAYER_KEYWORDS)
        }
        if matched_wall_layers:
            wall_segs = [s for s in all_segments if s[4] in matched_wall_layers]
            selected_layers = sorted(matched_wall_layers)
        else:
            wall_segs = all_segments
            selected_layers = sorted(layers_seen)

    walls, mode = _detect_walls_from_segments(
        wall_segs,
        min_wall_length_m=min_wall_length_m,
        max_wall_thickness_m=max_wall_thickness_m,
    )
    openings_attached = _attach_door_arcs_to_walls(walls, door_arcs)
    origin_offset, bounds = _normalize_plan_to_origin(walls, labels)

    return {
        "source_type": "dxf",
        "source_path": str(dxf_path),
        "units_detected": unit_name,
        "unit_source": unit_source,
        "detection_mode": mode,
        "layers_available": sorted(layers_seen),
        "wall_layers_used": selected_layers,
        "origin_offset_m": origin_offset,
        "overall_bounds_2d": bounds,
        "wall_count": len(walls),
        "openings_detected": openings_attached,
        "walls": walls,
        "labels": labels[:80],
    }


def _detect_scale_from_pdf_text(text_items: list[dict[str, Any]]) -> tuple[int, str]:
    """Scan PDF text spans for architectural scale markers like 'ESC 1/50' or '1:100'."""
    valid_scales = {10, 20, 25, 40, 50, 75, 100, 125, 150, 200, 250}
    candidates: list[int] = []
    for item in text_items:
        for m in SCALE_REGEX.finditer(item["text"]):
            val = int(m.group(1))
            if val in valid_scales:
                # Prefer explicit ESC / ESCALA matches
                if "ESC" in m.group(0).upper():
                    return val, f"detected_from_text('{m.group(0).strip()}')"
                candidates.append(val)
    if candidates:
        return candidates[0], f"detected_from_text('1/{candidates[0]}')"
    return 50, "default_50"


def _is_dark_fill(fill_rgb: Any) -> bool:
    if not fill_rgb:
        return False
    if isinstance(fill_rgb, (int, float)):
        return float(fill_rgb) < 0.30
    if isinstance(fill_rgb, (tuple, list)) and len(fill_rgb) >= 3:
        lum = 0.299 * float(fill_rgb[0]) + 0.587 * float(fill_rgb[1]) + 0.114 * float(fill_rgb[2])
        return lum < 0.30
    return False


def _parse_pdf_plan(
    pdf_path: Path,
    page_index: int = 0,
    scale_denominator: int | None = None,
    roi_normalized: list[float] | None = None,
    min_wall_length_m: float = 0.30,
    max_wall_thickness_m: float = 0.45,
    raster_fallback_png: Path | None = None,
) -> dict[str, Any]:
    if pymupdf is None:
        raise RuntimeError("PyMuPDF (pymupdf) is required to parse PDF plans. Run `pip install pymupdf`.")

    doc = pymupdf.open(str(pdf_path))
    try:
        if page_index < 0 or page_index >= len(doc):
            raise ValueError(f"page_index {page_index} out of range (PDF has {len(doc)} pages).")
        page = doc[page_index]
        pw, ph = float(page.rect.width), float(page.rect.height)

        # Optional ROI crop in normalized [0..1] PDF top-left coordinates: [x0, y0, x1, y1]
        if roi_normalized and len(roi_normalized) == 4:
            rx0, ry0, rx1, ry1 = [max(0.0, min(1.0, float(v))) for v in roi_normalized]
        else:
            rx0, ry0, rx1, ry1 = 0.0, 0.0, 1.0, 1.0
        clip_x0, clip_y0 = rx0 * pw, ry0 * ph
        clip_x1, clip_y1 = rx1 * pw, ry1 * ph

        # Extract text spans across full page for scale detection + ROI labels
        all_text_spans: list[dict[str, Any]] = []
        roi_text_spans: list[dict[str, Any]] = []
        text_dict = page.get_text("dict")
        for blk in text_dict.get("blocks", []):
            for line in blk.get("lines", []):
                line_txt = " ".join(sp.get("text", "").strip() for sp in line.get("spans", [])).strip()
                if not line_txt:
                    continue
                bx0, by0, bx1, by1 = line["bbox"]
                cx, cy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
                rec = {"text": line_txt, "px": cx, "py": cy}
                all_text_spans.append(rec)
                if clip_x0 <= cx <= clip_x1 and clip_y0 <= cy <= clip_y1:
                    roi_text_spans.append(rec)

        if scale_denominator and scale_denominator > 0:
            scale_den = int(scale_denominator)
            scale_source = "explicit"
        else:
            scale_den, scale_source = _detect_scale_from_pdf_text(all_text_spans)

        pt_to_m = PT_TO_METERS * scale_den

        drawings = page.get_drawings()
        if not drawings:
            png_saved = None
            if raster_fallback_png is not None:
                raster_fallback_png.parent.mkdir(parents=True, exist_ok=True)
                pix = page.get_pixmap(dpi=160)
                pix.save(str(raster_fallback_png))
                png_saved = str(raster_fallback_png)
            return {
                "source_type": "pdf_raster_only",
                "source_path": str(pdf_path),
                "page_index": page_index,
                "is_raster_only": True,
                "scale_denominator": scale_den,
                "scale_source": scale_source,
                "rendered_png": png_saved,
                "wall_count": 0,
                "walls": [],
                "labels": [],
                "note": "This PDF contains no vector paths (likely a scanned image). Inspect `rendered_png` visually.",
            }

        solid_walls: list[dict[str, Any]] = []
        stroked_segments: list[tuple[float, float, float, float, str]] = []

        # Margin to ignore outer paper sheet border frames
        border_margin_pt = 12.0

        def _in_roi(x: float, y: float) -> bool:
            return clip_x0 <= x <= clip_x1 and clip_y0 <= y <= clip_y1

        for d in drawings:
            rect = d.get("rect")
            if rect is None:
                continue
            # Quick ROI rejection
            if rect.x1 < clip_x0 or rect.x0 > clip_x1 or rect.y1 < clip_y0 or rect.y0 > clip_y1:
                continue

            # 1) Dark solid-filled architectural wall poché (rect or thin polygon)
            if _is_dark_fill(d.get("fill")):
                w_m = (rect.x1 - rect.x0) * pt_to_m
                h_m = (rect.y1 - rect.y0) * pt_to_m
                short_m = min(w_m, h_m)
                long_m = max(w_m, h_m)
                if 0.06 <= short_m <= max_wall_thickness_m and long_m >= min_wall_length_m:
                    # Convert PDF Y-down -> CAD Y-up meters
                    x0_m, x1_m = rect.x0 * pt_to_m, rect.x1 * pt_to_m
                    y0_m, y1_m = (ph - rect.y1) * pt_to_m, (ph - rect.y0) * pt_to_m
                    if w_m >= h_m:
                        cy_m = (y0_m + y1_m) / 2.0
                        solid_walls.append(
                            {
                                "x1": round(x0_m, 4),
                                "y1": round(cy_m, 4),
                                "x2": round(x1_m, 4),
                                "y2": round(cy_m, 4),
                                "thickness": round(short_m, 3),
                                "length_m": round(long_m, 3),
                                "layer": "PDF-POCHE",
                                "openings": [],
                            }
                        )
                    else:
                        cx_m = (x0_m + x1_m) / 2.0
                        solid_walls.append(
                            {
                                "x1": round(cx_m, 4),
                                "y1": round(y0_m, 4),
                                "x2": round(cx_m, 4),
                                "y2": round(y1_m, 4),
                                "thickness": round(short_m, 3),
                                "length_m": round(long_m, 3),
                                "layer": "PDF-POCHE",
                                "openings": [],
                            }
                        )
                    continue

            # 2) Stroked line items for parallel-pair detection
            if d.get("color") is None:
                continue
            for item in d.get("items", []):
                op = item[0]
                if op == "l":
                    p1, p2 = item[1], item[2]
                    if not (_in_roi(p1.x, p1.y) and _in_roi(p2.x, p2.y)):
                        continue
                    # Skip full-sheet border frames
                    if (
                        abs(p2.x - p1.x) > pw * 0.85
                        and (p1.y < border_margin_pt or p1.y > ph - border_margin_pt)
                    ) or (
                        abs(p2.y - p1.y) > ph * 0.85
                        and (p1.x < border_margin_pt or p1.x > pw - border_margin_pt)
                    ):
                        continue
                    x1_m, y1_m = p1.x * pt_to_m, (ph - p1.y) * pt_to_m
                    x2_m, y2_m = p2.x * pt_to_m, (ph - p2.y) * pt_to_m
                    if math.hypot(x2_m - x1_m, y2_m - y1_m) >= 0.20:
                        stroked_segments.append((x1_m, y1_m, x2_m, y2_m, "PDF-STROKE"))
                elif op == "re":
                    r = item[1]
                    if not (_in_roi(r.x0, r.y0) and _in_roi(r.x1, r.y1)):
                        continue
                    # Ignore sheet border rectangles
                    if (r.x1 - r.x0) > pw * 0.85 and (r.y1 - r.y0) > ph * 0.85:
                        continue
                    x0_m, x1_m = r.x0 * pt_to_m, r.x1 * pt_to_m
                    y0_m, y1_m = (ph - r.y1) * pt_to_m, (ph - r.y0) * pt_to_m
                    for seg in (
                        (x0_m, y0_m, x1_m, y0_m),
                        (x1_m, y0_m, x1_m, y1_m),
                        (x1_m, y1_m, x0_m, y1_m),
                        (x0_m, y1_m, x0_m, y0_m),
                    ):
                        if math.hypot(seg[2] - seg[0], seg[3] - seg[1]) >= 0.20:
                            stroked_segments.append((*seg, "PDF-RECT"))

        if solid_walls:
            walls = _merge_collinear_walls(solid_walls)
            walls = [w for w in walls if w["length_m"] >= min_wall_length_m]
            mode = "pdf_solid_wall_poche"
        else:
            walls, mode = _detect_walls_from_segments(
                stroked_segments,
                min_wall_length_m=min_wall_length_m,
                max_wall_thickness_m=max_wall_thickness_m,
            )

        labels = [
            {
                "text": sp["text"][:60],
                "x": round(sp["px"] * pt_to_m, 3),
                "y": round((ph - sp["py"]) * pt_to_m, 3),
                "layer": "PDF-TEXT",
            }
            for sp in roi_text_spans
            if len(sp["text"]) >= 2
        ]

        origin_offset, bounds = _normalize_plan_to_origin(walls, labels)

        return {
            "source_type": "pdf_vector",
            "source_path": str(pdf_path),
            "page_index": page_index,
            "page_size_mm": [round(pw * 0.3527778, 1), round(ph * 0.3527778, 1)],
            "roi_normalized": [rx0, ry0, rx1, ry1],
            "is_raster_only": False,
            "scale_denominator": scale_den,
            "scale_source": scale_source,
            "total_vector_drawings": len(drawings),
            "detection_mode": mode,
            "origin_offset_m": origin_offset,
            "overall_bounds_2d": bounds,
            "wall_count": len(walls),
            "openings_detected": 0,
            "walls": walls,
            "labels": labels[:80],
        }
    finally:
        doc.close()


def parse_external_plan(
    file_path: Path,
    page_index: int = 0,
    scale_denominator: int | None = None,
    roi_normalized: list[float] | None = None,
    wall_layers: list[str] | None = None,
    units_override: str | None = None,
    min_wall_length_m: float = 0.30,
    max_wall_thickness_m: float = 0.45,
    raster_fallback_png: Path | None = None,
) -> dict[str, Any]:
    """Parse an external `.dxf` or vector `.pdf` floorplan into meter-scale walls, openings, and labels."""
    path = Path(file_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"External plan file not found: {path}")

    ext = path.suffix.lower()
    if ext == ".dxf":
        return _parse_dxf_plan(
            dxf_path=path,
            wall_layers=wall_layers,
            units_override=units_override,
            min_wall_length_m=min_wall_length_m,
            max_wall_thickness_m=max_wall_thickness_m,
        )
    if ext == ".pdf":
        return _parse_pdf_plan(
            pdf_path=path,
            page_index=page_index,
            scale_denominator=scale_denominator,
            roi_normalized=roi_normalized,
            min_wall_length_m=min_wall_length_m,
            max_wall_thickness_m=max_wall_thickness_m,
            raster_fallback_png=raster_fallback_png,
        )
    raise ValueError(
        f"Unsupported plan format '{ext}'. Supported: .dxf and .pdf (export .dwg to .dxf first in AutoCAD)."
    )


def lift_plan_to_sketchup(
    su_client: Any,
    parsed_plan: dict[str, Any],
    wall_height_m: float = 2.60,
    add_floor_slab: bool = True,
    add_ceiling_slab: bool = False,
    wall_color_hex: str = "#F2EFE9",
    floor_color_hex: str = "#D7C6B2",
    max_walls: int = 120,
) -> dict[str, Any]:
    """Lift parsed external plan walls, openings, and floor/ceiling slabs into SketchUp 2025 3D."""
    walls = (parsed_plan.get("walls") or [])[:max_walls]
    bounds = parsed_plan.get("overall_bounds_2d") or {}

    if not walls:
        return {
            "lifted": False,
            "walls_created": 0,
            "openings_cut": 0,
            "reason": "No walls detected in parsed plan.",
        }

    # Ensure standard interior layers/tags exist
    su_client.call("create_tag", {"name": "01_ARQ_MUROS"})
    su_client.call("create_tag", {"name": "01_ARQ_PISO"})
    if add_ceiling_slab:
        su_client.call("create_tag", {"name": "01_ARQ_TECHO"})

    created_walls: list[dict[str, Any]] = []
    openings_cut = 0

    for idx, w in enumerate(walls, start=1):
        w_name = f"Muro_Ext_{idx:02d}"
        res = su_client.call(
            "create_wall",
            {
                "name": w_name,
                "x1": w["x1"],
                "y1": w["y1"],
                "x2": w["x2"],
                "y2": w["y2"],
                "height": wall_height_m,
                "thickness": w.get("thickness", 0.15),
                "tag": "01_ARQ_MUROS",
                "color_hex": wall_color_hex,
            },
        )
        created_walls.append({"name": w_name, "result": res})

        for op in w.get("openings") or []:
            try:
                su_client.call(
                    "cut_opening",
                    {
                        "wall_name": w_name,
                        "offset": op.get("offset_m", 0.3),
                        "width": op.get("width_m", 0.90),
                        "height": op.get("height_m", 2.10),
                        "sill_height": op.get("sill_m", 0.0),
                    },
                )
                openings_cut += 1
            except Exception:
                pass

    slab_w = max(0.5, float(bounds.get("width_m", 4.0)))
    slab_d = max(0.5, float(bounds.get("depth_m", 4.0)))
    slabs_created = []

    if add_floor_slab:
        su_client.call(
            "create_box_furniture",
            {
                "name": "Piso_Base_Plano",
                "x": 0.0,
                "y": 0.0,
                "z": -0.15,
                "width": slab_w,
                "depth": slab_d,
                "height": 0.15,
                "tag": "01_ARQ_PISO",
                "color_hex": floor_color_hex,
            },
        )
        slabs_created.append("Piso_Base_Plano")

    if add_ceiling_slab:
        su_client.call(
            "create_box_furniture",
            {
                "name": "Techo_Base_Plano",
                "x": 0.0,
                "y": 0.0,
                "z": wall_height_m,
                "width": slab_w,
                "depth": slab_d,
                "height": 0.15,
                "tag": "01_ARQ_TECHO",
                "color_hex": "#FAFAFA",
            },
        )
        slabs_created.append("Techo_Base_Plano")

    return {
        "lifted": True,
        "walls_created": len(created_walls),
        "openings_cut": openings_cut,
        "slabs_created": slabs_created,
        "wall_height_m": wall_height_m,
        "overall_bounds_2d": bounds,
    }
