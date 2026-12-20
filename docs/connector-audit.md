# Connector audit and release decision

## Decision

Use the local Texas pilot for supervised analyst evaluation. A public production launch remains blocked pending access controls, operational testing and independent field validation. The existing broader geographic datasets support discovery, with uneven layer coverage. Project screening against indexed parcels is Texas-only.

## Changes verified locally

| Finding | Resolution |
| --- | --- |
| Flood filtering retained parcels with no mapped flood share | Exclude unknowns when the filter is set and report how many were excluded at that stage. |
| Minimum town and airport distances could admit missing measurements | Exclude missing distances when the minimum is requested. |
| Invalid thresholds and coordinates could reach searches | Validate numeric ranges, bounds, area limits and coordinate finiteness. |
| Supplied substation distances could implicitly assume 138 kV | Require the matching voltage class as evidence. Missing classes remain unknown. |
| MCP notifications could trigger work and receive responses | Return no response for notifications and reject malformed parameters and empty batches. |

## Interpretation

Pass means the recorded fields satisfy the selected rules. It does not establish utility capacity, land availability, buildable contiguous acreage, permit approval or economics. A 100-acre inventory excludes smaller sites and assemblies. Distances are rounded to tenths of a mile in the parcel index. Filter thresholds in parcel search are rounded to that resolution. Use independent measurements near a threshold. The flood exclusion count reflects parcels reaching the flood check after earlier filters.

The comparison tool needs consistent voltage classes. Supply explicit substation_kv for external site records. Keep firm import MW, service date and phase tied to the same source and site. Review extraction output against the entire original brief, including unsupported clauses. Historical records are curated and do not represent comprehensive coverage.

## Commercial release gates

1. Put authenticated access, tenant authorization, request size limits, rate limits and abuse monitoring in front of the endpoint. Current public Worker configuration has no application authentication and permits all browser origins. Do not submit confidential records.
2. Validate MCP clients against the target host and protocol versions. Test initialization, notifications, invalid input and representative tool calls. Confirm Cloudflare CPU, memory and asset limits with cold and warm statewide scans.
3. Establish a data owner and refresh policy per layer. Track source dates, missing coverage and build versions. Monitor failed refreshes and retain rollback snapshots.
4. Run the independent analyst comparison in replay-pilot.md. Record timeouts and unsupported claims. No field time savings or adoption have been measured.
5. Review licensing and permitted redistribution for each source. Add audit logs with redaction and retention rules before accepting private customer evidence.

## Local verification

From the repository root run the following commands.

    node connector/test/transport.mjs
    node connector/test/parcels.mjs
    node connector/test/screen.mjs
    node --test connector/test/claims.mjs connector/test/history.mjs

These checks passed on the local working copy. The HTTP integration runner needs a running Worker. Live deployment, target-plan performance, browser visual verification and a user study remain unverified.
