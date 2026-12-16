"""Run pytest with a disposable loopback-only PG cluster. Never reuse an existing server."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    """Run pytest against a new local cluster and propagate its exit status.

    Use an ephemeral loopback port and random credentials. Stop the cluster before the
    temporary directory leaves scope, including on test failure.
    """
    pg = Path(os.environ.get("PG_BIN", r"C:\Program Files\PostgreSQL\16\bin"))
    root = Path(__file__).resolve().parents[1]
    tmp = root / "artifacts"
    tmp.mkdir(exist_ok=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def run(*args, **kw):
        """Invoke a PostgreSQL utility with checked status and no visible console on Windows."""
        subprocess.run(args, check=True, creationflags=flags, **kw)

    with tempfile.TemporaryDirectory(prefix="pg-", dir=tmp) as local:
        base = Path(local).resolve()
        assert base.parent == tmp.resolve()
        data = base / "data"
        pw = secrets.token_urlsafe(27)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        (base / "pw").write_text(pw, "ascii")
        run(
            pg / "initdb",
            "-D",
            data,
            "-U",
            "sway_test",
            "-E",
            "UTF8",
            "--locale=C",
            "--auth=scram-sha-256",
            "--pwfile=" + str(base / "pw"),
        )
        ctl = [pg / "pg_ctl", "-D", data, "-w"]
        run(*ctl, "-l", base / "postgres.log", "-o", f"-h 127.0.0.1 -p {port}", "start")
        try:
            url = f"postgresql://sway_test:{pw}@127.0.0.1:{port}/postgres"
            return subprocess.call(
                [sys.executable, "-m", "pytest", "-q", "--tb=short", *sys.argv[1:]],
                cwd=root,
                env={**os.environ, "SWAY_TEST_DSN": url},
            )
        finally:
            run(*ctl, "-m", "fast", "stop")


if __name__ == "__main__":
    sys.exit(main())
