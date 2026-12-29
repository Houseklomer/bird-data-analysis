"""集中读取项目配置，供后端代码引用。"""

import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"

with CONFIG_PATH.open(encoding="utf-8") as config_file:
    _config = json.load(config_file)

DATA_DIR = PROJECT_ROOT / _config["data_dir"]
DATABASE_CONFIG = _config.get("database")
