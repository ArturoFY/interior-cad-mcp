"""Tests for v0.7.0 Multi-Sheet Single-DWG (A-01, A-02 Cielo Raso, A-03 Carpinteria, S-01 Seguridad) + Multi-Layout Visual QA."""

from __future__ import annotations

from pathlib import Path

import ezdxf
from PIL import Image

from interior_cad_mcp.cad_qa import audit_all_layouts
from interior_cad_mcp.master_sheet import build_master_project_dxf
from interior_cad_mcp.multi_sheet import normalize_extra_sheets


def test_normalize_extra_sheets_aliases():
    assert normalize_extra_sheets(["ceiling", "carpentry", "safety"]) == ["A-02", "A-03", "S-01"]
    assert normalize_extra_sheets(["cielo_raso", "A-02", "evacuacion", "carpinteria"]) == ["A-02", "S-01", "A-03"]
    assert normalize_extra_sheets(None) == []


def test_multi_sheet_single_dxf_all_four_layouts_pass_qa(tmp_path: Path):
    plan_data = {
        "overall_bounds_2d": {"min_x": 0.0, "min_y": 0.0, "max_x": 5.2, "max_y": 3.8},
        "walls": [
            {"x1": 0.0, "y1": 0.0, "x2": 5.2, "y2": 0.0, "thickness": 0.15, "openings": [{"kind": "door", "offset_m": 0.55, "width_m": 0.90, "height_m": 2.10}]},
            {"x1": 5.2, "y1": 0.0, "x2": 5.2, "y2": 3.8, "thickness": 0.15, "openings": []},
            {"x1": 5.2, "y1": 3.8, "x2": 0.0, "y2": 3.8, "thickness": 0.15, "openings": [{"kind": "window", "offset_m": 1.40, "width_m": 2.20, "height_m": 1.40, "sill_m": 0.90}]},
            {"x1": 0.0, "y1": 3.8, "x2": 0.0, "y2": 0.0, "thickness": 0.15, "openings": []},
        ],
        "furniture": [
            {"name": "Sofa_Principal", "tag": "02_MOBILIARIO", "bbox_2d": {"min_x": 0.5, "min_y": 2.5, "max_x": 2.9, "max_y": 3.4}, "width_m": 2.4, "depth_m": 0.9, "height_m": 0.85},
            {"name": "Poltrona_Lectura", "tag": "02_MOBILIARIO", "bbox_2d": {"min_x": 3.5, "min_y": 2.1, "max_x": 4.3, "max_y": 2.9}, "width_m": 0.8, "depth_m": 0.8, "height_m": 0.80},
            {"name": "Mesa_Centro", "tag": "02_MOBILIARIO", "bbox_2d": {"min_x": 1.2, "min_y": 1.4, "max_x": 2.4, "max_y": 2.0}, "width_m": 1.2, "depth_m": 0.6, "height_m": 0.42},
            {"name": "Mueble_TV_Empotrado", "tag": "03_CARPINTERIA", "bbox_2d": {"min_x": 1.7, "min_y": 0.2, "max_x": 4.5, "max_y": 0.65}, "height_m": 0.55, "segments_2d": [[1.7, 0.2, 4.5, 0.2], [4.5, 0.2, 4.5, 0.65], [4.5, 0.65, 1.7, 0.65], [1.7, 0.65, 1.7, 0.2]]},
            {"name": "Librero_Empotrado", "tag": "03_CARPINTERIA", "bbox_2d": {"min_x": 0.2, "min_y": 0.8, "max_x": 0.55, "max_y": 2.2}, "height_m": 2.20, "segments_2d": [[0.2, 0.8, 0.55, 0.8], [0.55, 0.8, 0.55, 2.2], [0.55, 2.2, 0.2, 2.2], [0.2, 2.2, 0.2, 0.8]]},
        ],
    }
    sections = [
        {
            "label": "A-A'",
            "orientation": "horizontal",
            "look_direction": "north",
            "cut_coord_m": 1.9,
            "overall_bounds_2d": {"min_u": 0.0, "max_u": 5.2, "min_v": 0.0, "max_v": 2.65},
            "items": [
                {"name": "Muro_Oeste", "tag": "01_ARQ_MUROS", "is_cut": True, "bbox_2d": {"min_u": 0.0, "max_u": 0.15, "min_v": 0.0, "max_v": 2.65}, "segments_2d": [[0, 0, 0.15, 0], [0.15, 0, 0.15, 2.65], [0.15, 2.65, 0, 2.65], [0, 2.65, 0, 0]]},
                {"name": "Muro_Este", "tag": "01_ARQ_MUROS", "is_cut": True, "bbox_2d": {"min_u": 5.05, "max_u": 5.2, "min_v": 0.0, "max_v": 2.65}, "segments_2d": [[5.05, 0, 5.2, 0], [5.2, 0, 5.2, 2.65], [5.2, 2.65, 5.05, 2.65], [5.05, 2.65, 5.05, 0]]},
            ],
        },
        {
            "label": "B-B'",
            "orientation": "vertical",
            "look_direction": "east",
            "cut_coord_m": 2.6,
            "overall_bounds_2d": {"min_u": 0.0, "max_u": 3.8, "min_v": 0.0, "max_v": 2.65},
            "items": [
                {"name": "Muro_Sur", "tag": "01_ARQ_MUROS", "is_cut": True, "bbox_2d": {"min_u": 0.0, "max_u": 0.15, "min_v": 0.0, "max_v": 2.65}, "segments_2d": [[0, 0, 0.15, 0], [0.15, 0, 0.15, 2.65], [0.15, 2.65, 0, 2.65], [0, 2.65, 0, 0]]},
                {"name": "Muro_Norte", "tag": "01_ARQ_MUROS", "is_cut": True, "bbox_2d": {"min_u": 3.65, "max_u": 3.8, "min_v": 0.0, "max_v": 2.65}, "segments_2d": [[3.65, 0, 3.8, 0], [3.8, 0, 3.8, 2.65], [3.8, 2.65, 3.65, 2.65], [3.65, 2.65, 3.65, 0]]},
            ],
        },
    ]

    dxf_out = tmp_path / "paquete_completo_v07.dxf"
    res = build_master_project_dxf(
        plan_data=plan_data,
        sections=sections,
        elevations=[],
        dxf_path=dxf_out,
        project_name="LOCAL COMERCIAL DEMO",
        owner="CLIENTE DEMO",
        address="HUANCAYO - PERU",
        designer="ESTUDIO ARQ",
        extra_sheets=["ceiling", "carpentry", "safety"],
        ceiling_spec={"slab_height_m": 2.65, "drop_height_m": 2.45, "coffer_inset_m": 0.45},
        safety_spec={"aforo": 12},
    )

    assert res["all_layouts"] == [
        "A-01_LAMINA",
        "A-02_CIELO_RASO",
        "A-03_CARPINTERIA",
        "S-01_SEGURIDAD",
    ]
    assert len(res["extra_sheets"]) == 3

    doc = ezdxf.readfile(str(dxf_out))
    for lname in res["all_layouts"]:
        assert lname in doc.layouts.names()
    # Specialty blocks & layers exist
    layer_names = {lyr.dxf.name for lyr in doc.layers}
    assert {"A-CIELO-RASO", "A-LED-PERFIL", "A-SEGURIDAD", "A-SEGURIDAD-RUTA"}.issubset(layer_names)
    msp_inserts = {e.dxf.name for e in doc.modelspace() if e.dxftype() == "INSERT"}
    assert {"BLK_SPOT_LED", "BLK_EXTINTOR", "BLK_LUZ_EMERG", "BLK_SALIDA", "BLK_ZONA_SEGURA"}.issubset(msp_inserts)

    # Audit & render EVERY layout tab via audit_all_layouts
    qa_dir = tmp_path / "qa_sheets"
    qa_all = audit_all_layouts(dxf_out, qa_dir, base_slug="paquete_v07", width_px=1500)
    assert qa_all["layouts_count"] == 4
    assert qa_all["overall_status"] == "PASS", f"QA issues found: {qa_all['layouts']}"
    assert qa_all["average_qa_score"] == 100.0
    for item in qa_all["layouts"]:
        png_p = Path(item["preview_png"]["png_path"])
        assert png_p.exists()
        img = Image.open(png_p)
        assert any(lo < 100 for lo, _ in img.getextrema())
