from __future__ import annotations

from pathlib import Path
import json
from typing import Iterable

from .scanner import TrashCandidate, ScanStats



def write_reports(
    candidates: Iterable[TrashCandidate],
    stats: ScanStats,
    output_dir: str | Path = "reports",
) -> tuple[Path, Path]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    json_path = out / "deletion_suggestions.json"
    txt_path = out / "deletion_suggestions.txt"

    data = {
        "stats": {
            "scanned_files": stats.scanned_files,
            "selected_candidates": stats.selected_candidates,
            "total_candidate_size_mb": stats.total_candidate_size_mb,
            "total_candidate_size_gb": round(stats.total_candidate_size_mb / 1024, 2),
            "skipped_paths": stats.skipped_paths,
            "errors": stats.errors,
        },
        "candidates": [c.to_dict() for c in candidates],
    }
    json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "Smart Cleaner - Предложения на удаление",
        "=" * 54,
        f"Просканировано файлов: {stats.scanned_files}",
        f"Кандидатов: {stats.selected_candidates}",
        f"Потенциально освободится: {stats.total_candidate_size_mb:.2f} MB ({stats.total_candidate_size_mb / 1024:.2f} GB)",
        f"Пропущено защищенных путей: {stats.skipped_paths}",
        f"Ошибок доступа: {stats.errors}",
        "",
        f"APP (удаление папки приложения): {sum(1 for c in candidates if c.target_type == 'application')}",
        f"UNIN (удаление через деинсталлятор): {sum(1 for c in candidates if c.target_type == 'application_uninstall')}",
        "",
        "Топ-кандидаты:",
    ]

    for i, c in enumerate(candidates, start=1):
        reason_text = "; ".join(c.reasons)
        if c.target_type == "directory":
            kind = "DIR "
        elif c.target_type == "application":
            kind = "APP "
        elif c.target_type == "application_uninstall":
            kind = "UNIN"
        else:
            kind = "FILE"
        lines.append(
            f"{i:03}. {kind} | score={c.score:3d} | {c.size_mb:8.2f} MB | {c.days_unused:4d} дней | {c.path}"
        )
        lines.append(f"     причины: {reason_text}")

    txt_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, txt_path
