"""按文件事务写入鸟类库，或只读核对已有批次。"""

from __future__ import annotations

import re
from array import array

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from bird_records import FIELD_MAPS, ImportDataError, Scan, iter_records


ROW_TABLES = ("tracking_points", "observations", "stopover_events")
TABLES = ("species", "individuals", "import_batches", *ROW_TABLES)
COPY_COLUMNS = {
    "tracking_points": ("batch_id", "row_no", "individual_id", *FIELD_MAPS["movebank"], "extra"),
    "stopover_events": (
        "batch_id", "row_no", "individual_id", *FIELD_MAPS["ecological_informatics"],
    ),
    "observations": (
        "batch_id",
        "row_no",
        "species_id",
        *dict.fromkeys((*FIELD_MAPS["ebird"], *FIELD_MAPS["gbif"])),
        "individual_count",
        "extra",
    ),
}


class DatabaseWriteError(ImportDataError):
    def __init__(self, error, row_no=None):
        message = error.diag.message_primary or str(error).strip()
        super().__init__(message[:400], row_no, error.diag.column_name)
        self.sqlstate = error.sqlstate


def load_species(connection, expected_database):
    (database,) = connection.execute("SELECT current_database()").fetchone()
    if database != expected_database:
        raise ImportDataError(f"实际连接到 {database}，配置要求 {expected_database}")
    existing = {
        name: table for name, table in connection.execute(
            "SELECT name, to_regclass('public.' || name) FROM unnest(%s::text[]) AS names(name)",
            (list(TABLES),),
        )
    }
    missing = [table for table in TABLES if existing[table] is None]
    if missing:
        raise ImportDataError(f"目标数据库缺少表：{', '.join(missing)}")
    return dict(connection.execute("SELECT scientific_name, species_id FROM public.species"))


def get_or_create_individual(connection, key, species_id):
    row = connection.execute(
        """
        INSERT INTO public.individuals (source_code, study_key, local_id, species_id)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (source_code, study_key, local_id) DO NOTHING
        RETURNING individual_id, species_id
        """,
        (*key, species_id),
    ).fetchone()
    if row is None:
        row = connection.execute(
            """
            SELECT individual_id, species_id FROM public.individuals
            WHERE source_code = %s AND study_key = %s AND local_id = %s
            FOR SHARE
            """,
            key,
        ).fetchone()
    if row is None or row[1] != species_id:
        raise ImportDataError("该来源、研究和个体编号对应的物种与待导入记录不一致")
    return row[0]


def _actual_rows(connection, batch_id):
    statements = [
        sql.SQL("SELECT {}, count(*), max(row_no) FROM {} WHERE batch_id = %s").format(
            sql.Literal(table), sql.Identifier("public", table)
        )
        for table in ROW_TABLES
    ]
    return connection.execute(
        sql.SQL(" UNION ALL ").join(statements), (batch_id,) * len(ROW_TABLES)
    ).fetchall()


def verify_batch(connection, spec, precheck):
    """按来源和文件哈希找到一个批次，核对表、行数及原始行号范围。"""
    row = connection.execute(
        """
        SELECT batch_id, study_key, total_rows, loaded_rows, skipped_domestic
        FROM public.import_batches
        WHERE source_code = %s AND file_sha256 = %s
        """,
        (spec.source, precheck.sha256),
    ).fetchone()
    if row is None:
        raise ImportDataError("数据库中没有该来源及文件哈希对应的导入批次")
    batch_id, study_key, *counts = row
    if study_key != precheck.study_key or tuple(counts) != precheck.totals():
        raise ImportDataError(f"已有批次 {batch_id} 的研究或计数与当前文件不一致")
    for table, count, last_row in _actual_rows(connection, batch_id):
        expected = precheck.loaded_rows if table == spec.target_table else 0
        if count != expected or last_row is not None and last_row > precheck.total_rows:
            raise ImportDataError(
                f"批次 {batch_id} 在 {table} 的明细数或最大行号不符，"
                f"预计 {expected} 行，实际 {count} 行，最大原记录号 {last_row}"
            )
    return batch_id


def clear_import_tables(connection):
    """在调用者的事务中清除已导入数据，保留物种表和数据库结构。"""
    lock_order = ("import_batches", "individuals", *ROW_TABLES)
    connection.execute(
        sql.SQL("LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE").format(
            sql.SQL(", ").join(sql.Identifier("public", table) for table in lock_order)
        )
    )
    deleted = {}
    for table in (*ROW_TABLES, "individuals", "import_batches"):
        deleted[table] = connection.execute(
            sql.SQL("DELETE FROM {}").format(sql.Identifier("public", table))
        ).rowcount
    return deleted


def _copy_rows(connection, spec, batch_id, species_id, individuals, progress):
    columns = COPY_COLUMNS[spec.target_table]
    command = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier("public", spec.target_table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
    )
    actual = Scan()
    row_numbers = array("Q")
    try:
        with connection.cursor() as cursor, cursor.copy(command) as copy:
            for values in iter_records(spec, actual):
                row_no = values["row_no"]
                values["batch_id"] = batch_id
                if spec.target_table == "observations":
                    values["species_id"] = species_id
                else:
                    individual_id = individuals.get(values["local_id"])
                    if individual_id is None:
                        raise ImportDataError("写入时遇到预检中没有的个体编号", row_no)
                    values["individual_id"] = individual_id
                if "extra" in values:
                    values["extra"] = Jsonb(values["extra"])
                row_numbers.append(row_no)
                copy.write_row(tuple(values.get(column) for column in columns))
                if progress is not None and actual.loaded_rows % 10_000 == 0:
                    progress(actual.loaded_rows)
    except psycopg.Error as error:
        match = re.search(r"\bline (\d+)\b", error.diag.context or "")
        copy_index = int(match[1]) - 1 if match is not None else -1
        row_no = row_numbers[copy_index] if 0 <= copy_index < len(row_numbers) else None
        raise DatabaseWriteError(error, row_no) from error
    return actual


def load_file(connection, spec, precheck, species_id, progress=None):
    """返回批次编号和是否新建批次。已有外层事务时使用保存点。"""
    with connection.transaction():
        registered = connection.execute(
            """
            INSERT INTO public.import_batches (source_code, study_key, file_path, file_sha256)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (source_code, file_sha256) DO NOTHING
            RETURNING batch_id
            """,
            (spec.source, precheck.study_key, spec.relative_path, precheck.sha256),
        ).fetchone()
        if registered is None:
            return verify_batch(connection, spec, precheck), False

        (batch_id,) = registered
        individuals = {
            local_id: get_or_create_individual(
                connection, (spec.source, precheck.study_key, local_id), species_id
            )
            for local_id in sorted(precheck.individuals)
        }
        actual = _copy_rows(connection, spec, batch_id, species_id, individuals, progress)
        if (
            actual.sha256 != precheck.sha256
            or actual.totals() != precheck.totals()
            or actual.study_key != precheck.study_key
        ):
            raise ImportDataError("正式写入时文件内容与预检不一致，已取消本文件导入")
        connection.execute(
            """
            UPDATE public.import_batches
            SET total_rows = %s, loaded_rows = %s, skipped_domestic = %s
            WHERE batch_id = %s
            """,
            (*precheck.totals(), batch_id),
        )
        verify_batch(connection, spec, precheck)
        return batch_id, True
