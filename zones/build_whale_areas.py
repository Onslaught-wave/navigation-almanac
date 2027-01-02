#!/usr/bin/env python3
"""Adds the whale areas of the United States, Canada and Europe to zones.json.

usage: build_whale_areas.py <zones.json | whales.json> <shippinglanes.shp> <ne_10m_land.geojson> <output>

Run it after build_zones.py; or alone on whales.json, the file the app
downloads, to bring what the authorities serve up to date. NOT renewed here:
Transport Canada's yearly measures and those typed in from notices. The kinds of area are those the Whale Alert app
shows; the boundaries come from the authorities themselves, never from the app:
33 CFR 169          the two mandatory ship reporting systems
NOAA                sanctuaries, critical habitat, areas to be avoided (public domain)
Fisheries and Oceans Canada   The Gully (Open Government Licence - Canada)
IMO MEPC.134(53)    areas to be avoided off the Canary Islands
EMODnet Human Activities      European protected areas (cite the source)
A `habitat` puts no rule on a passing ship: it only tells where whales live.
"""
import datetime, json, sys, urllib.parse, urllib.request
import shapefile
from shapely.geometry import Polygon, box, shape as geometry
from shapely.ops import unary_union
from build_zones import Land, YEAR, dm, seasonal, shape

ARC = 'https://services2.arcgis.com/C8EMgrsFcRFL6LrL/arcgis/rest/services/All_critical_habitat_poly_20210904__generalized/FeatureServer/220/query?'
SANCTUARY = 'https://coast.noaa.gov/arcgis/rest/services/Hosted/NationalMarineSanctuaries/FeatureServer/0/query?'
GULLY = ('https://egisp.dfo-mpo.gc.ca/arcgis/rest/services/open_data_donnees_ouvertes/oceans_act_marine_protected_areas_zones_de_protection_marines_de_la_loi_sur_les_oceans'
         '/MapServer/0/query?')
EMODNET = 'https://ows.emodnet-humanactivities.eu/wfs?'


def ask(url, **q):
    return json.load(urllib.request.urlopen(url + urllib.parse.urlencode(q), timeout=90))['features']


def arcgis(url, where, fields):
    for f in ask(url, where=where, outFields=fields, outSR=4326, geometryPrecision=5, f='json'):
        # Even-odd: a ring within a ring is a hole.
        area = Polygon()
        for r in f['geometry']['rings']:
            if len(r) > 3: area = area.symmetric_difference(Polygon(r).buffer(0))
        yield f['attributes'], area


def emodnet(layer, field, name):
    found = ask(EMODNET, service='WFS', version='2.0.0', request='GetFeature', outputFormat='application/json',
                typeNames='emodnet:' + layer, cql_filter="%s = '%s'" % (field, name))
    assert found, name
    return unary_union([geometry(f['geometry']).buffer(0) for f in found])


class Builder:
    def __init__(self, land):
        self.land, self.zones = Land(land), []

    def add(self, name, by, rule, source, area, season=YEAR, coast=True, least=0.004, fine=0.002):
        """One zone for each piece of water; crumbs under `least` square degrees are left out."""
        # The map holds outer lines only, and paints its own land over them.
        if coast: area = area.simplify(0.0005).buffer(0).difference(self.land.near(area.envelope, -0.02))
        pieces = sorted((g for g in getattr(area, 'geoms', [area]) if g.area >= least), key=lambda g: -g.area)
        assert pieces, name
        for i, g in enumerate(pieces):
            line = shape(list(Polygon(g.exterior).simplify(fine).exterior.coords))[1]
            self.zones.append({'name': name + (' (%d)' % (i + 1) if len(pieces) > 1 else ''), 'by': by, 'rule': rule, 'p': line,
                               'from': season[0], 'to': season[1], 'source': source})


def main(base, lanes, land, out):
    b = Builder(land)
    # Points on land close the figures behind the coast.
    b.add('WHALESNORTH', 'US Coast Guard', 'report', '33 CFR 169.105; ships of 300 GT and more',
          Polygon(dm('42 39 -70 37 42 45 -70 13 42 10 -68 31 41 0 -68 31 41 0 -69 17 42 5 -70 2 42 4 -70 10 '
                     '41 50 -69 58 41 40 -70 20 41 44 -70 40 42 5 -70 50 42 20 -71 15 42 39 -70 50')))
    b.add('WHALESSOUTH', 'US Coast Guard', 'report', '33 CFR 169.115; ships of 300 GT and more',
          box(-81.6, 30, -(80 + 51.6 / 60), 31.45), ([11, 15], [4, 16]))

    for wanted, name in (('Stellwagen Bank%', 'Stellwagen Bank Sanctuary'), ('Hawaiian Islands Humpback%', 'Hawaiian Islands Humpback Whale Sanctuary')):
        for a, area in arcgis(SANCTUARY, "sitename LIKE '%s'" % wanted, 'sitename,unitname'):
            b.add(name + (': ' + a['unitname'] if (a['unitname'] or '').strip() else ''), 'NOAA', 'habitat', '15 CFR 922', area)
    for where, name, section in (
            ('Eubalaena glacialis', 'North Atlantic right whale', '226.203'),
            ('Eubalaena japonica', 'North Pacific right whale', '226.215'),
            ('Delphinapterus leucas', 'Cook Inlet beluga whale', '226.220')):
        parts = {}
        for a, area in arcgis(ARC, "SCIENAME = '%s'" % where, 'UNIT'):
            parts.setdefault(a['UNIT'], []).append(area)
        assert parts, name
        # NOAA's table has these two the wrong way round: one lies at 57 N 152 W, off Kodiak.
        if section == '226.215': parts = {{'Bering Sea': 'Gulf of Alaska', 'Gulf of Alaska': 'Bering Sea'}[u]: a for u, a in parts.items()}
        for unit, areas in sorted(parts.items()):
            b.add(name + ': ' + unit, 'NOAA', 'habitat', 'Critical habitat, 50 CFR ' + section, unary_union(areas), fine=0.004)

    avoid = {}
    for r in shapefile.Reader(lanes).iterShapeRecords():
        inform, title = r.record['INFORM'] or '', r.record['OBJNAM'] or ''
        if 'Avoided' not in r.record['THEMELAYER']: continue
        parts = list(r.shape.parts) + [len(r.shape.points)]
        rings = [Polygon([q[:2] for q in r.shape.points[i:j]]).buffer(0) for i, j in zip(parts, parts[1:]) if j - i > 3]
        circ = '331' if 'Circ.331' in inform else '336' if 'Circ.336' in inform else None
        if circ:
            title = title.replace(' Area to be Avoided', '').strip() or 'East'
            where = ('Aleutian Islands: ' if circ == '331' else 'Bering Sea: ') + title
            # Cut by the 180th meridian: one name for each side.
            if title == 'Amchitka': where += ' W' if rings[0].centroid.x < 0 else ' E'
            avoid.setdefault((where, 'IMO SN.1/Circ.%s; ships of 400 GT and more' % circ), []).extend(rings)
        elif inform.startswith('All ships, except those bound to and from ports on one of the islands'):
            avoid.setdefault(('Channel Islands', 'NOAA Office of Coast Survey; all ships but those bound to the islands'), []).extend(rings)
    for (name, source), rings in sorted(avoid.items()):
        b.add(name, 'IMO', 'avoid', source, unary_union(rings), least=0.01)

    gully = unary_union([a for _, a in arcgis(GULLY, "NAME_E LIKE 'Gully%'", 'NAME_E,ZONE_E')]).buffer(0.001)
    b.add('The Gully', 'Fisheries and Oceans Canada', 'habitat', 'Gully Marine Protected Area Regulations, SOR/2004-112', gully)

    # The meridian on one side, the coast of the island on the other.
    tankers = 'IMO MEPC.134(53); tankers and ships over 500 GT with oil or dangerous bulk cargo'
    b.add('Canary Islands: Tenerife', 'IMO', 'avoid', tankers, Polygon(dm('28 21 -17 22 28 0 -17 22 28 0 -16 41 28 5 -16 35 28 21 -16 40')))
    b.add('Canary Islands: Gran Canaria', 'IMO', 'avoid', tankers, Polygon(dm('28 0 -16 0 27 44 -16 0 27 44 -15 36 27 50 -15 34 28 0 -15 36')))

    for layer, field, name, title, by in (
            ('marineprotectedareas', 'name', 'Pelagos Sanctuary for the Conservation of Marine Mammals', 'Pelagos Sanctuary', 'France · Italia · Monaco'),
            ('marineprotectedareas', 'name', 'Cetaceans Migration Corridor in the Mediterranean', 'Cetacean Migration Corridor', 'España'),
            ('natura2000areas', 'sitename', 'Franja marina Teno-Rasca', 'Teno-Rasca', 'España'),
            ('natura2000areas', 'sitename', 'Cetáceos da Madeira', 'Cetáceos da Madeira', 'Portugal'),
            ('marineprotectedareas', 'name', 'INNER HEBRIDES AND THE MINCHES', 'Inner Hebrides and the Minches', 'United Kingdom'),
            ('marineprotectedareas', 'name', 'SEA OF THE HEBRIDES', 'Sea of the Hebrides', 'United Kingdom'),
            ('marineprotectedareas', 'name', 'SOUTHERN TRENCH', 'Southern Trench', 'United Kingdom')):
        b.add(title, by, 'habitat', 'EMODnet Human Activities: ' + ('Natura 2000' if layer[0] == 'n' else 'marine protected areas'),
              emodnet(layer, field, name), least=0.02, fine=0.004)

    file = json.load(open(base))
    before = file['whales']
    b.zones += seasonal(b.land)
    # By source, not by name: what an authority has withdrawn goes too.
    mine = {(z['by'], z['source']) for z in b.zones}
    file['whales'] = [z for z in before if (z['by'], z['source']) not in mine] + b.zones
    old, new = {z['name'] for z in before}, {z['name'] for z in file['whales']}
    print('gone:', sorted(old - new), 'new:', sorted(new - old))
    # An empty answer looks just like water without whales.
    if len(new & old) < 0.9 * len(old): sys.exit('refusing: too many zones are gone')
    file['checked'] = datetime.date.today().isoformat()
    json.dump(file, open(out, 'w'), separators=(',', ':'), ensure_ascii=False)
    for z in b.zones: print(z['by'], '|', z['name'], '|', z['rule'], len(z['p']) // 2, [round(f(z['p'][i::2]), 2) for i in (0, 1) for f in (min, max)])


main(*sys.argv[1:])
