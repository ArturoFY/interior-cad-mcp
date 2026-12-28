"""Unit & integration tests for v0.6.0 features:
  1. Bidirectional External Plan Ingestion (DXF mm/m + door ARC + Vector PDF + SketchUp 3D lifter)
  2. Clean 2D Architectural CAD Blocks & External Studio DXF Template loading
  3. Automated CAD Visual QA (DXF Paper Space Viewport PNG rendering, overlap detection, PDF PNG)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import ezdxf
import pymupdf
from PIL import Image

from interior_cad_mcp.cad_blocks import classify_furniture_block
from interior_cad_mcp.cad_qa import audit_dxf_quality, render_dxf_to_png, render_pdf_to_png
from interior_cad_mcp.external_plan import lift_plan_to_sketchup, parse_external_plan
from interior_cad_mcp.master_sheet import build_master_project_dxf


def _create_sample_dxf_mm(path: Path) -> None:
    """Create a realistic 5.0 m x 4.0 m room in millimeters ($INSUNITS=4) with 150 mm double-line walls + door arc."""
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4  # mm
    doc.layers.add("A-MUROS")
    doc.layers.add("A-PUERTAS")
    doc.layers.add("A-TEXTO")
    msp = doc.modelspace()

    # South wall (y=0..150, x=0..5000)
    msp.add_line((0, 0), (5000, 0), dxfattribs={"layer": "A-MUROS"})
    msp.add_line((0, 150), (5000, 150), dxfattribs={"layer": "A-MUROS"})
    # North wall (y=3850..4000, x=0..5000)
    msp.add_line((0, 3850), (5000, 3850), dxfattribs={"layer": "A-MUROS"})
    msp.add_line((0, 4000), (5000, 4000), dxfattribs={"layer": "A-MUROS"})
    # West wall (x=0..150, y=0..4000)
    msp.add_line((0, 0), (0, 4000), dxfattribs={"layer": "A-MUROS"})
    msp.add_line((150, 0), (150, 4000), dxfattribs={"layer": "A-MUROS"})
    # East wall (x=4850..5000, y=0..4000)
    msp.add_line((4850, 0), (4850, 4000), dxfattribs={"layer": "A-MUROS"})
    msp.add_line((5000, 0), (5000, 4000), dxfattribs={"layer": "A-MUROS"})

    # 900 mm door swing arc on South wall at x=1200
    msp.add_arc(
        center=(1200, 150),
        radius=900,
        start_angle=0,
        end_angle=90,
        dxfattribs={"layer": "A-PUERTAS"},
    )
    msp.add_text("ESTUDIO INFANTIL", height=120, dxfattribs={"layer": "A-TEXTO"}).set_placement((2500, 2000))
    doc.saveas(str(path))


def _create_sample_vector_pdf(path: Path) -> None:
    """Create a synthetic A3 vector architectural PDF at ESC 1/50 with solid-black 0.15 m walls."""
    doc = pymupdf.open()
    # A3 landscape in pt (420 x 297 mm)
    page = doc.new_page(width=1190.55, height=841.89)
    # At 1/50: 1 meter = 20 mm = 56.6929 pt
    m_to_pt = 20.0 / 0.3527777778
    ox, oy = 180.0, 140.0
    room_w, room_d, th = 4.5 * m_to_pt, 3.6 * m_to_pt, 0.15 * m_to_pt

    shape = page.new_shape()
    # Top, bottom, left, right solid black walls
    for r in (
        pymupdf.Rect(ox, oy, ox + room_w, oy + th),
        pymupdf.Rect(ox, oy + room_d - th, ox + room_w, oy + room_d),
        pymupdf.Rect(ox, oy, ox + th, oy + room_d),
        pymupdf.Rect(ox + room_w - th, oy, ox + room_w, oy + room_d),
    ):
        shape.draw_rect(r)
        shape.finish(color=(0, 0, 0), fill=(0, 0, 0))
    shape.commit()

    page.insert_text((ox + room_w * 0.35, oy + room_d * 0.5), "DORMITORIO PRINCIPAL", fontsize=11)
    page.insert_text((ox + room_w * 0.7, oy + room_d + 40), "ESC 1/50", fontsize=10)
    doc.save(str(path))
    doc.close()


def test_parse_external_dxf_mm_and_lift_to_sketchup(tmp_path: Path):
    dxf_in = tmp_path / "plano_cliente_mm.dxf"
    _create_sample_dxf_mm(dxf_in)

    parsed = parse_external_plan(dxf_in)
    assert parsed["source_type"] == "dxf"
    assert parsed["units_detected"] == "mm"
    assert parsed["detection_mode"] == "double_line_pairs"
    assert parsed["wall_count"] == 4
    assert parsed["openings_detected"] == 1
    assert 4.7 <= parsed["overall_bounds_2d"]["width_m"] <= 5.1
    assert 3.7 <= parsed["overall_bounds_2d"]["depth_m"] <= 4.1
    assert any("ESTUDIO INFANTIL" in lb["text"] for lb in parsed["labels"])

    # Verify SketchUp 3D lifter calls create_wall, cut_opening, and floor slab
    calls: list[tuple[str, dict[str, Any]]] = []

    class _FakeSU:
        def call(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            calls.append((action, params or {}))
            return {"ok": True}

    res = lift_plan_to_sketchup(_FakeSU(), parsed, wall_height_m=2.70, add_floor_slab=True)
    assert res["lifted"] is True
    assert res["walls_created"] == 4
    assert res["openings_cut"] == 1
    assert "Piso_Base_Plano" in res["slabs_created"]
    assert any(a == "create_wall" and p["height"] == 2.70 for a, p in calls)
    assert any(a == "cut_opening" and abs(p["width"] - 0.90) < 0.05 for a, p in calls)


def test_parse_external_vector_pdf_and_raster_fallback(tmp_path: Path):
    pdf_in = tmp_path / "plano_vectorial.pdf"
    _create_sample_vector_pdf(pdf_in)

    parsed = parse_external_plan(pdf_in)
    assert parsed["source_type"] == "pdf_vector"
    assert parsed["scale_denominator"] == 50
    assert "detected_from_text" in parsed["scale_source"]
    assert parsed["detection_mode"] == "pdf_solid_wall_poche"
    assert parsed["wall_count"] == 4
    assert 4.2 <= parsed["overall_bounds_2d"]["width_m"] <= 4.7
    assert 3.3 <= parsed["overall_bounds_2d"]["depth_m"] <= 3.8
    assert any("DORMITORIO PRINCIPAL" in lb["text"] for lb in parsed["labels"])

    # Also test PDF -> PNG Visual QA rendering
    png_out = tmp_path / "pdf_preview.png"
    pdf_png = render_pdf_to_png(pdf_in, png_out, dpi=120)
    assert png_out.exists()
    assert pdf_png["width_px"] > 500


def test_2d_blocks_external_template_and_visual_qa(tmp_path: Path):
    # Verify block classification keeps custom millwork projected and converts loose furniture to clean 2D blocks
    assert classify_furniture_block("Sofa_3Cuerpos", "02_MOBILIARIO") == "BLK_SOFA"
    assert classify_furniture_block("Poltrona_Lectura", "02_MOBILIARIO") == "BLK_POLTRONA"
    assert classify_furniture_block("Cama_Queen", "02_MOBILIARIO") == "BLK_CAMA"
    assert classify_furniture_block("Planta_Olivo", "04_DECORACION") == "BLK_PLANTA"
    assert classify_furniture_block("Mueble_TV_Empotrado", "03_CARPINTERIA") is None
    assert classify_furniture_block("Librero_Empotrado", "03_CARPINTERIA") is None

    # Create a custom studio external .dxf template
    tpl_path = tmp_path / "plantilla_estudio.dxf"
    tpl_doc = ezdxf.new("R2018", setup=True)
    tpl_doc.layers.add("STUDIO-LOGO-CUSTOM", color=3)
    tpl_blk = tpl_doc.blocks.new("STUDIO_SELLO")
    tpl_blk.add_circle((0, 0), radius=5.0)
    tpl_doc.saveas(str(tpl_path))

    plan_data = {
        "overall_bounds_2d": {"min_x": 0.0, "min_y": 0.0, "max_x": 4.5, "max_y": 3.6},
        "walls": [
            {"x1": 0.0, "y1": 0.0, "x2": 4.5, "y2": 0.0, "thickness": 0.15, "openings": [{"kind": "door", "offset_m": 0.5, "width_m": 0.9}]},
            {"x1": 4.5, "y1": 0.0, "x2": 4.5, "y2": 3.6, "thickness": 0.15, "openings": []},
            {"x1": 4.5, "y1": 3.6, "x2": 0.0, "y2": 3.6, "thickness": 0.15, "openings": [{"kind": "window", "offset_m": 1.2, "width_m": 1.8}]},
            {"x1": 0.0, "y1": 3.6, "x2": 0.0, "y2": 0.0, "thickness": 0.15, "openings": []},
        ],
        "furniture": [
            {"name": "Sofa_Principal", "tag": "02_MOBILIARIO", "bbox_2d": {"min_x": 0.5, "min_y": 2.4, "max_x": 2.7, "max_y": 3.3}, "width_m": 2.2, "depth_m": 0.9},
            {"name": "Mesa_Centro", "tag": "02_MOBILIARIO", "bbox_2d": {"min_x": 1.1, "min_y": 1.4, "max_x": 2.2, "max_y": 2.0}, "width_m": 1.1, "depth_m": 0.6},
            {"name": "Planta_Olivo", "tag": "04_DECORACION", "bbox_2d": {"min_x": 3.5, "min_y": 2.7, "max_x": 4.1, "max_y": 3.3}, "width_m": 0.6, "depth_m": 0.6},
            {"name": "Mueble_TV_Empotrado", "tag": "03_CARPINTERIA", "bbox_2d": {"min_x": 1.0, "min_y": 0.2, "max_x": 3.4, "max_y": 0.65}, "segments_2d": [[1.0, 0.2, 3.4, 0.2], [3.4, 0.2, 3.4, 0.65], [3.4, 0.65, 1.0, 0.65], [1.0, 0.65, 1.0, 0.2]]},
        ],
    }
    sections = [
        {
            "label": "A-A'",
            "orientation": "horizontal",
            "look_direction": "north",
            "cut_coord_m": 1.8,
            "overall_bounds_2d": {"min_u": 0.0, "max_u": 4.5, "min_v": 0.0, "max_v": 2.6},
            "items": [
                {"name": "Muro_Oeste", "tag": "01_ARQ_MUROS", "is_cut": True, "bbox_2d": {"min_u": 0.0, "max_u": 0.15, "min_v": 0.0, "max_v": 2.6}, "segments_2d": [[0.0, 0.0, 0.15, 0.0], [0.15, 0.0, 0.15, 2.6], [0.15, 2.6, 0.0, 2.6], [0.0, 2.6, 0.0, 0.0]]},
                {"name": "Muro_Este", "tag": "01_ARQ_MUROS", "is_cut": True, "bbox_2d": {"min_u": 4.35, "max_u": 4.5, "min_v": 0.0, "max_v": 2.6}, "segments_2d": [[4.35, 0.0, 4.5, 0.0], [4.5, 0.0, 4.5, 2.6], [4.5, 2.6, 4.35, 2.6], [4.35, 2.6, 4.35, 0.0]]},
            ],
        }
    ]

    out_dxf = tmp_path / "master_v06.dxf"
    res = build_master_project_dxf(
        plan_data=plan_data,
        sections=sections,
        elevations=[],
        dxf_path=out_dxf,
        project_name="SALA JAPANDI",
        owner="CLIENTE DEMO",
        address="LIMA - PERU",
        designer="ARQ. TEST",
        use_clean_2d_blocks=True,
        template_dxf_path=tpl_path,
    )
    assert res["used_template"] is True
    assert res["blocks_inserted"] == 3  # Sofa, Mesa_Centro, Planta_Olivo

    doc = ezdxf.readfile(str(out_dxf))
    # External template layer & block preserved!
    assert "STUDIO-LOGO-CUSTOM" in doc.layers
    assert "STUDIO_SELLO" in doc.blocks
    # Clean 2D blocks inserted in ModelSpace + North arrow in PaperSpace
    msp_blocks = [e.dxf.name for e in doc.modelspace() if e.dxftype() == "INSERT"]
    assert {"BLK_SOFA", "BLK_MESA_CENTRO", "BLK_PLANTA"}.issubset(set(msp_blocks))
    psp = doc.layouts.get("A-01_LAMINA")
    psp_blocks = [e.dxf.name for e in psp if e.dxftype() == "INSERT"]
    assert "BLK_NORTE" in psp_blocks

    # Run Visual QA on the master DXF (Paper Space with live viewports!)
    qa_png = tmp_path / "master_v06_qa.png"
    qa = audit_dxf_quality(out_dxf, layout_name="A-01_LAMINA", preview_png_path=qa_png, width_px=1600)
    assert qa["status"] == "PASS", f"Unexpected QA issues: {qa['issues']}"
    assert qa["qa_score"] == 100
    assert qa["metrics"]["paper_viewports"] == 2
    assert qa["metrics"]["cad_block_inserts"] >= 6  # 3 furniture + BLK_NIVEL_PLANTA + 2 BLK_NIVEL_CORTE
    assert qa_png.exists()
    # Verify rendered PNG is not blank white
    img = Image.open(qa_png)
    extrema = img.getextrema()
    assert any(lo < 100 for lo, _ in extrema)

    # Also test Model Space rendering directly
    msp_png = tmp_path / "model_qa.png"
    m_res = render_dxf_to_png(out_dxf, msp_png, layout_name="Model", width_px=1200)
    assert msp_png.exists()
    assert m_res["is_paper_space"] is False


def test_visual_qa_detects_text_overlap(tmp_path: Path):
    bad_dxf = tmp_path / "overlap_test.dxf"
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    msp.add_text("SALA DE ESTAR", height=0.25).set_placement((1.0, 1.0))
    msp.add_text("COMEDOR PRINCIPAL", height=0.25).set_placement((1.1, 1.02))
    doc.saveas(str(bad_dxf))

    qa = audit_dxf_quality(bad_dxf)
    codes = {i["code"] for i in qa["issues"]}
    assert "MODEL_TEXT_OVERLAP" in codes
    assert qa["qa_score"] < 100
