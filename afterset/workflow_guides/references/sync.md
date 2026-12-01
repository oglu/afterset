# Sync

For week/month analysis, prefer `training_summary(start, end)` in ranges of at most
31 days. Each response includes effective workouts, all session notes, a daily
sleep/HRV line with explicit missing days, and the following morning for the final
training day. Do not call `get_activity` once per session for routine analysis.
Compact workouts retain measurement conventions, recording links and field-source
labels, but omit audit bodies; retrieve `get_workout` when full evidence is needed.
Use `data_coverage` to inspect broader availability. Date bounds do not prove every
day is present; describe missing and null fields.
Dates on activities retain Garmin local dates; reading timestamps are UTC.
Use the timezone returned by `data_coverage` when configured. A null timezone
means unspecified: ask before converting UTC timestamps to local session times.
Sleep belongs to Garmin's wake-up date. For evening training followed by sleep,
join to the next calendar date, rather than the same date or next available row.

For a personal-record request, use `sync_overview(start, end, scope)` to inspect
active jobs and overlapping date-range attempts. A completed covering job is an
attempt, not proof that every measurement exists. Partial, failed and interrupted
jobs are not successful coverage; a newer failed attempt does not renew an older
success. An absent or truncated history is unknown. Treat
a covering completed job as fresh for the current day or preceding two days for one
hour, for days 3–30 for 24 hours, and for older days only if it completed after the
end of each requested day in the configured timezone. Assess each day with its own
age and successful covering attempt; combine evidence from separate covering jobs.
Coalesce only missing or stale days into needed
ranges of at most 31 days. Job timestamps are UTC. For activity detail, inspect `enrichment_status`
and use the same age rules on retained payload timestamps; a later failed attempt does
not refresh older data. Explicit cached-only or no-sync instructions override fetching.

Otherwise, start only the missing or stale date range and scope with
`start_garmin_sync` (at most 31 days) without asking permission. Use wellness for
sleep/recovery and activities for workouts. Use `start_activity_enrichment` for
required kinds of selected activities, with `refresh=true` for stale retained data.
Before starting, reuse a compatible active job, or wait for an incompatible active job
to finish; if a start races with another job, recheck the overview once. Poll
`sync_status` at most six times, with at least ten seconds between polls. If still
running, report that state instead of claiming completion. If no active job is visible
after the race, report contention and stop instead of repeatedly starting jobs. A date-range job is compatible only when scope matches and its range contains the
needed dates; wellness does not substitute for activities. For detail, splits or
samples the activity date-range job must have `enrich=true`. An enrichment job is
compatible only when IDs and kinds cover the request and `refresh=true` if any
needed retained kind is stale. Otherwise wait and start the needed targeted refresh.
After the job terminates, recheck exact required payload timestamps and outcomes with
`enrichment_status` and read the resulting records.
Do not repeat a completed sync in the same conversation if data remains unavailable.
Do not automatically retry a partial or failed job in that conversation; disclose
material gaps. Stop on rate limiting and honor service backoff. Explain authentication
blockers. Read tools never initiate sync, and no sync writes to Garmin.
