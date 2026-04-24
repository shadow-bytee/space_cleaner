from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SCAN_REPORT = BASE_DIR / "reports" / "deletion_suggestions.json"



def run_cli(args: list[str]) -> int:
    cmd = [sys.executable, "disc_scanner.py", *args]
    print(f"\n>>> {' '.join(cmd)}\n")
    return subprocess.call(cmd, cwd=BASE_DIR)



def print_header() -> None:
    print("=" * 58)
    print(" Smart Disk Cleaner Launcher")
    print("=" * 58)
    print("1. Сканировать диск и создать отчет")
    print("2. Очистить кэш/временные/мусор (dry-run, полный проход)")
    print("3. Очистить кэш/временные/мусор (реальное удаление, полный проход)")
    print("4. Применить план удаления (dry-run)")
    print("5. Применить план удаления (реальное удаление)")
    print("6. Отметить топ-N файлов в плане (selected=true)")
    print("0. Выход")



def mark_top_selected(top_n: int) -> None:
    if not SCAN_REPORT.exists():
        print(f"Отчет не найден: {SCAN_REPORT}")
        print("Сначала запустите сканирование (пункт 1).")
        return

    data = json.loads(SCAN_REPORT.read_text(encoding="utf-8"))
    candidates = data.get("candidates", [])
    if not candidates:
        print("В отчете нет кандидатов.")
        return

    for item in candidates:
        item["selected"] = False

    for item in candidates[:top_n]:
        item["selected"] = True

    SCAN_REPORT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Отмечено selected=true для первых {min(top_n, len(candidates))} файлов.")



def pause() -> None:
    input("\nНажмите Enter, чтобы продолжить...")



def main() -> int:
    while True:
        print_header()
        try:
            choice = input("\nВыберите действие: ").strip()
        except EOFError:
            return 0

        if choice == "1":
            run_cli(["scan", "--top", "500"])
            print(f"\nОтчеты: {BASE_DIR / 'reports'}")
            pause()
        elif choice == "2":
            run_cli(["clean-cache"])
            pause()
        elif choice == "3":
            confirm = input("Подтвердите реальную очистку кэша (yes/no): ").strip().lower()
            if confirm == "yes":
                run_cli(["clean-cache", "--execute"])
            else:
                print("Отменено.")
            pause()
        elif choice == "4":
            run_cli(["apply-plan", "--plan", str(SCAN_REPORT)])
            pause()
        elif choice == "5":
            confirm = input("Подтвердите реальное удаление по плану (yes/no): ").strip().lower()
            if confirm == "yes":
                run_cli(["apply-plan", "--plan", str(SCAN_REPORT), "--execute"])
            else:
                print("Отменено.")
            pause()
        elif choice == "6":
            value = input("Сколько первых файлов отметить? (например 30): ").strip()
            try:
                n = int(value)
                if n <= 0:
                    raise ValueError
            except ValueError:
                print("Введите положительное число.")
                pause()
                continue

            mark_top_selected(n)
            pause()
        elif choice == "0":
            return 0
        else:
            print("Неизвестный пункт меню.")
            pause()


if __name__ == "__main__":
    raise SystemExit(main())
