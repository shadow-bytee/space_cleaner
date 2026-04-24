from __future__ import annotations

from pathlib import Path
import json
import os
import shutil
import time

from .config import AppConfig


def _is_under(path: str, maybe_parent: str) -> bool:
    p = os.path.normcase(os.path.normpath(path))
    parent = os.path.normcase(os.path.normpath(maybe_parent))
    return p == parent or p.startswith(parent + os.sep)


def _is_protected(path: str, cfg: AppConfig) -> bool:
    return any(_is_under(path, protected) for protected in cfg.protected_paths)


def _is_cache_like_dir(path: str, cfg: AppConfig) -> bool:
    lower_path = os.path.normpath(path).replace("/", "\\").lower()
    parts = [part.lower() for part in Path(path).parts if part]
    keywords = {kw.lower() for kw in cfg.cleanup_dir_keywords}
    if not keywords:
        keywords = {"cache", "temp", "tmp", "__pycache__"}

    for part in parts:
        if part in keywords:
            return True
        for kw in keywords:
            if part.startswith(f"{kw}-") or part.startswith(f"{kw}_"):
                return True

    return any(k.lower() in lower_path for k in cfg.junk_path_keywords)


def _should_delete_file(path: str, cfg: AppConfig, now: float, min_age_seconds: int) -> bool:
    try:
        st = os.stat(path)
    except OSError:
        return False

    if (now - st.st_mtime) < min_age_seconds:
        return False

    lower_path = path.lower()
    ext = Path(path).suffix.lower()
    basename = os.path.basename(path).lower()
    junk_ext = {e.lower() for e in (cfg.junk_extensions + cfg.cleanup_extra_junk_extensions)}
    direct_junk_name = basename in {"thumbs.db", ".ds_store", "desktop.ini"}
    path_has_junk_keyword = any(k.lower() in lower_path for k in cfg.junk_path_keywords)
    inside_cache_like_dir = _is_cache_like_dir(os.path.dirname(path), cfg)
    has_junk_ext = ext in junk_ext
    return has_junk_ext or path_has_junk_keyword or inside_cache_like_dir or direct_junk_name


def _clean_roots(
    cfg: AppConfig,
    roots: list[str],
    execute: bool,
    min_age_seconds: int,
    skip_under_roots: list[str] | None = None,
) -> dict:
    deleted_files = 0
    deleted_dirs = 0
    freed_bytes = 0
    skipped = 0
    errors = 0
    scanned_files = 0
    now = time.time()
    skip_under_roots = [p for p in (skip_under_roots or []) if p]

    for target in roots:
        if not target or not os.path.exists(target):
            continue

        for root, dirs, files in os.walk(target, topdown=False):
            if _is_protected(root, cfg):
                skipped += 1
                continue
            if any(_is_under(root, s) for s in skip_under_roots):
                continue

            for name in files:
                path = os.path.join(root, name)
                scanned_files += 1

                if _is_protected(path, cfg):
                    skipped += 1
                    continue
                if any(_is_under(path, s) for s in skip_under_roots):
                    continue
                if not _should_delete_file(path, cfg, now, min_age_seconds):
                    continue

                try:
                    st = os.stat(path)
                    if execute:
                        os.remove(path)
                    deleted_files += 1
                    freed_bytes += st.st_size
                except (PermissionError, FileNotFoundError, OSError):
                    errors += 1

            for name in dirs:
                path = os.path.join(root, name)
                if _is_protected(path, cfg):
                    skipped += 1
                    continue
                if any(_is_under(path, s) for s in skip_under_roots):
                    continue
                if not _is_cache_like_dir(path, cfg):
                    continue

                try:
                    if not os.listdir(path):
                        if execute:
                            os.rmdir(path)
                        deleted_dirs += 1
                except (PermissionError, FileNotFoundError, OSError):
                    errors += 1

    return {
        "deleted_files": deleted_files,
        "deleted_dirs": deleted_dirs,
        "freed_bytes": freed_bytes,
        "skipped": skipped,
        "errors": errors,
        "scanned_files": scanned_files,
    }


def clean_cache_paths(cfg: AppConfig, execute: bool = False, full_disk_scan: bool = True) -> dict:
    min_age_seconds = cfg.cleanup_min_age_days * 86400
    base = _clean_roots(
        cfg=cfg,
        roots=cfg.cache_cleanup_paths,
        execute=execute,
        min_age_seconds=min_age_seconds,
    )

    deep = {
        "deleted_files": 0,
        "deleted_dirs": 0,
        "freed_bytes": 0,
        "skipped": 0,
        "errors": 0,
        "scanned_files": 0,
    }
    if full_disk_scan and cfg.cleanup_scan_entire_disk:
        deep = _clean_roots(
            cfg=cfg,
            roots=cfg.scan_roots,
            execute=execute,
            min_age_seconds=min_age_seconds,
            skip_under_roots=cfg.cache_cleanup_paths,
        )

    return {
        "execute": execute,
        "full_disk_scan": bool(full_disk_scan and cfg.cleanup_scan_entire_disk),
        "deleted_files": base["deleted_files"] + deep["deleted_files"],
        "deleted_dirs": base["deleted_dirs"] + deep["deleted_dirs"],
        "freed_mb": round((base["freed_bytes"] + deep["freed_bytes"]) / (1024 * 1024), 2),
        "skipped": base["skipped"] + deep["skipped"],
        "errors": base["errors"] + deep["errors"],
        "scanned_files": base["scanned_files"] + deep["scanned_files"],
        "base_cleanup": base,
        "deep_cleanup": deep,
    }


def apply_plan(plan_path: str | Path, execute: bool = False) -> dict:
    path = Path(plan_path)
    if not path.exists():
        raise FileNotFoundError(f"План не найден: {path}")

    data = json.loads(path.read_text(encoding="utf-8-sig"))
    candidates = data.get("candidates", [])

    removed = 0
    freed_bytes = 0
    missing = 0
    errors = 0
    manual_only = 0

    def get_path_size(target: str, target_type: str) -> int:
        if target_type in {"directory", "application"}:
            total = 0
            for root, _, files in os.walk(target):
                for name in files:
                    file_path = os.path.join(root, name)
                    try:
                        total += os.path.getsize(file_path)
                    except OSError:
                        continue
            return total
        return os.path.getsize(target)

    for item in candidates:
        if not item.get("selected", False):
            continue
        target_path = item.get("path")
        target_type = item.get("target_type", "file")
        if not target_path:
            continue
        if target_type == "application_uninstall":
            manual_only += 1
            continue

        try:
            size = get_path_size(target_path, target_type)
        except OSError:
            size = 0

        if execute:
            try:
                if target_type in {"directory", "application"}:
                    shutil.rmtree(target_path)
                else:
                    os.remove(target_path)
                removed += 1
                freed_bytes += size
            except FileNotFoundError:
                missing += 1
            except OSError:
                errors += 1
        else:
            removed += 1
            freed_bytes += size

    return {
        "execute": execute,
        "selected_for_delete": removed,
        "manual_only": manual_only,
        "freed_mb": round(freed_bytes / (1024 * 1024), 2),
        "missing": missing,
        "errors": errors,
    }
