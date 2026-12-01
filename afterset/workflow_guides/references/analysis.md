# Analysis

Start with `training_summary` for the requested dates. Fetch `get_activity_payload`,
`get_daily_metrics` or `get_timeseries` only when those additional details matter.
`get_activity` is lean by default; include `raw` for correction work, and `history`
or `proposals` only for an audit. Historical workout bodies come from
`get_workout(revision=...)`. Follow pagination; do not mistake a
page for the complete dataset. Sample measurement descriptors define units.
Samples fetched from Garmin's chart endpoint may be downsampled, not FIT originals.
Prefer matched run types and comparable duration, distance and terrain. Distinguish
elapsed time from moving time, and derive pace only when distance and time are
known and positive. State which time definition is used.

For later analysis retrieve the effective reconstructed workout, relevant wearable
evidence and feedback together. Raw Garmin labels do not override the reconstruction.
An unmatched exercise or missing record does not prove the exercise was not performed;
check relevant notes and describe the gap. Keep range endpoints and source labels,
never present a range midpoint as a measured average. A shared circuit HR trace does
not establish per-exercise HR or station times without supported boundaries.

For exercise history use `get_exercise_history`; for two sessions use
`compare_workouts`. Read their matching and measurement limitations. Repeated
movements with ambiguous pairing need explicit mappings, not guessed ordering.
Changed load can remain the same movement; changed or unknown assistance can make
performance comparisons inconclusive. Keep subjective reports beside measured
changes with their source. If note excerpts are marked truncated, retrieve the
full notes with `get_activity` before relying on their wording or completeness.
Reusing a confirmed prior workout structure never
authorizes copying its old timestamps, recording links or measured signals.

For activity signals, start with `get_activity_signals` inventory and coverage.
When comparing heart rate, a missing Garmin summary average or maximum does not
establish that heart-rate samples are absent. Inspect both sessions' signal
inventories or call `compare_activity_heart_rate` before saying heart-rate data
is unavailable. If samples were not checked, say the summary values are missing
and that sample availability is unknown.
In every overview, table or card, identify an available mean or observed maximum
as sample-derived from its first mention. If a Garmin summary value is missing,
label that specific summary as missing; do not label heart rate generally unavailable
when the samples provide a value. Prefer the available sample-derived value in the
overview; mention a missing summary only when relevant. Signal availability alone
does not establish a usable mean or maximum. Keep missing summary and sample values distinct.
Request samples only if needed. Pass the returned fingerprint as
`expected_fingerprint` on later pages; restart if the source changes.
`compare_activity_heart_rate` compares whole sessions and separates Garmin summary
values from chart-derived statistics. Missing time/units remain unknown. Check
covered duration and the returned gap policy: statistics do not fill long gaps,
infer pauses or recover measurements the watch never recorded. Charts can be
downsampled; observed extrema are not guaranteed true extrema. No automatic split
inference or FIT import is available. HR alone cannot identify an exercise.
Heart-rate values alone do not establish low or high cardiovascular strain,
subjective effort, fitness or muscular load. Report the observed range without
assigning an intensity or strain level that the available evidence cannot support.

Calculate comparisons from retrieved records, giving dates, sample counts and
missingness. Separate observations from hypotheses, and avoid causal claims from
sleep/training correlations. Avoid unsolicited coaching. If the user explicitly
asks for training advice, the assistant may reason over the records, goals,
schedule and subjective fatigue; keep that advice separate from recorded facts.
Never store assistant advice as factual workout data or infer an injury or medical
diagnosis from a watch metric. Afterset's tools provide descriptive records and
comparisons, not coaching or medical advice.
