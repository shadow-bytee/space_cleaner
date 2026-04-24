from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

from smart_cleaner import (
    load_or_create_config,
    scan_candidates,
    ScanStats,
    write_reports,
    clean_cache_paths,
    apply_plan,
)



def _clear_screen() -> None:
    os.system("cls" if os.name == "nt" else "clear")



def _phase_label(phase: str) -> str:
    return {
        "scan": "Сканирование",
        "scan_done": "Сканирование",
        "duplicate": "Проверка дубликатов",
        "system_apps": "Анализ установленных приложений",
        "analyze": "Анализ",
        "done": "Анализ",
    }.get(phase, phase)



def _format_bytes(value: int) -> str:
    num = float(value)
    units = ["B", "KB", "MB", "GB", "TB"]
    for unit in units:
        if num < 1024.0 or unit == units[-1]:
            return f"{num:.2f} {unit}"
        num /= 1024.0
    return f"{num:.2f} TB"



def _format_eta(processed: float, total: float | None, elapsed: float) -> str:
    if not total or processed <= 0:
        return "расчет..."
    speed = processed / max(elapsed, 1e-6)
    if speed <= 0:
        return "расчет..."
    remain = max(0.0, (total - processed) / speed)
    total_sec = int(remain)
    hours = total_sec // 3600
    mins = (total_sec % 3600) // 60
    secs = total_sec % 60
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _format_elapsed(seconds: float) -> str:
    total_sec = int(max(0, seconds))
    hours = total_sec // 3600
    mins = (total_sec % 3600) // 60
    secs = total_sec % 60
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _build_bar(ratio: float, width: int = 40) -> str:
    r = min(1.0, max(0.0, ratio))
    done = int(r * width)
    return "#" * done + "-" * (width - done)


def _overall_ratio(phase: str, phase_ratio: float) -> float:
    p = min(1.0, max(0.0, phase_ratio))
    if phase in {"scan", "scan_done"}:
        return 0.65 * p
    if phase == "duplicate":
        return 0.65 + 0.12 * p
    if phase == "system_apps":
        return 0.77 + 0.10 * p
    if phase in {"analyze", "done"}:
        return 0.87 + 0.13 * p
    return p


def _eta_from_ratio(ratio: float, elapsed: float) -> str:
    r = min(0.999999, max(0.0, ratio))
    if r <= 0:
        return "расчет..."
    total_est = elapsed / r
    remain = max(0.0, total_est - elapsed)
    return _format_elapsed(remain)



def _render_dashboard(state: dict, started: float) -> None:
    phase = state.get("phase", "scan")
    files_processed = int(state.get("processed", 0))
    files_total = state.get("total")
    current_path = state.get("current_path", "")
    processed_bytes = int(state.get("processed_bytes", 0))
    total_bytes = state.get("total_bytes")

    elapsed = max(0.0, time.time() - started)
    bar_w = 40

    use_bytes = bool(total_bytes and total_bytes > 0)
    if use_bytes:
        phase_ratio = min(1.0, processed_bytes / total_bytes) if total_bytes else 0.0
        phase_bar = _build_bar(phase_ratio, bar_w)
        eta = _format_eta(float(processed_bytes), float(total_bytes), elapsed)
        speed_mb_s = (processed_bytes / max(elapsed, 1e-6)) / (1024 * 1024)
    else:
        phase_ratio = (min(1.0, files_processed / files_total) if files_total else 0.0)
        if files_total and files_total > 0:
            phase_bar = _build_bar(phase_ratio, bar_w)
        else:
            pos = int((elapsed * 3) % bar_w)
            arr = ["-"] * bar_w
            arr[pos] = "#"
            phase_bar = "".join(arr)
        eta = _format_eta(float(files_processed), float(files_total) if files_total else None, elapsed)
        speed_mb_s = 0.0

    overall = _overall_ratio(phase, phase_ratio if (files_processed > 0 or processed_bytes > 0) else 0.0)
    overall_bar = _build_bar(overall, bar_w)
    overall_eta = _eta_from_ratio(overall, elapsed)

    _clear_screen()
    print("Smart Disk Cleaner - Progress")
    print("=" * 64)
    print(f"Фаза: {_phase_label(phase)}")
    print(f"Общий прогресс: [{overall_bar}] {overall * 100:6.2f}%")
    print(f"Прогресс этапа: [{phase_bar}] {phase_ratio * 100:6.2f}%")

    if use_bytes:
        print(f"Данные: {_format_bytes(processed_bytes)} / {_format_bytes(total_bytes)}")
        print(f"Скорость: {speed_mb_s:,.2f} MB/s")
        print(f"Файлы (счетчик): {files_processed:,}")
    else:
        if files_total:
            print(f"Файлы: {files_processed:,} / {files_total:,}")
        else:
            print(f"Файлы: {files_processed:,}")
        print(f"Скорость: {files_processed / max(elapsed, 1e-6):,.1f} ф/с")

    print(f"Осталось (ETA этапа): {eta}")
    print(f"Осталось (ETA общее): {overall_eta}")
    print(f"Прошло: {_format_elapsed(elapsed)}")
    if current_path:
        print(f"Текущий путь: {current_path}")



def cmd_scan(args: argparse.Namespace) -> int:
    cfg = load_or_create_config(args.config)

    started = time.time()
    state = {
        "phase": "scan",
        "processed": 0,
        "total": None,
        "current_path": "",
        "processed_bytes": 0,
        "total_bytes": None,
    }
    last_render = {"ts": 0.0}

    def on_progress(event) -> None:
        state["phase"] = event.phase
        state["processed"] = event.processed
        state["total"] = event.total
        state["current_path"] = event.current_path
        state["processed_bytes"] = getattr(event, "processed_bytes", 0)
        state["total_bytes"] = getattr(event, "total_bytes", None)

        now = time.time()
        if event.phase in {"scan", "duplicate", "system_apps", "analyze"} and (now - last_render["ts"]) < 1.0:
            return
        last_render["ts"] = now
        _render_dashboard(state, started)

    candidates, stats = scan_candidates(cfg, progress_cb=on_progress)
    _render_dashboard(state, started)
    print()

    if args.top > 0:
        must_keep = [c for c in candidates if c.target_type in {"application", "application_uninstall"}]
        normal = [c for c in candidates if c.target_type not in {"application", "application_uninstall"}]
        keep_n = max(0, args.top - len(must_keep))
        candidates = must_keep + normal[:keep_n]

    report_stats = ScanStats(
        scanned_files=stats.scanned_files,
        selected_candidates=len(candidates),
        total_candidate_size_mb=round(sum(c.size_mb for c in candidates), 2),
        skipped_paths=stats.skipped_paths,
        errors=stats.errors,
    )
    json_report, txt_report = write_reports(candidates, report_stats, args.output_dir)

    print(f"Просканировано файлов: {stats.scanned_files}")
    print(f"Кандидатов к удалению: {len(candidates)}")
    print(
        "Потенциально можно освободить: "
        f"{report_stats.total_candidate_size_mb:.2f} MB "
        f"({report_stats.total_candidate_size_mb / 1024:.2f} GB)"
    )
    print(f"Отчет (JSON): {json_report}")
    print(f"Отчет (TXT):  {txt_report}")
    print("Подсказка: отметьте в JSON поле selected=true и запустите apply-plan.")
    return 0



def cmd_clean_cache(args: argparse.Namespace) -> int:
    cfg = load_or_create_config(args.config)
    result = clean_cache_paths(cfg, execute=args.execute, full_disk_scan=not args.basic_only)

    mode = "РЕАЛЬНОЕ удаление" if args.execute else "dry-run"
    print(f"Режим: {mode}")
    print(f"Полный проход по дискам: {'включен' if result['full_disk_scan'] else 'выключен'}")
    print(f"Просканировано файлов: {result['scanned_files']}")
    print(f"Файлов к удалению/удалено: {result['deleted_files']}")
    print(f"Пустых папок удалено: {result['deleted_dirs']}")
    print(f"Освобождено: {result['freed_mb']:.2f} MB ({result['freed_mb'] / 1024:.2f} GB)")
    print(f"Пропущено: {result['skipped']}, ошибок: {result['errors']}")
    print(
        "Детали: "
        f"базовая очистка файлов={result['base_cleanup']['deleted_files']}, "
        f"глубокая очистка файлов={result['deep_cleanup']['deleted_files']}"
    )
    return 0



def cmd_apply_plan(args: argparse.Namespace) -> int:
    result = apply_plan(args.plan, execute=args.execute)

    mode = "РЕАЛЬНОЕ удаление" if args.execute else "dry-run"
    print(f"Режим: {mode}")
    print(f"Выбрано файлов: {result['selected_for_delete']}")
    print(f"Требуют удаления через деинсталлятор: {result.get('manual_only', 0)}")
    print(
        "Потенциально/фактически освобождено: "
        f"{result['freed_mb']:.2f} MB ({result['freed_mb'] / 1024:.2f} GB)"
    )
    print(f"Не найдено: {result['missing']}, ошибок: {result['errors']}")
    return 0



def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Smart Disk Cleaner: умное сканирование и безопасная очистка мусора"
    )
    parser.add_argument(
        "--config",
        default="smart_cleaner_config.json",
        help="Путь к конфигу (создастся автоматически при первом запуске)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser("scan", help="Сканировать и собрать кандидатов на удаление")
    scan_parser.add_argument("--output-dir", default="reports", help="Папка для отчетов")
    scan_parser.add_argument("--top", type=int, default=500, help="Сколько топ-кандидатов сохранить")
    scan_parser.set_defaults(func=cmd_scan)

    clean_parser = subparsers.add_parser(
        "clean-cache",
        help="Очистить кеш, временные и мусорные файлы (включая полный проход по дискам)",
    )
    clean_parser.add_argument(
        "--execute",
        action="store_true",
        help="Включить реальное удаление (без флага выполняется dry-run)",
    )
    clean_parser.add_argument(
        "--basic-only",
        action="store_true",
        help="Только базовая очистка cache_cleanup_paths без полного прохода по scan_roots",
    )
    clean_parser.set_defaults(func=cmd_clean_cache)

    apply_parser = subparsers.add_parser(
        "apply-plan",
        help="Применить план удаления из JSON-отчета (где selected=true)",
    )
    apply_parser.add_argument("--plan", default=str(Path("reports") / "deletion_suggestions.json"))
    apply_parser.add_argument(
        "--execute",
        action="store_true",
        help="Включить реальное удаление (без флага выполняется dry-run)",
    )
    apply_parser.set_defaults(func=cmd_apply_plan)

    return parser



def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
