
import os
import re
import sys
import time
import queue
import shutil
import signal
import socket
import threading
import subprocess
import webbrowser
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent

BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"

BACKEND_ENV = BACKEND_DIR / ".env"
FRONTEND_ENV = FRONTEND_DIR / ".env"

BACKEND_PORT = 8000
FRONTEND_PORT = 5173

URL_PATTERN = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

processes = []


def log(message):
    print(message, flush=True)


def update_env(path, updates):
    """Update selected .env keys without deleting other settings."""

    lines = []

    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()

    for key, value in updates.items():
        pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")

        matches = [
            i for i, line in enumerate(lines)
            if pattern.match(line)
        ]

        replacement = f"{key}={value}"

        if matches:
            lines[matches[0]] = replacement

            # Remove duplicate definitions of the same key.
            for index in reversed(matches[1:]):
                lines.pop(index)
        else:
            lines.append(replacement)

    path.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8"
    )


def wait_for_port(port, process, timeout=90):
    """Wait until a local application accepts connections."""

    deadline = time.time() + timeout

    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"Application exited before port {port} became available."
            )

        try:
            with socket.create_connection(
                ("127.0.0.1", port), timeout=1
            ):
                return
        except OSError:
            time.sleep(1)

    raise TimeoutError(f"Port {port} did not become available.")


def cloudflared_command():
    cloudflared = shutil.which("cloudflared")

    if cloudflared:
        return [cloudflared]

    if shutil.which("npx"):
        log("[INFO] Using npx to run cloudflared.")
        return ["cmd", "/c", "npx", "--yes", "cloudflared"]

    raise RuntimeError(
        "cloudflared and npx were not found. "
        "Install Cloudflare cloudflared or Node.js."
    )


def start_process(name, command, cwd):
    log(f"[START] {name}")

    kwargs = {
        "cwd": str(cwd),
        "stdout": None,
        "stderr": None,
    }

    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

    process = subprocess.Popen(command, **kwargs)
    processes.append(process)
    return process


def start_tunnel(name, port):
    command = cloudflared_command() + [
        "tunnel",
        "--no-autoupdate",
        "--url",
        f"http://127.0.0.1:{port}",
    ]

    log(f"[TUNNEL] Starting {name} tunnel...")

    kwargs = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "bufsize": 1,
    }

    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

    process = subprocess.Popen(command, **kwargs)
    processes.append(process)

    output_queue = queue.Queue()

    def read_output():
        for line in process.stdout:
            print(f"[{name}] {line.rstrip()}", flush=True)
            output_queue.put(line)

    threading.Thread(
        target=read_output,
        daemon=True
    ).start()

    deadline = time.time() + 90

    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{name} tunnel exited unexpectedly.")

        try:
            line = output_queue.get(timeout=0.5)
        except queue.Empty:
            continue

        match = URL_PATTERN.search(line)

        if match:
            return match.group(0)

    raise TimeoutError(f"Could not obtain the {name} tunnel URL.")


def stop_process(process):
    if process.poll() is not None:
        return

    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


def stop_all():
    log("\n[STOP] Shutting down RepoSense...")

    for process in reversed(processes):
        stop_process(process)

    processes.clear()

    log("[OK] All RepoSense processes stopped.")


def main():
    if not BACKEND_ENV.exists() or not FRONTEND_ENV.exists():
        raise FileNotFoundError(
            "backend/.env or frontend/.env is missing."
        )

    if not (FRONTEND_DIR / "node_modules").exists():
        raise FileNotFoundError(
            "Frontend dependencies missing. Run npm install first."
        )

    log("=" * 55)
    log("          REPOSENSE DEVELOPMENT LAUNCHER")
    log("=" * 55)

    # 1. Start local applications.
    backend = start_process(
        "Backend",
                [
            sys.executable, "-m", "uvicorn",
            "src.main:app",
            "--host", "0.0.0.0",
            "--port", "8000",
            "--log-level", "debug"
        ],
        BACKEND_DIR,
    )

    frontend = start_process(
        "Frontend",
        [
            "cmd",
            "/c",
            "npm",
            "run",
            "dev",
            "--",
            "--host",
            "0.0.0.0",
            "--strictPort",
        ],
        FRONTEND_DIR,
    )

    log("[WAIT] Waiting for local servers...")

    wait_for_port(BACKEND_PORT, backend)
    wait_for_port(FRONTEND_PORT, frontend)

    # 2. Create both Quick Tunnels.
    frontend_url = start_tunnel("FRONTEND", FRONTEND_PORT)
    backend_url = start_tunnel("BACKEND", BACKEND_PORT)

    # 3. Update environment files.
    log("\n[ENV] Updating environment files...")

    update_env(BACKEND_ENV, {
        "FRONTEND_BASE_URL": frontend_url,
        "API_BASE_URL": backend_url,
        "CORS_ORIGINS": f"http://localhost:5173,{frontend_url}",
        "GITHUB_OAUTH_REDIRECT_URI":
            f"{backend_url}/api/github/oauth/callback",
    })

    update_env(FRONTEND_ENV, {
        "VITE_API_BASE_URL": backend_url,
        "VITE_FRONTEND_BASE_URL": frontend_url,
    })

    log("[OK] Backend and frontend .env updated.")

    # 4. Restart applications to load the new environment.
    log("\n[RESTART] Restarting applications with updated URLs...")

    stop_process(backend)
    stop_process(frontend)

    processes.remove(backend)
    processes.remove(frontend)

    backend = start_process(
        "Backend",
        [sys.executable, "-m", "src.main"],
        BACKEND_DIR,
    )

    frontend = start_process(
        "Frontend",
        [
            "cmd",
            "/c",
            "npm",
            "run",
            "dev",
            "--",
            "--host",
            "0.0.0.0",
            "--strictPort",
        ],
        FRONTEND_DIR,
    )   

    wait_for_port(BACKEND_PORT, backend)
    wait_for_port(FRONTEND_PORT, frontend)

    # 5. Display URLs.
    callback_url = (
        f"{backend_url}/api/github/oauth/callback"
    )

    log("\n" + "=" * 55)
    log("              REPOSENSE IS READY")
    log("=" * 55)

    log(f"\nLOCAL:")
    log(f"Frontend : http://localhost:{FRONTEND_PORT}")
    log(f"Backend  : http://localhost:{BACKEND_PORT}")

    log(f"\nPUBLIC TUNNELS:")
    log(f"Frontend : {frontend_url}")
    log(f"Backend  : {backend_url}")

    log(f"\nGITHUB OAUTH CALLBACK (UPDATE MANUALLY):")
    log(callback_url)

    log("\nCLERK:")
    log("Add the frontend tunnel URL to your allowed origins.")

    log("\n[OPEN] Opening frontend in your browser...")
    webbrowser.open(frontend_url)

    log("\n[RUNNING] RepoSense is running.")
    log("[INFO] Press CTRL+C in this terminal to stop everything.")

    while True:
        for process in processes:
            if process.poll() is not None:
                raise RuntimeError(
                    "A RepoSense process stopped unexpectedly."
                )
        time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("\n[INFO] Shutdown requested.")
    except Exception as exc:
        log(f"\n[ERROR] {exc}")
    finally:
        stop_all()
