"""Tests for v1.5.0 (Analytical HLR), v1.6.0 (Parametric 3D Furniture + Smart Library), and v1.7.0 (Ching 9+ Styles incl. Gamer & Feng Shui)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import ezdxf
import pytest

from interior_cad_mcp import server as srv
from interior_cad_mcp.hlr_engine import apply_hlr_segments, apply_hlr_to_view_data
from interior_cad_mcp.master_sheet import build_master_project_dxf


# =============================================================================
# v1.5.0: ANALYTICAL HIDDEN LINE REMOVAL (HLR)
# =============================================================================


def test_hlr_removes_stairs_behind_opaque_wall_and_clips_overhang():
    # Front opaque solid wall covering u in [0, 3], v in [0, 2.6] at depth d = 1.0 m (closer)
    wall_tris = [
        [0.0, 0.0, 1.0, 3.0, 0.0, 1.0, 3.0, 2.6, 1.0],
        [0.0, 0.0, 1.0, 3.0, 2.6, 1.0, 0.0, 2.6, 1.0],
    ]

    segments_3d = [
        # 1. Staircase tread completely behind wall (u=0.5..2.0, v=0.4..0.4, d=3.0 m) -> MUST BE REMOVED
        [0.5, 0.4, 3.0, 2.0, 0.4, 3.0, "A-MOBILIARIO"],
        # 2. Staircase diagonal stringer behind wall (u=0.5..2.5, v=0.2..2.2, d=3.2 m) -> MUST BE REMOVED
        [0.5, 0.2, 3.2, 2.5, 2.2, 3.2, "A-MOBILIARIO"],
        # 3. Horizontal beam behind wall from u=1.0 to u=4.5 at v=1.5, d=2.8 m -> MUST BE CLIPPED to ~[3.0, 4.5]
        [1.0, 1.5, 2.8, 4.5, 1.5, 2.8, "A-PROYECCION"],
        # 4. Foreground furniture edge IN FRONT of wall (d=0.4 m) -> MUST STAY 100% VISIBLE
        [0.8, 0.5, 0.4, 1.8, 0.5, 0.4, "A-MOBILIARIO"],
    ]

    visible, stats = apply_hlr_segments(segments_3d, wall_tris)
    assert stats["input_segments"] == 4
    assert stats["hidden_removed"] == 2
    assert stats["occluders_count"] == 2
    assert len(visible) == 2

    # Check clipped beam starts near u=3.0 and reaches u=4.5
    beam = next(s for s in visible if s[4] == "A-PROYECCION")
    assert beam[0] >= 2.95 and beam[0] <= 3.15
    assert abs(beam[2] - 4.5) < 0.02

    # Check foreground segment preserved verbatim
    fg = next(s for s in visible if s[4] == "A-MOBILIARIO")
    assert fg[:4] == [0.8, 0.5, 1.8, 0.5]


def test_hlr_keeps_objects_visible_through_transparent_window():
    # Window glass is excluded from occluder_triangles (alpha < 0.85), so empty occluders keeps rear tree/stair visible
    rear_segs = [
        [0.5, 0.5, 4.0, 2.0, 1.8, 4.0, "A-MOBILIARIO"],
    ]
    visible, stats = apply_hlr_segments(rear_segs, [])
    assert len(visible) == 1
    assert stats["hidden_removed"] == 0
    assert visible[0][:4] == [0.5, 0.5, 2.0, 1.8]


def test_hlr_integrated_with_master_sheet_dxf(tmp_path: Path):
    plan_data = {
        "bounds_m": {"min_x": 0.0, "max_x": 4.0, "min_y": 0.0, "max_y": 3.5},
        "room_width_m": 4.0,
        "room_depth_m": 3.5,
        "items": [
            {
                "name": "Muro_Norte",
                "tag": "01_ARQ_MUROS",
                "is_structural": True,
                "bbox": {"min_x": 0.0, "max_x": 4.0, "min_y": 3.35, "max_y": 3.5},
                "segments_2d": [[0.0, 3.35, 4.0, 3.35], [4.0, 3.35, 4.0, 3.5], [4.0, 3.5, 0.0, 3.5], [0.0, 3.5, 0.0, 3.35]],
            }
        ],
    }

    # Section view with a direct SectionPlane payload where stairs at d=2.5 m sit behind a solid opaque wall at d=0.8 m
    section_view = {
        "view_type": "section_plane",
        "label": "CORTE A-A'",
        "plane_orientation": "horizontal",
        "cut_coord_m": 1.6,
        "span_m": 4.0,
        "height_m": 2.6,
        "u_min": 0.0,
        "u_max": 4.0,
        "v_min": 0.0,
        "v_max": 2.6,
        "cut_segments_2d": [
            [0.0, 0.0, 0.15, 0.0],
            [0.15, 0.0, 0.15, 2.6],
            [0.15, 2.6, 0.0, 2.6],
            [0.0, 2.6, 0.0, 0.0],
        ],
        "occluder_triangles": [
            [0.15, 0.0, 0.8, 3.85, 0.0, 0.8, 3.85, 2.6, 0.8],
            [0.15, 0.0, 0.8, 3.85, 2.6, 0.8, 0.15, 2.6, 0.8],
        ],
        "background_segments_3d": [
            # Hidden staircase steps behind wall (d=2.5 m) -> should be 100% eliminated by HLR
            [0.5, 0.2, 2.5, 1.5, 0.2, 2.5, "A-MOBILIARIO"],
            [0.5, 0.4, 2.5, 1.5, 0.4, 2.5, "A-MOBILIARIO"],
            [0.5, 0.6, 2.5, 1.5, 0.6, 2.5, "A-MOBILIARIO"],
            # Visible foreground shelf (d=0.3 m) -> should remain
            [1.0, 1.2, 0.3, 2.4, 1.2, 0.3, "A-MOBILIARIO"],
        ],
    }

    cleaned = apply_hlr_to_view_data(section_view)
    assert cleaned["hlr_stats"]["hidden_removed"] == 3
    assert len(cleaned["background_segments_2d"]) == 1

    out_dxf = tmp_path / "hlr_master.dxf"
    res = build_master_project_dxf(
        plan_data=plan_data,
        sections=[section_view],
        elevations=[],
        dxf_path=out_dxf,
        project_name="TEST HLR CORTE LIMPIO",
    )
    assert out_dxf.exists()
    assert len(res["model_views"]) == 2

    doc = ezdxf.readfile(str(out_dxf))
    msp = doc.modelspace()
    # Confirm exactly 1 background furniture line was drawn for the section (not 4!)
    mob_lines = [e for e in msp.query("LINE") if e.dxf.layer == "A-MOBILIARIO"]
    assert len(mob_lines) == 1


# =============================================================================
# v1.6.0: DETAILED PARAMETRIC 3D FURNITURE & SMART SKP LIBRARY
# =============================================================================


def test_su_create_detailed_furniture_gamer_and_library_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    lib_dir = tmp_path / "Libreria_SKP"
    monkeypatch.setattr(
        srv,
        "settings",
        srv.Settings(
            sketchup_host="127.0.0.1",
            sketchup_port=9876,
            sketchup_timeout_sec=5.0,
            skp_library_dir=lib_dir,
            output_dir=tmp_path / "out",
            gemini_api_key="",
            gemini_image_model="gemini-nano-banana-3",
        ),
    )

    captured: list[tuple[str, dict[str, Any]]] = []

    def _fake_call(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        captured.append((method, params or {}))
        return {"ok": True, "name": (params or {}).get("name"), "furniture_type": (params or {}).get("furniture_type")}

    monkeypatch.setattr(srv.su, "call", _fake_call)

    raw = srv.su_create_detailed_furniture(
        furniture_type="gamer_desk",
        style="gamer",
        name="Setup_Gamer_Pro",
        x=0.5,
        y=2.2,
        width_m=1.80,
        depth_m=0.80,
        height_m=0.75,
        save_to_library=True,
    )
    data = json.loads(raw)
    assert data["ok"] is True
    assert len(captured) == 1
    method, payload = captured[0]
    assert method == "create_detailed_furniture"
    assert payload["furniture_type"] == "gamer_desk"
    assert payload["style"] == "gamer"
    expected_lib_path = str(lib_dir / "gamer_desk" / "setup_gamer_pro.skp")
    assert payload["save_to_library_path"] == expected_lib_path


def test_su_list_skp_library_smart_query_and_scoring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    lib_dir = tmp_path / "Libreria_SKP"
    (lib_dir / "sofa").mkdir(parents=True)
    (lib_dir / "gamer_desk").mkdir(parents=True)
    (lib_dir / "sofa" / "Sofa_Japandi_3P.skp").write_bytes(b"SKP" * 400)
    (lib_dir / "sofa" / "Sofa_Clasico_Capitoniado.skp").write_bytes(b"SKP" * 200)
    (lib_dir / "gamer_desk" / "Setup_Gamer_Dual_RGB.skp").write_bytes(b"SKP" * 500)

    monkeypatch.setattr(
        srv,
        "settings",
        srv.Settings(
            sketchup_host="127.0.0.1",
            sketchup_port=9876,
            sketchup_timeout_sec=5.0,
            skp_library_dir=lib_dir,
            output_dir=tmp_path / "out",
            gemini_api_key="",
            gemini_image_model="gemini-nano-banana-3",
        ),
    )

    res_sofa = json.loads(srv.su_list_skp_library(query="sofa japandi"))
    assert res_sofa["count"] == 2
    assert res_sofa["entries"][0]["name"] == "Sofa_Japandi_3P"
    assert res_sofa["entries"][0]["category"] == "sofa"
    assert res_sofa["entries"][0]["size_kb"] > 0
    assert res_sofa["entries"][0]["match_score"] == 2
    assert res_sofa["files"][0] == "sofa/Sofa_Japandi_3P.skp"

    res_gamer = json.loads(srv.su_list_skp_library(query="gamer rgb"))
    assert res_gamer["count"] == 1
    assert res_gamer["entries"][0]["name"] == "Setup_Gamer_Dual_RGB"

    res_all = json.loads(srv.su_list_skp_library())
    assert res_all["count"] == 3


# =============================================================================
# v1.7.0: RUBY BEHAVIORAL HARNESS — 9+ STYLES (INCL. GAMER) & FENG SHUI AUDITOR
# =============================================================================


@pytest.mark.skipif(shutil.which("ruby") is None, reason="ruby CLI not installed")
def test_ruby_furniture_studio_styles_and_feng_shui_auditor():
    repo_root = Path(__file__).resolve().parents[1]
    ruby_code = r"""
require_relative "sketchup_plugin/su_mcp_bridge/furniture_studio"
require_relative "sketchup_plugin/su_mcp_bridge/modeling_pro"

# 1. Verify FurnitureStudio style palettes include all core styles + Gamer
required_styles = %w[minimalista japandi japones clasico contemporaneo industrial nordico wabi_sabi boho_calido gamer]
missing_styles = required_styles - InteriorCadMcp::FurnitureStudio::STYLE_PALETTES.keys
raise "Missing styles: #{missing_styles.inspect}" unless missing_styles.empty?
raise "Gamer LED must be cyan/neon" unless InteriorCadMcp::FurnitureStudio::STYLE_PALETTES['gamer'][:led] == '#00F0FF'

# 2. Verify automated Feng Shui auditor detects all 4 classic rules
module Sketchup
  class Group; end
  class ComponentInstance; end
end
LayerMock = Struct.new(:name)
PtMock = Struct.new(:x, :y, :z)
BBoxMock = Struct.new(:min, :max) do
  def empty?; false; end
end
class EntityMock < Sketchup::Group
  attr_reader :name, :layer, :bounds, :persistent_id
  def initialize(name, tag, x0, y0, z0, x1, y1, z1)
    @name = name; @layer = LayerMock.new(tag); @persistent_id = object_id
    @bounds = BBoxMock.new(PtMock.new(x0,y0,z0), PtMock.new(x1,y1,z1))
  end
  def hidden?; false; end
end
ModelMock = Struct.new(:active_entities)
class Harness
  include InteriorCadMcp::ModelingPro
  attr_reader :model
  def initialize(ents); @model = ModelMock.new(ents); end
  def to_m(v); v.to_f; end
end

ents = [
  EntityMock.new("Muro_Norte", "01_ARQ_MUROS", 0.0, 3.85, 0.0, 4.0, 4.0, 2.6),
  EntityMock.new("Puerta_Ingreso", "01_ARQ_VANOS", 1.5, 0.0, 0.0, 2.4, 0.15, 2.1),
  # Floating bed center x=1.95 aligned directly with door x=1.95 AND far from north wall (no wall backing)
  EntityMock.new("Cama_Principal", "02_MOBILIARIO", 1.2, 1.6, 0.0, 2.7, 3.2, 0.55),
  # Mirror facing bed across x overlap
  EntityMock.new("Espejo_Vestidor", "02_MOBILIARIO", 1.4, 3.75, 0.4, 2.5, 3.82, 1.9),
  # Obstacle blocking door entry (< 0.75 m from door center 1.95, 0.075)
  EntityMock.new("Zapatera_Entrada", "02_MOBILIARIO", 1.75, 0.25, 0.0, 2.25, 0.55, 0.70),
]

res = Harness.new(ents).cmd_audit_ergonomics_collisions({"min_walkway_m" => 0.80, "audit_feng_shui" => true})
fs = res[:feng_shui]
raise "Expected feng_shui hash" unless fs.is_a?(Hash)
rules = fs[:findings].map { |f| f[:rule] }
%w[posicion_de_mando alineacion_puerta_cama flujo_chi_ingreso espejo_frente_a_cama].each do |r|
  raise "Expected Feng Shui rule #{r}, got #{rules.inspect}" unless rules.include?(r)
end
raise "Expected score < 100" unless fs[:score] < 100
raise "Expected non-empty recommendations" if fs[:recommendations].empty?
puts "RUBY_V170_OK"
"""
    proc = subprocess.run(["ruby", "-e", ruby_code], cwd=repo_root, capture_output=True, text=True, check=True)
    assert "RUBY_V170_OK" in proc.stdout
