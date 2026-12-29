# 鸟类原始数据入库方案

当前只保存 [12 个数据文件](../data/data_formats.json) 中的原始记录。使用 PostgreSQL + PostGIS，建表脚本见 [raw_schema.sql](raw_schema.sql)。本方案独立于 [完整设计草案](../data/database-design.md)，不用先建其他表。

## 一、六张表分别存什么

| 表 | 每行表示 | 当前预计行数 |
|---|---|---:|
| `species` | 一个物种，用规范学名查找 | 3 |
| `import_batches` | 一个文件快照，记录来源、相对路径、文件校验值及行数 | 12 |
| `individuals` | 某个来源和研究下的一个个体编号 | 266 |
| `tracking_points` | Movebank 的一次 GPS 定位尝试 | 1,911,613 |
| `stopover_events` | Ecological Informatics 的一段停留 | 4,435 |
| `observations` | eBird 或 GBIF 的一条物种观测 | 1,907,924 |

定位和停留通过 `individual_id → individuals.species_id` 查物种。物种观测直接关联 `species_id`，没有个体编号。三张记录表都通过 `batch_id` 查来源，通过 `row_no` 回到文件中的原始记录。

## 二、哪些行写入

| 来源 | 分隔符 | 原始行数 | 跳过家养 | 预计写入 |
|---|---|---:|---:|---:|
| Movebank | 逗号 | 1,911,613 | 0 | 1,911,613 |
| Ecological Informatics | 逗号 | 4,435 | 0 | 4,435 |
| eBird | 制表符 | 802,927 | 37,444 | 765,483 |
| GBIF | 制表符 | 1,142,445 | 4 | 1,142,441 |
| **合计** | | **3,861,420** | **37,448** | **3,823,972** |

导入器在写表前跳过 eBird 中 `CATEGORY` 去除首尾空格后等于 `domestic` 的行，以及 GBIF 中 `verbatimScientificName` 包含 `(Domestic type)` 的行，均忽略大小写。单独出现 `EXOTIC CODE = X` 不作为家养判据。建表脚本中的检查约束用于拦截漏筛，触发时会报错，不能代替导入前的过滤。

两个平台独立导入，不比对观测编号，不合并记录。某条记录在 eBird 中标为家养、在 GBIF 中没有相应标记时，GBIF 记录仍保留。因此表中行数表示各来源记录数，不能解释为独立野生个体数或去重后的观测次数。

## 三、如何写入

在已安装 PostGIS 的 PostgreSQL 空项目库中执行一次建表脚本。以下命令在仓库根目录运行，`bird_data` 替换为实际数据库名。也可在数据库客户端中打开脚本执行。

```powershell
conda run --no-capture-output -n bird-data psql -X -v ON_ERROR_STOP=1 -d bird_data -f backend/raw_schema.sql
```

脚本创建六张表并写入三个物种。下列步骤是后续导入程序的写入规则，建表脚本本身不读取文件。

1. **按文件开启事务。** 计算原文件的 SHA-256 小写十六进制值，以 `(source_code, file_sha256)` 检查这个文件是否已导入。相同文件重跑时跳过。创建批次并取回 `batch_id`，路径保存为仓库相对路径。文件内容变化后会形成新批次，查询时按需要选用文件版本。
2. **解析和编号。** 按 UTF-8 读取，使用实际表头。两个制表符文件来源按字面制表符切列，eBird 忽略末尾无名空列。逗号文件按 CSV 引号规则解析。从表头后的第一条记录开始编号，先给 `row_no` 赋值，再过滤家养，保留原编号。
3. **查物种和个体。** 按下方映射查找物种。追踪和停留数据用 `(source_code, study_key, local_id)` 查找或创建个体，重用已取得的 `individual_id`。同一组合映射到不同物种时停止该文件的导入并检查映射。
4. **批量写入。** 用 PostgreSQL `COPY FROM STDIN` 分批写入目标表，显式列出要写的字段，省略自动主键和空间生成列。经度在前，纬度在后。空单元格写为 NULL，来源编号按文本保存。未单列的非空原始字段按原列名存入 `extra`，例如 eBird 观测时长、GBIF 定位误差、Movebank 卫星数。原文件继续保留。
5. **核对并提交。** 同一条 UPDATE 更新批次的 `total_rows`、`loaded_rows` 和 `skipped_domestic`，核对文件总行数等于实际写入数加跳过数。遇到解析错误或约束错误则回滚该文件，报告文件名和原始记录编号。

## 四、按来源映射字段

### Movebank → tracking_points

来源代码为 `movebank`。当前五个研究分别使用文件中的 `study-name` 作为 `study_key`。用 `individual-taxon-canonical-name` 查物种，`individual-local-identifier` 作为个体的 `local_id`。同一只鸟的不同定位行复用个体编号。

| 原始字段 | 目标字段 |
|---|---|
| event-id、timestamp | source_record_id、time_raw |
| location-long、location-lat | longitude、latitude |
| tag-local-identifier、sensor-type、visible | tag_id、sensor_type、visible |
| ground-speed、heading | ground_speed、heading |
| height-above-msl、height-above-ellipsoid | height_msl、height_ellipsoid |

不同研究缺少的列写 NULL。保留 6,082 条缺坐标的定位尝试，地图点 `geom` 为空。时间原文保留毫秒，暂不推断时区或转换速度、海拔单位。

### Ecological Informatics → stopover_events

来源代码为 `ecological_informatics`，当前文件使用固定研究代号 `ei_albifrons`。文件内无物种列，按文件名 `Anser albifrons.csv` 对应白额雁。即使编号与 Movebank 相同也分开登记。

| 原始字段 | 目标字段 |
|---|---|
| individual.local.identifier | individuals.local_id |
| timestamp.arrival、timestamp.departure | arrival_raw、departure_raw |
| location.long、location.lat | longitude、latitude |
| duration、radius、stop.type | duration_s、radius_raw、stop_type |

保留停歇、筑巢、换羽等原始类别和重叠时间段，半径保留原值。

### eBird 和 GBIF → observations

批次来源代码分别为 `ebird` 和 `gbif`。表内没有对应来源值的字段留空。

| 目标字段 | eBird | GBIF |
|---|---|---|
| species_id 查找依据 | SCIENTIFIC NAME | species |
| source_record_id | GLOBAL UNIQUE IDENTIFIER | gbifID |
| date_raw | OBSERVATION DATE | eventDate 原文，含时间或区间 |
| start_time_raw | TIME OBSERVATIONS STARTED | — |
| longitude、latitude | LONGITUDE、LATITUDE | decimalLongitude、decimalLatitude |
| country_code、locality | COUNTRY CODE、LOCALITY | countryCode、locality |
| count_raw | OBSERVATION COUNT | individualCount |
| category、exotic_code | CATEGORY、EXOTIC CODE | — |
| checklist_id、group_id | SAMPLING EVENT IDENTIFIER、GROUP IDENTIFIER | — |
| verbatim_scientific_name | — | verbatimScientificName |
| dataset_key、occurrence_id、license | — | datasetKey、occurrenceID、license |

`count_raw` 为非负整数文本时同时填写 `individual_count`。原值为 X 或空时，`individual_count` 留空，不补零。日期和区间保留原文，不补造时间。

## 五、导入后核对实际行数

```sql
WITH actual AS (
    SELECT batch_id, count(*) AS n FROM tracking_points GROUP BY batch_id
    UNION ALL
    SELECT batch_id, count(*) FROM stopover_events GROUP BY batch_id
    UNION ALL
    SELECT batch_id, count(*) FROM observations GROUP BY batch_id
)
SELECT b.source_code, sum(b.total_rows) AS original,
       sum(b.skipped_domestic) AS skipped, sum(b.loaded_rows) AS expected,
       sum(coalesce(a.n, 0)) AS actual
FROM import_batches b
LEFT JOIN actual a USING (batch_id)
GROUP BY b.source_code
ORDER BY b.source_code;
```

首次导入当前 12 个文件时，将结果与第二节对照。只加载建表脚本时这里应当没有结果。
