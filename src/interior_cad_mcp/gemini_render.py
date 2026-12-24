"""Photorealistic interior post-rendering via Google Gemini Image API (Nano Banana)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image


class RenderError(RuntimeError):
    """Raised when Gemini image rendering fails or is misconfigured."""


def build_interior_render_prompt(
    instructions: str,
    style: str = "modern contemporary warm minimalism",
    lighting: str = "soft natural daylight with subtle warm architectural accent lighting",
    camera_notes: str = "architectural interior photography, 24mm tilt-shift lens, vertical lines straight, crisp textures",
    preserve_geometry: bool = True,
) -> str:
    """Build a structured architectural rendering prompt that locks SketchUp geometry."""
    guardrail = (
        "CRITICAL GEOMETRY LOCK: Treat the first input image as the exact 3D SketchUp "
        "architectural perspective. Preserve the exact camera angle, room proportions, "
        "wall positions, ceiling height, door/window openings, and furniture placement. "
        "Do NOT move walls, change room layout, or alter camera perspective. "
        if preserve_geometry
        else ""
    )
    return (
        f"{guardrail}"
        "Transform the SketchUp viewport screenshot into an ultra-photorealistic "
        "architectural interior photograph.\n"
        f"- Design style: {style}\n"
        f"- Lighting & atmosphere: {lighting}\n"
        f"- Camera & optics: {camera_notes}\n"
        f"- Specific client instructions: {instructions}\n"
        "- Rendering quality: physically believable global illumination, soft contact shadows, "
        "realistic wood grain, fabric weave, matte plaster, brushed metal, subtle reflections, "
        "no SketchUp edge lines, no cartoon outlines, no watermarks or text."
    )


class GeminiRenderer:
    def __init__(self, api_key: str, model: str = "gemini-nano-banana-3") -> None:
        self.api_key = api_key
        self.model = model

    def render_from_viewport(
        self,
        viewport_image_path: Path,
        instructions: str,
        output_path: Path,
        style: str = "modern contemporary warm minimalism",
        lighting: str = "soft natural daylight with warm indirect LED accents",
        reference_images: list[Path] | None = None,
        preserve_geometry: bool = True,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise RenderError(
                "GEMINI_API_KEY is not set. Create a free/paid API key in Google AI Studio "
                "(https://aistudio.google.com/apikey) and set GEMINI_API_KEY in mcp_config.json."
            )
        if not viewport_image_path.is_file():
            raise RenderError(f"Viewport image not found: {viewport_image_path}")

        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise RenderError(
                "google-genai package is not installed. Run: pip install google-genai"
            ) from exc

        prompt = build_interior_render_prompt(
            instructions=instructions,
            style=style,
            lighting=lighting,
            preserve_geometry=preserve_geometry,
        )

        contents: list[Any] = [prompt, Image.open(viewport_image_path)]
        loaded_refs: list[str] = []
        for ref_path in reference_images or []:
            if ref_path.is_file():
                contents.append(Image.open(ref_path))
                loaded_refs.append(str(ref_path))

        client = genai.Client(api_key=self.api_key)
        response = client.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                response_modalities=["TEXT", "IMAGE"],
            ),
        )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        saved_image = False
        notes: list[str] = []

        for candidate in getattr(response, "candidates", []) or []:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", []) or []:
                if getattr(part, "text", None):
                    notes.append(part.text)
                inline = getattr(part, "inline_data", None)
                if inline and getattr(inline, "data", None) and not saved_image:
                    output_path.write_bytes(inline.data)
                    saved_image = True

        if not saved_image:
            raise RenderError(
                f"Model '{self.model}' returned no image data. Notes: {' '.join(notes)[:300]}"
            )

        return {
            "output_path": str(output_path),
            "model": self.model,
            "source_viewport": str(viewport_image_path),
            "reference_images_used": loaded_refs,
            "prompt_used": prompt,
            "model_notes": " ".join(notes).strip(),
            "rendered_at": datetime.now().isoformat(timespec="seconds"),
        }
