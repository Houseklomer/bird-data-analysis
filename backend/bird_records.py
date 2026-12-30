"""解析四个来源的原始文件，并在读取时计算文件校验值。"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


SOURCE_DIRECTORIES = {
    "movebank": "movebank",
    "Ecological Informatics": "ecological_informatics",
    "ebird": "ebird",
    "gbif": "gbif",
}
TARGET_TABLES = {
    "movebank": "tracking_points",
    "ecological_informatics": "stopover_events",
    "ebird": "observations",
    "gbif": "observations",
}
SPECIES_NAMES = {"Anser albifrons", "Anser cygnoides", "Anser fabalis"}
FIELD_MAPS = {
    "movebank": {
        "source_record_id": "event-id",
        "time_raw": "timestamp",
        "longitude": "location-long",
        "latitude": "location-lat",
        "tag_id": "tag-local-identifier",
        "sensor_type": "sensor-type",
        "visible": "visible",
        "ground_speed": "ground-speed",
        "heading": "heading",
        "height_msl": "height-above-msl",
        "height_ellipsoid": "height-above-ellipsoid",
    },
    "ecological_informatics": {
        "arrival_raw": "timestamp.arrival",
        "departure_raw": "timestamp.departure",
        "longitude": "location.long",
        "latitude": "location.lat",
        "duration_s": "duration",
        "radius_raw": "radius",
        "stop_type": "stop.type",
    },
    "ebird": {
        "source_record_id": "GLOBAL UNIQUE IDENTIFIER",
        "date_raw": "OBSERVATION DATE",
        "start_time_raw": "TIME OBSERVATIONS STARTED",
        "longitude": "LONGITUDE",
        "latitude": "LATITUDE",
        "country_code": "COUNTRY CODE",
        "locality": "LOCALITY",
        "count_raw": "OBSERVATION COUNT",
        "category": "CATEGORY",
        "exotic_code": "EXOTIC CODE",
        "checklist_id": "SAMPLING EVENT IDENTIFIER",
        "group_id": "GROUP IDENTIFIER",
    },
    "gbif": {
        "source_record_id": "gbifID",
        "date_raw": "eventDate",
        "longitude": "decimalLongitude",
        "latitude": "decimalLatitude",
        "country_code": "countryCode",
        "locality": "locality",
        "count_raw": "individualCount",
        "verbatim_scientific_name": "verbatimScientificName",
        "dataset_key": "datasetKey",
        "occurrence_id": "occurrenceID",
        "license": "license",
    },
}
SPECIES_COLUMNS = {
    "movebank": "individual-taxon-canonical-name",
    "ebird": "SCIENTIFIC NAME",
    "gbif": "species",
}
INDIVIDUAL_COLUMNS = {
    "movebank": "individual-local-identifier",
    "ecological_informatics": "individual.local.identifier",
}
REQUIRED_COLUMNS = {
    "movebank": {
        "event-id", "timestamp", "location-long", "location-lat", "study-name",
        SPECIES_COLUMNS["movebank"], INDIVIDUAL_COLUMNS["movebank"],
    },
    "ecological_informatics": set(FIELD_MAPS["ecological_informatics"].values())
    | {INDIVIDUAL_COLUMNS["ecological_informatics"]},
    "ebird": {
        "GLOBAL UNIQUE IDENTIFIER", "OBSERVATION DATE", "LATITUDE", "LONGITUDE",
        "OBSERVATION COUNT", "CATEGORY", SPECIES_COLUMNS["ebird"],
    },
    "gbif": {
        "gbifID", "eventDate", "decimalLatitude", "decimalLongitude",
        "individualCount", "verbatimScientificName", SPECIES_COLUMNS["gbif"],
    },
}
REQUIRED_VALUES = {
    "movebank": ("source_record_id", "time_raw"),
    "ecological_informatics": ("arrival_raw", "departure_raw", "stop_type"),
    "ebird": ("source_record_id", "date_raw"),
    "gbif": ("source_record_id", "date_raw"),
}
USED_COLUMNS = {
    source: set(mapping.values()) | REQUIRED_COLUMNS[source]
    for source, mapping in FIELD_MAPS.items()
}
LFS_PREFIX = b"version https://git-lfs.github.com/spec/v1"


class ImportDataError(ValueError):
    """携带原始记录位置的输入或核对错误。"""

    def __init__(self, message, row_no=None, column=None):
        super().__init__(message)
        self.row_no = row_no
        self.column = column


@dataclass(frozen=True)
class FileSpec:
    path: Path
    relative_path: str
    source: str
    species: str

    @property
    def target_table(self) -> str:
        return TARGET_TABLES[self.source]


@dataclass
class Scan:
    sha256: str = ""
    columns: tuple[str, ...] = ()
    study_key: str | None = None
    total_rows: int = 0
    loaded_rows: int = 0
    skipped_domestic: int = 0
    individuals: set[str] = field(default_factory=set)
    warnings: Counter = field(default_factory=Counter)
    warning_examples: dict = field(default_factory=dict)

    def warn(self, code, row_no, column=None):
        self.warnings[code] += 1
        self.warning_examples.setdefault(code, {"row_no": row_no, "column": column})

    def totals(self) -> tuple[int, int, int]:
        return self.total_rows, self.loaded_rows, self.skipped_domestic


def file_spec(data_dir: Path, relative: Path) -> FileSpec:
    parts = relative.parts
    if (
        relative.is_absolute() or ".." in parts or len(parts) < 2
        or parts[0] not in SOURCE_DIRECTORIES
    ):
        raise ImportDataError(f"文件必须在四个数据来源目录下：{relative}")
    source = SOURCE_DIRECTORIES[parts[0]]
    species = relative.stem if source == "ecological_informatics" else relative.parent.name
    if species not in SPECIES_NAMES or relative.suffix.lower() not in {".csv", ".txt"}:
        raise ImportDataError(f"不支持的物种或文件类型：{relative}")
    path = (data_dir / relative).resolve()
    if not path.is_relative_to(data_dir) or not path.is_file():
        raise ImportDataError(f"找不到数据目录内的文件：{relative}")
    return FileSpec(path, (Path("data") / relative).as_posix(), source, species)


def discover_files(data_dir: Path, selections: list[str]) -> list[FileSpec]:
    data_dir = data_dir.resolve()
    if selections:
        paths = [Path(selection) for selection in selections]
    else:
        manifest_path = data_dir / "data_formats.json"
        with manifest_path.open(encoding="utf-8-sig") as source:
            manifest = json.load(source)
        paths = []
        for group in manifest.values():
            for item in group:
                path = Path(item["file"])
                if not path.parts or path.parts[0] != "data":
                    raise ImportDataError(f"样例清单中的路径不以 data 开头：{path}")
                paths.append(Path(*path.parts[1:]))
        if not paths or len(paths) != len(set(paths)):
            raise ImportDataError("样例清单为空或含有重复的文件路径")
        actual = {
            path.relative_to(data_dir)
            for folder in SOURCE_DIRECTORIES
            for path in (data_dir / folder).rglob("*")
            if path.is_file() and path.suffix.lower() in {".csv", ".txt"}
        }
        if set(paths) != actual:
            missing = ", ".join(sorted(path.as_posix() for path in set(paths) - actual))
            extra = ", ".join(sorted(path.as_posix() for path in actual - set(paths)))
            raise ImportDataError(f"来源目录与清单不一致。缺少 {missing or '无'}，额外 {extra or '无'}")
    return [file_spec(data_dir, path) for path in dict.fromkeys(paths)]


class HashingReader(io.RawIOBase):
    """把流交给文本解码器，同时记录它读到的原始字节。"""

    def __init__(self, binary, digest):
        self.binary = binary
        self.digest = digest

    def readable(self):
        return True

    def readinto(self, buffer):
        size = self.binary.readinto(buffer)
        if size:
            self.digest.update(memoryview(buffer)[:size])
        return size


def _header(reader, source):
    header = next(reader, None)
    if not header:
        raise ImportDataError("文件没有表头")
    blank_tail = source == "ebird" and header[-1] == ""
    columns = header[:-1] if blank_tail else header
    if any(not column.strip() for column in columns) or len(set(columns)) != len(columns):
        raise ImportDataError("表头包含空列名或重复列名")
    missing = REQUIRED_COLUMNS[source] - set(columns)
    if missing:
        raise ImportDataError(f"缺少必需的表头列：{', '.join(sorted(missing))}")
    if source == "ecological_informatics":
        extra = set(columns) - REQUIRED_COLUMNS[source]
        if extra:
            raise ImportDataError(f"停留文件有未映射的列：{', '.join(sorted(extra))}")
    return header, columns, blank_tail


def _required_text(value, column, row_no):
    if value is None or not value.strip():
        raise ImportDataError("缺少必填值", row_no, column)
    return value


def _number(value, column, row_no, lower=None, upper=None):
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        raise ImportDataError("应为有效数字", row_no, column) from None
    if not math.isfinite(number):
        raise ImportDataError("数值必须是有限数", row_no, column)
    if (lower is not None and number < lower) or (upper is not None and number > upper):
        raise ImportDataError(f"数值越界，允许范围 {lower} 到 {upper}", row_no, column)
    return number


def _count(value, scan, row_no, column, diagnostics):
    if value is not None:
        text = value.strip()
        if re.fullmatch(r"[0-9]+", text):
            digits = text.lstrip("0") or "0"
            if len(digits) < 10 or len(digits) == 10 and digits <= "2147483647":
                return int(digits)
    if diagnostics:
        scan.warn("unknown_count", row_no, column)
        if value is not None and value.strip() != "X":
            scan.warn("invalid_count", row_no, column)
    return None


def _is_domestic(source, values):
    if source == "ebird":
        return values["CATEGORY"].strip().casefold() == "domestic"
    if source == "gbif":
        return "(domestic type)" in values["verbatimScientificName"].casefold()
    return False


def _record(spec, scan, columns, cells, row_no, diagnostics):
    source = spec.source
    original = dict(zip(columns, cells))
    if _is_domestic(source, original):
        scan.skipped_domestic += 1
        return None

    if any("\0" in cell for cell in cells):
        raise ImportDataError("记录含有 PostgreSQL 文本不支持的 NUL 字符", row_no)
    if source in SPECIES_COLUMNS:
        species_column = SPECIES_COLUMNS[source]
        raw_species = _required_text(original[species_column], species_column, row_no)
        if raw_species.strip() != spec.species:
            raise ImportDataError(f"数据行的物种与文件预期物种 {spec.species} 不一致", row_no, species_column)
    if source == "movebank":
        study = _required_text(original["study-name"], "study-name", row_no)
        if scan.study_key is None:
            scan.study_key = study
        elif scan.study_key != study:
            raise ImportDataError("同一个 Movebank 文件含有多个研究", row_no, "study-name")

    values = {
        target: original.get(column) or None
        for target, column in FIELD_MAPS[source].items()
    }
    for target in REQUIRED_VALUES[source]:
        _required_text(values[target], FIELD_MAPS[source][target], row_no)
    for target, bounds in (("longitude", (-180, 180)), ("latitude", (-90, 90))):
        values[target] = _number(values[target], FIELD_MAPS[source][target], row_no, *bounds)
    if diagnostics and (values["longitude"] is None or values["latitude"] is None):
        scan.warn("missing_coord", row_no)

    if source in INDIVIDUAL_COLUMNS:
        column = INDIVIDUAL_COLUMNS[source]
        local_id = _required_text(original[column], column, row_no)
        values["local_id"] = local_id
        scan.individuals.add(local_id)
    if source == "movebank":
        for target in ("ground_speed", "heading", "height_msl", "height_ellipsoid"):
            values[target] = _number(values[target], FIELD_MAPS[source][target], row_no)
        visible = values["visible"]
        if visible is not None:
            bool_values = {"true": True, "false": False, "t": True, "f": False, "1": True, "0": False}
            normalized = visible.strip().casefold()
            if normalized not in bool_values:
                raise ImportDataError("无法识别布尔值", row_no, "visible")
            values["visible"] = bool_values[normalized]
        heading = values["heading"]
        if diagnostics and heading is not None:
            if heading == 360:
                scan.warn("heading_360", row_no, "heading")
            elif heading < 0 or heading > 360:
                scan.warn("heading_out_of_range", row_no, "heading")
    elif source == "ecological_informatics":
        values["duration_s"] = _number(values["duration_s"], "duration", row_no, lower=0)
    else:
        values["individual_count"] = _count(
            values["count_raw"], scan, row_no, FIELD_MAPS[source]["count_raw"], diagnostics
        )
        if diagnostics and source == "ebird" and values["start_time_raw"] is None:
            scan.warn("missing_start_time", row_no, "TIME OBSERVATIONS STARTED")
        if diagnostics and source == "gbif":
            date_text = values["date_raw"]
            if "/" in date_text:
                scan.warn("date_interval", row_no, "eventDate")
            elif re.fullmatch(r"[0-9]{4}", date_text):
                scan.warn("date_year_only", row_no, "eventDate")
            elif re.fullmatch(r"[0-9]{4}-[0-9]{2}", date_text):
                scan.warn("date_month_only", row_no, "eventDate")
    if source != "ecological_informatics" and not diagnostics:
        values["extra"] = {
            key: value for key, value in original.items()
            if key not in USED_COLUMNS[source] and value != ""
        }
    values["row_no"] = row_no
    scan.loaded_rows += 1
    return values


def _collect_stopover(scan, values, intervals):
    row_no = values["row_no"]
    try:
        arrival = datetime.fromisoformat(values["arrival_raw"])
        departure = datetime.fromisoformat(values["departure_raw"])
        elapsed = (departure - arrival).total_seconds()
    except (ValueError, TypeError, OverflowError):
        scan.warn("unparsed_stopover_time", row_no)
        return
    if elapsed < 0:
        scan.warn("reversed_stopover_time", row_no)
        return
    if values["duration_s"] is not None and values["duration_s"] != elapsed:
        scan.warn("stopover_duration_mismatch", row_no, "duration")
    intervals[values["local_id"], arrival.tzinfo is not None].append((arrival, departure, row_no))


def iter_records(spec: FileSpec, scan: Scan, *, diagnostics=False):
    """生成已转换的记录。完全耗尽后，scan 才包含完整哈希及计数。"""
    digest = hashlib.sha256()
    intervals = defaultdict(list)
    if spec.source == "ecological_informatics":
        scan.study_key = "ei_albifrons"
    with spec.path.open("rb") as binary:
        if binary.peek(len(LFS_PREFIX)).startswith(LFS_PREFIX):
            raise ImportDataError("文件是 Git LFS 指针，请先取回原始数据")
        stream = io.BufferedReader(HashingReader(binary, digest))
        with io.TextIOWrapper(stream, encoding="utf-8-sig", newline="") as text:
            if spec.source in {"ebird", "gbif"}:
                reader = csv.reader(text, delimiter="\t", quoting=csv.QUOTE_NONE, strict=True)
            else:
                reader = csv.reader(text, strict=True)
            try:
                header, columns, blank_tail = _header(reader, spec.source)
                scan.columns = tuple(header)
                for row_no, cells in enumerate(reader, 1):
                    scan.total_rows = row_no
                    if len(cells) != len(header):
                        raise ImportDataError(
                            f"应有 {len(header)} 列，实际有 {len(cells)} 列", row_no
                        )
                    if blank_tail:
                        if cells[-1] != "":
                            raise ImportDataError("eBird 的末尾无名列有值", row_no)
                        cells.pop()
                    values = _record(spec, scan, columns, cells, row_no, diagnostics)
                    if values is not None:
                        if diagnostics and spec.source == "ecological_informatics":
                            _collect_stopover(scan, values, intervals)
                        yield values
            except csv.Error as error:
                row_no = scan.total_rows + 1 if scan.columns else None
                raise ImportDataError(f"记录解析失败：{error}", row_no) from error
            except UnicodeDecodeError as error:
                raise ImportDataError("文件包含无法解码的 UTF-8 字节") from error
    scan.sha256 = digest.hexdigest()
    if spec.source == "movebank" and scan.study_key is None:
        raise ImportDataError("Movebank 文件没有定位记录，无法确定研究")
    for visits in intervals.values():
        latest_departure = None
        for arrival, departure, row_no in sorted(visits):
            if latest_departure is not None and arrival < latest_departure:
                scan.warn("overlapping_stopover", row_no)
            if latest_departure is None or departure > latest_departure:
                latest_departure = departure


def precheck_file(spec: FileSpec, scan: Scan) -> None:
    for _ in iter_records(spec, scan, diagnostics=True):
        pass
