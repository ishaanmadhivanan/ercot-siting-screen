# Texas screening pilot

Open connector/pilot/index.html locally. It contains 13,497 real indexed parcels across 12 selected Texas counties. It works offline. The snapshot is dated December 17, 2026. The index excludes parcels below 100 acres. Distances use mapped assets and do not establish service. No results establish contiguous buildable acreage or availability.

## Rebuild and test

From the repository root, run node connector/pilot/build.mjs after a data refresh. Update the buildDate in that script to match the source snapshot. Run node connector/test/screen.mjs, node --test connector/test/claims.mjs connector/test/history.mjs for the screening and evidence checks.

## Workflow

Use the county selector and thresholds to compare confirmed matches, unknowns and exclusions. Change alternative thresholds to see their individual effects. Pin up to three parcels for comparison. Export CSV for the full selected scope. Review source records before making a decision.

## MCP examples

Call screen_project with {"counties":["Caldwell"],"constraints":{"min_acres":200,"max_miles_to_substation":3}}. Use relax_constraints with an alternatives object containing replacement thresholds. Use compare_sites with supplied numeric observations and explicit objectives. Use extract_requirements on plain text and review its held clauses. verify_site_claims compares redacted excerpts with site and phase labels. site_history supports dated evidence, and watch_site returns a client-side baseline for site_changes.

## Limits

This pilot has no production deployment, automatic subscriptions or private utility data. Requirement parsing supports a narrow set of English clauses. Historical cases are curated. The user trial and comparative benchmark remain unmeasured. Large statewide scans require performance testing on the target Worker plan. Browser automation on this machine failed to launch Edge in the sandbox, so full visual verification remains outstanding. JavaScript compilation and Node tests passed.
