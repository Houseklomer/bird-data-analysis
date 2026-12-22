# 鸟类数据分析

整理鸟类观测和个体追踪数据，提供数据格式样例与 Python 后端代码。

## 获取项目

先安装 Git 和 Git LFS，再执行：

```shell
git lfs install
git clone https://github.com/Houseklomer/bird-data-analysis.git
cd bird-data-analysis
```

`data/` 使用 Git LFS 管理。如果克隆后看到的是 LFS 指针而非完整数据，在仓库根目录执行 `git lfs pull`。

## 项目文件

```text
bird-data-analysis/
├── backend/
│   ├── settings.py         # 读取配置并提供路径变量
│   └── list_data_files.py  # 测试占位代码，列出 CSV 和 TXT 数据文件
├── config.json             # 数据目录配置
├── data/
│   ├── ebird/
│   ├── Ecological Informatics/
│   ├── gbif/
│   ├── movebank/
│   └── data_formats.json   # 各文件的真实样例记录
├── requirements.txt        # pip 依赖
└── README.md
```

## 配置文件

仓库根目录的 `config.json` 指定数据目录：

```json
{
  "data_dir": "data"
}
```

`data_dir` 使用相对于配置文件所在目录的路径，默认读取仓库中的 `data/`。更换数据目录时修改此项即可。

## settings.py

`backend/settings.py` 集中读取配置，并提供：

| 变量 | 含义 |
| --- | --- |
| `PROJECT_ROOT` | 仓库根目录 |
| `CONFIG_PATH` | 根目录的 `config.json` 路径 |
| `DATA_DIR` | 由 `data_dir` 配置计算出的数据目录 |

直接运行的后端脚本可以这样引用：

```python
from settings import DATA_DIR
```

路径根据 `settings.py` 的位置计算，不受终端当前目录影响。修改配置后重新运行脚本即可生效。

## 数据文件

`data/` 中共有 12 个 CSV/TXT 数据文件，按数据源和物种分目录保存。

| 数据源 | 文件数 | 实际分隔符 | 字段数 |
| --- | --- | --- | --- |
| `ebird` | 3 个 TXT | 制表符 | 53，含末尾空列 |
| `Ecological Informatics` | 1 个 CSV | 逗号 | 8 |
| `gbif` | 3 个 CSV | 制表符 | 50 |
| `movebank` | 5 个 CSV | 逗号 | 13、16 或 27 |

读取时应以实际分隔符和各文件表头为准。Movebank 不同研究的数据字段可能不同。

`data/data_formats.json` 按数据源分组，逐一记录这 12 个文件，每项仅包含：

- `file`：相对于仓库根目录的文件路径。
- `sample_record`：该文件的第一条数据记录，字段名与原文件表头一致。

样例值保留为字符串，空单元格保留为空字符串。eBird 的末尾空列使用空字符串键名表示。

物种观测记录不等同于个体追踪记录；缺少鸟类个体标识时，不能直接拼接成同一只鸟的轨迹。
