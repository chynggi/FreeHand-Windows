"""Native Windows command tools, exercised through the normal CLI."""
import json
import os
import subprocess
import sys

import pytest

from fakes import FakeResponses, call, say
from freehand.runtime.winshell import quote_powershell


pytestmark = pytest.mark.skipif(os.name != "nt", reason="requires the native Windows command hosts")


@pytest.mark.parametrize(("kind", "major"), [("pwsh", 7), ("powershell", 5)])
def test_windows_powershell_round_trip_and_resume_keep_the_shell(tmp_path, kind, major):
    work = tmp_path / "작업 폴더 with spaces"
    work.mkdir()
    home = tmp_path / "freehand"
    home.mkdir()
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in {"OPENAI_API_KEY", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"}}
    env.update(FREEHAND_HOME=str(home), FREEHAND_BASH="intentionally-missing.exe", NO_PROXY="127.0.0.1")
    native = quote_powershell(sys.executable)
    command = (
        "Set-Content -LiteralPath '한글 결과.txt' -Value '문장' -Encoding UTF8\n"
        "[Console]::Error.WriteLine('표준 오류')\n"
        "Write-Output \"major=$($PSVersionTable.PSVersion.Major)\"\n"
        f"& {native} -c 'raise SystemExit(7)'\n"
        "exit $LASTEXITCODE"
    )
    model = FakeResponses([[call("powershell", 1, command=command)], [say("First answer.")], [say("Resumed.")]])

    def run(*args):
        return subprocess.run([sys.executable, "-m", "freehand", *args], cwd=work, env=env, capture_output=True,
                              timeout=45)

    try:
        config = {"api_base": model.url, "model": "fake", "auth": "none", "session_titles": "off"}
        (home / "config.json").write_text(json.dumps(config), encoding="utf-8")
        first = run("--command-shell", kind, "-p", "Run the PowerShell command.")
        assert first.returncode == 0, first.stderr.decode("utf-8")
        assert (work / "한글 결과.txt").read_text(encoding="utf-8-sig").strip() == "문장"
        saved, = (entry for entry in (home / "sessions").iterdir() if entry.is_dir())
        assert json.loads((saved / "config.json").read_text(encoding="utf-8"))["command_shell"] == kind

        resumed = run("--resume", saved.name, "--command-shell", "bash", "-p", "Continue.")
        assert resumed.returncode == 0, resumed.stderr.decode("utf-8")
        assert "Resumed." in resumed.stdout.decode("utf-8")
        assert all([tool["name"] for tool in request["tools"]] == ["powershell"] for request in model.requests)
        assert "Tool: powershell." in model.requests[0]["instructions"]
        output = next(item["output"] for item in model.requests[1]["input"] if item.get("type") == "function_call_output")
        assert "표준 오류" in output and f"major={major}" in output and "[exit 7" in output
    finally:
        model.close()


def test_windows_cmd_batch_round_trip_through_the_cli(tmp_path):
    work = tmp_path / "작업 폴더 with spaces"
    work.mkdir()
    home = tmp_path / "freehand"
    home.mkdir()
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in {"OPENAI_API_KEY", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"}}
    env.update(FREEHAND_HOME=str(home), FREEHAND_BASH="intentionally-missing.exe", NO_PROXY="127.0.0.1")
    command = (
        'echo 한글>"한글 결과.txt"\n'
        'echo one ^& two\n'
        'for %%v in (first second) do @echo loop-%%v\n'
        'echo stderr marker 1>&2\n'
        'exit /b 8'
    )
    model = FakeResponses([[call("cmd", 1, command=command)], [say("CMD answer.")]])
    try:
        config = {"api_base": model.url, "model": "fake", "auth": "none", "session_titles": "off"}
        (home / "config.json").write_text(json.dumps(config), encoding="utf-8")
        argv = [sys.executable, "-m", "freehand", "--command-shell", "cmd", "-p", "Run the CMD command."]
        result = subprocess.run(argv, cwd=work, env=env, capture_output=True, timeout=45)
        assert result.returncode == 0, result.stderr.decode("utf-8")
        assert (work / "한글 결과.txt").read_text(encoding="utf-8").strip() == "한글"
        assert [tool["name"] for tool in model.requests[0]["tools"]] == ["cmd"]
        assert "Tool: cmd." in model.requests[0]["instructions"]
        output = next(item["output"] for item in model.requests[1]["input"] if item.get("type") == "function_call_output")
        assert all(fragment in output for fragment in ("one & two", "loop-first", "loop-second", "stderr marker"))
        assert "[exit 8" in output
    finally:
        model.close()
