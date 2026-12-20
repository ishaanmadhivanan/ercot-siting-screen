# Dated evidence and repeatable site checks

The pilot contains 34 public milestones for 12 developments, 10 in Texas. It is a small case library. Selection was deliberate and includes operating projects, delays and failed approvals. Do not use the proportion of completed cases as a probability of success.

## Reproduce a historical decision

Use `site_history` with an empty object for the inventory, or supply a state, a project ID, a date or a combination.

```json
{"site_id":"TX-ABI","as_of":"2024-12-31"}
```

This returns two records. The dated evidence available here shows the earlier Lancium agreement and the initial Crusoe plan. A later report describes the construction start as June 2024. That report was published on March 18, 2025, so this replay excludes it. Set the cutoff to March 18, 2025 to see both the backfilled construction start and the next phase. This is a simulation using the documents collected so far. It cannot tell you what every developer actually knew.

The cutoff is inclusive and requires a full calendar date. Both event and publication must qualify. Partial event dates retain year or month precision. A source already confirming an imprecisely dated event can be used on its publication date. The publication date is the evidence boundary. The date relation “by” means documented by that date, “on” means the particular date and “in” identifies a period. Undated sources are visible only in an unfiltered timeline without a cutoff. The San Marcos decision is a useful test because the meeting date is known but the publication date of the recap is unverified.

Empty results mean the pilot has no eligible records. They do not imply that a project never existed. Descriptive site IDs are internal labels. MW are reported amounts with a basis, and null means unspecified. Do not sum phased and total campus figures. A groundbreaking does not establish operation, and first fire is a test milestone.

## Save and compare

1. Call `watch_site` with one of the inputs below. Save the entire returned `snapshot` object on your own device.
2. Call `site_changes` with the saved object as the value of `snapshot`. For a historical project you may also pass a later `as_of`. An omitted cutoff on a project uses the pilot edition. Example inputs for the first step are listed below.
3. Review the list of changed fields, the returned evidence and the source dates. Compare each change with your saved baseline. After review, retain the replacement snapshot for the next comparison. Preserve older copies if you need an audit trail.

| Watch mode | Arguments for watch_site | Compared information |
| --- | --- | --- |
| Curated project | `{"site_id":"TX-ABI","as_of":"2024-12-31"}` | Dated project events with source URLs. No undated records. |
| Texas point | `{"lat":32.78,"lon":-96.80}` | Current map data for a Dallas example point. Parcel area and flood share are unknown. |
| Texas parcel | `{"parcel_id":"48113-0"}` | Current public Dallas County parcel example plus related map fields. Recheck parcel identity when the underlying inventory changes. |

For Texas map watches the Worker calls the bundled `site_report` handler and compares selected observations including nearest electrical facilities, the generation queue grouped by fuel across the county, gas distance, ozone and announced campuses within 50 miles. Returned dataset vintages and freshness notes are context. A changed timestamp alone does not trigger a change. Geographic watches cannot be backdated. A changed identifier or location can indicate an inventory rebuild. Verify before interpreting a difference as development activity. If a parcel no longer resolves, keep the baseline and investigate its current parcel ID. The tool does not infer grid headroom, a firm gas service commitment or legal approval.

The client owns the snapshot. The Worker does not authenticate its contents. Treat the supplied baseline as user-provided evidence. No background process, messages, server-side storage or subscription is created. Scheduling repeated requests and deciding where to store reviewed snapshots are client responsibilities. Map data reflect the loaded release. Project milestones update only when the curated seed is revised.

## Evidence maintenance

The first 26 entries of `connector/src/history-seed.js` come from the original eight-site siting_events.csv with numeric MW and null missing fields. Four projects were added from public statements. Each record carries the source URL and title. Combined MW across the two Entergy sites are purposely left out.

| IDs | Sources for the added records |
| --- | --- |
| TX-ELP | [Meta announcement](https://datacenters.atmeta.com/2025/10/hello-el-paso/) and [expansion](https://datacenters.atmeta.com/2026/03/big-things-are-happening-el-paso/) |
| TX-FTW | [Meta expansion and retrospective groundbreaking](https://datacenters.atmeta.com/2020/12/expanding-facebooks-fort-worth-data-center-by-approximately-170000-square-feet/) |
| TX-LEG and TX-LON | [Entergy announcement of approval](https://www.entergy.com/news/entergy-texas-receives-puct-approval-for-two-power-plants-to-support-southeast-texas-growth) and [Texas Governor groundbreaking release](https://gov.texas.gov/news/post/governor-abbott-celebrates-groundbreaking-of-two-new-power-stations-in-southeast-texas) |

To extend the pilot, review the source before adding each record, avoid later tenant names and inferred outcomes in early events, and keep the component, event and event date combination unique within a site. Update the edition in `connector/src/history.js` and the count fixtures. From the repository root, run `node connector/test/history.mjs` offline. The test uses real bundled map files and a deliberately changed prior queue observation to check detection.
