"""Longitude from a map that has crossed the antimeridian is still a real place."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from geoport.core.models import Coordinate, normalize_latlng, wrap_longitude  # noqa: E402
from geoport.services.drive import build_profile, segments_from_points  # noqa: E402
from geoport.services.position import PositionService  # noqa: E402
from geoport.services.trip import TripService, register_trip_routes  # noqa: E402


class QuietDrive:
    def stop(self, user: bool = False) -> dict:
        return {'ok': True, 'state': 'idle'}

    def status(self) -> dict:
        return {'ok': True, 'state': 'idle', 'remaining_s': 0}


def _drive_router(start, end, include_stops, offset):
    plan = build_profile(segments_from_points([start, end], [40]), 0, provider='osrm')
    return plan, end


class WrapLongitudeTests(unittest.TestCase):
    def test_pacific_crossing_and_edges(self) -> None:
        self.assertAlmostEqual(wrap_longitude(238.929119), -121.070881, places=6)
        self.assertAlmostEqual(wrap_longitude(-200), 160.0, places=6)
        self.assertAlmostEqual(wrap_longitude(180), -180.0, places=6)
        self.assertAlmostEqual(wrap_longitude(-180), -180.0, places=6)
        self.assertAlmostEqual(wrap_longitude(360), 0.0, places=6)
        self.assertAlmostEqual(wrap_longitude(-360), 0.0, places=6)
        self.assertAlmostEqual(wrap_longitude(-121.070881), -121.070881, places=6)

    def test_latitude_stays_strict_and_longitude_is_stored_wrapped(self) -> None:
        coord = Coordinate(latitude=39.227799, longitude=238.929119)
        coord.validate()
        self.assertAlmostEqual(coord.latitude, 39.227799, places=6)
        self.assertAlmostEqual(coord.longitude, -121.070881, places=6)
        lat, lng = normalize_latlng(39.227799, -200)
        self.assertAlmostEqual(lng, 160.0, places=6)
        self.assertAlmostEqual(lat, 39.227799, places=6)
        with self.assertRaises(ValueError) as raised:
            normalize_latlng(95, -121)
        self.assertIn('Latitude', str(raised.exception))
        with self.assertRaises(ValueError):
            wrap_longitude(float('nan'))


class CoordinateEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.position = PositionService(path=Path(self.tmp.name) / 'pos.json')
        self.position.note(39.20, -121.06, source='set')
        self.trip = TripService(
            QuietDrive(),
            position=self.position,
            path=Path(self.tmp.name) / 'trip.json',
            library_path=Path(self.tmp.name) / 'trips.json',
            drive_router=_drive_router,
            walk_router=lambda start, end: ([start, end], 'straight'),
            now=lambda: 1000.0,
            manual=True,
        )
        from flask import Flask
        self.app = Flask(__name__)
        self.app.extensions['geoport'] = {}
        register_trip_routes(self.app, self.trip)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.trip.close()
        self.position.stop()
        self.tmp.cleanup()

    def test_trip_create_patch_and_library_accept_unwrapped_longitude(self) -> None:
        created = self.client.post('/api/v1/trip', json={
            'start': False,
            'from': {'lat': 39.20, 'lng': -121.06},
            'walk_variation': 0,
            'stops': [{
                'lat': 39.227799,
                'lng': 238.929119,
                'label': 'Grass Valley',
                'dwell_minutes': 10,
                'mode': 'drive',
                'go_inside': False,
            }],
        })
        self.assertEqual(created.status_code, 200, created.get_json())
        stop = created.get_json()['stops'][0]
        self.assertAlmostEqual(stop['lat'], 39.227799, places=5)
        self.assertAlmostEqual(stop['lng'], -121.070881, places=5)

        edited = self.client.patch('/api/v1/trip/stops/1', json={'lng': -200})
        self.assertEqual(edited.status_code, 200, edited.get_json())
        self.assertAlmostEqual(edited.get_json()['stops'][0]['lng'], 160.0, places=5)

        edges = self.client.patch('/api/v1/trip/stops/1', json={'lng': 180})
        self.assertEqual(edges.status_code, 200, edges.get_json())
        self.assertAlmostEqual(edges.get_json()['stops'][0]['lng'], -180.0, places=5)
        other = self.client.patch('/api/v1/trip/stops/1', json={'lng': -180})
        self.assertEqual(other.status_code, 200, other.get_json())
        self.assertAlmostEqual(other.get_json()['stops'][0]['lng'], -180.0, places=5)

        denied = self.client.patch('/api/v1/trip/stops/1', json={'lat': 95})
        self.assertEqual(denied.status_code, 400)
        self.assertIn('Latitude', denied.get_json()['error'])

        library = {
            'Valley': {
                'stops': [{
                    'lat': 39.227799,
                    'lng': 238.929119,
                    'label': 'Grass Valley',
                    'dwell_minutes': 5,
                    'mode': 'drive',
                    'go_inside': False,
                }],
            },
        }
        Path(self.tmp.name, 'trips.json').write_text(json.dumps(library), encoding='utf-8')
        loaded = self.client.post('/api/v1/trip/library/load', json={'name': 'Valley', 'start': False})
        self.assertEqual(loaded.status_code, 200, loaded.get_json())
        self.assertAlmostEqual(loaded.get_json()['stops'][0]['lng'], -121.070881, places=5)

    def test_position_note_wraps_before_it_is_stored(self) -> None:
        fix = self.position.note(39.227799, 238.929119, source='pin')
        self.assertAlmostEqual(fix['true_lng'], -121.070881, places=5)
        self.assertAlmostEqual(self.position.snapshot()['true_lng'], -121.070881, places=5)


if __name__ == '__main__':
    unittest.main()
