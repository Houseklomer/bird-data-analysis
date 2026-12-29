-- 在空的项目数据库中执行一次。只创建原始数据表和三条物种记录。
BEGIN;
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE species (
    species_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scientific_name text NOT NULL UNIQUE,
    name_zh text NOT NULL
);

INSERT INTO species (scientific_name, name_zh) VALUES
    ('Anser albifrons', '白额雁'),
    ('Anser cygnoides', '鸿雁'),
    ('Anser fabalis', '豆雁');

-- 一个文件一个批次。相同来源、相同文件内容只导入一次。
CREATE TABLE import_batches (
    batch_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_code text NOT NULL CHECK (source_code IN
        ('movebank', 'ecological_informatics', 'ebird', 'gbif')),
    study_key text,
    file_path text NOT NULL,
    file_sha256 text NOT NULL CHECK (file_sha256 ~ '^[a-f0-9]{64}$'),
    imported_at timestamptz NOT NULL DEFAULT now(),
    total_rows bigint NOT NULL DEFAULT 0 CHECK (total_rows >= 0),
    skipped_domestic bigint NOT NULL DEFAULT 0 CHECK (skipped_domestic >= 0),
    loaded_rows bigint NOT NULL DEFAULT 0 CHECK (loaded_rows >= 0),
    CHECK (total_rows = loaded_rows + skipped_domestic),
    CHECK (source_code NOT IN ('movebank', 'ecological_informatics')
           OR NULLIF(btrim(study_key), '') IS NOT NULL),
    UNIQUE (source_code, file_sha256)
);

CREATE TABLE individuals (
    individual_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    species_id bigint NOT NULL REFERENCES species,
    source_code text NOT NULL CHECK (source_code IN ('movebank', 'ecological_informatics')),
    study_key text NOT NULL CHECK (btrim(study_key) <> ''),
    local_id text NOT NULL CHECK (btrim(local_id) <> ''),
    UNIQUE (source_code, study_key, local_id)
);

-- 保留经纬度原值。任一坐标缺失时，生成的地图点为空。
CREATE TABLE tracking_points (
    point_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id bigint NOT NULL REFERENCES import_batches,
    row_no bigint NOT NULL CHECK (row_no > 0),
    individual_id bigint NOT NULL REFERENCES individuals,
    source_record_id text NOT NULL,
    time_raw text NOT NULL,
    longitude double precision CHECK (longitude BETWEEN -180 AND 180),
    latitude double precision CHECK (latitude BETWEEN -90 AND 90),
    geom geometry(Point, 4326) GENERATED ALWAYS AS
        (ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)) STORED,
    tag_id text,
    sensor_type text,
    visible boolean,
    ground_speed double precision,
    heading double precision,
    height_msl double precision,
    height_ellipsoid double precision,
    extra jsonb NOT NULL DEFAULT '{}',
    UNIQUE (batch_id, row_no)
);

-- eBird 和 GBIF 共用这张表。来源由 batch_id 确定，不做平台间匹配。
CREATE TABLE observations (
    observation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id bigint NOT NULL REFERENCES import_batches,
    row_no bigint NOT NULL CHECK (row_no > 0),
    species_id bigint NOT NULL REFERENCES species,
    source_record_id text NOT NULL,
    date_raw text NOT NULL,
    start_time_raw text,
    longitude double precision CHECK (longitude BETWEEN -180 AND 180),
    latitude double precision CHECK (latitude BETWEEN -90 AND 90),
    geom geometry(Point, 4326) GENERATED ALWAYS AS
        (ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)) STORED,
    country_code text,
    locality text,
    count_raw text,
    individual_count integer CHECK (individual_count >= 0),
    category text CHECK (lower(btrim(category)) <> 'domestic'),
    exotic_code text,
    checklist_id text,
    group_id text,
    verbatim_scientific_name text CHECK (verbatim_scientific_name NOT ILIKE '%(Domestic type)%'),
    dataset_key text,
    occurrence_id text,
    license text,
    extra jsonb NOT NULL DEFAULT '{}',
    UNIQUE (batch_id, row_no)
);

CREATE TABLE stopover_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id bigint NOT NULL REFERENCES import_batches,
    row_no bigint NOT NULL CHECK (row_no > 0),
    individual_id bigint NOT NULL REFERENCES individuals,
    arrival_raw text NOT NULL,
    departure_raw text NOT NULL,
    longitude double precision CHECK (longitude BETWEEN -180 AND 180),
    latitude double precision CHECK (latitude BETWEEN -90 AND 90),
    center geometry(Point, 4326) GENERATED ALWAYS AS
        (ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)) STORED,
    duration_s double precision CHECK (duration_s >= 0),
    radius_raw text,
    stop_type text NOT NULL,
    UNIQUE (batch_id, row_no)
);

CREATE INDEX tracking_individual_idx ON tracking_points (individual_id);
CREATE INDEX observations_species_idx ON observations (species_id);
CREATE INDEX stopover_individual_idx ON stopover_events (individual_id);
CREATE INDEX tracking_geom_idx ON tracking_points USING gist (geom);
CREATE INDEX observations_geom_idx ON observations USING gist (geom);
CREATE INDEX stopover_center_idx ON stopover_events USING gist (center);
COMMIT;
