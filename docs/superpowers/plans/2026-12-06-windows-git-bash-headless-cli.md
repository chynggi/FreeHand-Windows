# Windows Git Bash 및 비대화형 CLI 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** — Windows 11의 네이티브 Python에서 `doctor`와 새 비대화형 세션을 지원하고 Git Bash로 도구 명령을 실행한다.

**Architecture** — Windows용 Bash 탐지를 런타임과 CLI가 공유한다. Windows 프로세스 시작과 Job Object 처리는
작은 런타임 모듈에 두고, CLI는 지원 범위와 설정을 검사한 뒤 기존 세션 실행 경로를 사용한다.

**Tech stack** — Python 표준 라이브러리, `ctypes`와 Win32 Job Object, Git for Windows, `uv`, `pytest`, GitHub Actions.

**Spec** — [FreeHand Windows 지원 설계](../specs/2026-12-06-windows-support-design.md)의 1단계.

## 공통 제약

- 지원 진입점은 `doctor`, 새 세션의 `-p TASK`, `-p -`, `-p … --json`, `--help`, `--version`이다.
- 런타임은 **Python 3.9 및 표준 라이브러리 전용**이다. CLI 프로젝트의 Python 3.10 하한을 유지한다.
- 기존 `bash` 도구 이름과 스키마, 모델 프롬프트, 첫 컨텍스트, POSIX Bash 실행 계약을 유지한다.
- Windows CLI 입출력은 리디렉션 시 UTF-8이다. 도구 명령의 중단은 실제 프로세스 종료로 확인한다.
- 모델 호출 테스트에서는 로컬 가짜 모델과 임시 `FREEHAND_HOME`을 쓴다. 실제 계정과 자격 증명을 사용하지 않는다.
- 각 작업의 테스트를 통과시킨 후 작업 파일만 커밋한다. 릴리스 버전과 변경 이력은 이 계획의 범위 밖이다.

## 검토 중점

- Microsoft Store Git 별칭 또는 빈 PATH 항목이 앞에 있어도 실제 Git for Windows 설치를 찾는다. 작업 1에서 검증한다.
- 실행 환경 필터가 키나 토큰을 제거해도 탐지와 실행이 성공하며, 제거된 값은 복구되지 않는다. 작업 2에서 검증한다.
- 키보드나 API의 취소가 프로세스 등록과 겹쳐도 프로세스와 핸들을 정리한다. 작업 2에서 검증한다.
- 유효한 차단 훅이나 MCP가 있으면 세션 디렉터리와 모델 요청이 생기기 전에 오류를 반환한다. 작업 3에서 검증한다.
- 리디렉션된 문자가 ANSI 코드 페이지로 표현되지 않아도 `doctor`와 `-p --json`이 UTF-8로 출력한다. 작업 3에서 검증한다.

## 파일 배치

| 파일 | 책임 |
| --- | --- |
| `src/freehand/runtime/shellenv.py` | 기존 환경 필터와 공용 Windows Bash 탐지 |
| `src/freehand/runtime/winprocess.py` | Windows Bash 프로세스와 Job Object의 시작, 대기, 중단, 핸들 관리 |
| `src/freehand/runtime/agent.py` | `tool_bash()` 실행 분기와 기존 취소 경로 연결 |
| `src/freehand/cli.py` | Windows 진입점 검사, `doctor`, 리디렉션 입출력 및 오류 안내 |
| `tests/test_windows_headless.py` | Windows Bash, 프로세스 수명 주기, 실제 CLI 오프라인 테스트 |
| `.github/workflows/ci.yml`, `.github/scripts/ci.py`, `tests/test_ci.py` | 대상 Windows CI와 기존 필수 검사 집계 |
| `README.md`, `docs/usage.md`, `docs/releasing.md` | Windows 비대화형 CLI 설치·실행과 지원 범위 |

### 작업 1 · 공용 Git Bash 탐지

**파일** · `src/freehand/runtime/shellenv.py`, `tests/test_windows_headless.py`

**인터페이스** · `shellenv.resolve_windows_bash(env: Mapping[str, str]) -> str`은 Windows 절대 경로를 반환한다.
실패는 설치 또는 설정 방법을 담은 `RuntimeError`다. 작업 2의 `Agent.tool_bash()`와 작업 3의 `doctor`·사전 검사가
이를 호출한다.

- [ ] 테스트를 추가한다. `test_windows_bash_override`는 명시 경로 우선, 빈 값의 자동 탐지, 상대 경로 및 존재하지 않는
  경로 오류를 검사한다. 오류에 `FREEHAND_BASH`가 들어가고 자동 탐지로 진행하지 않는지 확인한다.
- [ ] `test_windows_bash_discovery`는 임시 설치 트리를 사용해 `PATH`의 WSL 런처, Git 별칭, 빈 항목 뒤에 있는
  실제 Git `cmd` 설치를 고르는지 확인한다. 표준 설치 위치의 fallback과 후보가 없는 경우도 검사한다.
- [ ] RED를 확인한다. `uv run pytest -q tests/test_windows_headless.py -k 'bash_override or bash_discovery'`
  를 Windows에서 실행하고 탐지 경로가 없어서 실패하는지 확인한다.
- [ ] 탐지 순서는 비어 있지 않은 `FREEHAND_BASH`, 부모 `PATH`의 Git 설치, 표준 설치 위치다. PATH의 절대 경로 항목에서
  Git의 `cmd`, `bin`, `mingw64/bin`, `mingw32/bin` 구조를 확인하고 설치 루트 아래의 `bin/bash.exe`를 선택한다.
  기본 위치는 `ProgramW6432`, `ProgramFiles`, `ProgramFiles(x86)` 아래 `Git`과 `LOCALAPPDATA/Programs/Git`이다.
  경로 비교는 Windows 대소문자 규칙을 따른다. 명시 경로는 기존 `bash.exe` 파일이어야 하며 알려진 WSL 별칭은 거부한다.
- [ ] GREEN은 위 Windows 탐지 테스트로 확인한다. 실제 Git Bash 설치를 사용하는 테스트는 작업 2에 둔다. 작업 파일을 커밋한다.

### 작업 2 · Windows Job Object 시작과 취소

**파일** · `src/freehand/runtime/winprocess.py`, `src/freehand/runtime/agent.py`, `tests/test_windows_headless.py`

**인터페이스** · 작업 1의 `resolve_windows_bash()`를 사용한다. `winprocess.start_bash()`는 `argv: list[str]`와
키워드 인자 `cwd: str`, `env: Mapping[str, str]`, `output: BinaryIO`를 받아 `WindowsBashProcess`를 반환한다.
메서드는 `wait(timeout: float | None = None) -> int`, `terminate_tree() -> None`, `close() -> None`이다. `wait()`는
제한 시간 초과 시 `subprocess.TimeoutExpired`를 발생시킨다.

- [ ] `test_windows_bash_command_round_trip`은 한글·공백 경로에서 여러 줄 명령, 큰따옴표와 백슬래시를 전달한다.
  자식 stdin은 EOF이며, Git 및 Windows Python 호출, 합쳐진 stdout·stderr, 종료 코드 `0`과 `7`을 확인한다.
- [ ] `test_bash_uses_parent_path_with_filtered_child_env`는 `FREEHAND_BASH`를 제외하는 환경 정책에서도 경로 탐지가
  되며 합성 외부 토큰 변수는 Bash에 전달되지 않는지 검사한다. 기본 정책과 `inherit=none`을 실제 Bash로 실행한다.
- [ ] `test_windows_job_start_failure`, `test_windows_job_in_parent_job`을 추가한다. 전자는 Job이 설정되지 않은 명령이
  시작 표시 파일을 쓰지 않고 진단 가능한 오류를 반환하는지 검사한다. 후자는 별도 Job 안에 넣은 Windows Python에서도
  Bash의 표준 핸들이 유효하고 명령이 끝나는지 확인한다.
- [ ] `test_windows_bash_timeout`, `test_windows_bash_cancel`은 Bash 아래 네이티브 Python 자식과 손자가 준비 신호와
  PID를 남기는 명령을 실행한다. 준비 후 중단 요청 또는 타임아웃부터 5초 안에 프로세스 핸들이 종료 신호를 받는지 확인한다.
  타임아웃 결과는 기존 `[killed after …s timeout]` 문구와 다음 도구 호출 성공을 검사한다. 취소는 `Cancelled`로 턴을
  끝내며, 시작 경계에서 요청한 취소와 중복 취소도 동일한 정리 경로를 타는지 동기화된 테스트로 검사한다.
- [ ] `test_windows_bash_leaves_detached_work_running`은 `nohup` 명령이 끝나기 전에 Bash 종료 코드가 반환되고, 작업이
  이후 파일에 결과를 쓰는지 검사한다. 테스트는 자신이 실행한 프로세스와 파일만 정리한다.
- [ ] RED를 확인한다. 아래 명령을 실행해 Windows 런처 또는 동작이 없어서 실패하는지 확인한다.

  ```bash
  uv run pytest -q tests/test_windows_headless.py \
    -k 'round_trip or filtered_child or windows_job or timeout or cancel or detached'
  ```

- [ ] Windows 런처는 `CreateProcessW`와 `STARTUPINFOEXW`의 `PROC_THREAD_ATTRIBUTE_JOB_LIST`로 최초 실행부터 Job에
  연결한다. `lpApplicationName`에는 탐지한 경로를, 커맨드라인 버퍼에는 `subprocess.list2cmdline(argv)` 결과를 준다.
  `HANDLE_LIST`로 `NUL` stdin과 같은 로그 파일을 가리키는 stdout·stderr만 상속시킨다. 작업 폴더와 명령 환경은
  유니코드로 전달한다. 중첩 Job 및 로그 상속 테스트를 통과해야 이 방식을 확정하며, 실패 시 Job 밖으로 자동 실행하지 않는다.
  [Win32 프로세스 속성][api]
- [ ] `tool_bash()`에서 부모 환경으로 경로를 선택하고 기존 `filter_env()`의 결과로 명령을 실행한다. `FREEHAND_SESSION`
  주입은 보존한다. 필수 시스템 변수가 필요하다고 재현된 경우에만 그 변수와 근거를 추가 테스트로 고정한다.
- [ ] `wait()`는 단조 시계와 짧은 핸들 대기 구간으로 Python의 Ctrl+C 처리를 허용한다. 중단 시 `TerminateJobObject` 후
  프로세스와 Job 종료를 확인한다. Job 핸들 종료는 중단 호출과 동기화한다. 정상 종료는 Bash 종료 코드만 회수하며
  `KILL_ON_JOB_CLOSE`를 쓰지 않는다. 생성 실패, 중복 취소, 종료 후 호출과 시작 직후 Ctrl+C에서 핸들이 새지 않아야 한다.
- [ ] `Agent.cancel()`과 `tool_bash()`의 실행 직후 취소 확인, `KeyboardInterrupt`, `TimeoutExpired`를 같은 내부 중단
  호출로 연결한다. 등록 해제와 핸들 닫기는 `finally`에서 처리한다. POSIX에서는 `Popen`, `start_new_session=True`,
  기존 `killpg()`를 사용한다. 출력 기록·잘라내기·후크 콜백 및 `cancel()`의 모델 응답 중단 처리를 유지한다.
- [ ] GREEN은 작업 2의 Windows 테스트와 POSIX의
  `uv run pytest -q tests/test_runtime.py -k 'loop_runs_bash or bash_timeout'`로 확인한다. 아래 Python 3.9 격리 import를
  통과한 뒤 작업 파일을 커밋한다.

### 작업 3 · 비대화형 CLI와 진단 활성화

**파일** · `src/freehand/cli.py`, `tests/test_windows_headless.py`

**인터페이스** · 공개 진입점은 기존 `main(argv=None)`, `run_print()`와 `cmd_doctor()`다. Windows 전용 내부 오류 출력은
`_headless_error(message: str, *, as_json: bool) -> int`로 합치고 기존 사전 검사와 같은 오류 코드 `2`를 쓴다.

- [ ] `test_windows_cli_headless`는 `tests/fakes.py`의 `FakeResponses`를 루프백에서 실행한다. 임시 홈의 Responses
  `api_base`를 루프백으로 지정하고 Windows Python으로 CLI를 시작한다. 가짜 모델이 `bash`를 부르고 그 결과를 다음
  요청에서 받은 뒤 최종 응답을 보내는지 확인한다. `-p TASK`, `-p -`, `--json`을 검증한다.
- [ ] `test_windows_cli_preflight`는 Bash 누락·잘못된 경로, 활성 `pre_bash`와 MCP를 각각 검사한다. 오류 코드 `2`,
  안내 메시지, 임시 홈에서 새 세션이 생기지 않음, 모델 요청 0건을 확인한다. `--json`이면 기존과 같은 오류 결과 1줄을
  확인한다. 빈 훅·MCP는 정상 실행한다. 별도 케이스로 `--resume`, `--continue`, `--fork`, bare CLI와 `web`을 검사한다.
- [ ] `test_windows_redirected_utf8`은 기본 Python 환경에서 한글·이모지 UTF-8 입력과 출력 바이트를 검증한다.
  `test_windows_doctor`는 탐지 경로의 UTF-8 출력, Bash 누락 시 종료 코드 `1`, 인증 설정 안내, ACL 관련 `chmod` 안내
  부재와 합성 프록시 비밀번호의 비노출을 검사한다. 도움말과 버전 조회의 성공도 확인한다.
- [ ] RED를 확인한다. `uv run pytest -q tests/test_windows_headless.py -k 'windows_cli or redirected_utf8 or windows_doctor'`
  에서 기존 Windows 일괄 차단으로 실패해야 한다.
- [ ] `main()`의 Windows 제한을 파싱 뒤로 옮긴다. 지원되는 `doctor`와 새 `-p`만 전달하고, 사전 검사는 세션 생성 전에
  마친다. 사용자 훅은 `hooks.EVENTS`·`hooks.configured()`로, MCP는 `mcp.servers()`로 검사한다. 인자 파싱의 버전·도움말
  동작은 그대로 둔다. Windows `-p`의 인증 오류는 해당 API 키 환경 변수 또는 호환 엔드포인트로 안내한다.
- [ ] Windows에서는 리디렉션 스트림을 UTF-8로 구성하고 실제 콘솔 스트림을 그대로 사용한다. `-p -` stdin은 읽기 전에
  구성한다. `_headless_error()`는 stderr 안내와 `--json`의 `{type: result, status: error, summary: …}` 이벤트를 낸다.
  성공한 `--json`의 stdout은 기존 JSON Lines만 유지한다. `doctor`는 공용 탐지기를 사용하고 Windows의 ACL과 프록시
  표시는 각각 검사 범위와 설정 여부만 표시한다. POSIX `doctor`와 CLI 진입점은 기존 동작을 유지한다.
- [ ] GREEN은 Windows에서 위 CLI 테스트와 전체 `tests/test_windows_headless.py`를 실행해 확인하고 작업 파일을 커밋한다.

### 작업 4 · Windows CI와 사용자 문서

**파일** · `.github/workflows/ci.yml`, `.github/scripts/ci.py`, `tests/test_ci.py`, `README.md`, `docs/usage.md`,
`docs/releasing.md`

- [ ] `tests/test_ci.py`에 전체 검사에서 `windows-headless` 누락·실패·건너뜀을 결과 게이트가 실패로 집계하고,
  문서만 변경한 실행의 건너뜀은 기존과 같이 허용하는 검사를 추가한다. `uv run pytest -q tests/test_ci.py`로 RED를 확인한다.
- [ ] `windows-latest`에 `windows-headless` 작업을 추가한다. 기존 잠금 파일로 동기화하고 Windows Python과 Git Bash가
  있는지 확인한다. 사용자 상속 환경에 의존하지 않도록 실제 Bash 경로를 진단한 뒤 `tests/test_windows_headless.py`를
  실행한다. Windows에서 해당 테스트를 건너뛰지 않도록 하고, 테스트 0개 또는 실패는 작업 실패로 처리한다. `result.needs`와
  `.github/scripts/ci.py`의 `CHECKS`에 작업을 포함한다.
- [ ] README와 사용법에 Windows에서 포크를 설치·실행하는 명령, Git Bash 탐지와 `FREEHAND_BASH`, 공급자 환경 변수 및
  호환 엔드포인트 예제를 추가한다. Windows PowerShell 5.1에는 UTF-8 `$OutputEncoding`으로 `-p -`에 보내는 예를 넣는다.
  릴리스 문서에 새 비대화형 CLI, Web, Desktop의 지원 범위를 각각 표시한다.
- [ ] Windows 11에서 같은 임시 홈과 오프라인 가짜 모델로 CMD, Windows PowerShell 5.1, `pwsh` 7, Git Bash 각각에서
  Windows Python의 `doctor`와 `-p`를 실행한다. 네이티브 자식·손자의 준비 신호를 본 뒤 실제 콘솔 Ctrl+C를 보내고
  CLI 코드 `130`, 5초 내 프로세스 종료, 다음 `-p` 성공을 기록한다. 외부 `TerminateProcess`로 Ctrl+C를 대체하지 않는다.
- [ ] `uv run pytest -q tests/test_ci.py`와 아래 최종 검증을 실행한다. CI 실행에서 Windows의 대상 테스트가 실제로
  실행된 로그를 확인할 수 있으면 점검 결과에 포함한다. 로컬 확인과 원격 CI 상태를 각각 기록한다. 작업 파일을 커밋한다.

## 최종 검증

| 실행 위치 | 명령과 기준 |
| --- | --- |
| 로컬 | `uv run pyflakes src tests .github/scripts`가 아무것도 출력하지 않고 성공한다. `git diff --check`를 통과한다. |
| Windows 11 | `uv run pytest -q tests/test_windows_headless.py`에서 Windows 대상이 모두 실행되고 성공한다. |
| Linux·macOS CI | 기존 core의 Bash 결과가 유지되고 CI 결과 게이트가 통과한다. |
| Windows CI | 실제 Git Bash를 사용하는 `windows-headless`가 실행되고 결과 게이트에 포함된다. |

Python 3.9 격리 import 확인 명령은 저장소의 기존 검사를 따른다.

```bash
uv run --no-project --python 3.9 python -I -c \
  "import sys; sys.path.insert(0, 'src/freehand/runtime'); import agent, providers, auth, shellenv, wsclient, calltrace"
```

[api]: https://learn.microsoft.com/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute
