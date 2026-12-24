"""Run Abundance checks against a clean Git tree without loading provider keys."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
PYTHON = Path(sys.executable)
HOST = "127.0.0.1"


def run(*args: str | Path, cwd: Path, env: dict[str, str], quiet: bool = False) -> None:
    """Fail the suite at the first failed command."""
    sys.stdout.write("+ " + " ".join(map(str, args)) + "\n")
    sys.stdout.flush()
    subprocess.run(
        args, check=True, cwd=cwd, env=env, stdout=subprocess.DEVNULL if quiet else None
    )


def backend_checks(root: Path, env: dict[str, str]) -> None:
    """Run offline validation and integration tests on a disposable Unix socket."""
    folder = root / "backend"

    def check(*args: str | Path, quiet: bool = False) -> None:
        run(PYTHON, *args, cwd=folder, env=env, quiet=quiet)

    files = (
        "backend_server.py",
        "scholar_server.py",
        "src",
        "scripts",
        *sorted(folder.glob("evals/*.py")),
    )
    check("-m", "ruff", "check", *files, "tests", root / "scripts")
    check("-m", "compileall", "-q", *files)
    check("-m", "mypy", *files)
    check("-c", "import duckdb")
    bindir = Path(os.getenv("PG_BINDIR", ""))
    if not bindir.is_absolute():
        initdb = shutil.which("initdb")
        if not initdb:
            raise SystemExit(
                "Install PostgreSQL and put initdb on PATH or set PG_BINDIR."
            )
        bindir = Path(initdb).parent
    with tempfile.TemporaryDirectory(prefix="abpg-") as directory:
        data = Path(directory) / "data"
        ctl = (bindir / "pg_ctl", "-D", data, "-w")
        run(
            bindir / "initdb",
            "-D",
            data,
            "-A",
            "trust",
            "--no-locale",
            "-E",
            "UTF8",
            cwd=root,
            env=env,
            quiet=True,
        )
        run(
            *ctl,
            "-o",
            f"-k {directory} -h ''",
            "-l",
            Path(directory) / "pg.log",
            "start",
            cwd=root,
            env=env,
        )
        try:
            run(
                PYTHON,
                "-m",
                "pytest",
                "-q",
                cwd=folder,
                env={
                    **env,
                    "TEST_DATABASE_URL": f"postgresql:///postgres?host={directory}",
                },
            )
        finally:
            run(*ctl, "stop", cwd=root, env=env)
    check(
        "scripts/audit_corpus.py",
        "--min-works",
        "1008",
        "--min-local-links",
        "1600",
        quiet=True,
    )
    for module in (
        "abundance_research.scholar_eval",
        "evals.title_relevance",
        "evals.title_hints",
    ):
        check("-m", module, quiet=True)
    check("-m", "evals.catalog_retrieval", "--check")
    for name in (
        "eval_harness",
        "assessment_eval_harness",
        "claim_verification_eval_harness",
    ):
        check("-m", "abundance_research." + name, "--validate-only", quiet=True)
    # Replay the measured gate without contacting a model. The selected
    # variant and the exact development file must match the control run.
    quality = root / "docs" / "quality"
    development = quality / "verifier-v6-development.json"
    check(
        "-m", "abundance_research.verification_gate",
        "--score", quality / "verifier-v6-control.json",
        "--control", "evals/claim-verification-holdout.json",
        "--development", development,
        quiet=True,
    )
    check("-m", "pip_audit", "--progress-spinner", "off")


def frontend_checks(root: Path, env: dict[str, str], browser_workers: int = 3) -> None:
    """Install from the lockfile and exercise the standalone build in Chrome."""
    web = root / "frontend"

    def check(*args: str) -> None:
        run(*args, cwd=web, env=env)

    check("npm", "ci", "--no-fund", "--no-audit")
    samples = [web / "lib" / name for name in ("sample.json", "rankings.json")]
    before = [f.read_bytes() for f in samples]
    check("node", "scripts/sample.mjs")
    if before != [f.read_bytes() for f in samples]:
        raise SystemExit(
            "Regenerate and stage the browser fixtures with node scripts/sample.mjs."
        )
    check("npm", "test")
    for script in ("lint", "typecheck", "build"):
        check("npm", "run", script)
    check("npm", "run", "test:e2e", "--", f"--workers={browser_workers}")
    check("node", "scripts/workspace-smoke.mjs")
    check("node", "scripts/workspace-smoke.mjs", "--standalone")
    check("npm", "audit", "--audit-level=high")


@contextmanager
def serve(cwd: Path, env: dict[str, str], *args: str | Path):
    """Stop only the child processes created for this smoke test."""
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = str(sock.getsockname()[1])
    process = subprocess.Popen(
        [*args, port] if args[0] == PYTHON else args, cwd=cwd, env={**env, "PORT": port}
    )
    try:
        yield f"http://{HOST}:{port}"
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def ready(url: str) -> dict:
    """Allow time for a cold catalog index."""
    for attempt in range(60):
        try:
            with urlopen(url, timeout=5) as response:
                return json.load(response)
        except (URLError, TimeoutError):
            if attempt == 59:
                raise
            time.sleep(0.5)
    raise RuntimeError("Service did not become ready")


def smoke(root: Path, env: dict[str, str]) -> None:
    """Run the Python package and Node standalone build as separate processes."""
    if shutil.which("docker"):
        run(
            "docker",
            "compose",
            "-f",
            "compose.demo.yml",
            "config",
            "-q",
            cwd=root,
            env=env,
        )
    api = root / "api"
    api.mkdir()
    run(
        PYTHON,
        "-m",
        "pip",
        "install",
        "-q",
        "--target",
        api,
        "--no-deps",
        root / "backend",
        cwd=root,
        env=env,
    )
    shutil.copy(root / "backend/scholar_server.py", api)
    (api / "data").mkdir()
    for path in ("sample.jsonl", "catalog.jsonl.xz"):
        shutil.copy(root / "backend/data" / path, api / "data")
    web = root / "frontend/.next/standalone"
    common = {
        **env,
        "ABUNDANCE_CATALOG_ONLY": "1",
        "HOSTNAME": HOST,
        "PYTHONPATH": str(api),
    }
    with serve(
        api,
        common,
        PYTHON,
        "-m",
        "uvicorn",
        "scholar_server:app",
        "--host",
        HOST,
        "--no-access-log",
        "--port",
    ) as upstream:
        stats = ready(upstream + "/api/v1/scholar/stats")
        if (stats.get("size"), stats.get("links")) != (26000, 203944):
            raise SystemExit("Expected the packaged offline catalog.")
        with serve(
            web, {**common, "RESEARCH_BACKEND_URL": upstream}, "node", "server.js"
        ) as base:
            status = ready(base + "/api/health")
            if status.get("service") != "catalog" or status.get("works") != 26000:
                raise SystemExit("The standalone app did not reach the catalog.")
            result = ready(base + "/api/scholar?q=10.1038%2Fnature14539")
            if (
                result.get("method"),
                result.get("total"),
                result["items"][0]["doi"],
            ) != ("hybrid", 1, "10.1038/nature14539"):
                raise SystemExit("DOI lookup did not reach the packaged index.")
            params = "?sort=citations&limit=36"
            original = ready(upstream + "/api/v1/scholar/search" + params)["items"]
            page = ready(base + "/api/scholar" + params)["items"]
            ids = {work["id"] for work in original}
            expected = {
                work["id"]: [ref for ref in work["references"] if ref in ids]
                for work in original
            }
            if len(page) != 36 or not any(expected.values()):
                raise SystemExit("Expected a complete page with real citations.")
            for item in page:
                if item["references"] or item["links"] != expected[item["id"]]:
                    raise SystemExit("Page edges must match the packaged index.")
            try:
                with urlopen(base + "/api/research-runs", timeout=5):
                    raise SystemExit("Workspace unexpectedly allowed anonymous access.")
            except HTTPError as exc:
                if exc.code != 401:
                    raise


def main() -> None:
    """Export the exact staged tree or HEAD. Never copy a working .env."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--staged", action="store_true", help="Check the Git index instead of HEAD."
    )
    parser.add_argument(
        "--suite", choices=["all", "backend", "frontend"], default="all"
    )
    parser.add_argument(
        "--browser-workers",
        type=int,
        default=3,
        help="Parallel Playwright workers (default 3). Use 1 on a busy machine.",
    )
    args = parser.parse_args()
    if args.browser_workers < 1:
        parser.error("--browser-workers must be positive")
    git = ["git", "-C", str(ROOT)]
    tree = subprocess.check_output(
        git + (["write-tree"] if args.staged else ["rev-parse", "HEAD^{tree}"]),
        text=True,
    ).strip()
    sys.stdout.write(f"Checking Git tree {tree}\n")
    with tempfile.TemporaryDirectory(prefix="abundance-ci-") as tmp:
        root = Path(tmp)
        tracked = subprocess.check_output(git + ["archive", "--format=tar", tree])
        subprocess.run(["tar", "-xf", "-", "-C", root], input=tracked, check=True)
        env = {
            k: os.environ[k]
            for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")
            if k in os.environ
        }
        env.update(
            CI="1",
            NEXT_TELEMETRY_DISABLED="1",
            PYTHONPATH=str(root / "backend/src"),
            OPENBLAS_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
            SCHOLAR_CACHE_DIR=str(root / "catalog-cache"),
            PIP_DISABLE_PIP_VERSION_CHECK="1",
        )
        if args.suite != "frontend":
            backend_checks(root, env)
        if args.suite != "backend":
            frontend_checks(root, env, args.browser_workers)
        if args.suite == "all":
            smoke(root, env)
    sys.stdout.write(f"Passed {args.suite} checks for Git tree {tree}\n")


if __name__ == "__main__":
    main()
