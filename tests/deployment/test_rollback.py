#!/usr/bin/env python3
"""Isolated fault-injection tests for MediConnect's real deployment scripts.

Run in the documented disposable, network-disabled Linux container.
No Docker socket, AWS credentials, production configuration, or network is used.
The Docker CLI, AWS CLI and HTTP responses are simulated; the deployment Bash
scripts are executed unchanged.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

MOCK_NAMES = {"docker", "aws", "curl", "sleep"}
OLD_ID = "1" * 64
NEW_ID = "2" * 64
OLD_IMAGE = "sha256:" + "3" * 64
NEW_IMAGE = "sha256:" + "4" * 64
MAPPING = "mediconnect-backend:10.0.11.137"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def mock_command(tool, args):
    # AWS returns a dummy credential, and sleep is accelerated.
    if tool == "aws":
        require(args[:2] == ["ssm", "get-parameter"], "Unexpected AWS command")
        print("LOCAL-TEST-TOKEN-NOT-A-SECRET")
        return 0
    if tool == "sleep":
        return 0

    state_file = Path(os.environ["MC_ROLLBACK_STATE"])
    state = json.loads(state_file.read_text())
    containers = state["containers"]
    active_name = "mediconnect-" + state["tier"]

    def save(event):
        state["events"].append(event)
        state_file.write_text(json.dumps(state))

    def lookup(ref):
        for cid, container in containers.items():
            if ref == cid or ref == container["name"]:
                return cid, container
        return None, None

    if tool == "curl":
        _, active = lookup(active_name)
        if active is None or not active["running"]:
            return 7
        if active["image"] == NEW_IMAGE and state["mode"] == "health_failure":
            save("replacement_health_failure")
            return 22
        if "--write-out" in args:
            print("200", end="")
        elif args[-1].endswith("/cities"):
            print('[{"id":1,"name":"Synthetic Test City"}]')
        else:
            print('{"status":"MediConnect API is running"}')
        return 0

    require(tool == "docker", "Unexpected tool")
    if args[:1] == ["--config"]:
        args = args[2:]
    require(bool(args), "Missing Docker command")
    cmd = args[0]

    if cmd in {"info", "logout"}:
        return 0
    if cmd == "login":
        require(sys.stdin.read().strip() == "LOCAL-TEST-TOKEN-NOT-A-SECRET",
                "Unexpected registry credential")
        return 0
    if cmd == "pull":
        require(args[-1] == state["requested"], "Unexpected pulled image")
        save("pull")
        return 0
    if args[:2] == ["image", "inspect"]:
        require(state["requested"] in args, "Unexpected image inspection")
        fmt = args[args.index("--format") + 1]
        if fmt == "{{.Os}}/{{.Architecture}}":
            print("linux/amd64")
        elif fmt == "{{.Id}}":
            print(NEW_IMAGE)
        else:
            raise RuntimeError("Unexpected image format: " + fmt)
        return 0

    if args[:2] == ["container", "inspect"] or cmd == "inspect":
        tail = args[2:] if cmd == "container" else args[1:]
        i = tail.index("--format")
        fmt = tail[i + 1]
        ref, = tail[:i] + tail[i + 2:]
        cid, container = lookup(ref)
        if container is None:
            return 1
        outputs = {
            "{{.Id}}": cid,
            "{{.Image}}": container["image"],
            "{{.Name}}": "/" + container["name"],
            "{{.State.Running}}": str(container["running"]).lower(),
            "{{json .HostConfig.ExtraHosts}}": json.dumps(container["hosts"]),
            '{{index .Config.Labels "com.mediconnect.deployment"}}':
                container["label"],
        }
        require(fmt in outputs, "Unexpected container format: " + fmt)
        print(outputs[fmt])
        return 0

    if cmd == "stop":
        cid, container = lookup(args[-1])
        require(cid == OLD_ID and container["running"], "Unexpected stop")
        container["running"] = False
        save("stop_old")
    elif cmd == "rename":
        cid, container = lookup(args[1])
        require(cid == OLD_ID and lookup(args[2])[0] is None,
                "Unexpected rename")
        container["name"] = args[2]
        save("restore_name" if args[2] == active_name else "preserve_old")
    elif cmd == "run":
        old = containers[OLD_ID]
        require(not old["running"] and old["name"].startswith(active_name + "-previous-"),
                "Previous container was not safely preserved")
        require(lookup(active_name)[0] is None, "Active name is occupied")
        require(args[-1] == state["requested"], "Unexpected replacement image")
        if state["mode"] == "run_failure":
            save("replacement_start_failure")
            return 125
        name = args[args.index("--name") + 1]
        label = args[args.index("--label") + 1]
        require(name == active_name and
                label.startswith("com.mediconnect.deployment="),
                "Replacement missing expected name or deployment label")
        containers[NEW_ID] = {
            "name": name,
            "running": True,
            "image": NEW_IMAGE,
            "hosts": [MAPPING] if state["tier"] == "frontend" else [],
            "label": label.split("=", 1)[1],
        }
        save("create_replacement")
        print(NEW_ID)
        return 0
    elif cmd == "rm":
        cid, _ = lookup(args[-1])
        require(cid == NEW_ID, "Attempted to remove original container")
        del containers[cid]
        save("remove_replacement")
    elif cmd == "start":
        cid, container = lookup(args[-1])
        require(cid == OLD_ID and container["name"] == active_name,
                "Unexpected restore start")
        container["running"] = True
        save("start_old")
    else:
        raise RuntimeError("Unexpected Docker command: " + repr(args))
    return 0


def run_case(deploy_dir, base, tier, mode):
    name = "mediconnect-" + tier
    case = base / (tier + "-" + mode)
    case.mkdir()
    state_file = case / "state.json"
    image = "ghcr.io/munib796/" + name + "@sha256:" + "a" * 64
    original = {
        "name": name,
        "running": True,
        "image": OLD_IMAGE,
        "hosts": [MAPPING] if tier == "frontend" else [],
        "label": "",
    }
    initial = {
        "tier": tier,
        "mode": mode,
        "requested": image,
        "containers": {OLD_ID: original},
        "events": [],
    }
    state_file.write_text(json.dumps(initial))
    bin_dir = case / "bin"
    bin_dir.mkdir()
    # Create executable LF-only mocks, including when this file came from Windows.
    mock = bin_dir / "mock.py"
    mock.write_text(Path(__file__).read_text(encoding="utf-8-sig"), encoding="utf-8",
                    newline="\n")
    mock.chmod(0o700)
    for tool in MOCK_NAMES:
        (bin_dir / tool).symlink_to(mock)
    env = {
        "PATH": str(bin_dir) + os.pathsep + os.defpath + ":/usr/local/bin",
        "HOME": str(case),
        "LANG": "C.UTF-8",
        "MC_ROLLBACK_STATE": str(state_file),
    }
    temp_auth_before = set(Path("/run").glob("mediconnect-ghcr.*"))
    result = subprocess.run(
        ["/bin/bash", str(deploy_dir / ("deploy-" + tier + ".sh")), image],
        env=env, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=120,
    )
    output = result.stdout
    print("\n" + "=" * 68)
    print(f"{tier.upper()} | {mode}")
    print(output.rstrip(), flush=True)
    state = json.loads(state_file.read_text())
    expected = ["pull", "stop_old", "preserve_old"]
    if mode == "health_failure":
        expected += ["create_replacement", "replacement_health_failure",
                     "remove_replacement"]
    else:
        expected += ["replacement_start_failure"]
    expected += ["restore_name", "start_old"]
    # Multiple failed probes are expected. Check ordered critical operations.
    cursor = 0
    for event in state["events"]:
        if cursor < len(expected) and event == expected[cursor]:
            cursor += 1
    require(cursor == len(expected),
            "Expected failure and rollback operations were not observed: " + str(state["events"]))
    require(result.returncode != 0, "Failed release was incorrectly reported successful")
    require(tier.capitalize() + " rollback: SUCCESS" in output,
            "Deployment script did not confirm rollback health")
    require("ROLLBACK FAILED" not in output, "Deployment script reported rollback failure")
    require(state["containers"] == {OLD_ID: original},
            "Original container ID, image, name, running state or mapping was not restored")
    require(set(Path("/run").glob("mediconnect-ghcr.*")) == temp_auth_before,
            "Temporary registry authentication directory leaked")
    require("LOCAL-TEST-TOKEN-NOT-A-SECRET" not in output,
            "Mock registry token leaked into deployment output")
    print("Original container ID and image restored: YES")
    print("Original container running, with original name: YES")
    print("Failed replacement absent: YES")
    print("Deployment returned non-zero: YES")
    print("Temporary credentials cleaned: YES")
    print(f"[PASS] {tier} {mode}", flush=True)


def main():
    require(Path("/.dockerenv").is_file(),
            "Refusing to run outside a disposable Docker container")
    require(os.geteuid() == 0, "Run as root inside the disposable container")
    require(not Path("/var/run/docker.sock").exists() and
            not Path("/run/docker.sock").exists(),
            "Refusing to run with a mounted Docker socket")
    require({p.name for p in Path("/sys/class/net").iterdir()} == {"lo"},
            "Container must use --network none")
    require(not os.environ.get("DOCKER_HOST"), "Unexpected Docker daemon address")
    require(shutil.which("flock") is not None, "flock is required in the test image")
    deploy_dir = Path("/deploy")
    for file in ("common.sh", "deploy-backend.sh", "deploy-frontend.sh"):
        require((deploy_dir / file).is_file(), "Missing " + file)
    # Disposable dummy config files. No real database configuration.
    config = Path("/opt/mediconnect")
    require(not config.exists(), "Refusing to overwrite existing MediConnect configuration")
    config.mkdir(mode=0o700)
    (config / "backend.env").write_text("SYNTHETIC_TEST_ONLY=1\n")
    (config / "rds-ca-bundle.pem").write_text("SYNTHETIC TEST CERTIFICATE\n")

    passed = 0
    with tempfile.TemporaryDirectory(prefix="mediconnect-rollback-") as work:
        for tier in ("backend", "frontend"):
            for mode in ("run_failure", "health_failure"):
                run_case(deploy_dir, Path(work), tier, mode)
                passed += 1
    print("\nAUTOMATIC ROLLBACK SIMULATION:", f"{passed}/4 PASSED")
    print("No real AWS, registry, Docker daemon or database was contacted.")
    print("This is fault-injection testing with simulated dependencies, not a live AWS failure test.")


if __name__ == "__main__":
    tool = Path(sys.argv[0]).name
    if tool in MOCK_NAMES:
        sys.exit(mock_command(tool, sys.argv[1:]))
    main()
