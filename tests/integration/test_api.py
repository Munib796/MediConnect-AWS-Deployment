import unittest
import json
import urllib.request
import urllib.error


# Isolated CI environment only.
BASE_URL = "http://127.0.0.1:18081/api"

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "CI_Test_Admin_123!"


# ==========================================
# HTTP Request Helper
# ==========================================

def request(method, path, payload=None, token=None):
    headers = {"Accept": "application/json"}

    data = None

    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()

    if token is not None:
        headers["Authorization"] = "Bearer " + token

    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        headers=headers,
        method=method
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            body = response.read()

            return (
                response.status,
                json.loads(body) if body else None
            )

    except urllib.error.HTTPError as error:
        return error.code, None


# ==========================================
# Three-Tier Integration Tests
# ==========================================

class TestAPIIntegration(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        status, result = request(
            "POST",
            "/admin/login",
            {
                "email": ADMIN_EMAIL,
                "password": ADMIN_PASSWORD
            }
        )

        if (
            status != 200
            or not result
            or not result.get("access_token")
        ):
            raise RuntimeError(
                "CI administrator login failed. "
                f"HTTP status: {status}"
            )

        cls.token = result["access_token"]


    # 1. Application Health

    def test_application_health(self):
        status, result = request("GET", "/")

        self.assertEqual(status, 200)

        self.assertEqual(
            result["status"],
            "MediConnect API is running"
        )


    # 2. Public API Access

    def test_public_endpoints(self):

        for endpoint in (
            "/cities",
            "/specializations",
            "/hospitals"
        ):
            with self.subTest(endpoint=endpoint):

                status, result = request(
                    "GET",
                    endpoint
                )

                self.assertEqual(status, 200)
                self.assertIsNotNone(result)


    # 3. Authenticated Administrator Access

    def test_authenticated_admin(self):
        status, _ = request(
            "GET",
            "/admin/cities",
            token=self.token
        )

        self.assertEqual(status, 200)


    # 4. Unauthenticated Write Rejection

    def test_unauthenticated_write(self):
        status, _ = request(
            "POST",
            "/admin/cities",
            {"name": "Unauthorized Test City"}
        )

        self.assertEqual(status, 401)


    # 5. Invalid Token Rejection

    def test_invalid_token(self):
        status, _ = request(
            "POST",
            "/admin/specializations",
            {"name": "Invalid Token Test"},
            token="invalid-test-token"
        )

        self.assertEqual(status, 401)


    # 6. Role-Based Authorization

    def test_wrong_role(self):
        status, _ = request(
            "GET",
            "/patients/me",
            token=self.token
        )

        self.assertEqual(status, 403)


    # 7. Input Validation

    def test_input_validation(self):

        status, _ = request(
            "POST",
            "/admin/cities",
            {"province": "Sindh"},
            token=self.token
        )

        self.assertEqual(status, 422)

        status, _ = request(
            "POST",
            "/admin/hospitals",
            {
                "name": "Invalid Hospital",
                "address": "Test Address"
            },
            token=self.token
        )

        self.assertEqual(status, 422)


    # 8. Database Write and Read Integration

    def test_create_and_retrieve_records(self):

        # Verify clean CI database before writing.

        status, cities = request("GET", "/cities")

        self.assertEqual(status, 200)
        self.assertEqual(cities, [])

        status, specs = request("GET", "/specializations")

        self.assertEqual(status, 200)
        self.assertEqual(specs, [])

        status, hospitals = request("GET", "/hospitals")

        self.assertEqual(status, 200)
        self.assertEqual(hospitals["total"], 0)


        # Create City

        status, city = request(
            "POST",
            "/admin/cities",
            {
                "name": "CI Test City",
                "province": "Sindh"
            },
            token=self.token
        )

        self.assertIn(status, (200, 201))

        city_id = city["id"]


        # Create Specialization

        status, specialization = request(
            "POST",
            "/admin/specializations",
            {"name": "CI Test Specialization"},
            token=self.token
        )

        self.assertIn(status, (200, 201))

        specialization_id = specialization["id"]


        # Create Hospital

        status, hospital = request(
            "POST",
            "/admin/hospitals",
            {
                "name": "CI Test Hospital",
                "address": "CI Test Address",
                "city_id": city_id
            },
            token=self.token
        )

        self.assertIn(status, (200, 201))
        self.assertEqual(hospital["city_id"], city_id)

        hospital_id = hospital["id"]


        # Retrieve City

        status, cities = request("GET", "/cities")

        self.assertEqual(status, 200)

        self.assertTrue(
            any(
                item["id"] == city_id
                and item["name"] == "CI Test City"
                for item in cities
            )
        )


        # Retrieve Specialization

        status, specializations = request(
            "GET",
            "/specializations"
        )

        self.assertEqual(status, 200)

        self.assertTrue(
            any(
                item["id"] == specialization_id
                and item["name"] == "CI Test Specialization"
                for item in specializations
            )
        )


        # Retrieve Hospital

        status, hospitals = request(
            "GET",
            "/hospitals"
        )

        self.assertEqual(status, 200)
        self.assertEqual(hospitals["total"], 1)

        self.assertTrue(
            any(
                item["id"] == hospital_id
                and item["name"] == "CI Test Hospital"
                and item["city_id"] == city_id
                for item in hospitals["items"]
            )
        )


if __name__ == "__main__":
    unittest.main()