# Smart Disk Cleaner

Проект для умного сканирования диска и безопасной очистки кэша/мусора.

## Возможности
- Умное сканирование с приоритетом удаления (score)
- Эвристики: размер, возраст, cache/temp пути, мусорные расширения, вероятные дубликаты
- Расширенная очистка `clean-cache`: базовые cache-папки + полный проход по дискам (`scan_roots`) с поиском временных, cache и junk файлов
- Экран прогресса с обновлением раз в секунду: отдельный прогресс этапа + общий прогресс, ETA, скорость, текущий путь
- Ускоренная проверка дубликатов (параллельное хеширование в несколько потоков)
- Отдельный файл-предложение на удаление:
  - `reports/deletion_suggestions.txt`
  - `reports/deletion_suggestions.json`
- Безопасный режим по умолчанию (`dry-run`)

## Запуск
```powershell
python disc_scanner.py scan
python disc_scanner.py clean-cache
python disc_scanner.py clean-cache --execute
python disc_scanner.py clean-cache --basic-only
python disc_scanner.py apply-plan --plan reports/deletion_suggestions.json
python disc_scanner.py apply-plan --plan reports/deletion_suggestions.json --execute
```

## Как удалять по плану
1. Открой `reports/deletion_suggestions.json`
2. Для нужных файлов выставь `"selected": true`
3. Запусти `apply-plan --execute`

## Конфиг
При первом запуске автоматически создается `smart_cleaner_config.json`.
В нем можно менять:
- `scan_roots` - что сканировать
- `scan_entire_disk` - `true` = сканировать без лимита по количеству файлов
- `protected_paths` - что никогда не трогать
- `cache_cleanup_paths` - папки для очистки кэша
- `cleanup_scan_entire_disk` - включать ли полный проход `clean-cache` по `scan_roots`
- `cleanup_dir_keywords` - имена/префиксы папок, которые считать cache/temp-похожими при глубокой очистке
- `cleanup_extra_junk_extensions` - дополнительные расширения для удаления в режиме очистки
- `ignore_file_patterns` - маски файлов, которые не предлагать к удалению (например `*.sys`)
- `bulk_delete_dir_patterns` - маски папок-кэшей, которые предлагать удалять целиком (например Unity `Library`, `__pycache__`)
- `system_app_scan_paths` - пути для анализа установленных приложений (например `Program Files`), которые предлагаются к удалению через деинсталлятор
- пороги `min_score`, `min_size_mb`, `min_days_unused`
- `size_only_min_days_unused` - если файл попадает только из-за размера, он должен не использоваться минимум N дней (по умолчанию 14)
- `min_file_days_unused` - минимальный возраст для обычных файлов (по умолчанию 30 дней; для cache/junk действует мягче)
- `app_unused_days_threshold` - через сколько дней неактивности предлагать удаление приложения целиком
- `app_min_size_mb` - минимальный размер папки приложения для такого предложения
- `max_files` - лимит файлов (используется только если `scan_entire_disk=false`)

Примечание: кандидаты типа `application_uninstall` не удаляются автоматически через `apply-plan` — для них выводится счетчик ручных действий, удаляй такие приложения через штатный деинсталлятор.
