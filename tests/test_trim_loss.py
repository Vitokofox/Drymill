import os
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

# Add app/backend to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app", "backend")))

# Set environment variables for testing
os.environ["API_KEY"] = "test-secret-key"
os.environ["ALLOW_CLIENT_KEY_ENDPOINT"] = "true"
os.environ["APP_ENV"] = "development"

from industrial.sensors import round_despunte_value
from services.report_service import calculate_trim_loss_for_period, get_shift_for_timestamp
from fastapi.testclient import TestClient
from main import app
import core.mongo as mongo

class TestTrimLoss(unittest.TestCase):
    def setUp(self):
        self._orig_demo = mongo.DEMO_MODE
        mongo.DEMO_MODE = False

    def tearDown(self):
        mongo.DEMO_MODE = self._orig_demo

    def test_rounding_rules(self):
        # 50 mm -> 0 mm
        self.assertEqual(round_despunte_value(50.0), 0.0)
        # 100 mm -> 0 mm
        self.assertEqual(round_despunte_value(100.0), 0.0)
        # 101 mm -> 305 mm
        self.assertEqual(round_despunte_value(101.0), 305.0)
        # 305 mm -> 305 mm
        self.assertEqual(round_despunte_value(305.0), 305.0)
        # 306 mm -> 610 mm
        self.assertEqual(round_despunte_value(306.0), 610.0)
        # 609 mm -> 610 mm
        self.assertEqual(round_despunte_value(609.0), 610.0)
        # 610 mm -> 915 mm (exactly equal to 610 mm is 915 mm)
        self.assertEqual(round_despunte_value(610.0), 915.0)
        # 800 mm -> 915 mm
        self.assertEqual(round_despunte_value(800.0), 915.0)

    @patch("repositories.mongo_repository.is_db_available")
    @patch("repositories.mongo_repository.find_datalogger_products")
    @patch("repositories.mongo_repository.get_all_products")
    @patch("repositories.mongo_repository.get_all_sorts")
    def test_calculate_trim_loss_for_period(self, mock_get_all_sorts, mock_get_all_products, mock_find, mock_is_db):
        mock_is_db.return_value = True
        mock_get_all_products.return_value = []
        mock_get_all_sorts.return_value = []

        # Mock MongoDB piece documents
        mock_docs = [
            {
                "_id": "doc1",
                "created_at": datetime(2026, 6, 7, 12, 0, 0, tzinfo=timezone.utc), # 08:00 Local time offset -4h
                "reject": False,
                "stop": False,
                "product": {
                    "name": "MOLDURA 19x95 seco (1)",
                    "thickness_nominal": 19.0,
                    "width_nominal": 95.0,
                },
                "sensors": {
                    "edge_near_sensor": {"value": 150.0}, # rounds to 305 mm -> vol = 19*95*305/1e9 = 0.000550525
                    "edge_far_sensor": {"value": 50.0},   # rounds to 0 mm
                }
            },
            {
                "_id": "doc2",
                "created_at": datetime(2026, 6, 7, 16, 0, 0, tzinfo=timezone.utc), # 12:00 Local time
                "reject": True,
                "stop": False,
                "product": {
                    "name": "CHINA 19x95 col (1)",
                    "thickness_nominal": 19.0,
                    "width_nominal": 95.0,
                },
                "sensors": {
                    "edge_near_sensor": {"value": 610.0}, # rounds to 915 mm -> vol = 19*95*915/1e9 = 0.001651575
                    "edge_far_sensor": {"value": 305.0},  # rounds to 305 mm -> vol = 19*95*305/1e9 = 0.000550525
                }
            }
        ]
        mock_find.return_value = mock_docs

        res = calculate_trim_loss_for_period("2026-06-07T08:00:00", "2026-06-07T20:00:00")

        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["pieces_evaluated"], 2)
        self.assertEqual(res["pieces_with_trim"], 2)
        
        # doc1 total vol lost: 0.000550525
        # doc2 total vol lost: 0.001651575 + 0.000550525 = 0.0022021
        # Grand total volume lost: 0.000550525 + 0.0022021 = 0.002752625 -> rounded to 6 decimals: 0.002753
        self.assertAlmostEqual(res["total_volume_lost_m3"], 0.002753, places=6)

        # Assert breakdowns
        self.assertIn("MOLDURA 19x95 seco (1)", res["breakdown_product"])
        self.assertEqual(res["breakdown_product"]["MOLDURA 19x95 seco (1)"]["volume_lost_m3"], 0.000551)
        self.assertIn("CHINA 19x95 col (1)", res["breakdown_product"])
        self.assertEqual(res["breakdown_product"]["CHINA 19x95 col (1)"]["volume_lost_m3"], 0.002202)

        # Assert reject/no_reject
        self.assertEqual(res["breakdown_reject"]["rechazo"], 0.002202)
        self.assertEqual(res["breakdown_reject"]["no_rechazo"], 0.000551)

    @patch("repositories.mongo_repository.is_db_available")
    @patch("repositories.mongo_repository.find_datalogger_products")
    def test_api_endpoint(self, mock_find, mock_is_db):
        mock_is_db.return_value = True
        mock_find.return_value = []

        client = TestClient(app)
        response = client.get("/api/reports/trim-loss?start=2026-06-07T08:00:00&end=2026-06-07T20:00:00")
        
        # API requires X-API-Key because of router security
        self.assertEqual(response.status_code, 403)

        response = client.get(
            "/api/reports/trim-loss?start=2026-06-07T08:00:00&end=2026-06-07T20:00:00",
            headers={"X-API-Key": "test-secret-key"}
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["pieces_evaluated"], 0)

if __name__ == "__main__":
    unittest.main()
