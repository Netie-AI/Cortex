-- The plant database: what the collector writes, what is worked out from it, and the few views that DMS may read.
--
-- It can be run again on a database that has it already. PostgreSQL 14 or newer. Nothing in here can reach a machine.
--
--   intake.readings   the collector puts raw readings here and nothing stays: they are taken in at once, below
--   intake.held       readings that could not be taken in, kept with the reason, so nothing is lost
--   plant.*           the readings (UTC), the hours, how each machine stood, and the views for DMS
--
-- A reading that is wrong is never made right by guessing. It is kept and marked: good, doubtful (outside what it can be),
-- bad (the machine said so itself, or it is no number) or clock (from the future: the collector's clock is wrong). Only
-- good ones are averaged, and only good ones say how a machine stands.

\set ON_ERROR_STOP on
BEGIN;

CREATE SCHEMA IF NOT EXISTS plant;
CREATE SCHEMA IF NOT EXISTS intake;
REVOKE ALL ON SCHEMA plant, intake FROM PUBLIC;

CREATE TABLE IF NOT EXISTS plant.sites (
    site text PRIMARY KEY, name text NOT NULL, tz text NOT NULL DEFAULT 'UTC', made_up boolean NOT NULL DEFAULT false,
    newest timestamptz, got timestamptz, behind_s double precision NOT NULL DEFAULT 0, ahead_s double precision NOT NULL DEFAULT 0, ahead_at timestamptz,
    keep_days integer NOT NULL DEFAULT 90, tidied date
);
CREATE TABLE IF NOT EXISTS plant.devices (
    device_id text PRIMARY KEY, site text NOT NULL REFERENCES plant.sites, name text NOT NULL, line text NOT NULL DEFAULT '', area text NOT NULL DEFAULT '', kind text NOT NULL DEFAULT 'machine',
    place text NOT NULL DEFAULT '', called_before text NOT NULL DEFAULT '', renamed_at timestamptz, gone_at timestamptz, added_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS plant.signals (
    device_id text NOT NULL REFERENCES plant.devices, metric text NOT NULL, label text NOT NULL, unit text NOT NULL DEFAULT '', role text NOT NULL DEFAULT '', source text NOT NULL DEFAULT '',
    times double precision NOT NULL DEFAULT 1, plus double precision NOT NULL DEFAULT 0, bit smallint, wraps double precision, every_s double precision NOT NULL DEFAULT 10,
    can_min double precision, can_max double precision, warn_below double precision, warn_above double precision, runs_op text NOT NULL DEFAULT '', runs_at double precision[] NOT NULL DEFAULT '{}',
    words jsonb NOT NULL DEFAULT '{}', nth integer NOT NULL DEFAULT 0, gone_at timestamptz, PRIMARY KEY (device_id, metric)
);
CREATE TABLE IF NOT EXISTS plant.readings (
    ts timestamptz NOT NULL, site text NOT NULL, device_id text NOT NULL, metric text NOT NULL, value double precision, unit text NOT NULL DEFAULT '', quality text NOT NULL, raw double precision,
    PRIMARY KEY (device_id, metric, ts)
);
CREATE INDEX IF NOT EXISTS readings_ts ON plant.readings USING brin (ts);
CREATE TABLE IF NOT EXISTS plant.latest (
    device_id text NOT NULL, metric text NOT NULL, ts timestamptz NOT NULL, value double precision, quality text NOT NULL, PRIMARY KEY (device_id, metric)
);
-- One line for each local hour of the site. made: how many more a counter showed, for signals that count.
CREATE TABLE IF NOT EXISTS plant.hours (
    device_id text NOT NULL, metric text NOT NULL, hour timestamptz NOT NULL, n bigint NOT NULL, total double precision NOT NULL, low double precision NOT NULL, high double precision NOT NULL, made double precision,
    PRIMARY KEY (device_id, metric, hour)
);
-- How each machine stood, one line for each stretch: runs, stopped, or unknown (nothing came, or nothing that could be trusted).
CREATE TABLE IF NOT EXISTS plant.states (
    device_id text NOT NULL, began timestamptz NOT NULL, ended timestamptz, state text NOT NULL, code double precision, PRIMARY KEY (device_id, began)
);
CREATE TABLE IF NOT EXISTS plant.cursors (
    device_id text PRIMARY KEY, walked timestamptz, seen timestamptz, state text, began timestamptz, code double precision, fault double precision, beat double precision, moved timestamptz
);
CREATE TABLE IF NOT EXISTS plant.strangers (
    site text NOT NULL, device_id text NOT NULL, metric text NOT NULL, first_at timestamptz NOT NULL, last_at timestamptz NOT NULL, n bigint NOT NULL, PRIMARY KEY (site, device_id, metric)
);

-- What the collector may write to, and nothing else. The first word of these comments tells Telegraf which columns are tags.
CREATE TABLE IF NOT EXISTS intake.readings (ts timestamptz, site text, device_id text, metric text, value double precision, "Quality" text);
COMMENT ON COLUMN intake.readings.site IS 'tag';
COMMENT ON COLUMN intake.readings.device_id IS 'tag';
COMMENT ON COLUMN intake.readings.metric IS 'tag';
CREATE TABLE IF NOT EXISTS intake.held (LIKE intake.readings, held_at timestamptz NOT NULL DEFAULT now(), why text NOT NULL);

-- When nothing usable came for this long, nobody knows how the machine stands.
CREATE OR REPLACE FUNCTION plant.quiet_s(every_s double precision) RETURNS double precision LANGUAGE sql IMMUTABLE AS $$ SELECT greatest(3 * every_s, 60) $$;

CREATE OR REPLACE FUNCTION plant.runs(op text, at double precision[], value double precision) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE op WHEN '>' THEN value > at[1] WHEN '<' THEN value < at[1] WHEN '>=' THEN value >= at[1] WHEN '<=' THEN value <= at[1] ELSE value = ANY (at) END
$$;

-- Walk on from where this machine was last looked at. The same walk serves live readings, a backlog and a rebuild.
CREATE OR REPLACE FUNCTION plant.walk(the_device text) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, plant, pg_temp AS $$
DECLARE c plant.cursors; r record; gap interval; beats boolean; now_state text;
BEGIN
    INSERT INTO plant.cursors (device_id) VALUES (the_device) ON CONFLICT DO NOTHING;
    SELECT * INTO c FROM plant.cursors WHERE device_id = the_device FOR UPDATE;
    SELECT make_interval(secs => plant.quiet_s(max(every_s))) INTO gap FROM plant.signals WHERE device_id = the_device AND role = 'state' AND gone_at IS NULL;
    IF gap IS NULL THEN RETURN; END IF;
    SELECT count(*) > 0 INTO beats FROM plant.signals WHERE device_id = the_device AND role = 'alive' AND gone_at IS NULL;
    FOR r IN
        SELECT x.ts, x.value, s.role, s.runs_op, s.runs_at FROM plant.signals s JOIN plant.readings x ON x.device_id = s.device_id AND x.metric = s.metric
        WHERE s.device_id = the_device AND s.role IN ('state', 'fault', 'alive') AND s.gone_at IS NULL AND x.quality = 'good' AND x.ts > coalesce(c.walked, '-infinity')
        ORDER BY x.ts, CASE s.role WHEN 'alive' THEN 0 WHEN 'fault' THEN 1 ELSE 2 END
    LOOP
        c.walked := r.ts;
        IF r.role = 'alive' THEN
            IF c.beat IS DISTINCT FROM r.value THEN c.beat := r.value; c.moved := r.ts; END IF;
            CONTINUE;
        ELSIF r.role = 'fault' THEN
            c.fault := nullif(r.value, 0);
            IF c.state = 'stopped' AND c.code IS NULL AND c.fault IS NOT NULL THEN
                c.code := c.fault;
                UPDATE plant.states SET code = c.code WHERE device_id = the_device AND began = c.began;
            END IF;
            CONTINUE;
        END IF;
        -- The connection answers, but the machine's own counter stands still: what it says is old, so it says nothing.
        IF beats AND (c.moved IS NULL OR r.ts - c.moved > gap) THEN CONTINUE; END IF;
        now_state := CASE WHEN plant.runs(r.runs_op, r.runs_at, r.value) THEN 'runs' ELSE 'stopped' END;
        IF c.state IS NOT NULL AND r.ts - c.seen > gap THEN  -- nobody knows what it did in between
            UPDATE plant.states SET ended = c.seen WHERE device_id = the_device AND began = c.began;
            DELETE FROM plant.states WHERE device_id = the_device AND began = c.began AND ended = began;
            INSERT INTO plant.states VALUES (the_device, c.seen, r.ts, 'unknown', NULL) ON CONFLICT (device_id, began) DO UPDATE SET ended = EXCLUDED.ended, state = 'unknown', code = NULL;
            c.state := NULL;
        END IF;
        IF c.state IS DISTINCT FROM now_state THEN
            IF c.state IS NOT NULL THEN UPDATE plant.states SET ended = r.ts WHERE device_id = the_device AND began = c.began; END IF;
            c.state := now_state; c.began := r.ts; c.code := CASE WHEN now_state = 'stopped' THEN c.fault END;
            INSERT INTO plant.states VALUES (the_device, c.began, NULL, c.state, c.code) ON CONFLICT (device_id, began) DO UPDATE SET ended = NULL, state = EXCLUDED.state, code = EXCLUDED.code;
        END IF;
        c.seen := r.ts;
    END LOOP;
    UPDATE plant.cursors SET walked = c.walked, seen = c.seen, state = c.state, began = c.began, code = c.code, fault = c.fault, beat = c.beat, moved = c.moved WHERE device_id = the_device;
END $$;

-- Readings came for a time that was looked at already (a backlog, a second collector). Go back to the start of the stretch they fall in, and walk
-- again from there: the start of a stretch is a moment that is known for sure, the middle of one is not.
CREATE OR REPLACE FUNCTION plant.back_to(the_device text, at timestamptz) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, plant, pg_temp AS $$
DECLARE r timestamptz; f double precision; b record;
BEGIN
    PERFORM 1 FROM plant.cursors WHERE device_id = the_device FOR UPDATE;
    SELECT max(began) INTO r FROM plant.states WHERE device_id = the_device AND state != 'unknown' AND began < at;
    DELETE FROM plant.states WHERE device_id = the_device AND (r IS NULL OR began >= r);
    IF r IS NULL THEN DELETE FROM plant.cursors WHERE device_id = the_device; RETURN; END IF;
    SELECT nullif(x.value, 0) INTO f FROM plant.readings x JOIN plant.signals g USING (device_id, metric) WHERE x.device_id = the_device AND g.role = 'fault' AND x.quality = 'good' AND x.ts < r ORDER BY x.ts DESC LIMIT 1;
    -- The life sign moved not long before, or this stretch would not have begun.
    SELECT y.value, y.moved INTO b FROM (
        SELECT x.ts, x.value, max(CASE WHEN x.value IS DISTINCT FROM x.was THEN x.ts END) OVER (ORDER BY x.ts) AS moved FROM (
            SELECT z.ts, z.value, lag(z.value) OVER (ORDER BY z.ts) AS was FROM (
                SELECT o.ts, o.value FROM plant.readings o JOIN plant.signals g USING (device_id, metric) WHERE o.device_id = the_device AND g.role = 'alive' AND o.quality = 'good' AND o.ts < r ORDER BY o.ts DESC LIMIT 5000
            ) z
        ) x
    ) y ORDER BY y.ts DESC LIMIT 1;
    UPDATE plant.cursors SET walked = r - interval '1 microsecond', seen = NULL, state = NULL, began = NULL, code = NULL, fault = f, beat = b.value, moved = b.moved WHERE device_id = the_device;
END $$;

-- How many more a counter showed in each of these hours. A counter that jumps far back was set to zero, or was full and began again.
-- One that goes back a little was put right by somebody: that made nothing. Too few is said rather than too many.
CREATE OR REPLACE FUNCTION plant.count_hours(the_device text, the_metric text, first_hour timestamptz, last_hour timestamptz) RETURNS void LANGUAGE sql SET search_path = pg_catalog, plant, pg_temp AS $$
    WITH g AS (SELECT wraps, tz FROM plant.signals JOIN plant.devices USING (device_id) JOIN plant.sites USING (site) WHERE device_id = the_device AND metric = the_metric),
    r AS (
        SELECT ts, value FROM plant.readings WHERE device_id = the_device AND metric = the_metric AND quality = 'good' AND ts >= first_hour AND ts < last_hour + interval '2 hours'
        UNION ALL (SELECT ts, value FROM plant.readings WHERE device_id = the_device AND metric = the_metric AND quality = 'good' AND ts < first_hour ORDER BY ts DESC LIMIT 1)
    ),
    d AS (SELECT ts, value, lag(value) OVER (ORDER BY ts) AS before FROM r),
    m AS (
        SELECT date_trunc('hour', ts, g.tz) AS hour, sum(CASE WHEN before IS NULL THEN 0 WHEN value >= before THEN value - before
            WHEN g.wraps IS NOT NULL AND before > 0.9 * g.wraps AND value < 0.1 * g.wraps THEN value + g.wraps - before WHEN value <= before / 2 THEN value ELSE 0 END) AS made
        FROM d, g WHERE ts >= first_hour GROUP BY 1
    )
    UPDATE plant.hours h SET made = m.made FROM m WHERE h.device_id = the_device AND h.metric = the_metric AND h.hour = m.hour
$$;

-- Everything the collector just wrote, taken in with one statement each: a flood of a million is the same work as ten.
CREATE OR REPLACE FUNCTION intake.take() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, plant, pg_temp AS $$
DECLARE d record; t record;
BEGIN
    BEGIN
        CREATE TEMP TABLE IF NOT EXISTS batch_ (ts timestamptz, site text, device_id text, metric text, value double precision, unit text, quality text, raw double precision, role text, tz text) ON COMMIT DELETE ROWS;
        TRUNCATE pg_temp.batch_;

        INSERT INTO plant.strangers AS s
            SELECT coalesce(left(n.site, 40), ''), left(coalesce(n.device_id, ''), 80), left(coalesce(n.metric, ''), 80), now(), now(), count(*) FROM came n
            LEFT JOIN plant.devices v ON v.device_id = n.device_id AND v.site = n.site AND v.gone_at IS NULL LEFT JOIN plant.signals g ON g.device_id = v.device_id AND g.metric = n.metric AND g.gone_at IS NULL
            WHERE g.metric IS NULL OR n.ts IS NULL GROUP BY 1, 2, 3 ORDER BY 1, 2, 3 LIMIT greatest(0, 500 - (SELECT count(*) FROM plant.strangers))
        ON CONFLICT (site, device_id, metric) DO UPDATE SET last_at = EXCLUDED.last_at, n = s.n + EXCLUDED.n;

        INSERT INTO pg_temp.batch_
            SELECT DISTINCT ON (device_id, metric, ts) ts, site, device_id, metric, CASE WHEN quality = 'bad' THEN NULL ELSE v END, unit, CASE WHEN quality = 'good' AND (v < can_min OR v > can_max) THEN 'doubtful' ELSE quality END, raw, role, tz
            FROM (
                SELECT n.ts, n.site, n.device_id, n.metric, g.unit, g.role, g.can_min, g.can_max, st.tz, n.value AS raw,
                    CASE WHEN g.bit IS NULL THEN n.value WHEN n.value BETWEEN 0 AND 4294967295 THEN ((n.value::bigint >> g.bit) & 1)::double precision END * g.times + g.plus AS v,
                    CASE WHEN n.value IS NULL OR n.value IN ('NaN', 'Infinity', '-Infinity') OR (n."Quality" IS NOT NULL AND n."Quality" !~ '\(0x0\)\s*$' AND lower(n."Quality") NOT IN ('good', 'ok', '')) THEN 'bad'
                         WHEN n.ts > now() + interval '2 minutes' THEN 'clock' ELSE 'good' END AS quality
                FROM came n JOIN plant.devices v ON v.device_id = n.device_id AND v.site = n.site AND v.gone_at IS NULL JOIN plant.signals g ON g.device_id = n.device_id AND g.metric = n.metric AND g.gone_at IS NULL
                JOIN plant.sites st ON st.site = v.site WHERE n.ts IS NOT NULL
            ) x ORDER BY device_id, metric, ts, quality DESC;

        -- A batch that is sent twice is one batch. What was there already is not counted again.
        WITH kept AS (INSERT INTO plant.readings (ts, site, device_id, metric, value, unit, quality, raw) SELECT ts, site, device_id, metric, value, unit, quality, raw FROM pg_temp.batch_ ORDER BY device_id, metric, ts
                      ON CONFLICT DO NOTHING RETURNING device_id, metric, ts)
        DELETE FROM pg_temp.batch_ b WHERE NOT EXISTS (SELECT 1 FROM kept k WHERE k.device_id = b.device_id AND k.metric = b.metric AND k.ts = b.ts);

        INSERT INTO plant.latest AS l SELECT DISTINCT ON (device_id, metric) device_id, metric, ts, value, quality FROM pg_temp.batch_ WHERE quality != 'clock' ORDER BY device_id, metric, ts DESC
        ON CONFLICT (device_id, metric) DO UPDATE SET ts = EXCLUDED.ts, value = EXCLUDED.value, quality = EXCLUDED.quality WHERE EXCLUDED.ts > l.ts;

        INSERT INTO plant.hours AS h (device_id, metric, hour, n, total, low, high)
            SELECT device_id, metric, date_trunc('hour', ts, tz), count(*), sum(value), min(value), max(value) FROM pg_temp.batch_ WHERE quality = 'good' GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
        ON CONFLICT (device_id, metric, hour) DO UPDATE SET n = h.n + EXCLUDED.n, total = h.total + EXCLUDED.total, low = least(h.low, EXCLUDED.low), high = greatest(h.high, EXCLUDED.high);
        FOR t IN SELECT device_id, metric, date_trunc('hour', min(ts), min(tz)) AS a, date_trunc('hour', max(ts), min(tz)) AS b FROM pg_temp.batch_ WHERE role = 'count' AND quality = 'good' GROUP BY 1, 2 ORDER BY 1, 2 LOOP
            PERFORM plant.count_hours(t.device_id, t.metric, t.a, t.b);
        END LOOP;

        FOR d IN SELECT b.device_id, min(b.ts) AS first, (SELECT walked FROM plant.cursors c WHERE c.device_id = b.device_id) AS walked FROM pg_temp.batch_ b WHERE role IN ('state', 'fault', 'alive') AND quality = 'good' GROUP BY 1 ORDER BY 1 LOOP
            IF d.first <= d.walked THEN PERFORM plant.back_to(d.device_id, d.first); END IF;
            PERFORM plant.walk(d.device_id);
        END LOOP;

        UPDATE plant.sites s SET got = now(), newest = greatest(s.newest, x.newest), behind_s = coalesce(greatest(0, extract(epoch FROM now() - x.newest)), s.behind_s),
            ahead_s = CASE WHEN x.ahead > 0 THEN x.ahead ELSE s.ahead_s END, ahead_at = CASE WHEN x.ahead > 0 THEN now() ELSE s.ahead_at END
        FROM (SELECT site, max(ts) FILTER (WHERE quality != 'clock') AS newest, max(extract(epoch FROM ts - now())) FILTER (WHERE quality = 'clock') AS ahead FROM pg_temp.batch_ GROUP BY site) x WHERE x.site = s.site;

        IF EXISTS (SELECT 1 FROM plant.sites WHERE tidied IS DISTINCT FROM current_date) THEN  -- once a day; the hours and the stretches stay
            DELETE FROM plant.readings r USING plant.sites s WHERE r.site = s.site AND r.ts < now() - make_interval(days => s.keep_days);
            UPDATE plant.sites SET tidied = current_date;
        END IF;
    EXCEPTION WHEN OTHERS THEN
        -- An error here would make the collector throw the batch away. It is kept, with the reason, and the page says so.
        INSERT INTO intake.held SELECT n.*, now(), SQLSTATE || ' ' || SQLERRM FROM came n;
    END;
    DELETE FROM intake.readings;
    RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS take ON intake.readings;
CREATE TRIGGER take AFTER INSERT ON intake.readings REFERENCING NEW TABLE AS came FOR EACH STATEMENT EXECUTE FUNCTION intake.take();

-- After a mistake in the sheet was put right (scaling, a range, when it counts as running, the time zone): work the history out again from what the machine really said.
CREATE OR REPLACE FUNCTION plant.work_out_again(the_device text) RETURNS text LANGUAGE plpgsql SET search_path = pg_catalog, plant, pg_temp AS $$
DECLARE t record; n bigint;
BEGIN
    PERFORM 1 FROM plant.cursors WHERE device_id = the_device FOR UPDATE;
    UPDATE plant.readings r SET unit = x.unit, value = x.v, quality = CASE WHEN x.v < x.can_min OR x.v > x.can_max THEN 'doubtful' ELSE 'good' END
        FROM (SELECT o.metric, o.ts, g.unit, g.can_min, g.can_max, CASE WHEN g.bit IS NULL THEN o.raw WHEN o.raw BETWEEN 0 AND 4294967295 THEN ((o.raw::bigint >> g.bit) & 1)::double precision END * g.times + g.plus AS v
              FROM plant.readings o JOIN plant.signals g USING (device_id, metric) WHERE o.device_id = the_device) x
        WHERE r.device_id = the_device AND r.metric = x.metric AND r.ts = x.ts AND r.quality IN ('good', 'doubtful');
    GET DIAGNOSTICS n = ROW_COUNT;
    DELETE FROM plant.hours h WHERE device_id = the_device AND hour >= (SELECT min(ts) FROM plant.readings r WHERE r.device_id = the_device);
    INSERT INTO plant.hours (device_id, metric, hour, n, total, low, high)
        SELECT r.device_id, r.metric, date_trunc('hour', r.ts, s.tz), count(*), sum(value), min(value), max(value) FROM plant.readings r JOIN plant.sites s USING (site) WHERE r.device_id = the_device AND quality = 'good' GROUP BY 1, 2, 3
        ON CONFLICT (device_id, metric, hour) DO UPDATE SET n = EXCLUDED.n, total = EXCLUDED.total, low = EXCLUDED.low, high = EXCLUDED.high;
    FOR t IN SELECT h.metric, min(h.hour) AS a, max(h.hour) AS b FROM plant.hours h JOIN plant.signals g USING (device_id, metric) WHERE h.device_id = the_device AND g.role = 'count' GROUP BY 1 LOOP
        PERFORM plant.count_hours(the_device, t.metric, t.a, t.b);
    END LOOP;
    INSERT INTO plant.latest AS l SELECT DISTINCT ON (metric) the_device, metric, ts, value, quality FROM plant.readings WHERE device_id = the_device AND quality != 'clock' ORDER BY metric, ts DESC
        ON CONFLICT (device_id, metric) DO UPDATE SET value = EXCLUDED.value, quality = EXCLUDED.quality, ts = EXCLUDED.ts;
    DELETE FROM plant.states WHERE device_id = the_device AND began >= (SELECT min(ts) FROM plant.readings r WHERE r.device_id = the_device);
    DELETE FROM plant.cursors WHERE device_id = the_device;
    PERFORM plant.walk(the_device);
    RETURN n || ' readings worked out again';
END $$;

-- What was held back, once the reason is gone.
CREATE OR REPLACE FUNCTION intake.try_again() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, plant, pg_temp AS $$
DECLARE n bigint;
BEGIN
    WITH back AS (DELETE FROM intake.held RETURNING ts, site, device_id, metric, value, "Quality") INSERT INTO intake.readings SELECT * FROM back;
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;
END $$;

-- The sheet, as sheet.py wrote it. A machine keeps its id for life: a new name is only a new name. What is not in the sheet any more is put away, not deleted.
CREATE OR REPLACE FUNCTION plant.take_sheet(sheet jsonb) RETURNS SETOF text LANGUAGE plpgsql SET search_path = pg_catalog, plant, pg_temp AS $$
DECLARE the_site text := sheet->'site'->>'site'; d jsonb; g jsonb; old plant.signals;
BEGIN
    PERFORM now() AT TIME ZONE (sheet->'site'->>'tz');  -- an unknown time zone stops here
    INSERT INTO plant.sites (site, name, tz, made_up) VALUES (the_site, sheet->'site'->>'name', sheet->'site'->>'tz', (sheet->'site'->>'made_up')::boolean)
        ON CONFLICT (site) DO UPDATE SET name = EXCLUDED.name, tz = EXCLUDED.tz, made_up = EXCLUDED.made_up;
    FOR d IN SELECT * FROM jsonb_array_elements(sheet->'devices') LOOP
        IF EXISTS (SELECT 1 FROM plant.devices WHERE device_id = d->>'device_id' AND site != the_site) THEN
            RAISE EXCEPTION 'The machine % is already at another site. Give this one another id.', d->>'device_id';
        END IF;
        INSERT INTO plant.devices AS v (device_id, site, name, line, area, kind, place) VALUES (d->>'device_id', the_site, d->>'name', d->>'line', d->>'area', d->>'kind', d->>'place')
            ON CONFLICT (device_id) DO UPDATE SET name = EXCLUDED.name, line = EXCLUDED.line, area = EXCLUDED.area, kind = EXCLUDED.kind, place = EXCLUDED.place, gone_at = NULL,
                called_before = CASE WHEN v.name != EXCLUDED.name THEN v.name ELSE v.called_before END, renamed_at = CASE WHEN v.name != EXCLUDED.name THEN now() ELSE v.renamed_at END;
        FOR g IN SELECT x || jsonb_build_object('nth', n) FROM jsonb_array_elements(d->'signals') WITH ORDINALITY AS o(x, n) LOOP
            SELECT * INTO old FROM plant.signals WHERE device_id = d->>'device_id' AND metric = g->>'metric';
            INSERT INTO plant.signals (device_id, metric, label, unit, role, source, times, plus, bit, wraps, every_s, can_min, can_max, warn_below, warn_above, runs_op, runs_at, words, nth) VALUES (
                d->>'device_id', g->>'metric', g->>'label', g->>'unit', g->>'role', g->>'source', (g->>'times')::double precision, (g->>'plus')::double precision, (g->>'bit')::smallint, (g->>'wraps')::double precision, (g->>'every_s')::double precision,
                (g->>'can_min')::double precision, (g->>'can_max')::double precision, (g->>'warn_below')::double precision, (g->>'warn_above')::double precision, g->>'runs_op',
                ARRAY(SELECT x::double precision FROM jsonb_array_elements_text(g->'runs_at') x), g->'words', (g->>'nth')::integer)
            ON CONFLICT (device_id, metric) DO UPDATE SET label = EXCLUDED.label, unit = EXCLUDED.unit, role = EXCLUDED.role, source = EXCLUDED.source, times = EXCLUDED.times, plus = EXCLUDED.plus, bit = EXCLUDED.bit, wraps = EXCLUDED.wraps,
                every_s = EXCLUDED.every_s, can_min = EXCLUDED.can_min, can_max = EXCLUDED.can_max, warn_below = EXCLUDED.warn_below, warn_above = EXCLUDED.warn_above, runs_op = EXCLUDED.runs_op, runs_at = EXCLUDED.runs_at, words = EXCLUDED.words, nth = EXCLUDED.nth, gone_at = NULL;
            IF old.device_id IS NOT NULL AND (old.times, old.plus, old.unit, old.role, old.runs_op, old.runs_at) IS DISTINCT FROM (SELECT (n.times, n.plus, n.unit, n.role, n.runs_op, n.runs_at) FROM plant.signals n WHERE n.device_id = old.device_id AND n.metric = old.metric) THEN
                RETURN NEXT format('%s, %s: read in another way from now on. If the old way was a mistake, run: SELECT plant.work_out_again(%L);', d->>'name', g->>'label', d->>'device_id');
            END IF;
        END LOOP;
        UPDATE plant.signals SET gone_at = now() WHERE device_id = d->>'device_id' AND gone_at IS NULL AND metric NOT IN (SELECT x->>'metric' FROM jsonb_array_elements(d->'signals') x);
    END LOOP;
    FOR d IN SELECT to_jsonb(v) FROM plant.devices v WHERE v.site = the_site AND v.gone_at IS NULL AND v.device_id NOT IN (SELECT x->>'device_id' FROM jsonb_array_elements(sheet->'devices') x) LOOP
        UPDATE plant.devices SET gone_at = now() WHERE device_id = d->>'device_id';
        RETURN NEXT format('%s (%s) is not in the sheet any more. It is put away, and its history stays.', d->>'name', d->>'device_id');
    END LOOP;
    DELETE FROM plant.strangers s USING plant.devices v, plant.signals g WHERE v.device_id = s.device_id AND v.site = s.site AND g.device_id = v.device_id AND g.metric = s.metric AND v.gone_at IS NULL AND g.gone_at IS NULL;
END $$;

-- The views for DMS. Each stands by itself, small enough for a daily copy, and each says when it was asked.

DROP VIEW IF EXISTS plant.machines_now, plant.machine_signals, plant.machine_stops, plant.machine_states, plant.machine_days, plant.machine_hours, plant.machine_today;

CREATE VIEW plant.machines_now AS
SELECT v.device_id AS machine_id, v.name AS machine, v.line, v.area, v.kind, v.place, s.name AS site, s.tz AS time_zone,
    CASE WHEN c.state IS NULL THEN 'unknown' WHEN now() - c.seen > make_interval(secs => q.quiet) THEN 'unknown' ELSE c.state END AS state,
    c.state AS last_state, c.began AS last_state_since, c.code AS stop_code, coalesce(q.words ->> trim_scale(c.code::numeric)::text, '') AS stop_reason,
    CASE WHEN q.has_state THEN c.seen ELSE q.newest END AS last_reading_at,
    q.quiet AS quiet_after_s, q.has_state AS tells_state, now() AS asked_at, s.newest AS site_reading_at, s.got AS site_arrived_at, s.behind_s AS site_behind_s,
    CASE WHEN s.ahead_at > now() - interval '15 minutes' THEN s.ahead_s ELSE 0 END AS site_clock_ahead_s, (SELECT count(*) FROM plant.strangers x WHERE x.last_at > now() - interval '1 day') AS unknown_signals,
    (SELECT count(*) FROM intake.held) AS held_readings, s.made_up, v.called_before, v.renamed_at
FROM plant.devices v JOIN plant.sites s USING (site) LEFT JOIN plant.cursors c USING (device_id)
CROSS JOIN LATERAL (
    SELECT max(l.ts) AS newest, coalesce(bool_or(g.role = 'state'), false) AS has_state,
        plant.quiet_s(coalesce(max(g.every_s) FILTER (WHERE g.role = 'state'), min(g.every_s), 10)) AS quiet, (array_agg(g.words) FILTER (WHERE g.role = 'fault'))[1] AS words
    FROM plant.signals g LEFT JOIN plant.latest l USING (device_id, metric) WHERE g.device_id = v.device_id AND g.gone_at IS NULL
) q WHERE v.gone_at IS NULL;

CREATE VIEW plant.machine_signals AS
SELECT g.device_id AS machine_id, v.name AS machine, g.metric, g.label, g.role, l.value, g.unit, l.quality, l.ts AS read_at, g.warn_below, g.warn_above, plant.quiet_s(g.every_s) AS quiet_after_s, g.every_s, g.source,
    CASE WHEN g.times = 1 AND g.plus = 0 THEN '' ELSE 'times ' || g.times || CASE WHEN g.plus = 0 THEN '' ELSE ', plus ' || g.plus END END AS scaling,
    CASE WHEN l.quality = 'good' THEN coalesce(g.words ->> trim_scale(l.value::numeric)::text, '') ELSE '' END AS means, g.nth AS nth, now() AS asked_at
FROM plant.signals g JOIN plant.devices v USING (device_id) LEFT JOIN plant.latest l USING (device_id, metric) WHERE g.gone_at IS NULL AND v.gone_at IS NULL;

CREATE VIEW plant.machine_stops AS
SELECT t.device_id AS machine_id, v.name AS machine, v.line, t.began AS stopped_at, t.ended AS ended_at, coalesce(t.ended, c.seen) AS known_until,
    extract(epoch FROM coalesce(t.ended, c.seen) - t.began)::double precision AS seconds, t.code AS stop_code,
    coalesce((SELECT g.words ->> trim_scale(t.code::numeric)::text FROM plant.signals g WHERE g.device_id = t.device_id AND g.role = 'fault' LIMIT 1), '') AS stop_reason,
    coalesce((SELECT x.state FROM plant.states x WHERE x.device_id = t.device_id AND x.began = t.ended), '') AS then_state, now() AS asked_at
FROM plant.states t JOIN plant.devices v USING (device_id) JOIN plant.cursors c USING (device_id) WHERE t.state = 'stopped';

CREATE VIEW plant.machine_states AS
SELECT t.device_id AS machine_id, v.name AS machine, t.state, t.began AS from_at, coalesce(t.ended, c.seen) AS to_at, t.ended IS NULL AS still, t.code AS stop_code
FROM plant.states t JOIN plant.devices v USING (device_id) JOIN plant.cursors c USING (device_id) WHERE coalesce(t.ended, c.seen) > now() - interval '35 days';

-- By the calendar day of the site. The three add up to the part of the day that is over, or to less when the machine came later.
CREATE VIEW plant.machine_days AS
WITH parts AS (
    SELECT t.device_id, t.state, (t.began >= (d.day AT TIME ZONE s.tz)) AS begins, d.day::date AS day,
        extract(epoch FROM least(coalesce(t.ended, c.seen), (d.day + interval '1 day') AT TIME ZONE s.tz) - greatest(t.began, d.day AT TIME ZONE s.tz))::double precision AS seconds
    FROM plant.states t JOIN plant.cursors c USING (device_id) JOIN plant.devices v USING (device_id) JOIN plant.sites s USING (site)
    CROSS JOIN LATERAL generate_series(date_trunc('day', greatest(t.began, now() - interval '35 days') AT TIME ZONE s.tz), date_trunc('day', coalesce(t.ended, c.seen) AT TIME ZONE s.tz), interval '1 day') AS d(day)
    WHERE v.gone_at IS NULL AND coalesce(t.ended, c.seen) > now() - interval '35 days'
), made AS (
    SELECT h.device_id, (h.hour AT TIME ZONE s.tz)::date AS day, sum(h.made) AS made FROM plant.hours h JOIN plant.signals g USING (device_id, metric) JOIN plant.devices v USING (device_id) JOIN plant.sites s USING (site)
    WHERE g.role = 'count' AND g.gone_at IS NULL AND h.hour > now() - interval '35 days' GROUP BY 1, 2
), sums AS (
    SELECT device_id, day, sum(seconds) FILTER (WHERE state = 'runs') AS runs, sum(seconds) FILTER (WHERE state = 'stopped') AS stopped, sum(seconds) FILTER (WHERE state = 'unknown') AS unknown, count(*) FILTER (WHERE state = 'stopped' AND begins) AS stops
    FROM parts GROUP BY 1, 2
)
SELECT device_id AS machine_id, v.name AS machine, v.line, day, coalesce(runs, 0) AS running_s, coalesce(stopped, 0) AS stopped_s, coalesce(unknown, 0) AS unknown_s, coalesce(stops, 0) AS stops, made, now() AS asked_at
FROM sums FULL JOIN made USING (device_id, day) JOIN plant.devices v USING (device_id) WHERE v.gone_at IS NULL;

CREATE VIEW plant.machine_hours AS
SELECT h.device_id AS machine_id, v.name AS machine, h.metric, g.label, g.unit, h.hour, h.total / h.n AS average, h.low AS lowest, h.high AS highest, h.n AS readings, h.made
FROM plant.hours h JOIN plant.signals g USING (device_id, metric) JOIN plant.devices v USING (device_id) WHERE v.gone_at IS NULL AND g.gone_at IS NULL AND h.hour > now() - interval '400 days';

CREATE VIEW plant.machine_today AS
SELECT r.device_id AS machine_id, r.metric, to_timestamp(floor(extract(epoch FROM r.ts) / 300) * 300) AS five_minutes, avg(r.value) AS average, min(r.value) AS lowest, max(r.value) AS highest, count(*) AS readings
FROM plant.readings r WHERE r.ts > now() - interval '25 hours' AND r.quality = 'good' GROUP BY 1, 2, 3;

COMMENT ON VIEW plant.machines_now IS 'One line for each machine: how it stands at asked_at. state is runs, stopped or unknown. unknown means that no trusted reading came for longer than quiet_after_s; last_state is then only what it was at last_reading_at.';
COMMENT ON VIEW plant.machine_signals IS 'The newest reading of each signal of each machine, with its unit, its quality and the time it was read (read_at, UTC).';
COMMENT ON VIEW plant.machine_stops IS 'Each time a machine stood still: from stopped_at to ended_at (empty while it still stands), its length in seconds as far as it is known, and the reason the machine gave. All times UTC.';
COMMENT ON VIEW plant.machine_states IS 'How each machine stood over the last 35 days, one line for each stretch from from_at to to_at (UTC): runs, stopped or unknown.';
COMMENT ON VIEW plant.machine_days IS 'For each machine and calendar day at the site: seconds running, stopped and unknown, how many stops began, and how many pieces its counter showed (made).';
COMMENT ON VIEW plant.machine_hours IS 'For each signal and hour: average, lowest, highest of the good readings, and how many readings there were. For counters, made is how many more it showed.';
COMMENT ON VIEW plant.machine_today IS 'The last 25 hours of each signal in steps of five minutes. A step without a line had no good reading.';

-- Two logins. Give each a password: ALTER ROLE plant_collector PASSWORD '...'; ALTER ROLE plant_reader PASSWORD '...';
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'plant_collector') THEN CREATE ROLE plant_collector LOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'plant_reader') THEN CREATE ROLE plant_reader LOGIN; END IF;
END $$;
ALTER ROLE plant_reader SET default_transaction_read_only = on;
DO $$ BEGIN EXECUTE format('REVOKE TEMPORARY, CREATE ON DATABASE %I FROM PUBLIC', current_database()); END $$;  -- so the collector cannot put a table of its own in the way
REVOKE ALL ON ALL TABLES IN SCHEMA plant, intake FROM PUBLIC, plant_collector, plant_reader;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA plant, intake FROM PUBLIC;
GRANT USAGE ON SCHEMA intake TO plant_collector;
GRANT INSERT ON intake.readings TO plant_collector;
GRANT USAGE ON SCHEMA plant TO plant_reader;
GRANT EXECUTE ON FUNCTION plant.quiet_s(double precision) TO plant_reader;
GRANT SELECT ON plant.machines_now, plant.machine_signals, plant.machine_stops, plant.machine_states, plant.machine_days, plant.machine_hours, plant.machine_today TO plant_reader;

COMMIT;
