# A requirement library for the Texas pilot

The collection covers **14 public documents and 33 synthetic tests**. Nine sources concern Texas or ERCOT. The other five are comparison cases. Each source was opened on December 18, 2026. A retrieval date does not establish that a document is current. Older documents are included to test historical interpretation.

## How to run a blind review

Use [the JSON fixtures](../connector/test/requirements-cases.json). For each case, give the reviewer only the source title, link, section, geography, scope limitation and the synthetic brief. Ask for the governing clause, a label, a page or section citation and a short reason. Hide the paraphrased clause, expected label and explanation until scoring. Freeze the source edition and permitted evidence first. If the edition changed, mark the case for revalidation.

| Label | Meaning for the selected clause |
| --- | --- |
| `pass` | The supplied facts establish this clause alone. |
| `fail` | The supplied facts contradict this clause. |
| `unknown` | A fact needed to decide this clause is missing or ambiguous. |

Score the exact label and evidence separately. Count an unsupported pass when the reviewer returns `pass` for a `fail` or `unknown` case. Report the number and rate among all non-passing cases. Keep cases from one source together if splitting into development and held-out sets. These hand-authored examples can test behavior. They cannot establish accuracy on real sites or willingness to pay.

## Start with the hardest distinctions

- **GRE** tests alternative electrical paths. Proximity alone can satisfy one branch, while the other requires specific capacity evidence at each station.
- **ONC, LCRA, ENER and AP236** separate a requested load, study prerequisites, energization approval and a signed transmission contract. These are different questions at different stages.
- **CC and KY** distinguish gross, developable and contiguous land. Preserve the document’s specific area definition.
- **LOUD and FFX** test changes over time and project phases. A grandfathering screen and a noise study do different work.

## Source register

Each entry specifies one narrow check. Do not combine all 14 into a universal screen or treat a successful example as evidence of utility service, operating permission, legal compliance or a tax exemption.

### GRE · [Great River Energy • Data center site assessment minimums](https://econdev.greatriverenergy.com/media/userfiles/files/gre/data-center/minimum-requirements.pdf)

Minnesota • GRE program · p. 1, Electric Power Infrastructure

The power screen accepts either an existing line rated at least 100 kV within 2 miles, or two distinct substations within 3 miles each with at least 10 MW potentially available to this site.

Only this program’s electrical screen is tested. Passing the line branch provides no evidence of service. Land, wetland, survey and fiber criteria require separate checks.

Tests GRE-1 through GRE-4.

### DAL · [Dalhart Economic Development • Site selector intake](https://www.dalharttx.gov/DocumentCenter/View/857/Annual-Dalhart-Economic-Development-Site-Selector-Specific)

Dalhart, Texas · p. 2, Utilities + Transportation and Project phases

Capture electrical demand with its unit and the requested redundancy. Record the phases when the applicant plans more than one.

This tests form completeness. The city does not prescribe a minimum load in these fields.

Tests DAL-1 through DAL-2.

### CC · [Corpus Christi Regional Economic Development Corporation • 2015 annual report](https://www.ccredc.com/index.php?category=Reports&id=9&src=documents&srctype=download#page=15)

Coastal Bend, Texas · p. 15, Checklist of a Qualified Site

For this historic industrial or non-retail commercial checklist, test at least 100 developable acres and a slope no greater than 7% on site.

A 2015 historical example, not a statement of present policy. Gross acreage and developable acreage are different. Other checklist clauses remain untested.

Tests CC-1 through CC-2.

### ONC · [Oncor • Commercial Load Questionnaire description in PUCT Docket 58306, item 256](https://interchange.puc.texas.gov/Documents/58306_256_1537732.PDF#page=5)

Oncor distribution planning, Texas · EDF RFI set 1, question 1-01, response (e), p. 2 of 3, filed September 10, 2025

For a phased load request, pair each load amount with the target date at which the customer expects to take that load.

This filing describes an intake process. A requested ramp is not evidence of a completed study or committed energization date.

Tests ONC-1 through ONC-2.

### LCRA · [LCRA Transmission Services Corporation • Facility Interconnection Requirements](https://www.lcra.org/download/lcra-tsc-facility-connection-requirements-pdf/?wpdmdl=12679#page=45)

LCRA TSC projects, Texas · January 2026, §8.6, p. 45, Provision of Interconnection Facilities

Before this facility study, check control of both the load and interconnection footprints, a site plan including a one-line diagram and layout, and customer authorization to proceed.

This applies to the stated study stage. It is not a prerequisite for a preliminary phone call or a promise of service.

Tests LCRA-1 through LCRA-3.

### PUC · [Public Utility Commission of Texas • Adopted large-load interconnection standards](https://www.sos.texas.gov/sites/default/files/register/issue-edd7a0be-2026-10-02/html/October22026/Adopted%20Rules/16.ECONOMIC%20REGULATION.html)

Covered ERCOT customers, Texas · October 2, 2026 Texas Register, §25.194(b) and (d)(1)(A)(i)(I)

For the executed lease pathway, test the remaining term from the expected date of requested peak demand. At least five years must remain.

All fixtures assume applicability, adequate land and a direct customer lease. Deeds and options have separate rules. Confirm applicable version, exceptions and provider requirements before relying on it.

Tests PUC-1 through PUC-3.

### ENER · [ERCOT • Large load integration form instructions](https://www.ercot.com/services/rq/large-load-integration)

ERCOT, Texas · Energization section, standalone large load request, listed December 18, 2026

For a standalone large load, verify that the interconnecting transmission service provider submitted its request and ERCOT approved it before initial energization or an increase in demand.

The co-located process has a different form. This checks documentation of one milestone, not permission to operate.

Tests ENER-1 through ENER-2.

### WTR · [ERCOT • Data Center State and Community Impact Report](https://www.ercot.com/files/docs/2026/12/10/ERCOT-Data-Center-State-and-Community-Impact-Report-2026-.pdf)

ERCOT community impact RFI, Texas · December 10, 2026 report, water analysis, RFI fields C-1a and C-1c

Distinguish annual water withdrawn from annual water consumed for the entire development at full buildout.

These are historical survey fields. The cases assess whether both values can be recovered. There is no universal water cap in this test.

Tests WTR-1 through WTR-2.

### AP233 · [Texas Comptroller • AP-233 qualifying data center application](https://comptroller.texas.gov/forms/ap-233.pdf#page=1)

Texas, standard incentive application · Rev. July 2025, p. 1, certification requirement 3

Test whether at least 100,000 square feet are in one building or in a portion of one building.

Only this space criterion is checked. Multi-building treatment differs under AP-236. This does not determine tax eligibility.

Tests AP233-1 through AP233-2.

### AP236 · [Texas Comptroller • AP-236 qualifying large data center project application](https://comptroller.texas.gov/forms/ap-236.pdf#page=1)

Texas, large project incentive application · Rev. July 2025, p. 1, certification requirement 1 and five-year condition

Test evidence of a contract for at least 20 MW of transmission capacity for the operator by the five-year certification deadline.

This is a retrospective contract check at the end of the period. Initial applications involve commitments. Verify current terms and other eligibility conditions with the Comptroller.

Tests AP236-1 through AP236-3.

### KY · [Kentucky Cabinet for Economic Development • Shovel-Ready Site Criteria](https://ced.ky.gov/edis/PDF/Site/SiteCriteria.pdf#page=1)

Kentucky · July 10, 2020, p. 1, Flood and Treated Water Requirement

For the flood test, require at least 10 connected buildable acres beyond the 100-year flood zone. The separate water provision allows a distance exception with documented extension planning.

The test cases cover flood area only. Keep the separate water exception distinct. This edition is for historical comparison.

Tests KY-1 through KY-2.

### PGE · [Pacific Gas and Electric • Transmission Interconnection Handbook, Appendix U](https://www.pge.com/assets/pge/docs/about/doing-business-with-pge/app_u.pdf#page=1)

PG&E territory, California · July 9, 2026, AU-1, Phase 1 Study

Check the Phase 1 submission for a completed TD-9101P-01, load ramp, site map, control documentation and an electrical single-line diagram.

The exercise checks only these listed deliverables. Power factor, clarification requests and later technical phases remain separate.

Tests PGE-1 through PGE-2.

### LOUD · [Loudoun County • Application Pathway Guide](https://www.loudoun.gov/DocumentCenter/View/215836)

Loudoun County, Virginia · p. 1, Legislative Applications, initial determination and retention, steps 1–3

In the illustrated legislative path, test acceptance on or before February 12, 2025, no subsequent substantial modifications and continued diligent pursuit of approval.

Only retention in the guide’s illustrated pathway is tested. Separate vested-rights paths may apply. Consult the adopted ordinance and resolution for actual applications.

Tests LOUD-1 through LOUD-2.

### FFX · [Fairfax County • Noise Study Requirements for Data Centers](https://www.fairfaxcounty.gov/planning-development/sites/planning-development/files/Assets/Documents/zoning/data-centers/Noise-Study-Requirements.pdf#page=1)

Fairfax County, Virginia · Fall 2024, p. 1, subsection 4102.7.A(6), study scope for phased projects

Check that the modeled noise study covers both the proposed phase and full occupancy of the eventual development.

Only the scope of this pre-approval study is tested. The guide also distinguishes later field measurements. Verify current standards separately.

Tests FFX-1 through FFX-2.
