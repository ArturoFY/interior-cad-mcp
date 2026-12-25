"""Photorealistic interior post-rendering via Google Gemini Image API (Nano Banana)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import time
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


def build_relight_consistency_prompt(
    lighting_instructions: str,
    extra_instructions: str = "",
) -> str:
    """Build a strict relighting prompt that keeps 100% object & decor continuity with an anchor render."""
    extra = f"\n- Additional refinements: {extra_instructions}" if extra_instructions.strip() else ""
    return (
        "STRICT VISUAL CONTINUITY — RELIGHT ONLY: "
        "The first image is the already-approved photorealistic interior render of this exact room "
        "(and the optional second image is its SketchUp geometry reference). "
        "Keep EVERY physical object 100% IDENTICAL in shape, position, texture, and proportions: "
        "the exact same furniture, cushions, wood slat count & grain, coffee table books & vases, "
        "plant branches & leaves, curtains & folds, pendant fixture, flooring planks, and camera framing. "
        "Do NOT add, remove, reshape, or move ANY object or decor item.\n"
        "ONLY change the lighting, time of day, exterior view through the window, light fixtures "
        "(turning lamps/LED coves ON or OFF), and corresponding reflections/shadows:\n"
        f"- Target lighting & atmosphere: {lighting_instructions}{extra}\n"
        "- Output: ultra-photorealistic architectural photograph matching the exact camera of the anchor render."
    )


class GeminiRenderer:
    def __init__(self, api_key: str, model: str = "gemini-nano-banana-3") -> None:
        self.api_key = api_key
        self.model = model

    def _run_generation(
        self,
        prompt: str,
        images: list[Path],
        output_path: Path,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise RenderError(
                "GEMINI_API_KEY is not set. Create an API key in Google AI Studio "
                "(https://aistudio.google.com/apikey) and set GEMINI_API_KEY in mcp_config.json."
            )

        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise RenderError(
                "google-genai package is not installed. Run: pip install google-genai"
            ) from exc

        contents: list[Any] = [prompt]
        loaded: list[str] = []
        for img_path in images:
            if not img_path.is_file():
                raise RenderError(f"Input image not found: {img_path}")
            contents.append(Image.open(img_path))
            loaded.append(str(img_path))

        client = genai.Client(api_key=self.api_key)
        candidates_models = list(
            dict.fromkeys([self.model, "gemini-3.1-flash-image", "gemini-2.5-flash-image"])
        )
        response = None
        used_model = self.model
        last_err: Exception | None = None

        for model_name in candidates_models:
            for attempt in range(2):
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            response_modalities=["TEXT", "IMAGE"],
                        ),
                    )
                    used_model = model_name
                    break
                except Exception as exc:
                    last_err = exc
                    msg = str(exc)
                    if "503" in msg or "UNAVAILABLE" in msg:
                        time.sleep(2.0 * (attempt + 1))
                        continue
                    if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                        break
                    break
            if response is not None:
                break

        if response is None:
            err_txt = str(last_err or "unknown error")
            if "429" in err_txt or "RESOURCE_EXHAUSTED" in err_txt:
                raise RenderError(
                    f"Gemini API quota exceeded (429 RESOURCE_EXHAUSTED) across models {candidates_models}. "
                    "Enable billing/paid tier for image generation on your Google AI Studio API key, "
                    "or render via Antigravity's built-in Nano Banana image generator."
                ) from last_err
            raise RenderError(
                f"Gemini image generation failed across {candidates_models}: {err_txt[:400]}"
            ) from last_err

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
                f"Model '{used_model}' returned no image data. Notes: {' '.join(notes)[:300]}"
            )

        return {
            "output_path": str(output_path),
            "model": used_model,
            "input_images_used": loaded,
            "prompt_used": prompt,
            "model_notes": " ".join(notes).strip(),
            "rendered_at": datetime.now().isoformat(timespec="seconds"),
        }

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
        prompt = build_interior_render_prompt(
            instructions=instructions,
            style=style,
            lighting=lighting,
            preserve_geometry=preserve_geometry,
        )
        imgs = [viewport_image_path] + [p for p in (reference_images or []) if p.is_file()]
        res = self._run_generation(prompt=prompt, images=imgs, output_path=output_path)
        res["source_viewport"] = str(viewport_image_path)
        return res

    def relight_from_anchor(
        self,
        anchor_render_path: Path,
        lighting_instructions: str,
        output_path: Path,
        viewport_image_path: Path | None = None,
        extra_instructions: str = "",
    ) -> dict[str, Any]:
        """Re-render an approved render with new lighting/time-of-day while locking 100% of objects."""
        prompt = build_relight_consistency_prompt(
            lighting_instructions=lighting_instructions,
            extra_instructions=extra_instructions,
        )
        imgs = [anchor_render_path]
        if viewport_image_path and viewport_image_path.is_file():
            imgs.append(viewport_image_path)
        res = self._run_generation(prompt=prompt, images=imgs, output_path=output_path)
        res["anchor_render"] = str(anchor_render_path)
        return res
