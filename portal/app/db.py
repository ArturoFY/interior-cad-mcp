"""SQLite persistence layer for Client 3D Showcase Portal (v2.0.0)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class PortalDB:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _ensure_column(self, conn: sqlite3.Connection, table: str, col: str, ddl: str) -> None:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS studio_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    studio_name TEXT NOT NULL DEFAULT 'ATELIER 3D STUDIO',
                    tagline TEXT NOT NULL DEFAULT 'Arquitectura & Diseno Interior 3D',
                    accent_color TEXT NOT NULL DEFAULT '#B57A22',
                    whatsapp_number TEXT NOT NULL DEFAULT '',
                    logo_filename TEXT NOT NULL DEFAULT '',
                    admin_password_hash TEXT NOT NULL DEFAULT '',
                    admin_name TEXT NOT NULL DEFAULT 'Administrador',
                    admin_email TEXT NOT NULL DEFAULT '',
                    session_version INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS projects (
                    slug TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    client_name TEXT NOT NULL DEFAULT '',
                    client_phone TEXT NOT NULL DEFAULT '',
                    location TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    access_pin_hash TEXT NOT NULL DEFAULT '',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    show_budget INTEGER NOT NULL DEFAULT 0,
                    show_melamine INTEGER NOT NULL DEFAULT 0,
                    approval_status TEXT NOT NULL DEFAULT 'pending',
                    manifest_json TEXT NOT NULL DEFAULT '{}',
                    web_overrides_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_slug TEXT NOT NULL REFERENCES projects(slug) ON DELETE CASCADE,
                    author_name TEXT NOT NULL,
                    section TEXT NOT NULL DEFAULT 'General',
                    message TEXT NOT NULL,
                    resolved INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                """
            )
            # Safe idempotent migrations for existing VPS SQLite databases
            self._ensure_column(conn, "studio_settings", "admin_password_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "studio_settings", "admin_name", "TEXT NOT NULL DEFAULT 'Administrador'")
            self._ensure_column(conn, "studio_settings", "admin_email", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "studio_settings", "session_version", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(conn, "projects", "client_phone", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "projects", "web_overrides_json", "TEXT NOT NULL DEFAULT '{}'")

            now = _utc_now()
            conn.execute(
                """
                INSERT OR IGNORE INTO studio_settings (id, studio_name, tagline, accent_color, whatsapp_number, logo_filename, updated_at)
                VALUES (1, 'ATELIER 3D STUDIO', 'Arquitectura & Diseno Interior 3D', '#B57A22', '', '', ?)
                """,
                (now,),
            )

    # --- Studio Branding & Admin Account ---
    def get_branding(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM studio_settings WHERE id = 1").fetchone()
            return dict(row) if row else {}

    def get_admin_account(self) -> dict[str, Any]:
        b = self.get_branding()
        return {
            "admin_name": b.get("admin_name") or "Administrador",
            "admin_email": b.get("admin_email") or "",
            "has_custom_password": bool(b.get("admin_password_hash")),
            "session_version": int(b.get("session_version") or 1),
            "admin_password_hash": b.get("admin_password_hash") or "",
        }

    def update_admin_account(
        self,
        admin_name: str | None = None,
        admin_email: str | None = None,
        admin_password_hash: str | None = None,
        bump_session_version: bool = False,
    ) -> dict[str, Any]:
        cur = self.get_branding()
        new_sv = int(cur.get("session_version") or 1) + (1 if bump_session_version else 0)
        new_vals = {
            "admin_name": (admin_name if admin_name is not None else cur.get("admin_name") or "Administrador").strip()[:80] or "Administrador",
            "admin_email": (admin_email if admin_email is not None else cur.get("admin_email") or "").strip()[:120],
            "admin_password_hash": admin_password_hash if admin_password_hash is not None else (cur.get("admin_password_hash") or ""),
            "session_version": new_sv,
            "updated_at": _utc_now(),
        }
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE studio_settings
                SET admin_name=:admin_name, admin_email=:admin_email,
                    admin_password_hash=:admin_password_hash, session_version=:session_version,
                    updated_at=:updated_at
                WHERE id = 1
                """,
                new_vals,
            )
        return self.get_admin_account()

    def update_branding(
        self,
        studio_name: str | None = None,
        tagline: str | None = None,
        accent_color: str | None = None,
        whatsapp_number: str | None = None,
        logo_filename: str | None = None,
    ) -> dict[str, Any]:
        cur = self.get_branding()
        new_vals = {
            "studio_name": (studio_name if studio_name is not None else cur["studio_name"]).strip()[:60] or "ATELIER 3D STUDIO",
            "tagline": (tagline if tagline is not None else cur["tagline"]).strip()[:120],
            "accent_color": (accent_color if accent_color is not None else cur["accent_color"]).strip()[:16] or "#B57A22",
            "whatsapp_number": (whatsapp_number if whatsapp_number is not None else cur["whatsapp_number"]).strip()[:30],
            "logo_filename": (logo_filename if logo_filename is not None else cur["logo_filename"]).strip()[:120],
            "updated_at": _utc_now(),
        }
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE studio_settings
                SET studio_name=:studio_name, tagline=:tagline, accent_color=:accent_color,
                    whatsapp_number=:whatsapp_number, logo_filename=:logo_filename, updated_at=:updated_at
                WHERE id = 1
                """,
                new_vals,
            )
        return self.get_branding()

    # --- Projects ---
    def upsert_project(
        self,
        slug: str,
        title: str,
        client_name: str,
        location: str,
        description: str,
        manifest: dict[str, Any],
        access_pin_hash: str | None = None,
        show_budget: bool | None = None,
        show_melamine: bool | None = None,
        client_phone: str | None = None,
        overwrite_web_edits: bool = False,
    ) -> dict[str, Any]:
        now = _utc_now()
        existing = self.get_project(slug)

        if existing:
            overrides = {} if overwrite_web_edits else (existing.get("web_overrides") or {})
            eff_title = existing["title"] if overrides.get("title") else title
            eff_client = existing["client_name"] if overrides.get("client_name") else client_name
            eff_phone = existing.get("client_phone", "") if (overrides.get("client_phone") or client_phone is None) else client_phone
            eff_loc = existing["location"] if overrides.get("location") else location
            eff_desc = existing["description"] if overrides.get("description") else description

            # Preserve Day/Night pairing (scene/mode/label/floor) edited in /admin for renders with matching filenames!
            if overrides.get("renders") and manifest.get("renders"):
                old_by_fn = {
                    str(r.get("filename")): r
                    for r in ((existing.get("manifest") or {}).get("renders") or [])
                    if r.get("filename")
                }
                merged_renders = []
                for nr in manifest["renders"]:
                    fn = str(nr.get("filename") or "")
                    if fn in old_by_fn:
                        prev = old_by_fn[fn]
                        merged = dict(nr)
                        for mk in ("label", "scene", "mode", "floor", "room"):
                            if prev.get(mk):
                                merged[mk] = prev[mk]
                        merged_renders.append(merged)
                    else:
                        merged_renders.append(nr)
                manifest = dict(manifest)
                manifest["renders"] = merged_renders

            pin_val = existing["access_pin_hash"] if access_pin_hash is None else access_pin_hash
            sb_val = existing["show_budget"] if show_budget is None else int(bool(show_budget))
            sm_val = existing["show_melamine"] if show_melamine is None else int(bool(show_melamine))
            m_json = json.dumps(manifest, ensure_ascii=False)
            ov_json = json.dumps(overrides, ensure_ascii=False)
            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE projects
                    SET title=?, client_name=?, client_phone=?, location=?, description=?,
                        access_pin_hash=?, show_budget=?, show_melamine=?, manifest_json=?,
                        web_overrides_json=?, updated_at=?
                    WHERE slug=?
                    """,
                    (eff_title, eff_client, eff_phone, eff_loc, eff_desc, pin_val, sb_val, sm_val, m_json, ov_json, now, slug),
                )
        else:
            m_json = json.dumps(manifest, ensure_ascii=False)
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO projects (
                        slug, title, client_name, client_phone, location, description, access_pin_hash,
                        is_active, show_budget, show_melamine, approval_status, manifest_json,
                        web_overrides_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, 'pending', ?, '{}', ?, ?)
                    """,
                    (
                        slug,
                        title,
                        client_name,
                        (client_phone or "").strip()[:30],
                        location,
                        description,
                        access_pin_hash or "",
                        int(bool(show_budget)) if show_budget is not None else 0,
                        int(bool(show_melamine)) if show_melamine is not None else 0,
                        m_json,
                        now,
                        now,
                    ),
                )
        return self.get_project(slug)  # type: ignore[return-value]

    def get_project(self, slug: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["manifest"] = json.loads(d.get("manifest_json") or "{}")
            d["web_overrides"] = json.loads(d.get("web_overrides_json") or "{}")
            return d

    def list_active_projects_for_lookup(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT slug, title, client_name, access_pin_hash FROM projects WHERE is_active = 1 ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["manifest"] = json.loads(d.get("manifest_json") or "{}")
                d["web_overrides"] = json.loads(d.get("web_overrides_json") or "{}")
                d["has_pin"] = bool(d.get("access_pin_hash"))
                c_row = conn.execute(
                    "SELECT COUNT(*) AS total, SUM(CASE WHEN resolved=0 THEN 1 ELSE 0 END) AS open_cnt FROM comments WHERE project_slug = ?",
                    (d["slug"],),
                ).fetchone()
                d["comments_total"] = int(c_row["total"] or 0)
                d["comments_open"] = int(c_row["open_cnt"] or 0)
                d.pop("access_pin_hash", None)
                d.pop("manifest_json", None)
                d.pop("web_overrides_json", None)
                out.append(d)
            return out

    def update_project_flags(
        self,
        slug: str,
        updates: dict[str, Any],
        mark_web_overrides: bool = True,
    ) -> dict[str, Any] | None:
        allowed = {
            "title",
            "client_name",
            "client_phone",
            "location",
            "description",
            "is_active",
            "show_budget",
            "show_melamine",
            "access_pin_hash",
            "approval_status",
        }
        clean = {k: v for k, v in updates.items() if k in allowed}
        if not clean:
            return self.get_project(slug)

        if mark_web_overrides:
            proj = self.get_project(slug)
            if proj:
                ov = dict(proj.get("web_overrides") or {})
                for ok_key in ("title", "client_name", "client_phone", "location", "description"):
                    if ok_key in clean:
                        ov[ok_key] = True
                clean["web_overrides_json"] = json.dumps(ov, ensure_ascii=False)

        clean["updated_at"] = _utc_now()
        set_clause = ", ".join(f"{k}=?" for k in clean)
        vals = list(clean.values()) + [slug]
        with self._connect() as conn:
            conn.execute(f"UPDATE projects SET {set_clause} WHERE slug=?", vals)
        return self.get_project(slug)

    def update_project_manifest(
        self,
        slug: str,
        manifest: dict[str, Any],
        mark_renders_override: bool = False,
    ) -> dict[str, Any] | None:
        m_json = json.dumps(manifest, ensure_ascii=False)
        now = _utc_now()
        proj = self.get_project(slug)
        if not proj:
            return None
        ov = dict(proj.get("web_overrides") or {})
        if mark_renders_override:
            ov["renders"] = True
        ov_json = json.dumps(ov, ensure_ascii=False)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE projects SET manifest_json=?, web_overrides_json=?, updated_at=? WHERE slug=?",
                (m_json, ov_json, now, slug),
            )
            if cur.rowcount == 0:
                return None
        return self.get_project(slug)

    def delete_project(self, slug: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE slug = ?", (slug,))
            return cur.rowcount > 0

    # --- Comments & Approval ---
    def add_comment(self, slug: str, author_name: str, section: str, message: str) -> dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO comments (project_slug, author_name, section, message, resolved, created_at) VALUES (?, ?, ?, ?, 0, ?)",
                (slug, author_name.strip()[:80], section.strip()[:40], message.strip()[:1200], now),
            )
            cid = cur.lastrowid
            row = conn.execute("SELECT * FROM comments WHERE id = ?", (cid,)).fetchone()
            return dict(row)

    def list_comments(self, slug: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if slug:
                rows = conn.execute("SELECT * FROM comments WHERE project_slug = ? ORDER BY id DESC", (slug,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM comments ORDER BY resolved ASC, id DESC LIMIT 200").fetchall()
            return [dict(r) for r in rows]

    def set_comment_resolved(self, comment_id: int, resolved: bool) -> bool:
        with self._connect() as conn:
            cur = conn.execute("UPDATE comments SET resolved = ? WHERE id = ?", (int(bool(resolved)), comment_id))
            return cur.rowcount > 0
