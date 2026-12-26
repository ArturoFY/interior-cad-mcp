"""Tests for v0.8.0 SketchUp 2025 3D Interior Pro modeling tools (Python payload + Ruby behavioral harness)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from interior_cad_mcp import server as srv


def test_v080_modeling_pro_tool_payloads(monkeypatch: pytest.MonkeyPatch):
    captured: list[tuple[str, dict[str, Any]]] = []

    def _fake_call(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        captured.append((method, params or {}))
        return {"ok": True, "method": method}

    monkeypatch.setattr(srv.su, "call", _fake_call)

    r1 = json.loads(
        srv.su_create_profile_extrusion(
            name="Zocalo_Sala",
            path_points_m=[[0, 0, 0], [4, 0, 0], [4, 3, 0]],
            profile_preset="zocalo",
            tag="03_CARPINTERIA",
            color_hex="#FFFFFF",
        )
    )
    assert r1["ok"] is True

    r2 = json.loads(
        srv.su_solid_boolean_or_niche(
            operation="recessed_niche",
            target_name="Muro_Norte",
            offset_m=1.2,
            width_m=0.9,
            height_m=0.45,
            sill_m=1.15,
            depth_m=0.10,
        )
    )
    assert r2["ok"] is True

    r3 = json.loads(
        srv.su_edit_group_interior(
            entity_name="Librero_Estudio",
            action="add_shelf",
            z_local_m=1.20,
            thickness_m=0.018,
            color_hex="#D9C3A8",
        )
    )
    assert r3["ok"] is True

    r4 = json.loads(
        srv.su_manage_section_plane(
            action="create",
            name="Corte_AA",
            symbol="A",
            orientation="horizontal",
            coord_m=1.80,
        )
    )
    assert r4["ok"] is True

    r5 = json.loads(srv.su_audit_ergonomics_collisions(min_walkway_m=0.80))
    assert r5["ok"] is True

    methods = [m for m, _ in captured]
    assert methods == [
        "create_profile_extrusion",
        "solid_boolean_or_niche",
        "edit_group_interior",
        "manage_section_plane",
        "audit_ergonomics_collisions",
    ]


@pytest.mark.skipif(shutil.which("ruby") is None, reason="ruby CLI not installed")
def test_ruby_modeling_pro_ergonomics_behavioral():
    repo_root = Path(__file__).resolve().parents[1]
    ruby_code = r"""
require_relative "sketchup_plugin/su_mcp_bridge/modeling_pro"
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
  EntityMock.new("Sofa_Principal", "02_MOBILIARIO", 0.5, 2.0, 0.0, 2.5, 2.9, 0.85),
  EntityMock.new("Mesa_Centro", "02_MOBILIARIO", 0.9, 1.15, 0.0, 2.1, 1.65, 0.42),
  EntityMock.new("Poltrona_Choca", "02_MOBILIARIO", 2.2, 2.1, 0.0, 3.0, 2.8, 0.80),
  EntityMock.new("Comoda_Estrecha", "02_MOBILIARIO", 0.8, 0.1, 0.0, 2.2, 0.65, 0.80),
  EntityMock.new("Silla_Flotante", "02_MOBILIARIO", 3.5, 0.5, 0.40, 4.0, 1.0, 1.20),
]
res = Harness.new(ents).cmd_audit_ergonomics_collisions({"min_walkway_m" => 0.80})
raise "Expected FAIL" unless res[:status] == "FAIL"
raise "Expected 1 collision" unless res[:collisions_count] == 1
raise "Expected 1 tight clearance" unless res[:tight_clearances_count] == 1
raise "Expected 1 floating item" unless res[:floating_items_count] == 1
puts "OK"
"""
    proc = subprocess.run(["ruby", "-e", ruby_code], cwd=repo_root, capture_output=True, text=True, check=True)
    assert "OK" in proc.stdout
