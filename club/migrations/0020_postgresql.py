from django.db import migrations


SQL = r"""
CREATE FUNCTION club_casefold(text) RETURNS text LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
AS $$ SELECT casefold($1 COLLATE pg_unicode_fast) $$;

CREATE FUNCTION club_study_course(raw_group text, recorded integer) RETURNS integer
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT coalesce(
        substring(translate(regexp_replace(upper(raw_group COLLATE pg_unicode_fast), '\s', '', 'g'),
                  'ABCEHKMOPTX‐‑‒–—−', 'АВСЕНКМОРТХ------') COLLATE "C"
                  FROM '^[А-ЯЁ]+[1-9][0-9]?[А-ЯЁ]+-([1-6])[0-9]{2}[А-ЯЁ]+-[0-9]{2}$')::integer,
        nullif(recorded, 0),
        legacy.parts[1]::integer, legacy.parts[2]::integer)
    FROM (SELECT regexp_match(club_casefold(raw_group) COLLATE pg_unicode_fast,
          '\m([1-6])(?:-й)?\s*курс\M|\mкурс\s*([1-6])\M') AS parts) legacy
$$;

CREATE FUNCTION club_map_cohort(raw_group text, recorded integer, graduate boolean, year integer)
RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE WHEN graduate THEN 'alumni:' || coalesce(nullif(year, 0)::text, '')
        ELSE coalesce(club_study_course(raw_group, recorded)::text, 'unknown') || ':' ||
        CASE WHEN strpos(club_casefold(raw_group), 'курс') > 0
                  AND raw_group COLLATE pg_unicode_fast !~ '(?:^|[-\s])[1-6][0-9]{2}(?:\D|$)' THEN ''
             ELSE coalesce(raw_group, '') END END
$$;

CREATE FUNCTION club_add_work_period(periods int4multirange, first_day date, last_day date)
RETURNS int4multirange LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT CASE WHEN last_day < date_trunc('month', first_day::timestamp)::date THEN periods
        ELSE periods + int4multirange(int4range(
        extract(year FROM first_day)::int * 12 + extract(month FROM first_day)::int,
        extract(year FROM last_day)::int * 12 + extract(month FROM last_day)::int, '[]')) END
$$;
CREATE FUNCTION club_period_months(int4multirange) RETURNS integer LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
AS $$ SELECT coalesce(sum(upper(r) - lower(r)), 0)::integer FROM unnest($1) r $$;
CREATE AGGREGATE club_work_months(date, date) (
    STYPE = int4multirange, INITCOND = '{}', SFUNC = club_add_work_period, FINALFUNC = club_period_months
);

CREATE TABLE club_sqlite_import (
    instance text PRIMARY KEY CHECK (instance IN ('main', 'demo')),
    digest text NOT NULL, imported_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS projects_application_archive (
    id bigint PRIMARY KEY, created_at timestamp NOT NULL,
    opening_id bigint NOT NULL REFERENCES projects_teamopening(id) ON DELETE CASCADE,
    profile_id bigint NOT NULL REFERENCES club_profile(id) ON DELETE CASCADE
);
"""


def install(apps, editor):
    if editor.connection.vendor == "postgresql":
        if editor.connection.pg_version < 180000:
            raise RuntimeError("MAIKoresha requires PostgreSQL 18 or later (Unicode casefold).")
        editor.execute(SQL)


class Migration(migrations.Migration):
    dependencies = [("club", "0019_map_cohorts"), ("projects", "0003_cached_images")]
    operations = [migrations.RunPython(install)]
