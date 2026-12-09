"""Authenticated live browser GPS ingestion tests using an isolated SQLite DB."""

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_db
from app.api.routes.gps import router
from app.api.routes.trips import router as trip_router
from app.api.routes.ws import router as ws_router
from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import Base
from app.models import Driver, Fleet, GPSLocation, Trip, User, Vehicle


class TestLiveGPSIngestion(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.engine = create_engine(
            URL.create("sqlite", database=str(Path(self.temp.name) / "gps.db")),
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        with self.Session() as db:
            fleet = Fleet(name="GPS test fleet", description="isolated")
            db.add(fleet)
            db.flush()
            self.vehicle = Vehicle(
                code="VEH-GPS", plate_number="GPS-001", make="Test", model="Van",
                year=2024, type="van", status="active", fleet_id=fleet.id,
                odometer_km=0, fuel_level=100, next_service_due_km=1000,
            )
            self.user = User(
                email="gps.driver@test.local", hashed_password="unused",
                full_name="GPS Driver", role="driver", is_active=True,
            )
            db.add_all([self.vehicle, self.user])
            db.flush()
            self.vehicle_id = self.vehicle.id
            self.driver = Driver(
                code="DRV-GPS", name="GPS Driver", license_number="TEST-LIC",
                phone="000", email=self.user.email, status="on-trip",
                joined_date=date.today(), total_trips=0, total_distance_km=0,
                incident_count=0, user_id=self.user.id, assigned_vehicle_id=self.vehicle.id,
            )
            db.add(self.driver)
            db.flush()
            self.driver_id = self.driver.id
            trip = Trip(driver_id=self.driver.id, vehicle_id=self.vehicle.id,
                        start_time=datetime.now(timezone.utc) - timedelta(hours=1),
                        status="in-progress", gps_source="device")
            db.add(trip)
            db.commit()
            self.trip_id = trip.id
            self.driver_token = create_access_token(self.user.email)

        test_app = FastAPI()
        test_app.include_router(router, prefix="/gps")
        test_app.include_router(trip_router, prefix="/trips")
        test_app.include_router(ws_router)

        def override_db():
            with self.Session() as db:
                yield db

        test_app.dependency_overrides[get_db] = override_db
        self.client = TestClient(test_app)
        self.headers = {"Authorization": f"Bearer {self.driver_token}"}

    def tearDown(self):
        self.client.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()
        self.temp.cleanup()

    def _payload(self, **overrides):
        data = {
            "latitude": 12.9716,
            "longitude": 77.5946,
            "accuracy": 42.5,
            "speed": 4.0,
            "heading": 91.0,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        data.update(overrides)
        return data

    def test_authenticated_update_associates_assigned_vehicle_and_broadcasts(self):
        with patch("app.api.routes.gps.manager.broadcast", new_callable=AsyncMock) as broadcast:
            response = self.client.post("/gps/my-location", json=self._payload(), headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["accepted"])
        location = body["location"]
        self.assertEqual(location["driverId"], "DRV-GPS")
        self.assertEqual(location["vehicleId"], "VEH-GPS")
        self.assertEqual(location["source"], "live")
        self.assertEqual(location["tripId"], self.trip_id)
        self.assertEqual(location["accuracyM"], 42.5)
        self.assertAlmostEqual(location["speedKmh"], 14.4)
        broadcast.assert_awaited_once_with("gps_update", location)

    def test_gps_update_requires_authentication_and_driver_role(self):
        self.assertEqual(self.client.post("/gps/my-location", json=self._payload()).status_code, 401)
        manager_token = create_access_token("manager@test.local")
        with self.Session() as db:
            db.add(User(email="manager@test.local", hashed_password="unused", full_name="Manager", role="fleet_admin", is_active=True))
            db.commit()
        response = self.client.post(
            "/gps/my-location", json=self._payload(),
            headers={"Authorization": f"Bearer {manager_token}"},
        )
        self.assertEqual(response.status_code, 403)

    def test_manager_receives_location_and_trip_completion_on_websocket(self):
        email = "socket-manager@test.local"
        with self.Session() as db:
            db.add(User(email=email, hashed_password="unused", full_name="Manager", role="manager", is_active=True))
            db.commit()
        with patch("app.api.routes.ws.SessionLocal", self.Session), self.client:
            with self.client.websocket_connect(f"/ws?token={create_access_token(email)}") as socket:
                location = self.client.post("/gps/my-location", json=self._payload(), headers=self.headers)
                self.assertEqual(location.status_code, 200, location.text)
                gps_packet = socket.receive_json()
                self.assertEqual(gps_packet["type"], "gps_update")
                self.assertEqual(gps_packet["payload"]["tripId"], self.trip_id)
                self.client.post(f"/trips/my-trips/{self.trip_id}/end", headers=self.headers)
                trip_packet = socket.receive_json()
                self.assertEqual(trip_packet["type"], "trip_update")
                self.assertEqual(trip_packet["payload"]["status"], "completed")

    def test_invalid_coordinates_timestamp_and_vehicle_override_are_rejected(self):
        for bad in (
            {"latitude": 91},
            {"longitude": -181},
            {"timestamp": datetime.now(timezone.utc).replace(tzinfo=None).isoformat()},
            {"timestamp": (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()},
            {"vehicleId": "VEH-OTHER"},
        ):
            with self.subTest(bad=bad):
                response = self.client.post("/gps/my-location", json=self._payload(**bad), headers=self.headers)
                self.assertEqual(response.status_code, 422)

    def test_server_enforces_update_frequency(self):
        first = self.client.post("/gps/my-location", json=self._payload(), headers=self.headers)
        second = self.client.post("/gps/my-location", json=self._payload(), headers=self.headers)
        self.assertTrue(first.json()["accepted"])
        self.assertFalse(second.json()["accepted"])
        self.assertEqual(second.json()["reason"], "minimum update interval")
        with self.Session() as db:
            self.assertEqual(db.query(GPSLocation).filter_by(source="live").count(), 1)

    def test_live_position_becomes_stale_after_configured_threshold(self):
        old_time = datetime.now(timezone.utc) - timedelta(seconds=settings.gps_stale_after_seconds + 5)
        with self.Session() as db:
            db.add(GPSLocation(
                vehicle_id=self.vehicle_id, driver_id=self.driver_id, trip_id=self.trip_id, receiver="device", latitude=12.9, longitude=77.6,
                speed_kmh=0, heading=0, acceleration_ms2=0,
                accuracy_m=125.0, reported_speed_kmh=None, reported_heading=None,
                source="live", timestamp=old_time,
            ))
            db.commit()
        with patch.object(settings, "gps_mode", "live"):
            response = self.client.get("/gps/my-vehicle", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["gpsStatus"], "stale")
        self.assertEqual(response.json()["source"], "live")

    def test_live_mode_does_not_fall_back_to_simulated_coordinates(self):
        with patch.object(settings, "gps_mode", "live"):
            unavailable = self.client.get("/gps/my-vehicle", headers=self.headers)
        self.assertEqual(unavailable.status_code, 404)
        with patch.object(settings, "gps_mode", "simulation"):
            simulated = self.client.get("/gps/my-vehicle", headers=self.headers)
        self.assertEqual(simulated.status_code, 404)
        self.client.put(f"/gps/trips/{self.trip_id}/source", json={"source": "simulation"}, headers=self.headers)
        point = self.client.post(f"/gps/trips/{self.trip_id}/simulate", headers=self.headers)
        self.assertEqual(point.json()["location"]["gpsStatus"], "simulated")
        self.assertEqual(point.json()["location"]["tripId"], self.trip_id)

    def test_mobile_pair_lifecycle_and_real_trip_route(self):
        next_trip = self.client.post("/trips/my-trips/start", headers=self.headers)
        self.assertEqual(next_trip.json()["id"], self.trip_id)
        self.client.put(f"/gps/trips/{self.trip_id}/source", json={"source": "mobile"}, headers=self.headers)
        pair = self.client.post(f"/gps/trips/{self.trip_id}/pair", headers=self.headers)
        code = pair.json()["code"]
        self.assertEqual(self.client.post("/gps/mobile/claim", json={"code": code}).status_code, 401)
        with self.Session() as db:
            other = User(email="other@test.local", hashed_password="unused", full_name="Other", role="driver", is_active=True)
            manager = User(email="route@test.local", hashed_password="unused", full_name="Manager", role="manager", is_active=True)
            db.add_all([other, manager])
            db.flush()
            db.add(Driver(code="OTHER", name="Other", license_number="OTHER", phone="000", email=other.email,
                          status="active", joined_date=date.today(), user_id=other.id, assigned_vehicle_id=self.vehicle_id))
            db.commit()
        other_headers = {"Authorization": "Bearer " + create_access_token("other@test.local")}
        self.assertEqual(self.client.post("/gps/mobile/claim", json={"code": code}, headers=other_headers).status_code, 409)
        claim = self.client.post("/gps/mobile/claim", json={"code": code}, headers=self.headers)
        self.assertEqual(claim.status_code, 200, claim.text)
        self.assertEqual(self.client.post("/gps/mobile/claim", json={"code": code}, headers=self.headers).status_code, 401)
        phone = {"X-GPS-Grant": claim.json()["grant"]}
        # Mobile companion must use the strict DriverGPSUpdateIn request names;
        # dashboard response aliases (lat/lng/accuracyM/speedKmh) are rejected.
        rejected = dict(self._payload())
        rejected["lat"] = rejected.pop("latitude")
        rejected["lng"] = rejected.pop("longitude")
        rejected["accuracyM"] = rejected.pop("accuracy")
        self.assertEqual(self.client.post("/gps/mobile/location", json=rejected, headers=phone).status_code, 422)
        self.assertEqual(self.client.post("/gps/my-location", json=self._payload(), headers=self.headers).status_code, 409)
        with patch.object(settings, "gps_min_server_interval_seconds", 0), patch.object(settings, "gps_update_interval_seconds", 0):
            first_fix = self._payload(speed=None, heading=None)
            first = self.client.post("/gps/mobile/location", json=first_fix, headers=phone)
            second = self.client.post("/gps/mobile/location", json=self._payload(latitude=12.982), headers=phone)
            self.assertEqual(self.client.post("/gps/mobile/location", json=first_fix, headers=phone).status_code, 422)
        self.assertTrue(first.json()["accepted"], first.text)
        self.assertIsNone(first.json()["location"]["speedKmh"])
        self.assertTrue(second.json()["accepted"], second.text)
        admin = {"Authorization": "Bearer " + create_access_token("route@test.local")}
        route_url = f"/gps/trips/{self.trip_id}/route"
        self.assertEqual(self.client.get(route_url, headers=self.headers).status_code, 403)
        self.assertEqual([row["lat"] for row in self.client.get(route_url, headers=admin).json()], [12.9716, 12.982])
        result = self.client.post(f"/trips/my-trips/{self.trip_id}/end", headers=self.headers)
        self.assertEqual(result.json()["status"], "completed")
        self.assertEqual(self.client.post("/gps/mobile/location", json=self._payload(), headers=phone).status_code, 409)
        self.assertEqual(self.client.get("/gps/my-vehicle", headers=self.headers).json()["gpsStatus"], "stopped")
        self.engine.dispose()  # Force reopened SQLite connections for historical reads.
        self.assertEqual(len(self.client.get(route_url, headers=admin).json()), 2)
        restarted = self.client.post("/trips/my-trips/start", headers=self.headers)
        self.assertNotEqual(restarted.json()["id"], self.trip_id)

    def test_authenticated_trip_start_ignores_supplied_identity_codes(self):
        """Driver start uses JWT-linked driver and its assigned vehicle only."""
        with patch("app.ai.factory.get_detector") as get_detector:
            get_detector.return_value.camera = type("Camera", (), {"switch_source": lambda self, url: None})()
            response = self.client.post(
                "/trips/my-trips/start",
                json={
                    "driverCode": "SOMEONE-ELSE",
                    "vehicleCode": "UNAUTHORIZED-VEHICLE",
                    "endLocation": "Brindavan Gardens",
                    "cameraMode": "droidcam",
                    "cameraHost": "100.109.237.97",
                    "cameraPort": 4747,
                },
                headers=self.headers,
            )
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["driverId"], "DRV-GPS")
        self.assertEqual(body["vehicleId"], "VEH-GPS")

    def test_authenticated_trip_start_requires_assigned_vehicle(self):
        with self.Session() as db:
            db.query(Driver).filter(Driver.id == self.driver_id).update({"assigned_vehicle_id": None})
            db.commit()
        response = self.client.post("/trips/my-trips/start", json={"cameraMode": "webcam"}, headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "No vehicle assigned. Contact your fleet manager.")


if __name__ == "__main__":
    unittest.main()
