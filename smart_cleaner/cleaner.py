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



def clean_cache_paths(cfg: AppConfig, execute: bool = False) -> dict:
    deleted_files = 0
    deleted_dirs = 0
    freed_bytes = 0
    skipped = 0
    errors = 0
    min_age = cfg.cleanup_min_age_days * 86400
    now = time.time()

    for target in cfg.cache_cleanup_paths:
        if not target or not os.path.exists(target):
            continue

        for root, dirs, files in os.walk(target, topdown=False):
            if _is_protected(root, cfg):
                skipped += 1
                continue

            for name in files:
                path = os.path.join(root, name)
                if _is_protected(path, cfg):
                    skipped += 1
                    continue

                try:
                    st = os.stat(path)
                    if (now - st.st_mtime) < min_age:
                        continue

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

                try:
                    if execute and not os.listdir(path):
                        os.rmdir(path)
                        deleted_dirs += 1
                except (PermissionError, FileNotFoundError, OSError):
                    errors += 1

    return {
        "execute": execute,
        "deleted_files": deleted_files,
        "deleted_dirs": deleted_dirs,
        "freed_mb": round(freed_bytes / (1024 * 1024), 2),
        "skipped": skipped,
        "errors": errors,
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
