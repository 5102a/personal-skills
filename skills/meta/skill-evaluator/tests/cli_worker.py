from __future__ import annotations

import atexit
import contextlib
import io
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import traceback


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "evidence.py"


class _Worker:
    def __init__(self, *, isolated: bool) -> None:
        self._home = os.getcwd()
        flags = ["-I"] if isolated else []
        self._process = subprocess.Popen(
            [sys.executable, *flags, "-B", str(Path(__file__).resolve()), "--serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=self._home,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def run(self, request: dict[str, object]) -> dict[str, object]:
        assert self._process.stdin is not None and self._process.stdout is not None
        try:
            self._process.stdin.write(json.dumps(request) + "\n")
            self._process.stdin.flush()
            line = self._process.stdout.readline()
        except (BrokenPipeError, OSError):
            line = ""
        if not line:
            stderr = self._process.stderr.read() if self._process.stderr is not None else ""
            raise RuntimeError(f"evaluator worker exited unexpectedly: {stderr.strip()}")
        return json.loads(line)

    def close(self) -> None:
        if self._process.poll() is None:
            if self._process.stdin is not None:
                with contextlib.suppress(OSError):
                    self._process.stdin.close()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.terminate()
                try:
                    self._process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait(timeout=5)
        if self._process.stdout is not None:
            self._process.stdout.close()
        if self._process.stderr is not None:
            self._process.stderr.close()


class WorkerPool:
    """Small pool of persistent evaluator processes preserving concurrent SQLite tests."""

    def __init__(self, *, size: int, isolated: bool) -> None:
        self._isolated = isolated
        self._available: queue.Queue[_Worker] = queue.Queue()
        self._workers: list[_Worker] = []
        for _ in range(size):
            worker = _Worker(isolated=isolated)
            self._workers.append(worker)
            self._available.put(worker)
        atexit.register(self.close)

    def run(self, arguments: tuple[str, ...], *, cwd: Path, context_home: Path) -> subprocess.CompletedProcess[str]:
        worker = self._available.get()
        try:
            response = worker.run({
                "argv": [str(argument) for argument in arguments],
                "cwd": str(cwd),
                "context_home": str(context_home),
            })
        finally:
            self._available.put(worker)
        return subprocess.CompletedProcess(
            [sys.executable, *(["-I"] if self._isolated else []), "-B", str(SCRIPT), *arguments],
            response["returncode"],
            response["stdout"],
            response["stderr"],
        )

    def close(self) -> None:
        for worker in self._workers:
            worker.close()
        self._workers.clear()


def _serve() -> int:
    os.chdir(Path(__file__).resolve().parents[1])
    scripts = str(SCRIPT.parent)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import evidence

    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        stdout, stderr = io.StringIO(), io.StringIO()
        returncode = 0
        try:
            os.chdir(request["cwd"])
            os.environ["AGENT_CONTEXT_HOME"] = request["context_home"]
            sys.argv = ["evidence.py", *request["argv"]]
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    value = evidence.main()
                    returncode = value if isinstance(value, int) else 0
                except SystemExit as error:
                    if error.code is None:
                        returncode = 0
                    elif isinstance(error.code, int):
                        returncode = error.code
                    else:
                        returncode = 1
                        stderr.write(str(error.code) + "\n")
        except BaseException:
            returncode = 1
            stderr.write(traceback.format_exc())
        finally:
            os.chdir(Path(__file__).resolve().parents[1])
        response = {
            "returncode": returncode,
            "stdout": stdout.getvalue(),
            "stderr": stderr.getvalue(),
        }
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    if "--serve" in sys.argv:
        raise SystemExit(_serve())
    raise SystemExit(0)
