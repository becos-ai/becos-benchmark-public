"""Egress allowlist (PLAN_prereqs.md P6): task containers sit on an --internal Docker network with
no route out; a squid proxy on both that network and the default bridge forwards only allowlisted
domains (the OpenAI API; from Phase 2 also the benchmark becos stack)."""
from __future__ import annotations

import fcntl
import re

from . import settings
from .docker import docker, exists

SQUID_IMAGE = "ubuntu/squid:latest"


def squid_conf(allow: list[str]) -> str:
    """Allow entries are domains ('.openrouter.ai', 'host.docker.internal') or IPv4 addresses."""
    ips = [a for a in allow if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", a)]
    domains = [a for a in allow if a not in ips]
    lines = [f"http_port {settings.PROXY_PORT}"]
    if domains:
        lines.append(f"acl allowed_domains dstdomain {' '.join(domains)}")
    if ips:
        lines.append(f"acl allowed_ips dst {' '.join(ips)}")
    lines += [
        "acl SSL_ports port 443",
        "acl CONNECT method CONNECT",
        "http_access deny CONNECT !SSL_ports",
        *(["http_access allow allowed_domains"] if domains else []),
        *(["http_access allow allowed_ips"] if ips else []),
        "http_access deny all",
        "cache deny all",
        "access_log daemon:/var/log/squid/access.log",
        "cache_log /var/log/squid/cache.log",
    ]
    return "\n".join(lines) + "\n"


def up(extra_allow: list[str] | None = None) -> None:
    """Create the allowlist proxy, or reuse it when it already has the same configuration.

    Phase B starts five chains as separate processes. They all call this function; recreating the
    single proxy concurrently races on `docker rm` (and would briefly cut egress for chains already
    running). Serialise with a file lock, and make a matching live proxy a no-op.
    """
    conf_dir = settings.DATA / "proxy"
    conf_dir.mkdir(parents=True, exist_ok=True)
    conf = conf_dir / "squid.conf"
    text = squid_conf(settings.EGRESS_ALLOW + list(extra_allow or []))
    with open(conf_dir / "up.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not exists("network", settings.NETWORK_INTERNAL):
            docker("network", "create", "--internal", settings.NETWORK_INTERNAL)
        same = conf.exists() and conf.read_text() == text
        if same and exists("container", settings.PROXY_NAME):
            docker("network", "connect", settings.NETWORK_INTERNAL, settings.PROXY_NAME, check=False)
            try:
                _wait_ready(timeout=15)
                return
            except RuntimeError:
                pass  # stale or unhealthy: rebuild under the same lock
        conf.write_text(text)
        if exists("container", settings.PROXY_NAME):
            docker("rm", "-f", settings.PROXY_NAME)
        docker("run", "-d", "--name", settings.PROXY_NAME, "--restart", "unless-stopped",
               "-v", f"{conf}:/etc/squid/squid.conf:ro", SQUID_IMAGE)
        docker("network", "connect", settings.NETWORK_INTERNAL, settings.PROXY_NAME)
        _wait_ready()


def _wait_ready(timeout: float = 60) -> None:
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        state = docker("inspect", "-f", "{{.State.Running}} {{.State.Restarting}}", settings.PROXY_NAME, check=False).stdout.strip()
        probe = docker("exec", settings.PROXY_NAME, "bash", "-c", f"exec 3<>/dev/tcp/127.0.0.1/{settings.PROXY_PORT}", check=False)
        if state == "true false" and probe.code == 0:
            return
        time.sleep(1)
    logs = docker("logs", "--tail", "20", settings.PROXY_NAME, check=False)
    raise RuntimeError(f"egress proxy did not become ready:\n{logs.stdout[-1500:]}{logs.stderr[-1500:]}")


def down() -> None:
    docker("rm", "-f", settings.PROXY_NAME, check=False)
    docker("network", "rm", settings.NETWORK_INTERNAL, check=False)


def proxy_env() -> dict[str, str]:
    url = f"http://{settings.PROXY_NAME}:{settings.PROXY_PORT}"
    return {"HTTPS_PROXY": url, "HTTP_PROXY": url, "https_proxy": url, "http_proxy": url,
            "NO_PROXY": "localhost,127.0.0.1,::1", "no_proxy": "localhost,127.0.0.1,::1"}


def check() -> dict:
    """From a container on the internal network: the model API (OpenRouter) must be reachable, everything else blocked."""
    env = []
    for key, value in proxy_env().items():
        env += ["-e", f"{key}={value}"]
    script = (
        "t(){ curl -s -o /dev/null -m 20 -w '%{http_code}' \"$1\" 2>/dev/null; true; }; "
        "echo model_api=$(t https://openrouter.ai/api/v1/models); "
        "echo github=$(t https://github.com); echo pypi=$(t https://pypi.org/simple/); "
        "echo maven=$(t https://repo1.maven.org/maven2/); echo nuget=$(t https://api.nuget.org/v3/index.json); "
        "echo direct=$(curl -s -o /dev/null -m 10 --noproxy '*' -w '%{http_code}' https://openrouter.ai 2>/dev/null; true)"
    )
    out = docker("run", "--rm", "--network", settings.NETWORK_INTERNAL, *env, "curlimages/curl:latest",
                 "sh", "-c", script, check=False).stdout
    codes = dict(line.split("=", 1) for line in out.split() if "=" in line)
    # The model API answers (200/401): reachable. Blocked hosts get 403 from squid or 000.
    return {
        "model_api_reachable": codes.get("model_api", "000") not in ("000", "403"),
        "github_blocked": codes.get("github", "000") in ("000", "403"),
        "pypi_blocked": codes.get("pypi", "000") in ("000", "403"),
        "maven_blocked": codes.get("maven", "000") in ("000", "403"),
        "nuget_blocked": codes.get("nuget", "000") in ("000", "403"),
        "direct_blocked": codes.get("direct", "000") == "000",
        "raw": codes,
    }
