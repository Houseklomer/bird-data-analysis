"""本地鸟类数据概览。运行后打开 http://127.0.0.1:8000/ 。"""

import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row

from settings import DATABASE_CONFIG, PROJECT_ROOT


DIST = PROJECT_ROOT / "frontend" / "dist"

# 三张明细表先分别计数，避免同一物种的多条记录相互匹配，放大结果。
SUMMARY_SQL = """
    WITH tracking AS (
        SELECT i.species_id, count(*) AS n
        FROM public.tracking_points p
        JOIN public.individuals i USING (individual_id)
        GROUP BY i.species_id
    ), stops AS (
        SELECT i.species_id, count(*) AS n
        FROM public.stopover_events e
        JOIN public.individuals i USING (individual_id)
        GROUP BY i.species_id
    ), sightings AS (
        SELECT species_id, count(*) AS n
        FROM public.observations
        GROUP BY species_id
    )
    SELECT s.name_zh, s.scientific_name,
           coalesce(t.n, 0) AS tracking_points,
           coalesce(e.n, 0) AS stopover_events,
           coalesce(o.n, 0) AS observations
    FROM public.species s
    LEFT JOIN tracking t USING (species_id)
    LEFT JOIN stops e USING (species_id)
    LEFT JOIN sightings o USING (species_id)
    ORDER BY s.scientific_name
"""


def get_summary():
    options = {"connect_timeout": 5, **DATABASE_CONFIG}
    with psycopg.connect(**options, row_factory=dict_row) as connection:
        connection.read_only = True
        return connection.execute(SUMMARY_SQL).fetchall()


class Handler(SimpleHTTPRequestHandler):
    # 静态文件只能从 Vite 的构建目录读取，避免暴露仓库和数据库配置。
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/" and not (DIST / "index.html").is_file():
            message = "前端尚未构建，请按 README.md 的说明安装依赖并运行前端构建命令。"
            self.respond(503, "text/plain", message.encode())
            return
        if path != "/api/summary":
            return super().do_GET()
        try:
            result = get_summary()
        except psycopg.Error as error:
            self.log_error("Database query failed: %s", type(error).__name__)
            self.respond(503, "application/json", b'{"error":"database_unavailable"}')
            return
        self.respond(200, "application/json", json.dumps(result, ensure_ascii=False).encode())

    def respond(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    if not isinstance(DATABASE_CONFIG, dict) or not DATABASE_CONFIG:
        raise SystemExit("请在 config.json 中配置 database 连接参数。")
    with ThreadingHTTPServer(("127.0.0.1", 8000), Handler) as server:
        print("鸟类数据概览已启动，请打开 http://127.0.0.1:8000/ ，按 Ctrl+C 停止。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
