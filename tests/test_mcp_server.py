"""Smoke test verifying MCP server v1.7.0 loads cleanly and exposes exact 44 lean consolidated tools."""

from __future__ import annotations

import asyncio

from interior_cad_mcp.server import mcp


def test_mcp_server_registers_all_v170_tools():
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}

    expected = {
        # SketchUp 2025 + Modeling Pro + Detailed Furniture Studio + LayOut HLR + Multi-Instance (33 tools)
        "su_ping",
        "su_get_model_info",
        "su_list_entities",
        "su_get_selection",
        "su_inspect_model_deep",
        "su_manage_tag",
        "su_save_model",
        "su_create_room_shell",
        "su_create_wall",
        "su_cut_opening",
        "su_create_box_furniture",
        "su_create_detailed_furniture",
        "su_create_profile_extrusion",
        "su_solid_boolean_or_niche",
        "su_edit_group_interior",
        "su_transform_entity",
        "su_clear_non_structural",
        "su_list_skp_library",
        "su_place_skp_component",
        "su_save_entity_to_library",
        "su_apply_material",
        "su_create_scene_camera",
        "su_capture_viewport",
        "su_extract_2d_view",
        "su_manage_section_plane",
        "su_audit_ergonomics_collisions",
        "su_compute_takeoff_boq",
        "su_dimensions_3d",
        "su_export_cad",
        "su_build_3d_from_external_plan",
        "su_delete_entity",
        "su_undo",
        "su_run_ruby",
        # AutoCAD 2024 Multi-Sheet, External CAD, Visual QA & Melamine/Budget (9 tools)
        "acad_status",
        "acad_dxf_utility",
        "acad_build_master_project_dwg",
        "acad_build_2d_plan_from_sketchup",
        "acad_build_2d_elevation_from_sketchup",
        "acad_live_action",
        "cad_parse_external_plan",
        "acad_visual_qa_sheet",
        "cad_melamine_cutlist_and_budget",
        # Google Gemini Image API (1 unified tool)
        "render_interior_gemini",
        # Client 3D Showcase Portal Publisher (1 unified tool)
        "cad_publish_client_portal",
    }
    missing = expected - names
    extra = names - expected
    assert not missing, f"Missing MCP tools: {missing}"
    assert not extra, f"Unexpected MCP tools: {extra}"
    assert len(names) == 44
