"""AutoCAD 2024 Windows COM connector + cross-platform ezdxf 2D plan builder."""

from __future__ import annotations

import platform
from pathlib import Path
from typing import Any

import ezdxf

# Standard interior architecture CAD layers (ACI color index, lineweight in 1/100 mm)
INTERIOR_LAYERS: dict[str, dict[str, Any]] = {
    "A-MUROS": {"color": 7, "lineweight": 35, "description": "Muros estructurales y perimetrales"},
    "A-MUROS-BAJOS": {"color": 8, "lineweight": 25, "description": "Tabiques y muros bajos"},
    "A-PUERTAS-VENTANAS": {"color": 4, "lineweight": 18, "description": "Vanos, carpintería de puertas y ventanas"},
    "A-MOBILIARIO": {"color": 3, "lineweight": 15, "description": "Mobiliario fijo y móvil"},
    "A-CARPINTERIA": {"color": 30, "lineweight": 18, "description": "Detalles de melamina, closets y cocina"},
    "A-ILUMINACION": {"color": 2, "lineweight": 13, "description": "Luminarias, interruptores y circuitos"},
    "A-COTAS": {"color": 1, "lineweight": 13, "description": "Acotado general y parcial"},
    "A-TEXTO": {"color": 7, "lineweight": 15, "description": "Nombres de ambientes y notas técnicas"},
    "A-EJES": {"color": 9, "lineweight": 9, "description": "Ejes constructivos"},
    "A-HATCH": {"color": 253, "lineweight": 9, "description": "Sombreados de pisos y muros"},
    "A-DETALLES": {"color": 5, "lineweight": 20, "description": "Llamados de detalle y cortes"},
}


class AutoCADError(RuntimeError):
    """Raised when AutoCAD COM or DXF operations fail."""


class AutoCADClient:
    """Bridges to live AutoCAD 2024 on Windows (COM) and headless DXF files via ezdxf."""

    def _get_com_app(self) -> Any:
        if platform.system() != "Windows":
            raise AutoCADError(
                "Live AutoCAD COM automation requires Windows with AutoCAD 2024 installed. "
                "Use DXF tools (ezdxf) on non-Windows environments."
            )
        try:
            import win32com.client  # type: ignore[import-not-found]
        except ImportError as exc:
            raise AutoCADError(
                "pywin32 is not installed. Run: pip install pywin32"
            ) from exc

        try:
            return win32com.client.GetActiveObject("AutoCAD.Application")
        except Exception:
            try:
                app = win32com.client.Dispatch("AutoCAD.Application")
                app.Visible = True
                return app
            except Exception as exc:
                raise AutoCADError(
                    f"Could not connect to AutoCAD 2024 COM server: {exc}"
                ) from exc

    def status(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "platform": platform.system(),
            "ezdxf_available": True,
            "live_autocad_connected": False,
        }
        if platform.system() == "Windows":
            try:
                app = self._get_com_app()
                info["live_autocad_connected"] = True
                info["autocad_version"] = getattr(app, "Version", "unknown")
                doc = app.ActiveDocument
                info["active_document"] = getattr(doc, "Name", "")
            except Exception as exc:
                info["com_note"] = str(exc)
        else:
            info["com_note"] = "Headless DXF mode active (non-Windows host)."
        return info

    def setup_layers_dxf(self, dxf_path: Path) -> dict[str, Any]:
        dxf_path.parent.mkdir(parents=True, exist_ok=True)
        if dxf_path.exists():
            doc = ezdxf.readfile(str(dxf_path))
        else:
            doc = ezdxf.new("R2018", setup=True)
            doc.header["$INSUNITS"] = 6  # Meters

        created = []
        for name, spec in INTERIOR_LAYERS.items():
            if name not in doc.layers:
                doc.layers.add(
                    name=name,
                    color=spec["color"],
                    lineweight=spec["lineweight"],
                )
                created.append(name)
        doc.saveas(str(dxf_path))
        return {
            "dxf_path": str(dxf_path),
            "layers_created": created,
            "total_standard_layers": len(INTERIOR_LAYERS),
        }

    def add_plan_elements_dxf(
        self,
        dxf_path: Path,
        rectangles: list[dict[str, Any]] | None = None,
        lines: list[dict[str, Any]] | None = None,
        labels: list[dict[str, Any]] | None = None,
        dimensions: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Author 2D interior plan geometry, room labels, and aligned dimensions into DXF."""
        self.setup_layers_dxf(dxf_path)
        doc = ezdxf.readfile(str(dxf_path))
        msp = doc.modelspace()

        counts = {"rectangles": 0, "lines": 0, "labels": 0, "dimensions": 0}

        for rect in rectangles or []:
            x = float(rect["x"])
            y = float(rect["y"])
            w = float(rect["width"])
            d = float(rect["depth"])
            layer = rect.get("layer", "A-MOBILIARIO")
            if layer not in doc.layers:
                doc.layers.add(layer)
            pts = [(x, y), (x + w, y), (x + w, y + d), (x, y + d), (x, y)]
            msp.add_lwpolyline(pts, dxfattribs={"layer": layer})
            counts["rectangles"] += 1

        for ln in lines or []:
            layer = ln.get("layer", "A-MUROS")
            if layer not in doc.layers:
                doc.layers.add(layer)
            msp.add_line(
                (float(ln["x1"]), float(ln["y1"])),
                (float(ln["x2"]), float(ln["y2"])),
                dxfattribs={"layer": layer},
            )
            counts["lines"] += 1

        for lbl in labels or []:
            layer = lbl.get("layer", "A-TEXTO")
            if layer not in doc.layers:
                doc.layers.add(layer)
            height = float(lbl.get("height", 0.18))
            t = msp.add_text(
                str(lbl["text"]),
                height=height,
                dxfattribs={"layer": layer},
            )
            t.set_placement((float(lbl["x"]), float(lbl["y"])))
            counts["labels"] += 1

        for dim in dimensions or []:
            layer = dim.get("layer", "A-COTAS")
            if layer not in doc.layers:
                doc.layers.add(layer)
            p1 = (float(dim["x1"]), float(dim["y1"]))
            p2 = (float(dim["x2"]), float(dim["y2"]))
            dist = float(dim.get("offset", 0.45))
            d_ent = msp.add_aligned_dim(
                p1=p1,
                p2=p2,
                distance=dist,
                dxfattribs={"layer": layer},
            )
            d_ent.render()
            counts["dimensions"] += 1

        doc.saveas(str(dxf_path))
        return {"dxf_path": str(dxf_path), "added": counts}

    def open_dxf_in_autocad(self, dxf_path: Path) -> dict[str, Any]:
        if not dxf_path.exists():
            raise AutoCADError(f"DXF file not found: {dxf_path}")
        app = self._get_com_app()
        doc = app.Documents.Open(str(dxf_path.resolve()))
        doc.SendCommand("_.ZOOM _E ")
        return {
            "opened_in_autocad": True,
            "document_name": doc.Name,
            "path": str(dxf_path.resolve()),
        }

    def setup_layers_live(self) -> dict[str, Any]:
        app = self._get_com_app()
        doc = app.ActiveDocument
        created = []
        for name, spec in INTERIOR_LAYERS.items():
            try:
                layer = doc.Layers.Add(name)
                layer.color = int(spec["color"])
                created.append(name)
            except Exception:
                pass
        return {"active_document": doc.Name, "layers_configured": created}

    def send_command_live(self, command: str) -> dict[str, Any]:
        app = self._get_com_app()
        doc = app.ActiveDocument
        cmd = command if command.endswith((" ", "\n")) else f"{command}\n"
        doc.SendCommand(cmd)
        return {"active_document": doc.Name, "sent": command}
