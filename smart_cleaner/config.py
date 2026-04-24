from __future__ import annotations

from dataclasses import dataclass, asdict, field
from pathlib import Path
import json
import os

CONFIG_FILENAME = "smart_cleaner_config.json"


def _expand(path: str) -> str:
    return os.path.expandvars(os.path.expanduser(path))


@dataclass
class AppConfig:
    scan_roots: list[str]
    protected_paths: list[str]
    junk_extensions: list[str]
    junk_path_keywords: list[str]
    cache_cleanup_paths: list[str]
    ignore_file_patterns: list[str] = field(default_factory=list)
    bulk_delete_dir_patterns: list[str] = field(default_factory=list)
    system_app_scan_paths: list[str] = field(default_factory=list)
    min_size_mb: int = 20
    min_days_unused: int = 30
    size_only_min_days_unused: int = 14
    min_file_days_unused: int = 30
    app_unused_days_threshold: int = 30
    app_min_size_mb: int = 500
    min_score: int = 40
    cleanup_min_age_days: int = 2
    cleanup_scan_entire_disk: bool = True
    cleanup_dir_keywords: list[str] = field(default_factory=list)
    cleanup_extra_junk_extensions: list[str] = field(default_factory=list)
    max_files: int = 0
    scan_entire_disk: bool = True



def default_config() -> AppConfig:
    user = _expand("%USERPROFILE%")
    local = _expand("%LOCALAPPDATA%")
    temp = _expand("%TEMP%")

    scan_roots = [f"{letter}:\\"
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ"
        if os.path.exists(f"{letter}:\\")
    ]

    protected = [
        "C:\\Windows",
        "C:\\Program Files",
        "C:\\Program Files (x86)",
        "C:\\ProgramData",
        f"{user}\\AppData\\Roaming\\Microsoft",
    ]

    cache_paths = [
        temp,
        f"{local}\\Temp",
        f"{local}\\pip\\Cache",
        f"{local}\\NVIDIA\\DXCache",
        f"{local}\\NVIDIA\\GLCache",
        f"{local}\\Google\\Chrome\\User Data\\Default\\Cache",
        f"{local}\\Microsoft\\Edge\\User Data\\Default\\Cache",
    ]

    return AppConfig(
        scan_roots=scan_roots,
        protected_paths=protected,
        junk_extensions=[
            ".tmp",
            ".temp",
            ".log",
            ".old",
            ".bak",
            ".dmp",
            ".cache",
        ],
        junk_path_keywords=[
            "\\temp\\",
            "\\cache\\",
            "\\__pycache__\\",
            "\\npm-cache\\",
            "\\thumbnails\\",
            "\\crashdumps\\",
        ],
        cache_cleanup_paths=cache_paths,
        ignore_file_patterns=[
            "*.sys",
            "*/pagefile.sys",
            "*/hiberfil.sys",
            "*/swapfile.sys",
        ],
        bulk_delete_dir_patterns=[
            "*/unity/*/library",
            "*/__pycache__",
        ],
        system_app_scan_paths=[
            "C:\\Program Files",
            "C:\\Program Files (x86)",
        ],
        cleanup_scan_entire_disk=True,
        cleanup_dir_keywords=[
            "cache",
            "temp",
            "tmp",
            "__pycache__",
            "npm-cache",
            "thumbnails",
            "crashdumps",
            "shadercache",
        ],
        cleanup_extra_junk_extensions=[
            ".etl",
            ".mdmp",
            ".hdmp",
            ".gid",
            ".chk",
        ],
    )



def load_or_create_config(config_path: str | Path | None = None) -> AppConfig:
    path = Path(config_path or CONFIG_FILENAME)
    if not path.exists():
        cfg = default_config()
        path.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
        return cfg

    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    cfg = default_config()
    merged = asdict(cfg)
    merged.update(raw)
    return AppConfig(**merged)
