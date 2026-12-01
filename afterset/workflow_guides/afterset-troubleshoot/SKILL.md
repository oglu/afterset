---
name: afterset-troubleshoot
description: Investigate an explicitly requested Afterset connection, tool failure or technical behavior and return to the user's prior workflow afterward.
---

Read [shared boundaries](../references/shared.md) and [troubleshooting](../references/troubleshooting.md).
A tool error during recording is not itself a request for technical diagnostics;
repair it within that workflow. For an explicit diagnostic request, provide only
technical identifiers or payload details needed for that request. Respect explicit
no-read, no-sync and no-save boundaries. A diagnostic request does not authorize
new writes or retries when the user excludes them.

When the user resumes recording, retain established session, confirmed mappings
and constraints. Return to ordinary language: previous authorization to show IDs,
fingerprints or revision and schema details applies only to the diagnostic request.
An unchanged reviewed draft can be applied once approved; otherwise show it first.
