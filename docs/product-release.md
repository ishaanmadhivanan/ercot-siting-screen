# Texas siting connector — pilot release

## Deliverable

The existing MCP server exposes `create_decision_package`. The offline dashboard exports the same report as Markdown using the shared decision engine. The report includes criteria, counts, blockers, measured values, missing evidence, source dates and verification actions. Candidates are ordered for review by status, missing requirements and recorded acreage. The order does not estimate investment returns.

The connector accepts Texas counties, explicit indexed parcel IDs or caller-supplied site records. County screening covers the 100+ acre index. The dashboard contains 12 selected counties. A pass only covers requested recorded criteria. Utility capacity, connected buildable acreage, legal access and site control require verification. Never enter confidential documents into an unauthenticated endpoint.

## Try it

Open `connector/pilot/index.html` and select **Decision report**. The report covers the current county selection and up to five non-failing candidates. The CSV export contains all selected rows.

For MCP call `create_decision_package` with:

    {"counties":["Caldwell"],"constraints":{"min_acres":200,"max_miles_to_substation":5,"min_firm_mw":200},"limit":3}

The example intentionally leaves firm power unknown. See `example-decision-package.md` for actual local output.

From the repository root run `npm --prefix connector test`. Rebuild the offline dashboard with `node connector/pilot/build.mjs`. Run `node connector/test/self_simulation.mjs` and `node connector/test/spatial_sanity.mjs` for the additional consistency checks.

## Market assessment

Vendor descriptions reviewed December 19, 2026. These are public claims, with no independent product trials or price comparisons.

| Product | Overlap | Implication |
| --- | --- | --- |
| [LandGate](https://www.landgate.com/energy-markets/data-centers) | Data-center siting, due diligence, modeled offtake and AI Data Agent | Direct competition. An AI connector alone is insufficient differentiation. |
| [Paces](https://www.paces.com/data-center-developers) | Site selection, grid analysis, AI agent and expert reports | Avoid competing on expert service coverage. |
| [PVcase Prospect](https://www.pvcase.com/data-center-siting) | Power-first siting, fiber, environmental and upgrade analysis | Broad coverage is already offered. |
| [Enverus Site & Screen](https://www.enverus.com/solutions/site-and-screen/) | Land, grid, gas and market screening | Strong overlap in energy infrastructure workflows. |
| [Esri Business Analyst](https://doc.esri.com/en/arcgis-business-analyst/latest/web/suitability-analysis.html) | Configurable suitability analysis and mapping | Generic scoring has established alternatives. |
| [Regrid](https://regrid.com/api) | Parcel data API | Potential data integration subject to license and cost. |

Our working hypothesis is that a portable, inspectable evidence workflow can complement existing GIS tools. This is unvalidated positioning. Public datasets and deterministic rules are straightforward to replicate.

## Product paths

| Path | Reusable work | Additional work | Decision |
| --- | --- | --- | --- |
| Evidence-based site review | Screening, claims, report export | Source-level verification, versioned evidence, secure access | Build first |
| Portfolio change monitoring | Historical records and client snapshots | Reliable feeds, persistence, alert delivery and change evaluation | Explore next |
| Utility diligence tracker | Scoped power claims and missing checks | Private document controls and review workflow | Explore alongside site review |
| Infrastructure corridor screening | Spatial assets and proximity | Route optimization, rights-of-way and terrain | Defer |
| Full GIS marketplace or capacity prediction | Maps and public inventory | Licensed data, verified engineering models, distribution and support | Defer |

## Release boundary

This is a local pilot. The Worker has no application authentication and allows cross-origin access. Before hosting private evidence, add authentication, tenant isolation, rate and size limits, retention controls and security tests. Validate performance on the target hosting plan, source licenses and refresh reliability. No production deployment or independent user study has been completed.

The integration commit is based on the rebased local main. The existing Connecticut retired-county mapping remains approximate where old counties cross planning-region boundaries. Review that limitation before relying on county-level queue assignments.
