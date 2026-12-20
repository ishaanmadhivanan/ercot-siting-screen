"""Point-on-parcel audit of gas-dominant EIA plant records; no owner attributes read.

Use Python 3.10+, shapely >= 2.1, pyogrio >= 0.9, numpy, pyproj.
Raw data are optional. Without --parcels, summarize the included frozen overlay.
"""
import argparse
import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = ROOT / 'connector/public/data/tx'
DEFAULT_OUT = ROOT / 'docs/replay-points.csv'
ACRE = 4046.8564224


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def overlay(directory, raw):
    import numpy as np
    import pyogrio
    import shapely as sh
    from pyproj import CRS, Transformer

    # Match the Texas build's WGS84 -> Texas Centric Albers area convention.
    project = Transformer.from_crs(4326, 3083, always_xy=True)
    def transform(shape, tr):
        return sh.transform(shape, tr.transform, interleaved=False)

    db = json.loads((directory / 'plants.json').read_text(encoding='utf-8'))
    groups = defaultdict(list)
    for row in db['rows']:
        plant = dict(zip(db['columns'], row))
        if plant['fuel'] == 'Gas':
            groups[plant['fips']].append(plant)
    out = []
    for j, (fips, group) in enumerate(sorted(groups.items()), start=1):
        z = raw / f'parcels_{fips}.zip'
        with ZipFile(z) as archive:
            shp, = [n for n in archive.namelist() if n.lower().endswith('.shp')]
            crc = f"{archive.getinfo(shp).CRC:08x}"
        src = f'/vsizip/{z.resolve().as_posix()}/{shp}'
        crs = CRS(pyogrio.read_info(src)['crs'])
        pts = sh.points([r['lon'] for r in group], [r['lat'] for r in group])
        # Broad read window around each point; final 250 m sensitivity uses metric distances.
        mask = sh.union_all(sh.buffer(pts, .006))
        mask = transform(mask, Transformer.from_crs(4326, crs, always_xy=True))
        _, _, wkb, _ = pyogrio.raw.read(src, columns=[], mask=mask)
        unique = list(dict.fromkeys(g for g in wkb if g))
        geoms = sh.from_wkb(unique) if unique else np.array([], dtype=object)
        ll = sh.make_valid(transform(geoms, Transformer.from_crs(crs, 4326, always_xy=True)))
        areas = transform(ll, project)
        acres = sh.area(areas) / ACRE
        for plant, point in zip(group, pts):
            inside = sh.covers(ll, point) & (acres > 0)
            nearby = (sh.distance(areas, transform(point, project)) <= 250) | inside
            # Totals are counts of points, never sums of overlapping polygon acres.
            out.append(dict(eia_id=plant['eia_id'], name=plant['name'], status=plant['status'],
                            first_year=plant['first_year'], mw=plant['mw'], fips=fips,
                            source=Path(shp).stem, shp_crc32=crc, coverings=int(inside.sum()),
                            max_cover_ac=repr(float(acres[inside].max())) if inside.any() else '',
                            any_100_within_250m=int(bool((nearby & (acres >= 100)).any()))))
        print(f'{j}/{len(groups)}: {fips} ({len(out)} records)', file=sys.stderr, flush=True)
    return out


def summarize(rows):
    assert len(set((r['eia_id'],r['status']) for r in rows)) == len(rows)
    op = [r for r in rows if r['status']=='operating']
    year = lambda r: int(r['first_year'] or 0)
    big = [r for r in op if float(r['mw']) >= 100]
    print('group,all,no_cover,multiple,any_cover,20ac,50ac,100ac,200ac,100ac_250m')
    for name, group in [('Operating',op),('Pre-2015',[r for r in op if 0<year(r)<2015]),
                        ('2015-19',[r for r in op if 2015<=year(r)<=2019]),
                        ('2020+',[r for r in op if year(r)>=2020]),('100MW+',big),
                        ('100MW+ & 2015+',[r for r in big if year(r)>=2015]),
                        ('Proposed',[r for r in rows if r['status']=='proposed'])]:
        n = len(group)
        missing = sum(int(r['coverings'])==0 for r in group)
        multiple = sum(int(r['coverings'])>1 for r in group)
        counts = [sum(float(r['max_cover_ac'] or -1) >= floor for r in group)
                  for floor in [0,20,50,100,200]]
        near = sum(int(r['any_100_within_250m']) for r in group)
        assert counts == sorted(counts, reverse=True) and counts[0]+missing == n
        assert near >= counts[3]
        print(name,n,missing,multiple,*counts,near,sep=',')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--parcels',type=Path,help='raw TxGIO directory containing parcels_<FIPS>.zip')
    cli.add_argument('--data',type=Path,default=DEFAULT_INPUT)
    cli.add_argument('--csv',type=Path,default=DEFAULT_OUT)
    a = cli.parse_args()
    if a.parcels:
        rows = overlay(a.data,a.parcels)
        print('plants.json SHA-256:',digest(a.data/'plants.json'),file=sys.stderr)
        summarize(rows)
        with a.csv.open('w',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
            writer.writeheader()
            writer.writerows(rows)
    else:
        with a.csv.open(newline='',encoding='utf-8') as f:
            summarize(list(csv.DictReader(f)))


if __name__ == '__main__':
    main()
