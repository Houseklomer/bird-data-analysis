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

## 本地查看雁类数据概览

前端使用 Vue 3 和 Vite，后端使用 Python。以下命令均在仓库根目录运行。请先在 `bird-data` 环境中安装 `requirements.txt` 的依赖，并确保本机 `config.json` 的 `database` 连接参数指向已建表的 PostgreSQL 数据库。请勿提交数据库凭据。

**首次准备前端**（Windows，已验证 Node.js 24）。安装 Node.js 后，运行以下命令安装前端依赖并生成 `frontend/dist/`。依赖目录与构建结果不提交到 Git。

```powershell
conda run --no-capture-output -n bird-data npm.cmd --prefix frontend ci
conda run --no-capture-output -n bird-data npm.cmd --prefix frontend run build
```

**日常启动**只需一条命令。

```powershell
conda run --no-capture-output -n bird-data python backend/app.py
```

打开 [雁类数据概览](http://127.0.0.1:8000/)，点击“刷新数据”可重新查询。按 Ctrl+C 停止服务。

页面通过 `GET /api/summary` 只读查询各物种的入库行数。GPS 定位包含缺坐标的记录，停留事件包含全部停留类型，物种观测按 eBird 和 GBIF 各自的记录计数，不跨平台去重。

### 修改 Vue 页面

保持 Python 服务运行，在另一个终端启动 Vite。

```powershell
conda run --no-capture-output -n bird-data npm.cmd --prefix frontend run dev
```

打开 [开发预览](http://127.0.0.1:5173/)，保存 Vue 文件后可直接看到变化。Vite 会把 `/api` 请求转发给 8000 端口的 Python 服务。修改完成后重新运行上面的 `run build` 命令，刷新 8000 端口的页面即可看到新版。若依赖清单发生变化，先重新运行 `ci`。

## 项目文件

```text
bird-data-analysis/
├── backend/
│   ├── app.py              # 本地网页和只读统计接口
│   ├── settings.py         # 读取配置并提供路径变量
│   └── list_data_files.py  # 测试占位代码，列出 CSV 和 TXT 数据文件
├── frontend/
│   ├── index.html          # 网页入口
│   ├── package.json        # 前端依赖和运行命令
│   ├── vite.config.js      # Vue 插件和开发代理
│   └── src/
│       ├── main.js         # 挂载 Vue 应用
│       ├── App.vue         # 概览页面和统计查询
│       ├── style.css       # 页面样式
│       └── components/
│           └── SummaryTable.vue  # 物种统计表格
├── config.json             # 数据目录和本地数据库配置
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
