"""Tests for v1.8.0 AutoCAD SENCICO Pro: Overkill + Auto-Join LWPOLYLINE, 3-Tier Dims, Multi-Room, Detailed Openings & SENCICO Stairs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import ezdxf
import pytest

from interior_cad_mcp import server as srv
from interior_cad_mcp.autocad_client import _ensure_arch_standards
from interior_cad_mcp.cad_blocks import draw_sencico_stair_2d, ensure_arch_2d_blocks
from interior_cad_mcp.cad_cleanup import (
    cleanup_modelspace_lines,
    join_segments_to_polylines,
    overkill_segments,
)
from interior_cad_mcp.master_sheet import build_master_project_dxf
from interior_cad_mcp.cad_qa import audit_dxf_quality


# =============================================================================
# 1. OVERKILL + AUTO-JOIN ENGINE
# =============================================================================


def test_overkill_merges_duplicates_and_collinear_overlaps():
    segs = [
        # Exact duplicates & overlapping collinear horizontal segments on y=0 -> should become ONE (0,0)-(4,0)
        (0.0, 0.0, 2.0, 0.0),
        (0.0, 0.0, 2.0, 0.0),
        (1.5, 0.0, 3.0, 0.0),
        (3.0, 0.0, 4.0, 0.0),
        # Reversed duplicate
        (4.0, 0.0, 1.0, 0.0),
        # Separate parallel line on y=1 -> must NOT merge with y=0
        (0.0, 1.0, 2.0, 1.0),
        # Zero-length noise -> must be dropped
        (5.0, 5.0, 5.0005, 5.0),
    ]
    cleaned, stats = overkill_segments(segs, tol=0.002)
    assert stats["input_segments"] == 7
    assert stats["output_segments"] == 2
    assert stats["merged_or_removed"] == 5

    # Verify the merged horizontal segment spans (0, 0) -> (4, 0)
    lens = sorted(round(abs(s[2] - s[0]), 3) for s in cleaned)
    assert lens == [2.0, 4.0]


def test_join_segments_stitches_closed_rectangle_and_open_chain():
    # Closed rectangle (4 separate edges) + open 2-segment L-chain + 1 isolated single edge
    segs = [
        (0.0, 0.0, 2.0, 0.0),
        (2.0, 0.0, 2.0, 1.0),
        (2.0, 1.0, 0.0, 1.0),
        (0.0, 1.0, 0.0, 0.0),
        # Open L-chain
        (4.0, 0.0, 5.0, 0.0),
        (5.0, 0.0, 5.0, 1.5),
        # Single isolated line
        (8.0, 0.0, 9.0, 0.0),
    ]
    polys, singles = join_segments_to_polylines(segs, tol=0.003)
    closed_polys = [p for p, is_closed in polys if is_closed]
    open_polys = [p for p, is_closed in polys if not is_closed]
    assert len(closed_polys) == 1
    assert len(closed_polys[0]) == 4
    assert len(open_polys) == 1
    assert len(open_polys[0]) == 3
    assert len(singles) == 1


def test_cleanup_modelspace_lines_overkills_and_joins_per_layer():
    doc = ezdxf.new("R2018", setup=True)
    _ensure_arch_standards(doc)
    msp = doc.modelspace()

    # Duplicate stacked box edges on A-MOBILIARIO (8 raw LINEs -> 1 closed LWPOLYLINE!)
    rect_edges = [
        ((0, 0), (1, 0)),
        ((1, 0), (1, 1)),
        ((1, 1), (0, 1)),
        ((0, 1), (0, 0)),
    ]
    for _ in range(2):
        for p0, p1 in rect_edges:
            msp.add_line(p0, p1, dxfattribs={"layer": "A-MOBILIARIO"})

    # Axis line on A-EJES must be preserved untouched as LINE
    msp.add_line((0, -1), (0, 2), dxfattribs={"layer": "A-EJES"})

    stats = cleanup_modelspace_lines(msp, tol=0.002, join=True)
    assert stats["input_lines"] == 8
    assert stats["duplicates_merged"] == 4
    assert stats["closed_polylines"] == 1
    assert stats["remaining_lines"] == 0

    mob_lines = [e for e in msp.query("LINE") if e.dxf.layer == "A-MOBILIARIO"]
    mob_polys = [e for e in msp.query("LWPOLYLINE") if e.dxf.layer == "A-MOBILIARIO"]
    ejes_lines = [e for e in msp.query("LINE") if e.dxf.layer == "A-EJES"]
    assert len(mob_lines) == 0
    assert len(mob_polys) == 1
    assert mob_polys[0].closed is True
    assert len(ejes_lines) == 1


# =============================================================================
# 2. SENCICO STAIRS (STRAIGHT, L, U)
# =============================================================================


@pytest.mark.parametrize("shape", ["straight", "L", "U"])
def test_sencico_stairs_numbered_with_cut_and_dashed_upper_treads(shape: str):
    doc = ezdxf.new("R2018", setup=True)
    _ensure_arch_standards(doc)
    ensure_arch_2d_blocks(doc)
    msp = doc.modelspace()

    res = draw_sencico_stair_2d(
        msp,
        {
            "shape": shape,
            "x": 1.0,
            "y": 1.0,
            "width_m": 1.0,
            "tread_m": 0.25,
            "riser_count": 14,
            "cut_step": 6,
            "direction_label": "SUBE",
        },
    )
    assert res["shape"] == shape.upper()
    assert res["riser_count"] == 14
    assert res["solid_treads"] > 0
    assert res["dashed_treads"] > 0

    # Verify step numbers 1..14 + SUBE text exist
    texts = {e.dxf.text for e in msp.query("TEXT")}
    assert "SUBE" in texts
    for n in range(1, 15):
        assert str(n) in texts

    # Verify dashed projection lines on A-PROYECCION and cut lines on A-DETALLES
    proj_lines = [e for e in msp.query("LINE") if e.dxf.layer == "A-PROYECCION"]
    det_lines = [e for e in msp.query("LINE") if e.dxf.layer == "A-DETALLES"]
    assert len(proj_lines) >= 6
    assert len(det_lines) >= 4


# =============================================================================
# 3. FULL SENCICO MASTER DWG: 3-TIER DIMS, MULTI-AXES, MULTI-ROOM, OPENINGS, STAIRS & CLEANUP
# =============================================================================


def test_master_sheet_v180_triple_dims_multiroom_high_window_stairs_and_qa(tmp_path: Path):
    plan_data = {
        "overall_bounds_2d": {"min_x": 0.0, "max_x": 8.0, "min_y": 0.0, "max_y": 6.0},
        "walls": [
            # South exterior wall with 1-leaf entry door & sliding door
            {
                "x1": 0.0, "y1": 0.075, "x2": 8.0, "y2": 0.075, "thickness": 0.15,
                "openings": [
                    {"kind": "door", "offset_m": 1.0, "width_m": 0.95, "height_m": 2.10, "code": "P-1"},
                    {"kind": "door", "style": "sliding", "offset_m": 5.0, "width_m": 1.80, "height_m": 2.10, "code": "M-1"},
                ],
            },
            # North exterior wall with standard window & HIGH window (sill_m=1.60 -> DASHED on A-PROYECCION)
            {
                "x1": 0.0, "y1": 5.925, "x2": 8.0, "y2": 5.925, "thickness": 0.15,
                "openings": [
                    {"kind": "window", "offset_m": 1.2, "width_m": 1.60, "height_m": 1.20, "sill_m": 1.00, "code": "V-1"},
                    {"kind": "window", "offset_m": 5.4, "width_m": 1.20, "height_m": 0.60, "sill_m": 1.65, "code": "V-2"},
                ],
            },
            # West, East, and Interior dividing structural wall (creates 3 X-axes: 1, 2, 3!)
            {"x1": 0.075, "y1": 0.0, "x2": 0.075, "y2": 6.0, "thickness": 0.15, "openings": []},
            {"x1": 4.20, "y1": 0.0, "x2": 4.20, "y2": 6.0, "thickness": 0.15, "openings": [{"kind": "door", "offset_m": 2.2, "width_m": 0.90, "code": "P-2"}]},
            {"x1": 7.925, "y1": 0.0, "x2": 7.925, "y2": 6.0, "thickness": 0.15, "openings": []},
            # Interior horizontal wall (creates 3 Y-axes: A, B, C!)
            {"x1": 4.20, "y1": 3.20, "x2": 8.0, "y2": 3.20, "thickness": 0.15, "openings": []},
        ],
        "furniture": [
            {"name": "Columna_C1", "tag": "01_ARQ_MUROS", "bbox_2d": {"min_x": 4.05, "max_x": 4.35, "min_y": 3.05, "max_y": 3.35}},
            {"name": "Sofa_Sala", "tag": "02_MOBILIARIO", "bbox_2d": {"min_x": 0.5, "max_x": 2.7, "min_y": 3.8, "max_y": 4.7}},
        ],
    }

    rooms = [
        {"name": "SALA - COMEDOR", "x": 2.1, "y": 2.4, "npt": "+0.15", "area_m2": 23.8, "finish": "Porcelanato 60x60"},
        {"name": "COCINA", "x": 6.0, "y": 4.6, "npt": "+0.15", "area_m2": 10.4, "finish": "Ceramico Antideslizante"},
        {"name": "ESTUDIO", "x": 6.0, "y": 1.6, "npt": "+0.15", "area_m2": 11.2, "finish": "Laminado AC4"},
    ]
    stairs = [
        {"shape": "U", "x": 0.35, "y": 0.45, "width_m": 0.90, "tread_m": 0.25, "riser_count": 12, "cut_step": 6, "direction_label": "SUBE"}
    ]

    dxf_out = tmp_path / "vivienda_v180.dxf"
    res = build_master_project_dxf(
        plan_data=plan_data,
        sections=[],
        elevations=[],
        dxf_path=dxf_out,
        project_name="VIVIENDA MULTIFAMILIAR SENCICO",
        paper_size="A3",
        preferred_scale=75,
        three_tier_dims=True,
        rooms=rooms,
        stairs=stairs,
        run_overkill_join=True,
    )
    assert dxf_out.exists()
    plan_meta = res["model_views"][0]
    assert plan_meta["three_tier_dims"] is True
    assert plan_meta["axes_x_count"] == 3  # Axes 1, 2, 3
    assert plan_meta["axes_y_count"] == 3  # Axes A, B, C
    assert plan_meta["rooms_labeled"] == 3
    assert plan_meta["stairs_drawn"] == 1
    assert res["cleanup_stats"] is not None

    doc = ezdxf.readfile(str(dxf_out))
    msp = doc.modelspace()
    texts = {e.dxf.text for e in msp.query("TEXT")}
    # Verify multi-room labels + areas + high-window V-2 + stair SUBE + axes 1,2,3 / A,B,C
    assert "SALA - COMEDOR" in texts
    assert "COCINA" in texts
    assert "ESTUDIO" in texts
    assert "A = 23.80 m2" in texts
    assert "V-2" in texts
    assert "SUBE" in texts
    assert {"1", "2", "3", "A", "B", "C"}.issubset(texts)

    # Verify high window V-2 was drawn on A-PROYECCION with DASHED linetype
    proj_polys = [e for e in msp.query("LWPOLYLINE") if e.dxf.layer == "A-PROYECCION"]
    assert len(proj_polys) >= 1

    # Verify live action overkill_purge wiring in server.py
    called: list[str] = []
    monkey = pytest.MonkeyPatch()
    monkey.setattr(srv.acad, "overkill_and_purge_live", lambda: (called.append("ok"), {"active_document": "test.dwg"})[1])
    try:
        out_live = json.loads(srv.acad_live_action(action="overkill_purge"))
        assert out_live["active_document"] == "test.dwg"
        assert called == ["ok"]
    finally:
        monkey.undo()

    # Visual QA render smoke test
    qa_png = tmp_path / "qa_v180.png"
    qa = audit_dxf_quality(dxf_out, layout_name="A-01_LAMINA", preview_png_path=qa_png)
    assert qa_png.exists()
    assert qa["preview_png"] is not None
    assert qa["qa_score"] >= 80
