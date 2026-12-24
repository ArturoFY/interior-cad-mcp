"""Tests for AutoCAD headless DXF authoring and standard interior layers."""

from __future__ import annotations

from pathlib import Path

import ezdxf

from interior_cad_mcp.autocad_client import INTERIOR_LAYERS, AutoCADClient


def test_setup_layers_and_add_plan_elements_dxf(tmp_path: Path):
    client = AutoCADClient()
    dxf_file = tmp_path / "sala_planta.dxf"

    layer_res = client.setup_layers_dxf(dxf_file)
    assert dxf_file.exists()
    assert layer_res["total_standard_layers"] == len(INTERIOR_LAYERS)

    add_res = client.add_plan_elements_dxf(
        dxf_path=dxf_file,
        rectangles=[
            {"x": 0.0, "y": 0.0, "width": 4.5, "depth": 3.8, "layer": "A-MUROS"},
            {"x": 0.4, "y": 2.6, "width": 2.2, "depth": 0.9, "layer": "A-MOBILIARIO"},
        ],
        labels=[{"x": 2.0, "y": 1.8, "text": "SALA COMEDOR", "height": 0.2}],
        dimensions=[{"x1": 0.0, "y1": 0.0, "x2": 4.5, "y2": 0.0, "offset": -0.5}],
    )
    assert add_res["added"]["rectangles"] == 2
    assert add_res["added"]["labels"] == 1
    assert add_res["added"]["dimensions"] == 1

    doc = ezdxf.readfile(str(dxf_file))
    assert "A-MUROS" in doc.layers
    assert "A-COTAS" in doc.layers
    assert len(list(doc.modelspace())) >= 4
