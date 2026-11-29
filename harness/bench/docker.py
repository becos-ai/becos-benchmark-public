"""Thin wrapper over the docker CLI (works with Docker Desktop on macOS and Docker Engine on Linux)."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass

PLATFORM = "linux/amd64"   # all task images are x86_64


@dataclass
class Result:
    code: int
    stdout: str
    stderr: str


def docker(*args: str, check: bool = True, timeout: float | None = None, input: str | None = None) -> Result:
    proc = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, input=input)
    result = Result(proc.returncode, proc.stdout, proc.stderr)
    if check and proc.returncode != 0:
        raise RuntimeError(f"docker {' '.join(args[:3])} … failed ({proc.returncode}): {proc.stderr.strip()[-2000:]}")
    return result


def exists(kind: str, name: str) -> bool:
    return docker(kind, "inspect", name, check=False).code == 0


def image_present(image: str) -> bool:
    return docker("image", "inspect", image, check=False).code == 0


def pull(image: str) -> None:
    if not image_present(image):
        docker("pull", "--platform", PLATFORM, image, timeout=3600)


def run_detached(name: str, image: str, *, network: str | None, mounts: list[tuple[str, str, bool]],
                 env: dict[str, str], cpus: str | None = None, memory: str | None = None) -> None:
    args = ["run", "-d", "--name", name, "--platform", PLATFORM, "--init", "--entrypoint", "sleep"]
    if network:
        args += ["--network", network]
    if cpus:
        args += ["--cpus", cpus]
    if memory:
        args += ["--memory", memory]
    for host, container, readonly in mounts:
        args += ["-v", f"{host}:{container}{':ro' if readonly else ''}"]
    for key, value in env.items():
        args += ["-e", f"{key}={value}"]
    args += [image, "infinity"]
    docker(*args)


def exec_(name: str, *cmd: str, env_from_host: list[str] | None = None, env: dict[str, str] | None = None,
          workdir: str | None = None, timeout: float | None = None, check: bool = False) -> Result:
    """docker exec. `env_from_host` names are passed as `-e NAME` (value taken from this process's
    environment, so secrets never appear on a command line or in a file)."""
    args = ["exec"]
    for name_ in env_from_host or []:
        args += ["-e", name_]
    for key, value in (env or {}).items():
        args += ["-e", f"{key}={value}"]
    if workdir:
        args += ["-w", workdir]
    args += [name, *cmd]
    return docker(*args, check=check, timeout=timeout)


def remove(name: str) -> None:
    docker("rm", "-f", name, check=False)
