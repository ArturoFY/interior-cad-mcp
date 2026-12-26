"""Tests for AutoCAD clean flat 2D plan builder, ARCH_METROS dimstyle, and DXF authoring."""

from __future__ import annotations

from pathlib import Path

import ezdxf

from interior_cad_mcp.autocad_client import (
    ARCH_DIMSTYLE_NAME,
    INTERIOR_LAYERS,
    AutoCADClient,
)


def test_setup_layers_and_add_plan_elements_dxf(tmp_path: Path):
    client = AutoCADClient()
    dxf_file = tmp_path / "sala_planta.dxf"

    layer_res = client.setup_layers_dxf(dxf_file)
    assert dxf_file.exists()
    assert layer_res["total_standard_layers"] == len(INTERIOR_LAYERS)
    assert layer_res["dimstyle"] == ARCH_DIMSTYLE_NAME

    add_res = client.add_plan_elements_dxf(
        dxf_path=dxf_file,
        rectangles=[
            {"x": 0.0, "y": 0.0, "width": 4.5, "depth": 3.8, "layer": "A-MUROS"},
            {"x": 0.4, "y": 2.6, "width": 2.2, "depth": 0.9, "layer": "A-MOBILIARIO"},
        ],
        labels=[{"x": 2.0, "y": 1.8, "text": "SALA COMEDOR", "height": 0.14}],
        dimensions=[{"x1": 0.0, "y1": 0.0, "x2": 4.5, "y2": 0.0, "offset": -0.45}],
    )
    assert add_res["added"]["rectangles"] == 2
    assert add_res["added"]["labels"] == 1
    assert add_res["added"]["dimensions"] == 1

    doc = ezdxf.readfile(str(dxf_file))
    assert "A-MUROS" in doc.layers
    assert "A-COTAS" in doc.layers
    assert ARCH_DIMSTYLE_NAME in doc.dimstyles
    ds = doc.dimstyles.get(ARCH_DIMSTYLE_NAME)
    assert ds.dxf.dimdec == 2
    assert abs(ds.dxf.dimtxt - 0.085) < 1e-6
    assert ds.dxf.dimblk == "_ARCHTICK"


def test_build_2d_plan_from_sketchup_creates_flat_plan_with_openings(tmp_path: Path):
    client = AutoCADClient()
    dxf_file = tmp_path / "sala_japandi_2d.dxf"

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
                "name": "Room_Wall_South",
                "x1": -0.15,
                "y1": -0.075,
                "x2": 4.15,
                "y2": -0.075,
                "thickness": 0.15,
                "openings": [{"kind": "door", "offset_m": 0.4, "width_m": 0.9, "sill_height_m": 0.0}],
            },
            {
                "name": "Room_Wall_East",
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
                "polygon_2d": [[1.0, 0.2], [3.2, 0.2], [3.2, 1.1], [1.0, 1.1]],
                "width_m": 2.2,
                "depth_m": 0.9,
            },
            {
                "name": "Mueble_TV",
                "tag": "02_INT_CARPINTERIA",
                "polygon_2d": [[0.8, 3.05], [3.2, 3.05], [3.2, 3.47], [0.8, 3.47]],
                "width_m": 2.4,
                "depth_m": 0.42,
            },
        ],
    }

    res = client.build_2d_plan_from_sketchup(
        plan_data=plan_data,
        dxf_path=dxf_file,
        room_title="SALA DE ESTAR JAPANDI",
    )
    assert dxf_file.exists()
    assert res["walls_segments"] == 4  # 2 walls split around 1 opening each -> 4 solid segments
    assert res["openings"] == 2
    assert res["furniture"] == 2
    assert res["dimensions"] == 2

    doc = ezdxf.readfile(str(dxf_file))
    layers_used = {e.dxf.layer for e in doc.modelspace()}
    assert {"A-MUROS", "A-PUERTAS-VENTANAS", "A-MOBILIARIO", "A-CARPINTERIA", "A-COTAS", "A-TEXTO"}.issubset(
        layers_used
    )
    assert abs(doc.dimstyles.get(ARCH_DIMSTYLE_NAME).dxf.dimrnd - 0.01) < 1e-6


def test_build_2d_elevation_and_add_a3_title_block(tmp_path: Path):
    client = AutoCADClient()
    elev_file = tmp_path / "elevacion_norte.dxf"

    elev_data = {
        "direction": "north",
        "overall_bounds_2d": {
            "min_u": 0.0,
            "max_u": 4.0,
            "min_v": 0.0,
            "max_v": 2.6,
            "width_m": 4.0,
            "height_m": 2.6,
        },
        "items": [
            {
                "name": "Mueble_TV",
                "tag": "02_INT_CARPINTERIA",
                "segments_2d": [
                    [0.8, 0.25, 3.2, 0.25],
                    [3.2, 0.25, 3.2, 0.65],
                    [3.2, 0.65, 0.8, 0.65],
                    [0.8, 0.65, 0.8, 0.25],
                ],
            },
            {
                "name": "Room_Wall_North",
                "tag": "01_ARQ_MUROS",
                "segments_2d": [[0.0, 0.0, 4.0, 0.0], [4.0, 0.0, 4.0, 2.6], [4.0, 2.6, 0.0, 2.6], [0.0, 2.6, 0.0, 0.0]],
            },
        ],
    }

    res = client.build_2d_elevation_from_sketchup(elev_data=elev_data, dxf_path=elev_file)
    assert elev_file.exists()
    assert res["segments_drawn"] == 8
    assert res["dimensions"] == 2

    tb_res = client.add_sheet_title_block_dxf(
        dxf_path=elev_file,
        project_name="SALA JAPANDI",
        sheet_title="ELEVACION MURO TV",
        sheet_code="A-02",
        paper_size="A3",
        scale=25,
    )
    assert tb_res["paper_size"] == "A3"
    assert tb_res["scale"] == "1:25"
    assert tb_res["sheet_code"] == "A-02"

    doc = ezdxf.readfile(str(elev_file))
    layers_used = {e.dxf.layer for e in doc.modelspace()}
    assert {"A-MUROS", "A-CARPINTERIA", "A-COTAS", "A-EJES", "A-DETALLES", "A-TEXTO"}.issubset(layers_used)
