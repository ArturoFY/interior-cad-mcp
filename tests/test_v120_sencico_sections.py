"""Tests for v1.2.0: SENCICO normative CAD symbols/layers/linetypes, SectionPlane parallel-projection 2D, and output_dir_override."""

from __future__ import annotations

import json
from pathlib import Path

import ezdxf
import pytest

from interior_cad_mcp import server as srv
from interior_cad_mcp.cad_qa import audit_all_layouts
from interior_cad_mcp.master_sheet import build_master_project_dxf


def _sample_plan_data() -> dict:
    return {
        "overall_bounds_2d": {"min_x": 0.0, "min_y": 0.0, "max_x": 4.2, "max_y": 3.4},
        "walls": [
            {
                "name": "Muro_Norte",
                "x1": 0.0,
                "y1": 3.4,
                "x2": 4.2,
                "y2": 3.4,
                "thickness": 0.15,
                "openings": [{"kind": "window", "offset_m": 1.2, "width_m": 1.6, "height_m": 1.4, "sill_height_m": 0.9}],
            },
            {
                "name": "Muro_Sur",
                "x1": 4.2,
                "y1": 0.0,
                "x2": 0.0,
                "y2": 0.0,
                "thickness": 0.15,
                "openings": [{"kind": "door", "offset_m": 0.6, "width_m": 0.9, "height_m": 2.1}],
            },
            {"name": "Muro_Oeste", "x1": 0.0, "y1": 0.0, "x2": 0.0, "y2": 3.4, "thickness": 0.15, "openings": []},
            {"name": "Muro_Este", "x1": 4.2, "y1": 3.4, "x2": 4.2, "y2": 0.0, "thickness": 0.15, "openings": []},
        ],
        "furniture": [
            {
                "name": "Escritorio_Doble",
                "tag": "03_CARPINTERIA",
                "width_m": 2.2,
                "depth_m": 0.6,
                "bbox_2d": {"min_x": 1.0, "max_x": 3.2, "min_y": 2.6, "max_y": 3.2},
            },
            {
                "name": "Sofa_Lectura",
                "tag": "02_MOBILIARIO",
                "width_m": 1.8,
                "depth_m": 0.85,
                "bbox_2d": {"min_x": 0.4, "max_x": 2.2, "min_y": 0.5, "max_y": 1.35},
            },
        ],
    }


def _sample_section_plane_payload(label: str = "A-A'", orientation: str = "horizontal") -> dict:
    """Simulated output from SketchUp `export_section_parallel_2d`."""
    return {
        "label": label,
        "section_plane_name": f"Corte_{label}",
        "orientation": orientation,
        "look_direction": "north" if orientation == "horizontal" else "east",
        "cut_coord_m": 1.7,
        "plane_normal": [0.0, 1.0, 0.0] if orientation == "horizontal" else [1.0, 0.0, 0.0],
        "cut_segments_count": 6,
        "background_segments_count": 3,
        "cut_segments_2d": [
            [0.0, 0.0, 0.0, 2.6],
            [0.15, 0.0, 0.15, 2.6],
            [4.05, 0.0, 4.05, 2.6],
            [4.2, 0.0, 4.2, 2.6],
            [0.0, 2.6, 4.2, 2.6],
            [0.0, 2.75, 4.2, 2.75],
        ],
        "background_segments_2d": [
            [1.0, 0.0, 1.0, 0.75, "A-CARPINTERIA"],
            [1.0, 0.75, 3.2, 0.75, "A-CARPINTERIA"],
            [3.2, 0.0, 3.2, 0.75, "A-CARPINTERIA"],
        ],
        "overall_bounds_2d": {"min_u": 0.0, "max_u": 4.2, "min_v": 0.0, "max_v": 2.75},
    }


def test_sencico_blocks_linetypes_levels_axes_and_visual_qa(tmp_path: Path):
    dxf_path = tmp_path / "estudio_sencico_v120.dxf"
    finishes = [
        {
            "ambiente": "ESTUDIO INFANTIL",
            "pisos": "Laminado Roble AC4",
            "zocalos": "MDF Blanco h=0.10m",
            "muros": "Latex Mate Humo",
            "cielo_raso": "Drywall + LED 3000K",
            "carpinteria": "Melamina 18mm",
        }
    ]
    res = build_master_project_dxf(
        plan_data=_sample_plan_data(),
        sections=[
            _sample_section_plane_payload("A-A'", "horizontal"),
            _sample_section_plane_payload("B-B'", "vertical"),
        ],
        elevations=[],
        dxf_path=dxf_path,
        project_name="ESTUDIO INFANTIL",
        sheet_title="PLANTA AMOBLADA Y CORTES",
        sheet_code="A-01",
        paper_size="A3",
        preferred_scale=50,
        npt_level="+0.15",
        include_structural_axes=True,
        finishes_schedule=finishes,
        extra_sheets=["ceiling", "carpentry"],
    )
    assert dxf_path.exists()

    doc = ezdxf.readfile(str(dxf_path))
    # Verify SENCICO linetypes & layers
    assert {"DASHED", "CENTER", "DASHDOT"}.issubset(set(doc.linetypes.entries.keys()) | {lt.dxf.name for lt in doc.linetypes})
    for lyr_name in ("A-PROYECCION", "A-NIVELES", "A-ELECTRICAS", "A-EJES", "A-CORTES"):
        assert lyr_name in doc.layers

    # Verify all 7 new SENCICO blocks exist
    for blk in (
        "BLK_NIVEL_PLANTA",
        "BLK_NIVEL_CORTE",
        "BLK_ELEV_TAG",
        "BLK_ALUMBRADO_TECHO",
        "BLK_BRAQUETE",
        "BLK_TOMACORRIENTE",
        "BLK_TABLERO_TD",
    ):
        assert blk in doc.blocks

    msp = doc.modelspace()
    block_inserts = {e.dxf.name for e in msp.query("INSERT")}
    assert "BLK_NIVEL_PLANTA" in block_inserts
    assert "BLK_NIVEL_CORTE" in block_inserts

    texts = [e.dxf.text for e in msp.query("TEXT")]
    assert any("N.P.T. +0.15" in t for t in texts)
    assert any("N.T.T. +2.90" in t for t in texts)
    assert "P-1" in texts
    assert "V-1" in texts

    # Verify Paper Space SENCICO Cuadro de Acabados
    psp = doc.layouts.get("A-01_LAMINA")
    psp_texts = [e.dxf.text for e in psp.query("TEXT")]
    assert any("CUADRO DE ACABADOS" in t for t in psp_texts)

    # Visual QA across all layouts must render cleanly without fatal errors
    qa = audit_all_layouts(dxf_path=dxf_path, output_dir=tmp_path / "qa", base_slug="sencico_test")
    assert qa["layouts_count"] == 3
    assert qa["overall_status"] == "PASS", f"QA issues: {qa['layouts']}"
    assert qa["average_qa_score"] == 100.0
    assert len(res["all_layouts"]) == 3


def test_mcp_section_plane_parallel_2d_and_output_dir_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple[str, dict]] = []

    def _fake_su_call(method: str, params=None):
        calls.append((method, dict(params or {})))
        if method == "extract_2d_plan":
            return _sample_plan_data()
        if method == "export_section_parallel_2d":
            return _sample_section_plane_payload(
                label=str((params or {}).get("section_plane_name") or (params or {}).get("label") or "A-A'")
            )
        raise AssertionError(f"Unexpected su.call: {method}")

    monkeypatch.setattr(srv.su, "call", _fake_su_call)

    # 1. Direct su_extract_2d_view(view_type="section_plane")
    raw_sp = srv.su_extract_2d_view(
        view_type="section_plane",
        section_plane_name="Corte_Escalera",
        export_native_dwg_path=str(tmp_path / "corte_nativo.dwg"),
    )
    sp_data = json.loads(raw_sp)
    assert sp_data["cut_segments_count"] == 6
    assert calls[-1][0] == "export_section_parallel_2d"
    assert calls[-1][1]["section_plane_name"] == "Corte_Escalera"
    assert calls[-1][1]["export_native_dwg_path"].endswith("corte_nativo.dwg")

    # 2. acad_build_master_project_dwg with use_sketchup_section_planes=True and output_dir_override
    custom_dir = tmp_path / "MiProyectoCliente" / "Planos"
    raw_master = srv.acad_build_master_project_dwg(
        project_name="Estudio Doble",
        dwg_filename="estudio_doble.dwg",
        use_sketchup_section_planes=True,
        section_plane_names=["Corte_AA", "Corte_BB"],
        npt_level="+0.15",
        output_dir_override=str(custom_dir),
        open_in_autocad=False,
        export_pdf=False,
        run_visual_qa=True,
    )
    master_out = json.loads(raw_master)
    dxf_created = Path(master_out["master_sheet"]["dxf_path"])
    assert dxf_created.exists()
    assert dxf_created.parent == custom_dir.resolve()
    assert any(c[0] == "export_section_parallel_2d" and c[1].get("section_plane_name") == "Corte_AA" for c in calls)
    assert any(c[0] == "export_section_parallel_2d" and c[1].get("section_plane_name") == "Corte_BB" for c in calls)
