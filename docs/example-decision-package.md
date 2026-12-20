# Site screening decision package

Preliminary screen. Pass means recorded fields meet the specified thresholds. Utility service, site control and permitting require separate verification.

## Scope and rules

Origin: TX parcel index
Snapshot: 2026-12-17

- min\_acres = 200
- max\_miles\_to\_substation = 5
- min\_firm\_mw = 200

## Results

Pass: 0 | Unknown: 167 | Fail: 654

Candidates are ordered by pass before unknown, then fewer missing requirements, then larger recorded acreage and ID. This is a review order, not an investment ranking.

## Requirement blockers

- min_acres — failed 545, missing 0
- max_miles_to_substation — failed 334, missing 0
- min_firm_mw — failed 0, missing 821

### 48055-314 — unknown

County: Caldwell | Gross acres: 3126
Met: min\_acres, max\_miles\_to\_substation
- min_acres: recorded 3126, threshold 200
- max_miles_to_substation: recorded 3.3, threshold 5
Missing: min\_firm\_mw
Source: See scope sources

- Request a utility study or agreement confirming firm import MW for this site and phase.

### 48055-190 — unknown

County: Caldwell | Gross acres: 1464
Met: min\_acres, max\_miles\_to\_substation
- min_acres: recorded 1464, threshold 200
- max_miles_to_substation: recorded 0.6, threshold 5
Missing: min\_firm\_mw
Source: See scope sources

- Request a utility study or agreement confirming firm import MW for this site and phase.

### 48055-542 — unknown

County: Caldwell | Gross acres: 1243
Met: min\_acres, max\_miles\_to\_substation
- min_acres: recorded 1243, threshold 200
- max_miles_to_substation: recorded 1.7, threshold 5
Missing: min\_firm\_mw
Source: See scope sources

- Request a utility study or agreement confirming firm import MW for this site and phase.

## Evidence and limitations

First screen only. Pass means supplied criteria met on recorded fields. Gross acres do not establish contiguous area. Distance does not establish firm MW. Confirm utility, service year, approval and site control independently. Smaller parcels are outside this inventory. Only stored distances (0.1 mile) and rounded flood shares are screened. IDs may change between builds. No parcel assembly.
- Parcels of 100+ acres | TxGIO StratMap Land Parcels (county appraisal districts) | parcel files 2025-2025
- Gas transmission pipelines | Railroad Commission of Texas pipeline map (NGT lines) | 2026-09-30
- Substations and power lines | OpenStreetMap | 2026-11-11
- Floodplain share | FEMA National Flood Hazard Layer (1% annual chance zone) | 2026-12
- County factors | Project database (see docs/methodology.md) | 2026-12-17
