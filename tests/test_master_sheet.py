"""Tests for unified single-DWG Master Architectural Sheet (Model + Paper Space Layout + Viewports)."""

from __future__ import annotations

from pathlib import Path

import ezdxf

from interior_cad_mcp.master_sheet import build_master_project_dxf, pick_architectural_scale


def test_pick_architectural_scale_selects_clean_standard_scale():
    # 6.0m x 5.5m plan inside 190mm x 265mm viewport -> 1:50 gives 9.5m x 13.25m (fits cleanly!)
    assert pick_architectural_scale(6.0, 5.5, 190.0, 265.0, preferred_scale=50) == 50
    # Very large 18m x 14m plan inside 190mm x 265mm -> bumps cleanly to 1:125
    assert pick_architectural_scale(18.0, 14.0, 190.0, 265.0, preferred_scale=50) == 125


def test_build_master_project_dxf_creates_model_and_paper_space_viewports(tmp_path: Path):
    out_dxf = tmp_path / "sala_japandi_master.dxf"

    plan_data = {
        "overall_bounds_2d": {
            "min_x": -0.15,
            "min_y": -0.15,
            "max_x": 4.15,
            "max_y": 3.65,
            "width_m": 4.30,
            "depth_m": 3.80,
        },
        "walls": [
            {
                "name": "Wall_South",
                "x1": -0.15,
                "y1": -0.075,
                "x2": 4.15,
                "y2": -0.075,
                "thickness": 0.15,
                "openings": [{"kind": "door", "offset_m": 0.4, "width_m": 0.9, "sill_height_m": 0.0}],
            },
            {
                "name": "Wall_East",
                "x1": 4.075,
                "y1": 0.0,
                "x2": 4.075,
                "y2": 3.5,
                "thickness": 0.15,
                "openings": [{"kind": "window", "offset_m": 0.75, "width_m": 2.0, "sill_height_m": 0.9}],
            },
        ],
        "furniture": [
            {
                "name": "Sofa_3C",
                "tag": "02_INT_MOBILIARIO",
                "bbox_2d": {"min_x": 1.0, "min_y": 0.2, "max_x": 3.2, "max_y": 1.1},
                "segments_2d": [[1.0, 0.2, 3.2, 0.2], [3.2, 0.2, 3.2, 1.1], [3.2, 1.1, 1.0, 1.1], [1.0, 1.1, 1.0, 0.2]],
                "width_m": 2.2,
                "depth_m": 0.9,
            }
        ],
    }

    sections = [
        {
            "label": "A-A'",
            "orientation": "horizontal",
            "look_direction": "north",
            "cut_coord_m": 1.75,
            "overall_bounds_2d": {"min_u": 0.0, "max_u": 4.3, "min_v": 0.0, "max_v": 2.6},
            "items": [
                {
                    "name": "Wall_West",
                    "tag": "01_ARQ_MUROS",
                    "is_cut": True,
                    "bbox_2d": {"min_u": 0.0, "min_v": 0.0, "max_u": 0.15, "max_v": 2.6},
                    "segments_2d": [[0.0, 0.0, 0.15, 0.0], [0.15, 0.0, 0.15, 2.6], [0.15, 2.6, 0.0, 2.6], [0.0, 2.6, 0.0, 0.0]],
                },
                {
                    "name": "Mueble_TV",
                    "tag": "02_INT_CARPINTERIA",
                    "is_cut": False,
                    "bbox_2d": {"min_u": 0.8, "min_v": 0.25, "max_u": 3.2, "max_v": 0.65},
                    "segments_2d": [[0.8, 0.25, 3.2, 0.25], [3.2, 0.25, 3.2, 0.65], [3.2, 0.65, 0.8, 0.65], [0.8, 0.65, 0.8, 0.25]],
                },
            ],
        },
        {
            "label": "B-B'",
            "orientation": "vertical",
            "look_direction": "east",
            "cut_coord_m": 2.0,
            "overall_bounds_2d": {"min_u": 0.0, "max_u": 3.8, "min_v": 0.0, "max_v": 2.6},
            "items": [
                {
                    "name": "Wall_North",
                    "tag": "01_ARQ_MUROS",
                    "is_cut": True,
                    "bbox_2d": {"min_u": 3.65, "min_v": 0.0, "max_u": 3.8, "max_v": 2.6},
                    "segments_2d": [[3.65, 0.0, 3.8, 0.0], [3.8, 0.0, 3.8, 2.6], [3.8, 2.6, 3.65, 2.6], [3.65, 2.6, 3.65, 0.0]],
                }
            ],
        },
    ]

    elevations = [
        {
            "direction": "north",
            "title": "ELEVACION MURO TV",
            "overall_bounds_2d": {"min_u": 0.0, "max_u": 4.0, "min_v": 0.0, "max_v": 2.6},
            "items": [
                {
                    "name": "Mueble_TV",
                    "tag": "02_INT_CARPINTERIA",
                    "segments_2d": [[0.8, 0.25, 3.2, 0.25], [3.2, 0.25, 3.2, 0.65], [3.2, 0.65, 0.8, 0.65], [0.8, 0.65, 0.8, 0.25]],
                }
            ],
        }
    ]

    res = build_master_project_dxf(
        plan_data=plan_data,
        sections=sections,
        elevations=elevations,
        dxf_path=out_dxf,
        project_name="SALA JAPANDI",
        layout_name="A-01_LAMINA",
        paper_size="A3",
        preferred_scale=50,
        owner="CLIENTE PRUEBA",
        address="AV. PRINCIPAL 123",
        designer="A.F.",
        include_title_block=True,
    )
    assert out_dxf.exists()
    assert res["layout_name"] == "A-01_LAMINA"
    assert res["include_title_block"] is True
    assert len(res["model_views"]) == 4  # Plan + Corte A-A' + Corte B-B' + Elevacion
    assert len(res["paper_viewports"]) == 4

    doc = ezdxf.readfile(str(out_dxf))
    assert "A-01_LAMINA" in doc.layouts.names()
    psp = doc.layouts.get("A-01_LAMINA")
    # 1 default paper-space viewport + 4 added viewports = 5 VIEWPORT entities
    vps = list(psp.query("VIEWPORT"))
    assert len(vps) == 5
    # Verify non-plotting A-VIEWPORTS, SOLID black poché, and amber Membrete frame exist
    assert "A-VIEWPORTS" in doc.layers
    assert doc.layers.get("A-VIEWPORTS").dxf.plot == 0
    assert "A-MUROS-POCHE" in doc.layers
    msp_layers = {e.dxf.layer for e in doc.modelspace()}
    psp_layers = {e.dxf.layer for e in psp}
    assert {"A-MUROS", "A-MUROS-POCHE", "A-CORTES", "A-COTAS"}.issubset(msp_layers)
    assert "A-MEMBRETE-MARCO" in psp_layers
    # Verify Model Space views are horizontally separated with zero X-overlap
    views = res["model_views"]
    for i in range(1, len(views)):
        assert views[i]["min_x"] > views[i - 1]["max_x"] + 2.0

    # Also verify minimalist mode without Membrete (like Plantas_y_Corte_-_Local_hyo.pdf)
    out_clean = tmp_path / "sala_clean_no_membrete.dxf"
    res_clean = build_master_project_dxf(
        plan_data=plan_data,
        sections=sections,
        elevations=[],
        dxf_path=out_clean,
        project_name="SALA JAPANDI",
        include_title_block=False,
    )
    assert res_clean["include_title_block"] is False
    doc_clean = ezdxf.readfile(str(out_clean))
    psp_clean_layers = {e.dxf.layer for e in doc_clean.layouts.get("A-01_LAMINA")}
    assert "A-MEMBRETE-MARCO" not in psp_clean_layers
