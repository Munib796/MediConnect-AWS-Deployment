import unittest
import json
import subprocess
import time
import urllib.request
import urllib.error

from pathlib import Path


BASE_URL = "http://127.0.0.1:18081/api"

PROJECT_ROOT = Path(__file__).resolve().parents[2]

COMPOSE_COMMAND = [
    "docker",
    "compose",
    "-p",
    "mediconnect-ci",
    "-f",
    "docker-compose.ci.yml"
]


def get_data(endpoint):
    with urllib.request.urlopen(
        BASE_URL + endpoint,
        timeout=10
    ) as response:

        return json.loads(response.read())


def snapshot():
    return {
        "cities": get_data("/cities"),
        "specializations": get_data("/specializations"),
        "hospitals": get_data("/hospitals")
    }


def wait_for_application(timeout=90):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        try:
            result = get_data("/")

            if result.get("status") == "MediConnect API is running":
                return

        except (urllib.error.URLError, OSError):
            pass

        time.sleep(2)

    raise RuntimeError(
        "Application did not become ready after recreation."
    )


class TestDataPersistence(unittest.TestCase):

    def test_records_survive_container_recreation(self):

        # 1. Capture database records before recreation.

        before = snapshot()

        self.assertEqual(len(before["cities"]), 1)
        self.assertEqual(len(before["specializations"]), 1)
        self.assertEqual(before["hospitals"]["total"], 1)

        self.assertEqual(
            before["cities"][0]["name"],
            "CI Test City"
        )

        self.assertEqual(
            before["specializations"][0]["name"],
            "CI Test Specialization"
        )

        self.assertEqual(
            before["hospitals"]["items"][0]["name"],
            "CI Test Hospital"
        )

        print("\nInitial records verified.")

        # 2. Recreate only our isolated CI containers.

        print("Recreating CI containers...")

        subprocess.run(
            COMPOSE_COMMAND + [
                "up",
                "-d",
                "--force-recreate",
                "--no-build",
                "--wait",
                "--wait-timeout",
                "180"
            ],
            cwd=PROJECT_ROOT,
            check=True,
            timeout=300
        )

        # 3. Verify application readiness.

        wait_for_application()

        print("Application is available again.")

        # 4. Retrieve database records after recreation.

        after = snapshot()

        # 5. Compare records before and after recreation.

        self.assertEqual(before, after)

        print("City data preserved: YES")
        print("Specialization data preserved: YES")
        print("Hospital data preserved: YES")
        print("Original record IDs preserved: YES")
        print("Database persistence test: PASSED")


if __name__ == "__main__":
    unittest.main()