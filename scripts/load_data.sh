#!/usr/bin/env bash
# Loads data/csv/*.csv into the schema created by db/01..06:
#   * as the table owner, inside ONE transaction (all-or-nothing)
#   * tables in foreign-key order, with \copy and the column list from each CSV header
#   * every validation trigger fires (the seed data is checked by the same rules as the app);
#     only the audit trigger is suspended (app.bulk_load = on) so seeding does not flood audit_log
#   * then resets every identity / serial sequence to MAX(id) + 1
#   * finally pins app.today to the dataset's reference date (DATA_REF_DATE, default 2026-11-30)
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/db_env.sh"

CSV_DIR="$ROOT/data/csv"
REF_DATE="${DATA_REF_DATE:-2026-11-30}"
TABLES=(court judge client client_phone lawyer lawyer_specialization party legal_case case_assignment
        case_party case_note hearing document time_entry invoice payment app_user)

[ -d "$CSV_DIR" ] || { echo "ERROR: $CSV_DIR not found - run: python scripts/generate_data.py" >&2; exit 1; }

sql() {
    echo '\set QUIET on'
    echo 'BEGIN;'
    echo "DO \$\$ BEGIN PERFORM set_config('app.bulk_load', 'on', true); PERFORM set_config('app.today', '$REF_DATE', true); END \$\$;"
    local IFS=,
    echo "TRUNCATE ${TABLES[*]} RESTART IDENTITY CASCADE;"
    unset IFS
    local t header
    for t in "${TABLES[@]}"; do
        [ -f "$CSV_DIR/$t.csv" ] || { echo "ERROR: missing $CSV_DIR/$t.csv" >&2; exit 1; }
        header="$(head -n 1 "$CSV_DIR/$t.csv" | tr -d '\r')"
        echo "\\echo '  loading $t'"
        echo "\\copy $t ($header) FROM 'csv/$t.csv' WITH (FORMAT csv, HEADER true)"
    done
    cat <<'SQL'
DO $$
DECLARE r record; v bigint; n int := 0;
BEGIN
    FOR r IN SELECT c.table_name, c.column_name
             FROM information_schema.columns c
             WHERE c.table_schema = 'public'
               AND (c.is_identity = 'YES' OR c.column_default LIKE 'nextval(%')
    LOOP
        EXECUTE format('SELECT max(%I) FROM %I', r.column_name, r.table_name) INTO v;
        PERFORM setval(pg_get_serial_sequence(format('public.%I', r.table_name), r.column_name), coalesce(v, 0) + 1, false);
        n := n + 1;
    END LOOP;
    RAISE NOTICE 'reset % sequences', n;
END $$;
COMMIT;
SQL
    echo "ALTER DATABASE :\"DBNAME\" SET app.today = '$REF_DATE';"
    echo 'ANALYZE;'
    echo '\set QUIET off'
    echo '\echo'
    local first=1
    for t in "${TABLES[@]}" nlp_analysis audit_log; do
        [ $first -eq 1 ] && first=0 || echo "UNION ALL"
        echo "SELECT '$t' AS table_name, count(*) AS row_count FROM $t"
    done
    echo ";"
}

echo "loading $CSV_DIR (mode: $MODE, reference date $REF_DATE)"
set +e
sql | psql_as owner data -f - 2>&1 | clean_psql_output
rc=${PIPESTATUS[1]}
set -e
[ "$rc" -eq 0 ] && echo "load complete" || echo "LOAD FAILED (exit $rc) - transaction rolled back" >&2
exit "$rc"
