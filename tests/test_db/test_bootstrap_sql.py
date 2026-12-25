from netie.db.bootstrap import migration_sql_paths, split_sql_migration_script


def test_migration_file_yields_three_statements():
    node_exec = [p for p in migration_sql_paths() if p.name == "node_executions.sql"][0]
    assert node_exec.exists()
    stmts = split_sql_migration_script(node_exec.read_text(encoding="utf-8"))
    assert len(stmts) == 3
    assert stmts[0].upper().startswith("CREATE TABLE")


def test_sql_split_strips_comments_and_empty():
    script = """
-- leading
CREATE TABLE t (a INT);

-- ignored
CREATE INDEX i ON t (a);
"""
    out = split_sql_migration_script(script)
    assert len(out) == 2
    assert "CREATE TABLE" in out[0]


def test_migration_filename():
    names = {p.name for p in migration_sql_paths()}
    assert "node_executions.sql" in names
    assert "sparse_index.sql" in names
    assert "user_facts.sql" in names


def test_do_block_stays_one_statement():
    """A ``DO $$ ... $$;`` body has inner semicolons; it is still one statement."""
    sparse = [p for p in migration_sql_paths() if p.name == "sparse_index.sql"][0]
    stmts = split_sql_migration_script(sparse.read_text(encoding="utf-8"))
    assert len(stmts) == 1
    assert stmts[0].startswith("DO $$")
    assert stmts[0].rstrip().endswith("END $$;")
    assert "UPDATE public.listings" in stmts[0]


def test_no_bundled_statement_splits_a_dollar_body():
    for path in migration_sql_paths():
        for stmt in split_sql_migration_script(path.read_text(encoding="utf-8")):
            assert stmt.count("$$") % 2 == 0, f"{path.name}: split inside $$: {stmt[:60]!r}"


def test_split_keeps_semicolons_inside_quotes_and_tagged_bodies():
    script = """
INSERT INTO t VALUES ('a;b', 'it''s; fine');
CREATE FUNCTION f() RETURNS int AS $fn$ BEGIN RETURN 1; END; $fn$ LANGUAGE plpgsql;
SELECT $1
"""
    out = split_sql_migration_script(script)
    assert len(out) == 3
    assert out[0] == "INSERT INTO t VALUES ('a;b', 'it''s; fine');"
    assert out[1].startswith("CREATE FUNCTION") and out[1].endswith("LANGUAGE plpgsql;")
    assert out[2] == "SELECT $1;"
