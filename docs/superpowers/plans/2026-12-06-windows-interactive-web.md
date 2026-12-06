# Windows 대화형 CLI와 Web 구현 계획

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task.

**목표** — Windows에서 Git Bash를 사용하는 대화형 CLI, Web 및 데스크톱 경로를 안전하게 활성화한다.

**스펙** — [Windows 대화형 CLI와 Web 지원 설계](../specs/2026-12-06-windows-interactive-web-design.md).

**공통 조건** — 런타임 Python 3.9 표준 라이브러리 유지, 오프라인 가짜 모델, 기존 POSIX 동작과 모델 도구 계약 유지.

## 작업 1 · 잠금 원시 동작과 세션 수명 주기

- [ ] `tests/test_windows_locks.py`에서 `runtime.filelock.hold(path, *, shared=False, blocking=True)`의
  차단·비차단 잠금, Windows 별도 프로세스 충돌 및 해제를 검증한다. 공유 잠금끼리는 동시 사용을 허용하고,
  단독 잠금과 충돌한 비차단 시도는 `BlockingIOError`를 발생시킨다. 빈 파일, 잠금 프로세스 종료를 검증한다.
- [ ] Windows에서 테스트가 런타임 모듈 부재로 실패하는지 확인한다.
- [ ] `runtime/filelock.py`에 POSIX `flock`과 Windows `LockFileEx`를 붙인다. `hold()`는 반환값 없는 컨텍스트
  매니저다. 공유 관찰이 호출 전에 파일 존재를 확인할 수 있게 `existing_only=True` 인자를 지원한다.
- [ ] `session_lock_path(root: Path) -> Path`를 정의하고 Agent, 세션 삭제, Web 관찰, Workbench가 재사용한다.
  Windows에서는 세션 밖의 안정된 경로를 사용한다. 실제 `Agent`와 Web 관찰 객체를 별도 프로세스와 연결해
  `SessionBusy`, 관찰 상태, 이동 거부·재시도, 1단계 세션 재개를 검증한다.
- [ ] 설정·인증·스냅샷의 기존 파일 잠금 경로에 같은 동작을 적용한다. 두 프로세스가 서로 다른 설정을 저장한 뒤
  두 변경이 모두 남는지 확인한다. 로컬 대상 테스트와 Python 3.9 격리 import 후 커밋한다.

## 작업 2 · Git Bash를 사용하는 대화형 CLI와 Web

- [ ] `inputs.run_shell()`의 `on_output`과 취소 신호를 유지하는 테스트를 추가한다. Windows Bash 런처가 기존
  파일 출력 외에 필요한 표준 스트림을 받도록 확장한다. 출력 읽기와 프로세스 중단을 동시에 할 수 있어야 한다.
- [ ] 훅의 JSON stdin, 거부 문구, 타임아웃, 정상 백그라운드 인계에 대한 실제 Windows 테스트를 추가한다.
  기존 `hooks.run_event()`의 Windows 차단을 새 Bash 실행 경로로 바꾼다.
- [ ] `cli.main()`의 Windows 분기를 지원되는 진입점별로 명시한다. 기존 대화형 드라이버와 별도의 실제 Windows
  콘솔 실행으로 새 세션, 중단, `--resume`을 검증한다. 같은 세션을 Web에서 관찰하고 다시 시작하는 테스트를 추가한다.
- [ ] Windows의 로컬 `freehand web` 시작과 종료, 사용자 `!command`, 공급자 키 설정과 로그인 및 MCP의 지원 경로를
  실제 오프라인 진입점으로 확인한다. 로그인 전에 인증 임시 파일과 최종 파일의 Windows DACL을 검증한다.
  Windows의 백그라운드 데몬과 영구 MCP는 전용 수명 주기 테스트로 검증한다.
- [ ] Windows 테스트 대상과 사용자 문서를 갱신한다. POSIX가 사용하는 기존 실행 경로를 검증한 뒤 커밋한다.

## 작업 3 · Web 내장 Windows 터미널

- [ ] Windows에서 실제 터미널을 열고 문자를 보내며 이모지 출력, 크기 변경, 종료 및 다른 소유자 접근 거부를 검증한다.
- [ ] `terminals.py`의 공개 인터페이스와 Web API를 유지하면서 Windows에 ConPTY 구현을 연결한다. 입출력의 차단과
  터미널 종료가 서로를 기다리지 않도록 독립적으로 처리한다. 시작 중 오류와 닫기 중 동시 요청 처리를 테스트한다.
- [ ] 오프라인 브라우저에서 터미널 열기·쓰기·닫기를 검증하고 리소스가 정리되는지 확인한다. 대상 검증 후 커밋한다.

## 작업 4 · Windows 데스크톱과 전체 CI

- [ ] 패키징 설정과 Python 실행 파일 탐지·리소스 경로를 점검하고 Windows 배포 대상과 실행 테스트를 정의한다.
  앱 시작 직후의 Web 연결, 가짜 모델 응답, 앱과 런타임 종료를 실제 패키지로 검증한다.
- [ ] 기존 `.github/workflows/ci.yml`의 Windows 결과 게이트에 검증을 추가한다. Linux·macOS의 Core와 Browser 및
  Windows 대상 작업을 검증한다. `desktop/` 변경 시 저장소 지침의 npm 감사·의존성·업데이트 테스트를 실행한다.
- [ ] 작업별 커밋과 변경 전체를 자체 검토한다. PR CI가 실패하면 이번 변경에서 생긴 원인을 고쳐 새 실행을 끝까지 확인한다.

## 이후 단계

2단계 완료 후 같은 순서로 MSYS2 Bash와 win-bash의 명시적 선택 및 호환 테스트를 진행한다. 이어 `pwsh` 7,
Windows PowerShell 5.1, CMD를 각각 구현하고 실제 실행기와 모델 도구 계약을 검증한다. 모델에 표시되는 동작을
바꾸는 작업에 들어가기 전에 저장소의 모델 출력 변경 승인 규칙을 적용한다.
