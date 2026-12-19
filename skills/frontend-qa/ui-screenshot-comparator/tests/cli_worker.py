from __future__ import annotations

import atexit
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class CliWorker:
    """Reuse one Python process so CLI tests do not pay import cost per call."""

    def __init__(self) -> None:
        self._home = os.getcwd()
        self._process: subprocess.Popen[str] | None = None
        atexit.register(self.close)

    def _start(self) -> subprocess.Popen[str]:
        if self._process is None or self._process.poll() is not None:
            self._process = subprocess.Popen(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--serve"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                cwd=self._home,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return self._process

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        process = self._start()
        assert process.stdin is not None and process.stdout is not None
        request = {"argv": [str(argument) for argument in arguments], "cwd": os.getcwd()}
        try:
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
        except (BrokenPipeError, OSError):
            line = ""
        if not line:
            stderr = process.stderr.read() if process.stderr is not None else ""
            raise RuntimeError(f"UI CLI worker exited unexpectedly: {stderr.strip()}")
        response = json.loads(line)
        return subprocess.CompletedProcess(
            [sys.executable, str(SCRIPTS / "compare_ui.py"), *request["argv"]],
            response["returncode"],
            response["stdout"],
            response["stderr"],
        )

    def close(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        if process.stdin is not None:
            with contextlib.suppress(OSError):
                process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if process.stdout is not None:
            process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()


def _serve() -> int:
    os.chdir(Path(__file__).resolve().parents[1])
    scripts = str(SCRIPTS)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from check_prerequisites import configure_cli_threads
    configure_cli_threads()
    import compare_ui

    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        stdout, stderr = io.StringIO(), io.StringIO()
        returncode = 0
        try:
            os.chdir(request["cwd"])
            sys.argv = ["compare_ui.py", *request["argv"]]
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    value = compare_ui.main()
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
