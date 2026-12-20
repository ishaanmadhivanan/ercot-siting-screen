# Local pilot handoff

This branch contains the Texas screening pilot and queue geography repairs. See docs/texas-pilot.md for the interface and MCP examples, docs/claims.md for evidence review, docs/history.md for historical records, docs/requirements-library.md for source requirements and docs/replay-pilot.md for the analyst protocol.

Run from the repository root:

    node connector/test/screen.mjs
    node --test connector/test/claims.mjs connector/test/history.mjs
    node connector/pilot/build.mjs

Open connector/pilot/index.html. The pilot uses 12 Texas counties and the bundled 100+ acre index. The screen cannot verify firm utility service or contiguous buildable land. The historical records are curated. The client carries watch snapshots between calls.

The queue geography repair preserves unresolved state-only records. Review the workflow changes and the queue crosswalk before merging. Refresh and deploy through the existing authorized GitHub workflows after testing on a branch. No live deployment or external user study was performed. The browser automation smoke test could not launch Edge in the current sandbox. The generated HTML scripts compiled in Node.
