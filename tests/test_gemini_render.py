"""Tests for Gemini interior render prompt builder and validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from interior_cad_mcp.gemini_render import (
    GeminiRenderer,
    RenderError,
    build_interior_render_prompt,
)


def test_build_interior_render_prompt_includes_geometry_lock():
    prompt = build_interior_render_prompt(
        instructions="Piso de madera roble claro, sofa lino beige y luz calida",
        style="japandi",
        lighting="golden hour afternoon light",
        preserve_geometry=True,
    )
    assert "CRITICAL GEOMETRY LOCK" in prompt
    assert "japandi" in prompt
    assert "Piso de madera roble claro" in prompt


def test_renderer_requires_api_key(tmp_path: Path):
    dummy_img = tmp_path / "view.png"
    dummy_img.write_bytes(b"fake")
    renderer = GeminiRenderer(api_key="")
    with pytest.raises(RenderError, match="GEMINI_API_KEY"):
        renderer.render_from_viewport(
            viewport_image_path=dummy_img,
            instructions="modern kitchen",
            output_path=tmp_path / "out.png",
        )
