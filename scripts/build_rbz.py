"""Build an official installable SketchUp Extension `.rbz` archive for Interior CAD MCP Bridge.

Usage:
    python scripts/build_rbz.py
Output:
    dist/interior_cad_mcp_bridge_v<version>.rbz
Install in SketchUp 2025 via: Extensions > Extension Manager > Install Extension.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path


def build_rbz(repo_root: Path | None = None, output_dir: Path | None = None) -> Path:
    root = (repo_root or Path(__file__).resolve().parents[1]).resolve()
    plugin_dir = root / "sketchup_plugin"
    entry_rb = plugin_dir / "su_mcp_bridge.rb"
    sub_dir = plugin_dir / "su_mcp_bridge"
    if not entry_rb.exists() or not sub_dir.is_dir():
        raise FileNotFoundError(f"SketchUp plugin files missing under {plugin_dir}")

    m = re.search(r"EXTENSION_VERSION\s*=\s*['\"]([^'\"]+)['\"]", entry_rb.read_text(encoding="utf-8"))
    version = m.group(1) if m else "1.0.0"

    dist = (output_dir or (root / "dist")).resolve()
    dist.mkdir(parents=True, exist_ok=True)
    rbz_path = dist / f"interior_cad_mcp_bridge_v{version}.rbz"

    with zipfile.ZipFile(rbz_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(entry_rb, arcname="su_mcp_bridge.rb")
        for rb in sorted(sub_dir.rglob("*.rb")):
            rel = rb.relative_to(plugin_dir).as_posix()
            zf.write(rb, arcname=rel)

    return rbz_path


if __name__ == "__main__":
    out = build_rbz()
    print(f"Built SketchUp Extension archive: {out}")
