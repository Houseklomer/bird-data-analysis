# 鸟类数据库表说明

项目库 `bird_data` 使用 PostgreSQL 和 PostGIS。本文说明当前建成的六张业务表，字段定义以 [raw_schema.sql](raw_schema.sql) 为准。

## 表和数据来源

| 表名 | 每行表示 | 来源或用途 |
| --- | --- | --- |
| `species` | 一个物种 | 提供白额雁、鸿雁和豆雁的统一物种编号 |
| `import_batches` | 一个导入文件的批次 | 记录文件来源、路径、校验值和导入行数 |
| `individuals` | 一个来源研究中的鸟类个体 | Movebank 和 Ecological Informatics |
| `tracking_points` | 一次 GPS 定位尝试 | Movebank |
| `observations` | 一条物种观测记录 | eBird 和 GBIF |
| `stopover_events` | 一只鸟在某一区域的一段停留 | Ecological Informatics |

```mermaid
erDiagram
    species ||--o{ individuals : "物种与个体"
    species ||--o{ observations : "物种与观测"
    individuals ||--o{ tracking_points : "个体与定位"
    individuals ||--o{ stopover_events : "个体与停留"
    import_batches ||--o{ tracking_points : "定位文件"
    import_batches ||--o{ observations : "观测文件"
    import_batches ||--o{ stopover_events : "停留文件"
```

## 重点字段

### `species` 物种

| 字段 | 类型 | 用途 |
| --- | --- | --- |
| `species_id` | `bigint` | 自动生成的主键，供个体表与观测表引用 |
| `scientific_name` | `text` | 唯一学名，用来匹配和查询物种 |
| `name_zh` | `text` | 中文名，用于页面展示 |

### `import_batches` 导入批次

| 字段 | 类型 | 用途 |
| --- | --- | --- |
| `batch_id` | `bigint` | 自动生成的主键，用于追溯记录所在文件 |
| `source_code` | `text` | 来源代号，取值为 `movebank`、`ecological_informatics`、`ebird` 或 `gbif` |
| `study_key` | `text` | 研究代号，Movebank 和 Ecological Informatics 批次必填 |
| `file_path`、`file_sha256` | `text` | 原文件相对路径和 SHA-256 校验值，`source_code` 与 `file_sha256` 的组合唯一 |
| `imported_at` | `timestamptz` | 批次入库时间 |
| `total_rows`、`loaded_rows`、`skipped_domestic` | `bigint` | 原始行数、写入行数和跳过的家养记录数，数据库校验原始行数等于后两项之和 |

### `individuals` 鸟类个体

| 字段 | 类型 | 用途 |
| --- | --- | --- |
| `individual_id` | `bigint` | 自动生成的主键，用于关联该个体的定位和停留记录 |
| `species_id` | `bigint` | 外键，指向 `species.species_id` |
| `source_code`、`study_key`、`local_id` | `text` | 来源、研究代号和原始个体编号，三者组合唯一 |

原始个体编号只在所属来源和研究内解释。跨来源的相同编号需要身份对应证据才能关联。

### `tracking_points` GPS 定位

| 字段 | 类型 | 用途 |
| --- | --- | --- |
| `point_id` | `bigint` | 自动生成的主键 |
| `individual_id` | `bigint` | 外键，定位所属个体 |
| `source_record_id` | `text` | Movebank 的 `event-id` |
| `time_raw` | `text` | 原始定位时间，保留原文本和毫秒信息 |
| `longitude`、`latitude`、`geom` | `double precision`、`double precision`、`geometry(Point,4326)` | 经度、纬度和数据库生成的地图点 |
| `tag_id`、`sensor_type`、`visible` | `text`、`text`、`boolean` | 原始设备编号、传感器类型和可见性 |
| `ground_speed`、`heading`、`height_msl`、`height_ellipsoid` | `double precision` | 来源记录的速度、航向、海平面基准高度和椭球面基准高度 |
| `extra` | `jsonb` | 尚未单独建列的来源字段，例如 GPS 卫星数 |

### `observations` 物种观测

| 字段 | 类型 | 用途 |
| --- | --- | --- |
| `observation_id` | `bigint` | 自动生成的主键 |
| `species_id` | `bigint` | 外键，观测物种 |
| `source_record_id` | `text` | eBird 的全局观测编号或 GBIF 的 `gbifID` |
| `date_raw`、`start_time_raw` | `text` | 原始日期或时间文本，GBIF 可能含日期区间，eBird 开始时间单独保存 |
| `longitude`、`latitude`、`geom` | `double precision`、`double precision`、`geometry(Point,4326)` | 经度、纬度和数据库生成的地图点 |
| `count_raw`、`individual_count` | `text`、`integer` | 原始数量和解析后的数量，原值为 `X` 或缺失时，数值列为 `NULL` |
| `category`、`exotic_code`、`verbatim_scientific_name` | `text` | 来源分类、外来标记和原始学名，用于判断记录的适用范围 |
| `checklist_id`、`group_id` | `text` | eBird 清单和共享清单组编号 |
| `dataset_key`、`occurrence_id`、`license` | `text` | GBIF 数据集编号、出现记录编号和许可 |
| `extra` | `jsonb` | 尚未单独建列的来源字段，例如观测时长或坐标不确定性 |

这张表没有个体编号。eBird 与 GBIF 记录独立保留。按来源统计时，通过 `batch_id` 关联 `import_batches.source_code`。

### `stopover_events` 个体停留

| 字段 | 类型 | 用途 |
| --- | --- | --- |
| `event_id` | `bigint` | 自动生成的主键 |
| `individual_id` | `bigint` | 外键，停留所属个体 |
| `arrival_raw`、`departure_raw` | `text` | 来源报告的到达和离开时间原文 |
| `longitude`、`latitude`、`center` | `double precision`、`double precision`、`geometry(Point,4326)` | 停留范围中心的坐标和数据库生成的地图点 |
| `duration_s`、`radius_raw` | `double precision`、`text` | 停留秒数和来源半径原值，半径单位确认后再换算 |
| `stop_type` | `text` | 来源类型，例如 `Stopover`、`Nest_site` 或 `Moult_site` |

## 读取和写入约定

- 三张记录表都使用 `(batch_id, row_no)` 唯一定位文件中的一条记录。行号从第一条数据开始，表头不计。
- 空间字段使用 WGS 84（SRID 4326），由经度和纬度自动生成。任一坐标缺失时，空间点为空。写入时填写经纬度即可。
- `spatial_ref_sys` 是 PostGIS 提供的坐标系定义表，`4326` 对应 WGS 84。
- 首批数据保留原始时间字符串。涉及时间排序、区间筛选或轨迹计算时，需要先根据来源格式和时区规则解析。
- 按当前入库约定，跳过来源中明确标记为家养的记录。只有能关联到同一个体的 GPS 点才可用于个体轨迹重建。

## 查询示例

在 DBeaver 中查看观测所属的物种和数据来源。

```sql
SELECT s.name_zh, b.source_code, o.date_raw,
       o.individual_count, o.longitude, o.latitude
FROM observations AS o
JOIN species AS s ON s.species_id = o.species_id
JOIN import_batches AS b ON b.batch_id = o.batch_id
LIMIT 20;
```
