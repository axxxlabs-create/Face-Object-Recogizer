# SQLite migration note (v1.10.11 source hotfix)

The project can preserve legacy `scan_failures` rows that use the older
`category` and `updated_at` columns. The migration runs **before** creating
indexes or querying the `kind` column; it adds missing `kind`, `reason`,
`attempts`, `first_seen`, `last_seen`, and `fingerprint` columns as needed.
Historical `id`, `path`, `reason`, and `attempts` values are preserved.

**Back up the SQLite library before upgrading.** Never run schema changes while
an organizer process is active; SQLite WAL databases should be backed up with
SQLite's online backup API rather than by copying the main `.sqlite3` file while
it is open. The migration has a synthetic regression test in
`test_scan_failures.py`. It does not prove the live-device error came from this
specific table; request the complete stack trace if it persists.

The entire application source remains v1.10.11; this is a source-level schema
compatibility hotfix, not a rebuilt/retagged binary release.
