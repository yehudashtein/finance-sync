"""Read-only analysis over data/finance.db.

Deliberately independent of the fetching layer: nothing here imports from
`core/` or `sources/`, and the transactions database is opened read-only.
Review state (what you already looked at) lives in its own file,
data/analysis.db.
"""
