"""使用项目配置检查 PostgreSQL 连接和查询。"""

import sys

import psycopg

from settings import DATABASE_CONFIG


def main() -> int:
    if not isinstance(DATABASE_CONFIG, dict) or not DATABASE_CONFIG:
        print("请在 config.json 中填写 database 连接参数。", file=sys.stderr)
        return 1

    try:
        with psycopg.connect(**DATABASE_CONFIG) as connection:
            database, user, encrypted, species_count = connection.execute(
                """
                SELECT current_database(),
                       current_user,
                       (SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()),
                       (SELECT count(*) FROM public.species)
                """
            ).fetchone()
    except psycopg.Error as error:
        print(f"数据库连接或查询失败：{error}", file=sys.stderr)
        return 1

    print(f"连接成功，数据库 {database}，用户 {user}。")
    print(f"TLS 加密：{'已启用' if encrypted else '未启用'}。")
    print(f"物种表记录数：{species_count}。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
