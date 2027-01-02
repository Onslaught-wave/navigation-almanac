#!/usr/bin/env python3
"""Builds Sources/Resources/zones.json: traffic separation and whale zones.

usage: build_zones.py <tss.json> <ca.gpx> <shippinglanes.shp> <ne_10m_land.geojson> <output>

tss.json  Overpass answer (out tags geom) for seamark:type = separation_*,
          inshore_traffic_zone, precautionary_area, recommended_traffic_lane,
          two-way_route. (c) OpenStreetMap contributors, ODbL.
ca.gpx    The zones of Transport Canada's yearly measures, from the notice of
          Fisheries and Oceans Canada. NEW EVERY SPRING: check the dates too.
shippinglanes.shp  NOAA Office of Coast Survey (public domain):
          encdirect.noaa.gov/theme_layers/data/shipping_lanes/shippinglanes.zip
          The United States are missing from OpenStreetMap.
ne_10m_land.geojson  Natural Earth (public domain): where a zone ends at the
          coast, the land is cut out of it.
US seasonal areas are read from NOAA's feature service (public domain).
"""
import json, sys, urllib.request, xml.etree.ElementTree as ET
import shapefile
from shapely.geometry import LineString, Point, Polygon, shape as geometry
from shapely.ops import unary_union
from shapely.strtree import STRtree

NOAA = ('https://services2.arcgis.com/C8EMgrsFcRFL6LrL/arcgis/rest/services/Seasonal_Management_Areas'
        '/FeatureServer/3/query?where=1%3D1&outFields=*&outSR=4326&f=json')
KIND = {'separation_zone': 'zone', 'separation_lane': 'lane', 'separation_boundary': 'edge', 'separation_line': 'line',
        'separation_crossing': 'zone', 'separation_roundabout': 'zone', 'inshore_traffic_zone': 'inshore',
        'precautionary_area': 'caution', 'recommended_traffic_lane': 'lane', 'two-way_route': 'lane'}

YEAR = ([1, 1], [12, 31])


def dm(text):
    """'36 00.6 -5 28.8 ...' (degrees, minutes; the sign on the degrees) to points."""
    v = text.split()
    n = [(-1 if d.startswith('-') else 1) * (abs(float(d)) + float(m) / 60) for d, m in zip(v[::2], v[1::2])]
    return [(lon, lat) for lat, lon in zip(n[::2], n[1::2])]


# The rest of the world, typed in from the documents named in `source`. The World
# Shipping Council's Whale Chart (2026) was the guide to what exists; where no
# boundary exists there is a single point. `traced`: read off the authority's map.
# `unconfirmed`: the figures are the Whale Chart's, the notice was not found.
# Points on land close the figure behind a coast; `coast` cuts the land out.
WORLD = [
    # MEPC.380(80), annex 1. Points on land from Tuscany round to Valencia.
    dict(name='North-Western Mediterranean PSSA', by='IMO', rule='voluntary', knots=13, least=10, season=YEAR, coast=True,
         source='IMO MEPC.380(80)',
         points=dm('38 39.98965 0 6.0 38 39.98965 0 47.99127 38 50.05552 1 0.00663 39 19.0302 1 0.4202 '
                   '39 28.70125 1 40.04158 39 51.36643 2 16.16422 40 34.21778 4 4.5321 40 58.0 8 12.0 '
                   '40 45.0 8 30.0 40 55.0 9 20.0 41 9.18 9 31.18 42 21.24 11 31.0 43 30.0 11 30.0 44 50.0 10 0.0 '
                   '45 0.0 8 30.0 44 0.0 6 30.0 44 0.0 3 0.0 42 0.0 2 0.0 40 0.0 -1 0.0 38 45.0 -0 30.0')),
    # COLREG.2/Circ.65: both lanes of the scheme, north of 8 N.
    dict(name='Gulf of Panama', by='IMO', rule='voluntary', knots=10, season=([8, 1], [11, 30]),
         source='Panama Canal Advisory A-24-2026; IMO SN.1/Circ.326',
         points=dm('8 0 -79 28.2 8 35 -79 28.2 8 44 -79 28 8 46 -79 24.62 8 35 -79 21 8 0 -79 21')),
    dict(name='Roseway Basin', by='IMO', rule='avoid', knots=10, season=([6, 1], [12, 31]),
         source='Canadian Notices to Mariners 401/26; IMO SN.1/Circ.263',
         points=dm('43 16 -64 55 42 47 -64 59 42 39 -65 31 42 52 -66 5')),
    dict(name='Great South Channel', by='IMO', rule='avoid', season=([4, 1], [7, 31]),
         source='NOAA Office of Coast Survey',
         points=dm('41 44.14 -69 34.83 42 10 -68 31 41 24.89 -68 31 40 50.47 -68 58.67')),
    # Read in the notice itself (chart 445, WGS-84); the 13 knots are in the
    # sailing directions, group 5 of 2007. Looked for and no cancellation found.
    dict(name='Strait of Gibraltar', by='España', rule='voluntary', knots=13, season=YEAR,
         source='IHM, Avisos a los Navegantes 4/30, 2007: check that it is still in force',
         points=dm('36 0.6 -5 28.8 35 55.2 -5 27 35 51.6 -5 38.4 35 57 -5 40.2')),
    # A sharper lookout, no speed. The notices give the seaward line "and the
    # opposite coastline": the last points here only lead across the land. Still
    # in the yearly amendments to the sailing directions of December 2025.
    dict(name='Hellenic Trench: Zakynthos – Peloponnese', by='Ελλάς', rule='lookout', season=YEAR, coast=True,
         source='Hellenic Notices to Mariners 24/2021',
         points=dm('37 53 20 38 38 3 20 26 38 3 20 18 37 48 20 9.4 36 53.2 20 58.6 36 25 21 53 36 18 22 16.2 '
                   '36 18 22 31.5 36 27 22 31.5 36 50 22 24 37 20 22 0 37 40 21 35 37 50 21 15 37 50 20 50')),
    dict(name='Hellenic Trench: Crete', by='Ελλάς', rule='lookout', season=YEAR, coast=True,
         source='Hellenic Notices to Mariners 27/2021',
         points=dm('34 55 24 44 34 47 24 44 34 45 24 5 35 10 23 22 35 30 23 22 35 39 23 34 35 25 23 45 35 15 24 0 35 10 24 44')),
    # bluewhalesblueskies.org, season of 2026. NEW EVERY SPRING.
    dict(name='California', by='NOAA · BWBS', rule='voluntary', knots=10, season=([4, 22], [12, 31]), coast=True,
         source='Protecting Blue Whales and Blue Skies, 11 March 2026',
         points=dm('41 58.02 -125 27.36 40 20.16 -125 10.8 37 41.22 -124 6.72 36 19.2 -123 0 35 30 -123 0 35 3 -122 6 '
                   '33 18.066 -121 12.7234 32 32.82 -117 7.5 33 30 -116 30 35 0 -119 30 37 0 -121 50 37 49 -122 28 '
                   '38 0 -122 35 38 30 -122 50 40 0 -123 40 41 58.02 -124 0')),
    # Notices to Mariners, annual edition, A5; order of 2026. NEW EVERY SPRING.
    dict(name='Mouth of the Nitinat River', by='Transport Canada', rule='seasonal', knots=10, source='Canadian Notices to Mariners 2026, A5', season=([6, 1], [11, 30]), coast=True,
         points=dm('48 42.377 -125 0 48 36.683 -125 0 48 36.683 -124 45.083 48 45 -124 40 48 50 -124 55')),
    dict(name='Swiftsure Bank', by='Transport Canada', rule='seasonal', knots=10, source='Canadian Notices to Mariners 2026, A5', season=([6, 1], [11, 30]),
         points=dm('48 34 -125 6 48 32.1 -125 1.76 48 32.1 -124 49.545 48 32.017 -124 46.593 48 31.15 -124 43.483 '
                   '48 35.717 -124 43.067 48 34 -124 54.19')),
    # The same notices, A2: no entry.
    dict(name='Pender Island', by='Transport Canada', rule='closed', source='Canadian Notices to Mariners 2026, A2', season=([6, 1], [11, 30]),
         points=dm('48 45.817 -123 19.3 48 46.217 -123 18.867 48 44.167 -123 13.917 48 44.153 -123 15.517')),
    dict(name='Saturna Island', by='Transport Canada', rule='closed', source='Canadian Notices to Mariners 2026, A2', season=([6, 1], [11, 30]),
         points=dm('48 47.15 -123 2.733 48 47.367 -123 2.915 48 47.617 -123 2.483 48 47.473 -123 1.975 48 46.558 -123 3.147 '
                   '48 46.333 -123 3.805 48 46.35 -123 5.15 48 46.683 -123 5.15')),
    # Visiting South Georgia, 1.2.
    dict(name='South Georgia', by='GSGSSI', rule='voluntary', knots=10, season=YEAR, source='Visiting South Georgia 2024-25',
         points=[(-34.15, -55.75), (-35.4, -55.6), (-40, -54.6), (-42, -54), (-43.3, -53.4), (-43.3, -53.2), (-42.7, -53.15),
                 (-41, -53.5), (-39.5, -53.75), (-37, -53.25), (-35.6, -53.5), (-34, -55)]),
    # Decree 41003-MOPT-SP-MINAE.
    dict(name='Bahía Pavón', by='Costa Rica', rule='avoid', source='Decreto 41003-MOPT-SP-MINAE', season=YEAR, coast=True,
         points=dm('8 32.48 -83 8.795 8 32.48 -83 12.07 8 20 -83 12.07 8 20 -83 6.61')),
    dict(name='Península de Osa', by='Costa Rica', rule='avoid', source='Decreto 41003-MOPT-SP-MINAE', season=YEAR, coast=True,
         points=dm('8 32.5 -83 17.06 8 32.48 -83 14.1 8 20 -83 14.1 8 24.5 -83 40 8 43.6 -84 0 8 47.25 -83 38.69 8 29 -83 24')),
    # Notices to Mariners 407/26. The figures of its table; the shoreward side of
    # the area to be avoided, and the caution area, read off its map.
    dict(name='St. Lawrence Estuary', by='Transport Canada', rule='voluntary', knots=10, season=([5, 1], [10, 31]), coast=True,
         source='Canadian Notices to Mariners 407/26',
         points=[(-69.647, 48.1566), (-69.6144, 48.1082), (-69.5664, 48.0938), (-69.5176, 48.1147), (-69.406, 48.1853), (-69.3673, 48.2201),
                 (-69.4109, 48.2115), (-69.4951, 48.1667), (-69.5571, 48.2026), (-69.4499, 48.2654), (-69.3715, 48.3248), (-69.332, 48.349),
                 (-69.3553, 48.3754), (-69.415, 48.3601), (-69.5104, 48.2904), (-69.6058, 48.2208), (-69.6693, 48.1672)]),
    dict(name='St. Lawrence Estuary: blue whales', by='Transport Canada', rule='avoid', knots=10, season=([5, 1], [10, 31]), traced=True,
         source='Canadian Notices to Mariners 407/26',
         points=[(-69.332, 48.349), (-69.0429, 48.5227), (-69.1243, 48.5557), (-69.1687, 48.5514), (-69.1965, 48.5448), (-69.2204, 48.5234),
                 (-69.2522, 48.4982), (-69.26, 48.4674), (-69.2838, 48.4327), (-69.3235, 48.4005), (-69.3553, 48.3754)]),
    dict(name='St. Lawrence Estuary: Pointe à Boisvert – Cap de la Tête au Chien', by='Transport Canada', rule='lookout', season=([5, 1], [10, 31]),
         coast=True, traced=True, source='Canadian Notices to Mariners 407/26',
         points=[(-69.1243, 48.5557), (-69.0429, 48.5227), (-68.8735, 48.4592), (-68.9285, 48.2356), (-69.4766, 47.7327), (-69.8676, 47.9056),
                 (-70, 48.05), (-69.75, 48.35), (-69.35, 48.62), (-69.1432, 48.5691)]),
    dict(name='Baie Sainte-Marguerite', by='Transport Canada', rule='closed', season=([6, 21], [9, 21]),
         source='Canadian Notices to Mariners 406/26',
         points=dm('48 15.3618 -69 59.3152 48 15.426 -69 58.878 48 14.894 -69 57.546 48 14.413 -69 57.2937')),
    dict(name='Baie Sainte-Marguerite: transit', by='Transport Canada', rule='voluntary', knots=10, least=5, season=([6, 21], [9, 21]),
         source='Canadian Notices to Mariners 406/26',
         points=dm('48 15.3618 -69 59.3152 48 14.413 -69 57.2937 48 13.9903 -69 57.7062 48 14.9417 -69 59.7258')),
    # A2, notice 5: shown on a map only, which was fitted to the corners of the Saturna zone.
    dict(name='Tumbo Channel', by='Transport Canada', rule='voluntary', knots=10, season=([6, 1], [11, 30]), traced=True, source='Canadian Notices to Mariners 2026, A2',
         points=[(-123.103, 48.798), (-123.11, 48.7918), (-123.102, 48.7895), (-123.082, 48.7858), (-123.067, 48.7837), (-123.06, 48.7834),
                 (-123.046, 48.7843), (-123.046, 48.7858), (-123.049, 48.7895), (-123.041, 48.7936), (-123.052, 48.7937), (-123.058, 48.7907),
                 (-123.067, 48.7903), (-123.077, 48.7919), (-123.09, 48.7946)]),
    # A2, notice 5A: likewise. Good to a few miles.
    dict(name='Beaufort Sea – Amundsen Gulf', by='Transport Canada', rule='voluntary', knots=10, season=([6, 1], [10, 31]), coast=True, traced=True, source='Canadian Notices to Mariners 2026, A2',
         points=[(-141.135, 70.2734), (-140.41, 70.2548), (-139.66, 70.2466), (-139.053, 70.3011), (-138.408, 70.4043), (-137.657, 70.5465),
                 (-136.905, 70.7044), (-136.153, 70.8965), (-135.372, 71.0113), (-134.688, 71.0649), (-134.015, 71.1906), (-133.338, 71.3328),
                 (-132.532, 71.4482), (-131.715, 71.501), (-131.011, 71.5167), (-130.306, 71.5002), (-129.487, 71.4516), (-128.789, 71.3745),
                 (-127.983, 71.2569), (-127.304, 71.1193), (-126.518, 70.9778), (-125.74, 70.8445), (-124.958, 70.7602), (-124.18, 70.6766),
                 (-123.527, 70.5713), (-122.879, 70.4638), (-122.271, 70.4155), (-121.744, 70.4513), (-121.134, 70.539), (-120.427, 70.5719),
                 (-119.811, 70.5275), (-119.216, 70.4404), (-118.605, 70.2818), (-118.208, 70.1638), (-118.059, 70.0213), (-118.134, 69.8921),
                 (-118.397, 69.8314), (-118.835, 69.8188), (-118.881, 69.6124), (-120.613, 69.5617), (-120.817, 69.132), (-124.082, 69.1564),
                 (-125.767, 69.2038), (-127.09, 69.5242), (-128.267, 69.5387), (-128.391, 69.3561), (-130.828, 69.2507), (-133.947, 68.9511),
                 (-136.218, 68.8106), (-137.832, 68.894), (-139.086, 69.3213), (-141.06, 69.4032), (-141.057, 69.6122)]),
    dict(name='Sachs Harbour', by='Transport Canada', rule='voluntary', knots=10, season=([6, 1], [10, 31]), coast=True, traced=True, source='Canadian Notices to Mariners 2026, A2',
         points=[(-126.145, 71.9996), (-126.122, 71.9242), (-125.405, 71.9111), (-124.608, 71.7249), (-123.931, 71.5764), (-123.781, 71.4783),
                 (-123.235, 71.519), (-124.884, 72.0883), (-125.487, 72.1005)]),
    dict(name='Prince of Wales Strait', by='Transport Canada', rule='voluntary', knots=10, season=([6, 1], [10, 31]), coast=True, traced=True, source='Canadian Notices to Mariners 2026, A2',
         points=[(-120.403, 71.568), (-119.777, 71.4836), (-119.159, 71.5121), (-118.954, 71.6092), (-118.326, 72.2075), (-120.099, 72.2866)]),
    dict(name='Ulukhaktok', by='Transport Canada', rule='voluntary', knots=10, season=([6, 1], [10, 31]), coast=True, traced=True, source='Canadian Notices to Mariners 2026, A2',
         points=[(-118.954, 71.6092), (-119.054, 71.3543), (-118.891, 71.079), (-118.564, 70.7947), (-118.113, 70.5406), (-117.269, 70.3758),
                 (-116.222, 70.3553), (-115.486, 71.5015), (-117.755, 71.633)]),
    # 36 CFR 13.1174: from the line Point Carolus - Point Gustavus to Lars and Strawberry
    # Islands (their northern points from OpenStreetMap), then round the Beardslee Islands.
    dict(name='Glacier Bay, lower bay', by='US National Park Service', rule='seasonal', knots=20, least=13, season=([5, 15], [9, 30]), coast=True, traced=True,
         source='36 CFR 13.1174, 13.1176: 20 kn, 13 kn where the park says so',
         points=dm('58 22.694 -136 2.535 58 22.748 -135 54.927 58 27.3 -135 53 58 28.5 -135 57.5 58 31.476 -136 0.025 58 31.644 -136 7.968 58 30 -136 12 58 25 -136 8')),
    # The port's own map, fitted to the two ends of Masirah and its scale.
    dict(name='Gulf of Masirah', by='Port of Duqm', rule='voluntary', knots=10, season=YEAR, coast=True, traced=True,
         source='Port of Duqm, Advisory Notice',
         points=[(58.4566, 20.3488), (58.6426, 20.3469), (58.6387, 20.1705), (58.7541, 20.1631), (58.7307, 20.1098), (58.6426, 20.0363),
                 (58.6034, 19.9352), (58.5741, 19.8617), (58.4762, 19.7881), (58.3627, 19.7054), (58.3529, 19.6503), (58.3, 19.5767),
                 (58.255, 19.5032), (58.2354, 19.3469), (58.163, 19.2367), (58.0612, 19.1356), (58.0612, 19.0896), (58.0103, 19.0069),
                 (57.8498, 19.0069), (57.6736, 19.0069), (57.5953, 19.6778), (57.7323, 20.1742), (57.9085, 20.4499), (58.0455, 20.6521),
                 (58.3392, 20.6521), (58.3783, 20.4499)]),
    # No boundary exists: a mark with the rule.
    dict(name='Hauraki Gulf', by='Port of Auckland', rule='voluntary', knots=10, season=YEAR,
         source='Hauraki Gulf Transit Protocol for Commercial Shipping (WSC Whale Chart 2026)', points=[(175.1, -36.45)]),
    dict(name='São Sebastião', by='Brasil', rule='voluntary', knots=10, season=([5, 1], [11, 30]),
         source='Whale Guardians (WSC Whale Chart 2026): 10 kn within 20 nm, 5 kn in the port', points=[(-45.5, -23.97)]),
    dict(name='Dondra Head', by='Sri Lanka', rule='lookout', season=YEAR,
         source='WSC Whale Chart 2026: pass 15 nm south of the separation scheme', points=[(80.6, 5.55)]),
    dict(name='Great Barrier Reef, Torres Strait and Coral Sea', by='Australia', rule='lookout', season=YEAR,
         source='WSC Whale Chart 2026', points=[(147.6, -18.4)]),
    dict(name='New York – New Jersey', by='Port Authority NY & NJ', rule='voluntary', knots=10, season=YEAR,
         source='Clean Vessel Incentive Program (WSC Whale Chart 2026): 10 kn within 20 nm', points=[(-73.8, 40.3)]),
]


# Slowdowns "in the lanes" between two limits: the charted scheme itself, cut there.
LANES = [
    dict(name='Haro Strait and Boundary Pass', by='ECHO', rule='voluntary', knots=14.5, least=11, seasons=[([3, 1], [3, 31]), ([6, 1], [11, 30])],
         source='Canadian Notices to Mariners 2026, A2: 11 kn bulkers, tankers, general cargo; 14.5 kn others',
         inside=dm('48 24.3797 -123 20 48 24.3797 -123 10.2 48 28.2 -123 8.3 48 33 -123 6 48 41 -123 8 48 41 -123 0 48 44.5 -122 58.5 48 46.6547 -123 1.614 48 49 -123 4 48 49 -123 20')),
    dict(name='Swiftsure Bank (ECHO)', by='ECHO', rule='voluntary', knots=14.5, least=11, seasons=[([6, 1], [10, 31])],
         source='Canadian Notices to Mariners 2026, A2: 11 kn bulkers, tankers, general cargo; 14.5 kn others',
         inside=dm('48 19 -125 17 48 19 -124 40 48 40 -124 40 48 40 -125 17')),
    # Local Notice to Mariners, Northwest District, 45/2026.
    dict(name='Admiralty Inlet – Puget Sound', by='Quiet Sound', rule='voluntary', knots=14.5, least=11, seasons=[([9, 3], [1, 31])],
         source='USCG Local Notice to Mariners 45/2026: 11 kn bulkers, tankers, general cargo; 14.5 kn others',
         inside=dm('48 7.0358 -122 44.9344 48 9.2530 -122 40.7702 48 6 -122 33 47 58.9942 -122 21.1723 47 56.8909 -122 18.4826 47 48.2004 -122 23.6954 47 48.9321 -122 28.8531 47 56 -122 40')),
    # 401/26: the lanes and the waters of Grand Manan Basin, when whales are seen there.
    dict(name='Bay of Fundy – Grand Manan Basin', by='Transport Canada', rule='asked', knots=10, seasons=[YEAR], close=0.08,
         source='Canadian Notices to Mariners 401/26: Fundy Traffic, VHF 12 / 14',
         inside=dm('44 0 -67 10 44 0 -65 55 45 5 -65 55 45 5 -67 10'),
         # Critical habitat, Fisheries and Oceans Canada.
         plus=[(-66.5, 44.48333), (-66.61667, 44.48333), (-66.61667, 44.7), (-66.45, 44.81667), (-66.28333, 44.78333), (-66.28333, 44.66667), (-66.36667, 44.55)]),
]

# The marine protected areas of the western Arctic, from Fisheries and Oceans Canada.
MPA = ('https://egisp.dfo-mpo.gc.ca/arcgis/rest/services/open_data_donnees_ouvertes/oceans_act_marine_protected_areas_zones_de_protection_marines_de_la_loi_sur_les_oceans'
       '/MapServer/0/query?where=1%3D1&geometry=-139,68,-122,71.5&geometryType=esriGeometryEnvelope&inSR=4326&outSR=4326&outFields=NAME_E,ZONE_E&geometryPrecision=5&f=json')


class Land:
    """The map draws its own, finer land over the zones. So a zone has to reach
    just past the shore: ending short of it would leave a strip of free water."""
    def __init__(self, path):
        self.all = [geometry(f['geometry']) for f in json.load(open(path))['features']]

    def near(self, area, by):
        box = area.buffer(0.2).envelope
        return unary_union([l.intersection(box) for l in self.all if l.intersects(box)]).buffer(by)

    def cut(self, area):
        """Without what lies well inland. The biggest piece: the others are bays and lagoons."""
        rest = area.difference(self.near(area, -0.02))
        return max(getattr(rest, 'geoms', [rest]), key=lambda g: g.area)

    def reach(self, area):
        """An outline drawn along another survey's coast, taken over to the shore."""
        whole = area.buffer(0).union(area.buffer(0.02).intersection(self.near(area, 0.004)))
        return self.cut(max(getattr(whole, 'geoms', [whole]), key=lambda g: g.area))


def coastal(area):
    return shape(list(area.exterior.simplify(0.002).coords))


def world(land):
    for z in WORLD:
        if len(z['points']) == 1:
            yield zone(z, flat(z['points']), z['season'])
            continue
        area = Polygon(z['points'])
        assert area.is_valid, z['name']
        s = coastal(land.cut(area)) if z.get('coast') else shape(z['points'] + z['points'][:1])
        yield zone(z, s[1], z['season'])


def zone(z, line, season):
    w = {'name': z['name'], 'by': z['by'], 'rule': z['rule'], 'p': line, 'from': season[0], 'to': season[1]}
    w.update({k: z[k] for k in ('knots', 'least', 'source', 'unconfirmed', 'traced') if k in z})
    return w


def biggest(area):
    return max(getattr(area, 'geoms', [area]), key=lambda g: g.area)


def lanes(pieces):
    for z in LANES:
        inside = Polygon(z['inside'])
        assert inside.is_valid, z['name']
        # Lanes, the zone between them and the crossings, with the hairlines between them closed.
        parts = [p.buffer(0.003) for p in pieces if p.intersects(inside)] + ([Polygon(z['plus']).buffer(0.003)] if 'plus' in z else [])
        area = biggest(unary_union(parts).buffer(z.get('close', 0.004)).buffer(-z.get('close', 0.004) - 0.003).intersection(inside))
        s = shape(list(Polygon(area.exterior).simplify(0.0005).exterior.coords))
        for season in z['seasons']: yield zone(z, s[1], season)


def arctic():
    for f in json.load(urllib.request.urlopen(MPA, timeout=60))['features']:
        a = f['attributes']
        area = biggest(unary_union([Polygon(r).buffer(0) for r in f['geometry']['rings'] if len(r) > 3]))
        yield zone({'name': a['NAME_E'].replace(' Marine Protected Area', '') + ': ' + a['ZONE_E'], 'by': 'Transport Canada', 'rule': 'avoid', 'knots': 10,
                    'source': 'Canadian Notices to Mariners 2026, A2; Fisheries and Oceans Canada'}, coastal(area)[1], ([6, 1], [10, 31]))


def flat(points):
    return [round(v, 4) for p in points for v in p]


def shape(points):
    closed = len(points) > 3 and points[0] == points[-1]
    if len(points) < 2:
        return None
    # A tenth of a cable: finer than the map can show.
    g = (Polygon(points).exterior if closed else LineString(points)).simplify(0.0002)
    return closed, flat(list(g.coords)[:-1] if closed else list(g.coords))


def rings(members):
    """Joins the outer ways of a relation end to end."""
    parts = [[(p['lon'], p['lat']) for p in m['geometry']] for m in members
             if m.get('geometry') and m.get('role') != 'inner']
    while parts:
        ring = parts.pop(0)
        while ring[0] != ring[-1]:
            for i, p in enumerate(parts):
                if p[0] == ring[-1]: ring += parts.pop(i)[1:]; break
                if p[-1] == ring[-1]: ring += parts.pop(i)[::-1][1:]; break
            else: break
        yield ring


def american(path):
    for r in shapefile.Reader(path).iterShapeRecords():
        theme = r.record['THEMELAYER']
        kind = ('avoid' if 'Avoided' in theme else 'caution' if 'Precautionary' in theme
                else 'lane' if 'Lanes' in theme and 'Separation' in theme else 'zone' if 'Separation' in theme else None)
        if not kind: continue
        parts = list(r.shape.parts) + [len(r.shape.points)]
        for a, b in zip(parts, parts[1:]):
            points = [tuple(p[:2]) for p in r.shape.points[a:b]]
            if len(points) > 3: yield kind, points


def seasonal(land):
    for f in json.load(urllib.request.urlopen(NOAA, timeout=40))['features']:
        a = f['attributes']
        for ring in f['geometry']['rings']:
            ring = [tuple(p) for p in ring]
            # A few corners are no coast.
            s = coastal(land.reach(Polygon(ring))) if len(ring) > 10 else shape(ring)
            yield {'name': a['zone_name'], 'by': 'NOAA', 'rule': 'seasonal', 'knots': 10, 'p': s[1], 'source': '50 CFR 224.105',
                   'from': [a['st_mo'], a['st_day']], 'to': [a['end_mo'], a['end_day']]}


def main(tss, gpx, us, land, out):
    schemes, areas, pieces, land = [], [], [], Land(land)
    for kind, points in american(us):
        s = shape(points)
        if s:
            schemes.append({'k': kind, 'c': s[0], 'p': s[1]})
            areas.append(Polygon(points).buffer(0.01))
            if kind != 'avoid': pieces.append(Polygon(points).buffer(0))
    tree = STRtree(areas)
    for e in json.load(open(tss))['elements']:
        kind = KIND.get(e['tags'].get('seamark:type'))
        if not kind: continue
        lines = [[(p['lon'], p['lat']) for p in e['geometry']]] if e['type'] == 'way' else list(rings(e['members']))
        for line in lines:
            # Not the same scheme twice.
            if any(areas[i].contains(Point(line[0])) for i in tree.query(Point(line[0]))): continue
            s = shape(line)
            if s: schemes.append({'k': kind, 'c': s[0], 'p': s[1]})
            if s and s[0] and kind in ('lane', 'zone'): pieces.append(Polygon(line).buffer(0))
    whales = list(seasonal(land))
    ns = {'g': 'http://www.topografix.com/GPX/1/1'}
    root = ET.parse(gpx).getroot()
    for t in root.findall('g:trk', ns) + root.findall('g:rte', ns):
        name = t.find('g:name', ns).text.strip()
        pts = [(float(p.get('lon')), float(p.get('lat'))) for p in t.iter() if p.tag.split('}')[1] in ('trkpt', 'rtept')]
        if pts[0] != pts[-1]: pts.append(pts[0])
        rule = ('voluntary' if 'Voluntary' in name else 'closed' if 'Restricted' in name
                else 'seasonal' if 'Static' in name else 'notice')
        area = Polygon(pts)
        # Its northern side follows the coast, not a line.
        if name.endswith('Zone - D'): area = area.union(Polygon([(-64, 50.26), (-63, 50.26), (-63, 50.45), (-64, 50.45)]))
        s = coastal(land.cut(area))
        # The voluntary one, in Cabot Strait, rests in summer; the seasonal
        # management areas bind everyone in spring, later only by warning.
        for rule, *season in ([(rule, [4, 22], [6, 30]), (rule, [9, 2], [11, 15])] if rule == 'voluntary' else
                              [('seasonal', [4, 22], [6, 30]), ('notice', [7, 1], [11, 15])] if 'Seasonal Management' in name else
                              [(rule, [4, 22], [11, 15])]):
            whales.append({'name': name, 'by': 'Transport Canada', 'rule': rule, 'source': 'Canadian Notices to Mariners 401/26', 'knots': 8 if rule == 'closed' else 10,
                           'p': s[1], 'from': season[0], 'to': season[1]})
    whales += world(land)
    whales += lanes(pieces)
    whales += arctic()
    json.dump({'schemes': schemes, 'whales': whales}, open(out, 'w'), separators=(',', ':'), ensure_ascii=False)
    print(len(schemes), 'schemes', len(whales), 'whale zones')
    for w in whales: print(w['by'], '|', w['name'], w['rule'], w['from'], w['to'], len(w['p']) // 2)


if __name__ == '__main__': main(*sys.argv[1:])
