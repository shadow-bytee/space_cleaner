from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
import fnmatch
import hashlib
import os
import shutil
import time

from .config import AppConfig


@dataclass
class TrashCandidate:
    path: str
    size_mb: float
    days_unused: int
    score: int
    reasons: list[str]
    target_type: str = "file"
    selected: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ScanStats:
    scanned_files: int
    selected_candidates: int
    total_candidate_size_mb: float
    skipped_paths: int
    errors: int


@dataclass
class ProgressEvent:
    phase: str
    processed: int
    total: int | None
    current_path: str = ""
    processed_bytes: int = 0
    total_bytes: int | None = None


@dataclass
class FileEntry:
    path: str
    size: int
    atime: float



def _normalize(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))



def _is_under(path: str, maybe_parent: str) -> bool:
    p = _normalize(path)
    parent = _normalize(maybe_parent)
    return p == parent or p.startswith(parent + os.sep)



def _is_protected(path: str, cfg: AppConfig) -> bool:
    return any(_is_under(path, protected) for protected in cfg.protected_paths)



def _to_match_path(path: str) -> str:
    return os.path.normpath(path).replace("\\", "/").lower()



def _match_any(path: str, patterns: list[str]) -> bool:
    if not patterns:
        return False
    normalized = _to_match_path(path)
    return any(fnmatch.fnmatch(normalized, pattern.lower()) for pattern in patterns)



def _collect_dir_stats(root: str, cfg: AppConfig) -> tuple[int, int]:
    total_size = 0
    file_count = 0
    for sub_root, dirs, files in os.walk(root):
        if _is_protected(sub_root, cfg):
            dirs[:] = []
            continue

        dirs[:] = [d for d in dirs if not _is_protected(os.path.join(sub_root, d), cfg)]
        for name in files:
            path = os.path.join(sub_root, name)
            if _is_protected(path, cfg):
                continue
            try:
                total_size += os.path.getsize(path)
                file_count += 1
            except OSError:
                continue
    return total_size, file_count



def _hash_head(path: str, bytes_to_read: int = 1024 * 1024) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        h.update(f.read(bytes_to_read))
    return h.hexdigest()



def _score(path: str, size_bytes: int, atime: float, is_duplicate: bool, cfg: AppConfig) -> tuple[int, int, list[str]]:
    reasons: list[str] = []
    score = 0

    size_mb = size_bytes / (1024 * 1024)
    days_unused = int((time.time() - atime) // 86400)

    size_points = int(size_mb // 50) * 10
    days_points = int(days_unused // 30) * 10
    score += size_points + days_points

    if size_points:
        reasons.append(f"большой размер ({size_mb:.1f} MB)")
    if days_points:
        reasons.append(f"не использовался {days_unused} дней")

    lower = path.lower()
    ext = Path(path).suffix.lower()
    if ext in cfg.junk_extensions:
        score += 20
        reasons.append(f"мусорное расширение {ext}")

    if any(k in lower for k in [kw.lower() for kw in cfg.junk_path_keywords]):
        score += 20
        reasons.append("расположен в cache/temp")

    if is_duplicate and size_bytes >= 1024 * 1024:
        score += 30
        reasons.append("вероятный дубликат")

    return score, days_unused, reasons



def _estimate_total_bytes(scan_roots: list[str]) -> int:
    total = 0
    seen_anchors: set[str] = set()
    for root in scan_roots:
        anchor = Path(root).anchor.upper()
        if not anchor or anchor in seen_anchors:
            continue
        seen_anchors.add(anchor)
        try:
            total += shutil.disk_usage(anchor).used
        except OSError:
            continue
    return total



def scan_candidates(
    cfg: AppConfig,
    progress_cb: Callable[[ProgressEvent], None] | None = None,
) -> tuple[list[TrashCandidate], ScanStats]:
    scanned = 0
    skipped = 0
    errors = 0
    candidates: list[TrashCandidate] = []
    size_buckets: dict[int, list[FileEntry]] = {}

    file_limit: int | None = None
    if not cfg.scan_entire_disk and cfg.max_files > 0:
        file_limit = cfg.max_files

    progress_interval = 1000
    total_bytes = _estimate_total_bytes(cfg.scan_roots)
    scanned_bytes = 0

    for root in cfg.scan_roots:
        if not os.path.exists(root):
            continue
        for current_root, dirs, files in os.walk(root):
            if _is_protected(current_root, cfg):
                skipped += 1
                dirs[:] = []
                continue

            dirs[:] = [d for d in dirs if not _is_protected(os.path.join(current_root, d), cfg)]

            # Directories matching these patterns are better removed as a whole.
            if _match_any(current_root, cfg.bulk_delete_dir_patterns):
                try:
                    dir_stat = os.stat(current_root)
                except OSError:
                    dir_stat = None

                dir_size, dir_files = _collect_dir_stats(current_root, cfg)
                scanned += dir_files
                scanned_bytes += dir_size

                if dir_stat and dir_size > 0:
                    score, days_unused, reasons = _score(current_root, dir_size, dir_stat.st_atime, False, cfg)
                    reasons.append("папка предложена к удалению целиком по шаблону")
                    candidates.append(
                        TrashCandidate(
                            path=current_root,
                            size_mb=round(dir_size / (1024 * 1024), 2),
                            days_unused=days_unused,
                            score=max(score, cfg.min_score),
                            reasons=reasons,
                            target_type="directory",
                        )
                    )

                dirs[:] = []
                continue

            for file_name in files:
                if file_limit is not None and scanned >= file_limit:
                    break

                path = os.path.join(current_root, file_name)
                if _is_protected(path, cfg):
                    skipped += 1
                    continue
                if _match_any(path, cfg.ignore_file_patterns):
                    skipped += 1
                    continue

                try:
                    stat = os.stat(path)
                except (PermissionError, FileNotFoundError, OSError):
                    errors += 1
                    continue

                scanned += 1
                scanned_bytes += stat.st_size
                size_buckets.setdefault(stat.st_size, []).append(
                    FileEntry(path=path, size=stat.st_size, atime=stat.st_atime)
                )

                if progress_cb and scanned % progress_interval == 0:
                    progress_cb(
                        ProgressEvent(
                            phase="scan",
                            processed=scanned,
                            total=file_limit,
                            current_path=path,
                            processed_bytes=scanned_bytes,
                            total_bytes=total_bytes if total_bytes > 0 else None,
                        )
                    )

            if file_limit is not None and scanned >= file_limit:
                break
        if file_limit is not None and scanned >= file_limit:
            break

    if progress_cb:
        progress_cb(
            ProgressEvent(
                phase="scan_done",
                processed=scanned,
                total=scanned if scanned > 0 else None,
                processed_bytes=scanned_bytes,
                total_bytes=total_bytes if total_bytes > 0 else None,
            )
        )

    duplicate_fingerprints: dict[tuple[int, str], int] = {}
    hash_cache: dict[str, str] = {}
    duplicate_groups = [entries for entries in size_buckets.values() if len(entries) >= 2]
    duplicate_hash_targets: list[FileEntry] = []
    for entries in duplicate_groups:
        for entry in entries[:15]:
            if entry.size >= 1024 * 1024:
                duplicate_hash_targets.append(entry)

    total_hash_targets = len(duplicate_hash_targets)
    if total_hash_targets > 0:
        workers = min(32, max(4, (os.cpu_count() or 4) * 2))

        def hash_target(entry: FileEntry) -> tuple[str, int, str] | None:
            try:
                return (entry.path, entry.size, _hash_head(entry.path))
            except OSError:
                return None

        completed = 0
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(hash_target, entry) for entry in duplicate_hash_targets]
            for fut in as_completed(futures):
                result = fut.result()
                completed += 1
                if result:
                    path, size, head = result
                    hash_cache[path] = head
                    duplicate_fingerprints[(size, head)] = duplicate_fingerprints.get((size, head), 0) + 1

                if progress_cb and completed % 200 == 0:
                    progress_cb(
                        ProgressEvent(
                            phase="duplicate",
                            processed=completed,
                            total=total_hash_targets,
                            current_path=result[0] if result else "",
                            processed_bytes=0,
                            total_bytes=None,
                        )
                    )

        if progress_cb:
            progress_cb(
                ProgressEvent(
                    phase="duplicate",
                    processed=total_hash_targets,
                    total=total_hash_targets,
                    current_path="",
                    processed_bytes=0,
                    total_bytes=None,
                )
            )

    analyzed = 0
    total_for_analysis = scanned if scanned > 0 else None
    analyzed_bytes = 0

    for same_size_entries in size_buckets.values():
        for entry in same_size_entries:
            path = entry.path
            size = entry.size
            atime = entry.atime

            dup_count = 1
            if len(same_size_entries) > 1 and size >= 1024 * 1024:
                head = hash_cache.get(path)
                if head is None:
                    try:
                        head = _hash_head(path)
                        hash_cache[path] = head
                    except OSError:
                        head = None
                if head is not None:
                    dup_count = duplicate_fingerprints.get((size, head), 1)

            score, days_unused, reasons = _score(path, size, atime, dup_count > 1, cfg)
            size_mb = size / (1024 * 1024)

            likely_junk = any(k in path.lower() for k in [kw.lower() for kw in cfg.junk_path_keywords])
            ext = Path(path).suffix.lower()
            direct_junk_signal = likely_junk or ext in cfg.junk_extensions
            tiny_file = size_mb < 1.0
            if _match_any(path, cfg.ignore_file_patterns):
                continue
            if (
                (score >= cfg.min_score and (not tiny_file or direct_junk_signal))
                or (size_mb >= cfg.min_size_mb and days_unused >= cfg.min_days_unused)
                or (direct_junk_signal and days_unused >= 7)
            ):
                candidates.append(
                    TrashCandidate(
                        path=path,
                        size_mb=round(size_mb, 2),
                        days_unused=days_unused,
                        score=score,
                        reasons=reasons or ["эвристика по размеру/возрасту"],
                        target_type="file",
                    )
                )

            analyzed += 1
            analyzed_bytes += size
            if progress_cb and analyzed % progress_interval == 0:
                progress_cb(
                    ProgressEvent(
                        phase="analyze",
                        processed=analyzed,
                        total=total_for_analysis,
                        current_path=path,
                        processed_bytes=analyzed_bytes,
                        total_bytes=scanned_bytes if scanned_bytes > 0 else None,
                    )
                )

    if progress_cb:
        progress_cb(
            ProgressEvent(
                phase="done",
                processed=analyzed,
                total=total_for_analysis,
                processed_bytes=analyzed_bytes,
                total_bytes=scanned_bytes if scanned_bytes > 0 else None,
            )
        )

    candidates.sort(key=lambda c: (c.score, c.size_mb), reverse=True)
    total_size = round(sum(c.size_mb for c in candidates), 2)
    stats = ScanStats(
        scanned_files=scanned,
        selected_candidates=len(candidates),
        total_candidate_size_mb=total_size,
        skipped_paths=skipped,
        errors=errors,
    )
    return candidates, stats
