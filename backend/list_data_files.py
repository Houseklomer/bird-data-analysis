"""测试代码:输出 data 目录下的 CSV 和 TXT 数据文件路径，不读取文件内容。"""

from settings import DATA_DIR, PROJECT_ROOT


def main() -> int:
    if not DATA_DIR.is_dir():
        print(f"未找到数据目录，请检查 config.json 中的 data_dir：{DATA_DIR}")
        return 1

    data_files = sorted(
        path
        for path in DATA_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in {".csv", ".txt"}
    )
    for path in data_files:
        print(path.relative_to(PROJECT_ROOT).as_posix())

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
