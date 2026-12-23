import json
import os
import re
import sys
import time
import queue
import shutil
import socket
import threading
import subprocess
import webbrowser
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent.parent

BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"

BACKEND_ENV = BACKEND_DIR / ".env"
FRONTEND_ENV = FRONTEND_DIR / ".env"

BACKEND_PORT = 8000
FRONTEND_PORT = 5173
OLLAMA_PORT = 11434

TAILSCALE_FRONTEND_HTTPS_PORT = 443
TAILSCALE_BACKEND_HTTPS_PORT = 8443

CLOUDFLARE_URL_PATTERN = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

processes = []
process_names = {}
active_tailscale_exe = None
tailscale_funnel_ports = []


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


def wait_for_dns(url, timeout=30):
    """Wait until a tunnel hostname resolves in DNS before opening a browser."""

    hostname = urlparse(url).hostname
    if not hostname:
        return False

    deadline = time.time() + timeout

    while time.time() < deadline:
        try:
            socket.getaddrinfo(hostname, 443)
            return True
        except socket.gaierror:
            time.sleep(1)

    return False


def tailscale_executable():
    """Locate the Tailscale CLI on PATH or standard Windows install location."""

    exe = shutil.which("tailscale")
    if exe:
        return exe

    if os.name == "nt":
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tailscale" / "tailscale.exe",
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)

    raise RuntimeError(
        "Tailscale CLI was not found.\n"
        "Install Tailscale from https://tailscale.com/download (or run: winget install Tailscale.Tailscale),\n"
        "sign in, and enable MagicDNS + HTTPS certificates in your Tailscale admin console.\n"
        "To temporarily use Cloudflare instead, run: start.bat --cloudflare"
    )


def get_tailscale_dns_name(tailscale_exe):
    """Return this machine's permanent Tailscale MagicDNS hostname (no trailing dot)."""

    result = subprocess.run(
        [tailscale_exe, "status", "--json"],
        capture_output=True,
        text=True,
        timeout=15,
    )

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(
            f"Could not query Tailscale status: {detail or 'unknown error'}\n"
            "Make sure the Tailscale app is running and signed in."
        )

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON from 'tailscale status --json': {exc}")

    backend_state = data.get("BackendState", "")
    if backend_state != "Running":
        raise RuntimeError(
            f"Tailscale is not connected (state: {backend_state or 'unknown'}).\n"
            "Open the Tailscale app, sign in, and make sure it shows Connected."
        )

    dns_name = (data.get("Self") or {}).get("DNSName", "").rstrip(".")
    if not dns_name:
        raise RuntimeError(
            "Tailscale did not return a MagicDNS hostname.\n"
            "Enable MagicDNS and HTTPS Certificates under DNS in https://login.tailscale.com/admin/dns"
        )

    return dns_name


def enable_tailscale_funnel(tailscale_exe, name, https_port, local_port):
    """Expose a local port publicly via Tailscale Funnel on the given HTTPS port."""

    command = [
        tailscale_exe,
        "funnel",
        "--bg",
        f"--https={https_port}",
        f"http://127.0.0.1:{local_port}",
    ]

    log(f"[FUNNEL] Enabling {name} funnel: https://:{https_port} -> http://127.0.0.1:{local_port}")

    # Run interactively (inherited stdout/stderr) so any one-time Tailscale
    # Funnel approval URL is immediately visible to the user.
    result = subprocess.run(command)
    if result.returncode != 0:
        raise RuntimeError(
            f"Failed to enable Tailscale Funnel for {name} (port {https_port}).\n"
            "If this is your first time using Funnel, enable HTTPS Certificates and Funnel "
            "in https://login.tailscale.com/admin/dns (or visit the link printed above)."
        )

    tailscale_funnel_ports.append(https_port)


def disable_tailscale_funnels():
    if not active_tailscale_exe or not tailscale_funnel_ports:
        return

    for https_port in reversed(tailscale_funnel_ports):
        log(f"[FUNNEL] Turning off port {https_port}...")
        subprocess.run(
            [active_tailscale_exe, "funnel", f"--https={https_port}", "off"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    tailscale_funnel_ports.clear()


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
    process_names[process] = name
    return process


def start_cloudflare_tunnel(name, port):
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
    process_names[process] = f"{name} tunnel"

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

        match = CLOUDFLARE_URL_PATTERN.search(line)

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

    disable_tailscale_funnels()

    for process in reversed(processes):
        stop_process(process)

    processes.clear()
    process_names.clear()

    log("[OK] All RepoSense processes stopped.")


def apply_env_urls(frontend_url, backend_url):
    log("\n[ENV] Updating environment files...")

    update_env(BACKEND_ENV, {
        "FRONTEND_BASE_URL": frontend_url,
        "API_BASE_URL": backend_url,
        "CORS_ORIGINS": f"http://localhost:{FRONTEND_PORT},{frontend_url}",
        "GITHUB_OAUTH_REDIRECT_URI":
            f"{backend_url}/api/github/oauth/callback",
    })

    update_env(FRONTEND_ENV, {
        "VITE_API_BASE_URL": backend_url,
        "VITE_FRONTEND_BASE_URL": frontend_url,
    })

    log("[OK] Backend and frontend .env updated.")


def is_port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def ensure_ollama_running():
    """Start local Ollama server automatically if installed and not already running."""

    if is_port_open(OLLAMA_PORT):
        log(f"[OK] Ollama is already running on port {OLLAMA_PORT}.")
        return

    ollama_exe = shutil.which("ollama")
    if not ollama_exe and os.name == "nt":
        candidate = (
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Programs"
            / "Ollama"
            / "ollama.exe"
        )
        if candidate.exists():
            ollama_exe = str(candidate)

    if not ollama_exe:
        log("[WARN] Ollama CLI not found. GitHub Summarizer will use static fallback analysis.")
        return

    log("[START] Ollama (for AI GitHub Summarizer)")
    process = start_process("Ollama", [ollama_exe, "serve"], ROOT)

    try:
        wait_for_port(OLLAMA_PORT, process, timeout=30)
        log(f"[OK] Ollama is ready on http://127.0.0.1:{OLLAMA_PORT}")
    except Exception as exc:
        log(f"[WARN] Ollama did not become ready ({exc}). Summarizer will use static fallback.")
        if process in processes:
            processes.remove(process)
        process_names.pop(process, None)
        stop_process(process)


def start_local_apps():
    ensure_ollama_running()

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

    log("[WAIT] Waiting for local servers...")
    wait_for_port(BACKEND_PORT, backend)
    wait_for_port(FRONTEND_PORT, frontend)

    return backend, frontend


def print_summary(provider_label, frontend_url, backend_url):
    callback_url = f"{backend_url}/api/github/oauth/callback"

    log("\n" + "=" * 55)
    log(f"       REPOSENSE IS READY ({provider_label})")
    log("=" * 55)

    log("\nLOCAL:")
    log(f"Frontend : http://localhost:{FRONTEND_PORT}")
    log(f"Backend  : http://localhost:{BACKEND_PORT}")

    log(f"\nPUBLIC ({provider_label}):")
    log(f"Frontend : {frontend_url}")
    log(f"Backend  : {backend_url}")

    if provider_label == "TAILSCALE FUNNEL":
        log("\nNOTE: These Tailscale URLs stay the same across restarts!")
        log("You only need to set GitHub OAuth & Clerk origins ONCE:")
    else:
        log("\nGITHUB OAUTH CALLBACK (UPDATE MANUALLY):")

    log(f"GitHub OAuth Callback : {callback_url}")
    log(f"Clerk Allowed Origin  : {frontend_url}")


def monitor_processes():
    log("\n[RUNNING] RepoSense is running.")
    log("[INFO] Press CTRL+C in this terminal to stop everything.")

    while True:
        for process in processes:
            exit_code = process.poll()
            if exit_code is not None:
                name = process_names.get(process, "RepoSense process")
                raise RuntimeError(
                    f"{name} stopped unexpectedly (exit code {exit_code})."
                )
        time.sleep(2)


def run_with_tailscale():
    global active_tailscale_exe

    active_tailscale_exe = tailscale_executable()
    dns_name = get_tailscale_dns_name(active_tailscale_exe)

    frontend_url = f"https://{dns_name}"
    backend_url = f"https://{dns_name}:{TAILSCALE_BACKEND_HTTPS_PORT}"

    # Write permanent URLs BEFORE starting servers — no restart loop needed.
    apply_env_urls(frontend_url, backend_url)

    start_local_apps()

    enable_tailscale_funnel(
        active_tailscale_exe,
        "FRONTEND",
        TAILSCALE_FRONTEND_HTTPS_PORT,
        FRONTEND_PORT,
    )
    enable_tailscale_funnel(
        active_tailscale_exe,
        "BACKEND",
        TAILSCALE_BACKEND_HTTPS_PORT,
        BACKEND_PORT,
    )

    print_summary("TAILSCALE FUNNEL", frontend_url, backend_url)

    log("\n[OPEN] Opening frontend in your browser...")
    webbrowser.open(frontend_url)

    monitor_processes()


def run_with_cloudflare():
    backend, frontend = start_local_apps()

    frontend_url = start_cloudflare_tunnel("FRONTEND", FRONTEND_PORT)
    backend_url = start_cloudflare_tunnel("BACKEND", BACKEND_PORT)

    apply_env_urls(frontend_url, backend_url)

    log("\n[RESTART] Restarting applications with updated URLs...")
    stop_process(backend)
    stop_process(frontend)
    processes.remove(backend)
    processes.remove(frontend)
    process_names.pop(backend, None)
    process_names.pop(frontend, None)

    start_local_apps()

    print_summary("CLOUDFLARE TUNNEL", frontend_url, backend_url)

    log("\n[WAIT] Checking tunnel DNS before opening browser...")
    if wait_for_dns(frontend_url, timeout=30):
        log("[OPEN] Opening frontend tunnel in your browser...")
        webbrowser.open(frontend_url)
    else:
        log(f"[WARN] Tunnel DNS did not resolve yet ({frontend_url}).")
        log("[INFO] Try flushing DNS (ipconfig /flushdns) or wait a moment.")
        log(f"[OPEN] Opening local frontend instead: http://localhost:{FRONTEND_PORT}")
        webbrowser.open(f"http://localhost:{FRONTEND_PORT}")

    monitor_processes()


def main():
    if not BACKEND_ENV.exists() or not FRONTEND_ENV.exists():
        raise FileNotFoundError(
            "backend/.env or frontend/.env is missing."
        )

    if not (FRONTEND_DIR / "node_modules").exists():
        raise FileNotFoundError(
            "Frontend dependencies missing. Run npm install first."
        )

    args = {arg.lower() for arg in sys.argv[1:]}
    provider = os.environ.get("TUNNEL_PROVIDER", "tailscale").strip().lower()
    if "--cloudflare" in args:
        provider = "cloudflare"
    elif "--tailscale" in args:
        provider = "tailscale"

    log("=" * 55)
    log(f"    REPOSENSE DEVELOPMENT LAUNCHER ({provider.upper()})")
    log("=" * 55)

    if provider == "cloudflare":
        run_with_cloudflare()
    else:
        run_with_tailscale()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("\n[INFO] Shutdown requested.")
    except Exception as exc:
        log(f"\n[ERROR] {exc}")
    finally:
        stop_all()
