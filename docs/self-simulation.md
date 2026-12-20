# Self-simulation scorecard

## What ran

The local test evaluated 13,497 indexed parcels across 12 Texas counties against eight fictional project briefs. It compared each result with a separately written reference decision rule. The source parcel binary is fingerprinted in self-simulation-results.json.

| Scenario | Pass | Unknown | Fail |
| --- | ---: | ---: | ---: |
| Large campus | 1,770 | 0 | 11,727 |
| Tight grid proximity | 1,371 | 0 | 12,126 |
| Unmeasured 345 kV class in this 138 kV snapshot | 0 | 4,563 | 8,934 |
| Flood-sensitive | 648 | 1,265 | 11,584 |
| Gas proximity | 2,268 | 0 | 11,229 |
| Buildable pad required | 0 | 4,563 | 8,934 |
| Firm power by 2031 | 0 | 4,563 | 8,934 |
| Deliberately impossible acreage | 0 | 0 | 13,497 |

107,976 site-scenario comparisons produced zero classification mismatches. A relaxed distance threshold did not reduce passes. Separate fictional evidence records exercised pass, unknown, late service and insufficient acreage cases.

## What changed

The simulation exposed a missing voltage-class field in the generated dashboard inventory. The build now includes it and the dashboard was rebuilt.

## What you can inspect

Open connector/pilot/index.html. Try a minimum of 500 acres and a 5-mile substation limit, then tighten the distance. Add a flood limit and inspect unknowns. Review the reason for each exclusion and export the selected scope. The figures above are from the test engine, not a visual browser test.

To rerun from the repository root:

    node connector/test/self_simulation.mjs

## What this establishes

The screening logic agrees with the reference rules on this snapshot. Both implementations use the same input inventory, so shared source errors can survive. The 345 kV case intentionally requests a class absent from this dashboard inventory. Pass means the specified recorded criteria were met. It does not confirm power, permitting or site control.

This simulation cannot establish market demand, real utility service, contiguous buildable land, professional time savings or commercial readiness. Those need independent evidence. A useful next self-test is to hand-check a small sample against original public records and record discrepancies with dates and sources.

## Additional spatial consistency check

We checked 365 sampled parcel locations at each of 138 and 345 kV against the locally stored substation GeoJSON. There were zero violations of the approximate bound that a parcel-edge distance should be no greater than the distance from its representative point to a mapped substation, allowing 0.2 miles plus 3% tolerance.

Run `node connector/test/spatial_sanity.mjs` from the repository root. Results are in spatial-sanity-results.json. The check uses a separate distance calculation and the project's local map layer. It cannot detect shared map errors, confirm exact parcel geometry or validate utility capacity. Original county parcel source archives were absent from this working copy.
