"""
config.py  --  per-state settings for the state pipeline (fetch_state.py, extract_osm_state.py, build_state.py)

Each entry says where the statewide parcel layer lives, which of its fields hold the
parcel ID, owner and acres, and how the state is described to users. Everything else
(OpenStreetMap, EIA pipelines, FAA airports, FEMA, Census, EIA-860, queues) is national
and handled the same way for every state.

Parcels are fetched only where the service's own area field (or the shape area) says
about 95 acres or more; acres are always recomputed in an equal-area projection later.

Ohio was built first with its own scripts (scripts/states/oh/) and is listed here for reference.
"""
from __future__ import annotations

STATES: dict[str, dict] = {
    "in": {
        "name": "Indiana", "fips": "18", "abbr": "IN", "geofabrik": "indiana",
        "parcels": {
            "url": "https://gisdata.in.gov/server/rest/services/Hosted/Parcel_Boundaries_of_Indiana_Current/FeatureServer/0",
            "source": "Indiana statewide parcel boundaries (IGIO Data Harvest), IndianaMap",
            "where": "SHAPE__Area >= 0.0000385",   # square degrees; about 90 acres at Indiana's latitudes
            "oid": "objectid", "page": 200, "by_ids": True,
            "fields": ["objectid", "parcel_id", "state_parcel_id", "county_fips", "dlgf_prop_class_code"],
            "pid": "state_parcel_id", "gid": "parcel_id", "owners": [], "class": "dlgf_prop_class_code",
        },
        "owner_note": "Indiana's statewide layer has no owner names; owner type is 'government' only where the assessor's property class says government-owned exempt (600 to 670), else 'not listed'.",
        "owner_office": "County Assessor",
    },
    "wi": {
        "name": "Wisconsin", "fips": "55", "abbr": "WI", "geofabrik": "wisconsin",
        "parcels": {
            "url": "https://services3.arcgis.com/n6uYoouQZW75n5WI/arcgis/rest/services/Wisconsin_Statewide_Parcels_DB/FeatureServer/0",
            "source": "Wisconsin Statewide Parcel Map Database, Version 12 (State Cartographer's Office / WLIP)",
            "where": "GISACRES >= 95 OR DEEDACRES >= 95 OR ASSDACRES >= 95",
            "oid": "OBJECTID", "page": 1000,
            "fields": ["OBJECTID", "PARCELID", "STATEID", "OWNERNME1", "OWNERNME2", "CONAME", "GISACRES"],
            "pid": "PARCELID", "gid": "STATEID", "owners": ["OWNERNME1", "OWNERNME2"],
        },
        "owner_note": "Wisconsin parcels are often split along 40-acre survey lines, so one owner's farm can be several parcels under 100 acres.",
        "owner_office": "County Land Information Office",
    },
    "nc": {
        "name": "North Carolina", "fips": "37", "abbr": "NC", "geofabrik": "north-carolina",
        "parcels": {
            "url": "https://services.nconemap.gov/secure/rest/services/NC1Map_Parcels/FeatureServer/1",
            "source": "NC OneMap statewide parcels (NC Center for Geographic Information and Analysis, from all 100 counties)",
            "where": "gisacres >= 95",
            # eight counties send no GIS acres; for them use the recorded (deed) acres instead
            "extra_wheres": ["(gisacres IS NULL OR gisacres = 0) AND recareano >= 80 AND cntyname IN "
                             "('Alleghany','Bladen','Chowan','Clay','Columbus','Hoke','Orange','Robeson')"],
            "oid": "objectid", "page": 1000,
            "fields": ["objectid", "parno", "altparno", "ownname", "cntyname", "gisacres"],
            "pid": "parno", "gid": "altparno", "owners": ["ownname"],
        },
        "owner_office": "County Tax Office",
    },
    "wv": {
        "name": "West Virginia", "fips": "54", "abbr": "WV", "geofabrik": "west-virginia",
        "parcels": {
            "url": "https://services.wvgis.wvu.edu/arcgis/rest/services/Planning_Cadastre/WV_Parcels/MapServer/0",
            "source": "West Virginia statewide parcels (WV GIS Technical Center and State Tax Department)",
            "where": "CALC_ACRE >= 95",
            "oid": "OBJECTID", "page": 1000,
            "fields": ["OBJECTID", "CleanParcelID", "GISPID", "OWNER1", "OWNER2", "COUNTY", "CALC_ACRE"],
            "pid": "CleanParcelID", "gid": "GISPID", "owners": ["OWNER1", "OWNER2"],
        },
        "owner_office": "County Assessor",
    },
    "ms": {
        "name": "Mississippi", "fips": "28", "abbr": "MS", "geofabrik": "mississippi",
        "parcels": {
            "url": "https://mgis19.mdeq.ms.gov/arcgis/rest/services/GeologyParcelAndFloodGIS/Parcels_Statewide_2023/FeatureServer/3",
            "source": "Mississippi statewide parcels 2023 (MDEQ, MARIS, county tax assessors)",
            "where": "GISACRES >= 95 OR TAXACRES >= 95",
            "oid": "OBJECTID", "page": 1000,
            "fields": ["OBJECTID", "PARNO", "PPIN", "OWNNAME", "CNTYNAME", "GISACRES"],
            "pid": "PARNO", "gid": "PPIN", "owners": ["OWNNAME"],
        },
        "owner_office": "County Tax Assessor",
    },
    "ar": {
        "name": "Arkansas", "fips": "05", "abbr": "AR", "geofabrik": "arkansas",
        "parcels": {
            "url": "https://gis.arkansas.gov/arcgis/rest/services/FEATURESERVICES/Planning_Cadastre/FeatureServer/6",
            "source": "Arkansas parcel polygons, County Assessor Mapping Program (Arkansas GIS Office)",
            "where": "Shape__Area >= 380000",        # square meters, UTM 15N
            "oid": "objectid", "page": 200,
            "fields": ["objectid", "parcelid", "camakey", "ownername", "county"],
            "pid": "parcelid", "gid": "camakey", "owners": ["ownername"],
        },
        "owner_note": "Arkansas publishes parcels only for counties that have joined the state mapping program; a few counties are missing.",
        "owner_office": "County Assessor",
    },
    "fl": {
        "name": "Florida", "fips": "12", "abbr": "FL", "geofabrik": "florida",
        "parcels": {
            "url": "https://services9.arcgis.com/Gh9awoU677aKree0/arcgis/rest/services/Florida_Statewide_Cadastral/FeatureServer/0",
            "source": "Florida Department of Revenue statewide cadastral (county property appraisers' tax roll joined to parcels)",
            "where": "Shape__Area >= 380000",        # square meters, Florida Albers (equal-area)
            "oid": "OBJECTID", "page": 100, "by_ids": True, "threads": 16,
            "fields": ["OBJECTID", "PARCEL_ID", "ALT_KEY", "OWN_NAME", "CO_NO"],
            "pid": "PARCEL_ID", "gid": "ALT_KEY", "owners": ["OWN_NAME"],
        },
        "owner_note": "Florida counties remove confidential owners (Chapter 119) before sending parcels to the state.",
        "owner_office": "County Property Appraiser",
    },
    "mt": {
        "name": "Montana", "fips": "30", "abbr": "MT", "geofabrik": "montana",
        "parcels": {
            "url": "https://gisservice.mt.gov/ArcGIS/rest/services/msdi_cadastral_map_v1/MapServer/1",
            "source": "Montana Cadastral Framework (Montana State Library and Department of Revenue)",
            "where": "GISAcres >= 95 OR TotalAcres >= 95",
            "oid": "OBJECTID", "page": 500,
            "fields": ["OBJECTID", "PARCELID", "PropertyID", "OwnerName", "CountyName", "GISAcres"],
            "pid": "PARCELID", "gid": "PropertyID", "owners": ["OwnerName"],
        },
        "owner_office": "County Clerk and Recorder (Montana Cadastral, Department of Revenue)",
    },
    "nd": {
        "name": "North Dakota", "fips": "38", "abbr": "ND", "geofabrik": "north-dakota",
        "parcels": {
            "url": "https://services1.arcgis.com/GOcSXpzwBHyk2nog/arcgis/rest/services/NDGISHUB_Parcels/FeatureServer/0",
            "source": "North Dakota statewide parcels (NDGISHub State Parcel Program, from county data)",
            "where": "CalculatedAcres >= 95",
            "oid": "OBJECTID", "page": 1000,
            "fields": ["OBJECTID", "GISID", "UniqueGISID", "CountyName", "CalculatedAcres", "Ownership"],
            "pid": "GISID", "gid": "UniqueGISID", "owners": [], "class": "Ownership",
        },
        "owner_note": "North Dakota's statewide layer has no owner names; owner type comes from its public/private ownership field where filled.",
        "owner_office": "County Director of Tax Equalization",
    },
    "ut": {
        "name": "Utah", "fips": "49", "abbr": "UT", "geofabrik": "utah",
        "parcels": {
            # Utah has no single statewide layer: UGRC hosts one basic parcel service per county.
            "urls": [f"https://services1.arcgis.com/99lidPhWCzftIe9K/arcgis/rest/services/Parcels_{c}/FeatureServer/0" for c in (
                "Beaver", "BoxElder", "Cache", "Carbon", "Daggett", "Davis", "Duchesne", "Emery", "Garfield", "Grand", "Iron", "Juab",
                "Kane", "Millard", "Morgan", "Piute", "Rich", "SaltLake", "SanJuan", "Sanpete", "Sevier", "Summit", "Tooele", "Uintah",
                "Utah", "Wasatch", "Washington", "Wayne", "Weber")],
            "source": "Utah county parcels (UGRC SGID basic parcel layers, one per county)",
            "where": "Shape__Area >= 380000",         # Web Mercator square meters (overstates area, so this keeps every 95+ acre parcel)
            "oid": "OBJECTID", "page": 1000,
            "fields": ["*"],
            "pid": "PARCEL_ID", "gid": "ACCOUNT_NUM", "owners": ["OWNERNAME"], "class": "OWN_TYPE",
        },
        "owner_note": "Utah's basic parcel layers carry owner names only where a county chose to share them; owner type comes from the layer's federal/state/private/tribal field.",
        "owner_office": "County Recorder",
    },
}

# Interconnection queues: which grid operators' queues to read for each state, by the state field in each queue.
QUEUES = {"in": ["MISO", "PJM"], "wi": ["MISO"], "nc": ["PJM"], "wv": ["PJM"], "ms": ["MISO"], "ar": ["MISO", "SPP"],
          "fl": [], "mt": ["MISO", "SPP"], "nd": ["MISO", "SPP"], "ut": []}
QUEUE_GAPS = {
    "nc": "Duke Energy Carolinas and Duke Energy Progress run their own queues (not in PJM, MISO or SPP), so most of North Carolina has no queue data here.",
    "fl": "Florida's utilities (FPL, Duke Energy Florida, TECO and others) are not in an organized market and run their own queues; none are included yet.",
    "ut": "PacifiCorp (Rocky Mountain Power) runs its own queue; it is not included yet.",
    "mt": "NorthWestern Energy (western Montana) runs its own queue; only the SPP and MISO parts of eastern Montana are covered.",
    "ms": "Mississippi Power (Southern Company) and TVA run their own queues; only MISO's part of Mississippi is covered.",
}


# ------------------------------------------------------------------ states without a free statewide parcel layer (yet)
# Every base layer except parcels: substations (OpenStreetMap), queues, plants, pipelines, airports, grid by county,
# ozone, and which counties have a digital FEMA map. Parcels get added per state when a free source is found.
_BASE = [
    ("al", "Alabama", "01", "AL", "alabama"), ("ak", "Alaska", "02", "AK", "alaska"), ("az", "Arizona", "04", "AZ", "arizona"),
    ("ca", "California", "06", "CA", "california"), ("co", "Colorado", "08", "CO", "colorado"), ("ct", "Connecticut", "09", "CT", "connecticut"),
    ("de", "Delaware", "10", "DE", "delaware"), ("dc", "District of Columbia", "11", "DC", "district-of-columbia"), ("ga", "Georgia", "13", "GA", "georgia"),
    ("hi", "Hawaii", "15", "HI", "hawaii"), ("id", "Idaho", "16", "ID", "idaho"), ("il", "Illinois", "17", "IL", "illinois"),
    ("ia", "Iowa", "19", "IA", "iowa"), ("ks", "Kansas", "20", "KS", "kansas"), ("ky", "Kentucky", "21", "KY", "kentucky"),
    ("la", "Louisiana", "22", "LA", "louisiana"), ("me", "Maine", "23", "ME", "maine"), ("md", "Maryland", "24", "MD", "maryland"),
    ("ma", "Massachusetts", "25", "MA", "massachusetts"), ("mi", "Michigan", "26", "MI", "michigan"), ("mn", "Minnesota", "27", "MN", "minnesota"),
    ("mo", "Missouri", "29", "MO", "missouri"), ("ne", "Nebraska", "31", "NE", "nebraska"), ("nv", "Nevada", "32", "NV", "nevada"),
    ("nh", "New Hampshire", "33", "NH", "new-hampshire"), ("nj", "New Jersey", "34", "NJ", "new-jersey"), ("nm", "New Mexico", "35", "NM", "new-mexico"),
    ("ny", "New York", "36", "NY", "new-york"), ("ok", "Oklahoma", "40", "OK", "oklahoma"), ("or", "Oregon", "41", "OR", "oregon"),
    ("pa", "Pennsylvania", "42", "PA", "pennsylvania"), ("ri", "Rhode Island", "44", "RI", "rhode-island"), ("sc", "South Carolina", "45", "SC", "south-carolina"),
    ("sd", "South Dakota", "46", "SD", "south-dakota"), ("tn", "Tennessee", "47", "TN", "tennessee"), ("vt", "Vermont", "50", "VT", "vermont"),
    ("va", "Virginia", "51", "VA", "virginia"), ("wa", "Washington", "53", "WA", "washington"), ("wy", "Wyoming", "56", "WY", "wyoming"),
]
for _st, _name, _fips, _abbr, _geo in _BASE:
    STATES.setdefault(_st, {"name": _name, "fips": _fips, "abbr": _abbr, "geofabrik": _geo, "parcels": None,
                            "owner_office": "County Assessor"})

# Every queue source is filtered by each request's state field, so all of them can be read for every state.
ALL_QUEUES = ["PJM", "MISO", "SPP", "CAISO", "NYISO"]
for _st in STATES:
    if _st not in ("tx", "oh"):
        QUEUES[_st] = ALL_QUEUES
QUEUE_GAPS.update({
    "ct": "ISO New England's queue is not reachable from this build yet.", "ma": "ISO New England's queue is not reachable from this build yet.",
    "me": "ISO New England's queue is not reachable from this build yet.", "nh": "ISO New England's queue is not reachable from this build yet.",
    "ri": "ISO New England's queue is not reachable from this build yet.", "vt": "ISO New England's queue is not reachable from this build yet.",
    "al": "Alabama Power (Southern Company) and TVA run their own queues; not included yet.",
    "ga": "Georgia Power (Southern Company) and other utilities run their own queues; not included yet.",
    "sc": "Duke, Dominion Energy South Carolina and Santee Cooper run their own queues; not included yet.",
    "tn": "TVA runs its own queue; not included yet.",
    "az": "Arizona utilities (APS, SRP, TEP) run their own queues; only CAISO requests sited in Arizona are included.",
    "nv": "NV Energy runs its own queue; only CAISO requests sited in Nevada are included.",
    "co": "Xcel Energy Colorado and others run their own queues (SPP's western expansion may add some); not included yet.",
    "id": "Idaho Power and PacifiCorp run their own queues; not included yet.",
    "or": "PacifiCorp, PGE and BPA run their own queues; not included yet.", "wa": "BPA and Washington utilities run their own queues; not included yet.",
    "ak": "Alaska is not connected to the national grid; utilities run their own queues.", "hi": "Hawaii's utilities run their own queues; not included yet.",
})
