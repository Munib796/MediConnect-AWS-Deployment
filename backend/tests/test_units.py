import unittest
from datetime import datetime, timedelta, timezone, time

import jwt

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError

from src.utils.settings import settings

from src.utils.helpers import (
    hash_password,
    verify_password,
    create_access_token,
    decode_access_token,
    get_current_admin,
    create_email_token,
    decode_email_token,
    normalize_time_string,
)

from src.admin.dtos import (
    AdminLogin,
    CityCreate,
    HospitalCreate,
    SpecializationCreate,
)


# ==========================================
# 1. Password Security Tests
# ==========================================

class TestPasswordSecurity(unittest.TestCase):

    def test_password_hashing(self):
        password = "CI_Test_Password_123!"
        hashed = hash_password(password)

        self.assertNotEqual(password, hashed)

    def test_correct_password(self):
        password = "CI_Test_Password_123!"
        hashed = hash_password(password)

        self.assertTrue(
            verify_password(password, hashed)
        )

    def test_wrong_password(self):
        hashed = hash_password("CorrectPassword123!")

        self.assertFalse(
            verify_password("WrongPassword123!", hashed)
        )


# ==========================================
# 2. JWT Authentication Tests
# ==========================================

class TestJWTAuthentication(unittest.TestCase):

    def test_valid_access_token(self):
        token = create_access_token({
            "role": "admin"
        })

        payload = decode_access_token(token)

        self.assertEqual(payload["role"], "admin")
        self.assertIn("exp", payload)

    def test_invalid_access_token(self):
        with self.assertRaises(HTTPException) as context:
            decode_access_token("invalid-test-token")

        self.assertEqual(
            context.exception.status_code, 401
        )

    def test_expired_access_token(self):
        payload = {
            "role": "admin",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5)
        }

        token = jwt.encode(
            payload,
            settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM
        )

        with self.assertRaises(HTTPException) as context:
            decode_access_token(token)

        self.assertEqual(
            context.exception.status_code, 401
        )


# ==========================================
# 3. Role-Based Authorization Tests
# ==========================================

class TestRoleAuthorization(unittest.TestCase):

    def test_admin_role_allowed(self):
        token = create_access_token({
            "role": "admin"
        })

        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer",
            credentials=token
        )

        payload = get_current_admin(credentials)

        self.assertEqual(payload["role"], "admin")

    def test_patient_role_rejected(self):
        token = create_access_token({
            "role": "patient",
            "patient_id": 1
        })

        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer",
            credentials=token
        )

        with self.assertRaises(HTTPException) as context:
            get_current_admin(credentials)

        self.assertEqual(
            context.exception.status_code, 403
        )

    def test_doctor_role_rejected(self):
        token = create_access_token({
            "role": "doctor",
            "doctor_id": 1
        })

        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer",
            credentials=token
        )

        with self.assertRaises(HTTPException) as context:
            get_current_admin(credentials)

        self.assertEqual(
            context.exception.status_code, 403
        )


# ==========================================
# 4. Email Token Tests
# ==========================================

class TestEmailTokens(unittest.TestCase):

    def test_correct_token_purpose(self):
        token = create_email_token(
            {"email": "test@example.com"},
            purpose="verify_email"
        )

        payload = decode_email_token(
            token,
            expected_purpose="verify_email"
        )

        self.assertEqual(
            payload["email"], "test@example.com"
        )

    def test_wrong_token_purpose(self):
        token = create_email_token(
            {"email": "test@example.com"},
            purpose="verify_email"
        )

        with self.assertRaises(HTTPException) as context:
            decode_email_token(
                token,
                expected_purpose="reset_password"
            )

        self.assertEqual(
            context.exception.status_code, 400
        )


# ==========================================
# 5. DTO Input Validation Tests
# ==========================================

class TestInputValidation(unittest.TestCase):

    def test_valid_city(self):
        city = CityCreate(
            name="CEA Test City",
            province="Sindh"
        )

        self.assertEqual(city.name, "CEA Test City")
        self.assertEqual(city.province, "Sindh")

    def test_city_without_name(self):
        with self.assertRaises(ValidationError):
            CityCreate(province="Sindh")

    def test_valid_hospital(self):
        hospital = HospitalCreate(
            name="CEA Test Hospital",
            address="Test Address",
            city_id=1
        )

        self.assertEqual(hospital.city_id, 1)

    def test_hospital_without_city_id(self):
        with self.assertRaises(ValidationError):
            HospitalCreate(
                name="CEA Test Hospital",
                address="Test Address"
            )

    def test_blank_hospital_address(self):
        with self.assertRaises(ValidationError):
            HospitalCreate(
                name="CEA Test Hospital",
                address="   ",
                city_id=1
            )

    def test_hospital_address_normalization(self):
        hospital = HospitalCreate(
            name="CEA Test Hospital",
            address="  Test Address  ",
            city_id=1
        )

        self.assertEqual(
            hospital.address, "Test Address"
        )

    def test_specialization_without_name(self):
        with self.assertRaises(ValidationError):
            SpecializationCreate()

    def test_invalid_admin_email(self):
        with self.assertRaises(ValidationError):
            AdminLogin(
                email="invalid-email",
                password="TestPassword123!"
            )


# ==========================================
# 6. Time Normalization Tests
# ==========================================

class TestTimeNormalization(unittest.TestCase):

    def test_single_digit_hour(self):
        self.assertEqual(
            normalize_time_string("9:00"),
            time(9, 0)
        )

    def test_valid_24_hour_time(self):
        self.assertEqual(
            normalize_time_string("21:30"),
            time(21, 30)
        )

    def test_invalid_time(self):
        with self.assertRaises(HTTPException) as context:
            normalize_time_string("25:99")

        self.assertEqual(
            context.exception.status_code, 400
        )


if __name__ == "__main__":
    unittest.main()