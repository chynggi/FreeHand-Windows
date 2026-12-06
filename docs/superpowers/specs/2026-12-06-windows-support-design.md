# FreeHand Windows 지원 설계

2026-12-06 · 검토용 초안

## 목표

WSL 없이 Windows Python에서 FreeHand를 실행한다. Windows에서 에이전트 명령을 실행할 기본 셸은 Git Bash다.
첫 출시 범위는 새 세션을 만드는 비대화형 CLI다. 이후 대화형 CLI와 Web, 대체 Bash 배포판, 네이티브 명령 실행을
단계적으로 검증한다. 초기 검증은 Windows 11 x64와 이 단계에서 추가할 Windows CI 작업에서 진행한다.

FreeHand를 **실행하는 셸**은 사용자가 `freehand`를 입력하는 터미널의 셸이다. FreeHand가 **명령을 실행하는 셸**은
에이전트가 보낸 명령 문자열을 해석하는 자식 프로세스다. 예를 들어 `cmd.exe`에서 `freehand -p`를 실행해도
첫 출시의 에이전트 명령은 Git Bash에서 처리한다. Git Bash에서 실행할 때도 동일한 Windows Python을 사용한다.

## 현재 구조와 접근 선택

- [CLI](../../../src/freehand/cli.py)는 Windows에서 도움말과 버전 조회를 제외한 실행을 차단한다.
  `doctor`와 에이전트 런타임은 현재 각각 `PATH`에서 Bash 또는 `sh`를 찾는다.
- [런타임](../../../src/freehand/runtime/agent.py)은 `bash -lc`로 받은 문자열을 실행하고 출력을 파일에 저장한다.
  POSIX 프로세스 세션과 `killpg()`가 실행 중 취소, 타임아웃 및 Ctrl+C의 정리를 담당한다.
- [사용자 `!command`](../../../src/freehand/inputs.py), [라이프사이클 훅](../../../src/freehand/hooks.py),
  [Web 내장 터미널](../../../src/freehand/terminals.py)은 각각 별도의 실행 경로를 사용한다.
  [세션](../../../src/freehand/session.py)과 [Web 제어](../../../src/freehand/control.py)의 일부 경로는 `flock()`에 의존한다.

기존 Bash 계약을 활용하는 단계적 포팅을 선택한다. WSL은 기존 설치 경로로 쓸 수 있지만 Windows Python과 Windows의
네이티브 도구를 직접 쓰려는 목표가 남는다. PowerShell과 CMD부터 구현하면 Windows 프로세스 이식과 동시에 모델에
노출되는 명령 문법 및 도구 설명까지 설계해야 한다. Git Bash를 먼저 적용하면 프로세스 실행과 취소를 기존 Bash
계약으로 검증한 뒤 다른 셸에서도 같은 수명 주기 처리를 활용할 수 있다.

## 1단계 · Git Bash와 비대화형 CLI

### 사용자에게 보이는 동작

- Windows Python에서 `freehand doctor`, `freehand -p TASK`, `freehand -p -`, `freehand -p TASK --json`을 지원한다.
  새 세션의 단일 실행으로 범위를 잡는다. `--continue`, `--resume`, 대화형 CLI와 Web 등 나머지 진입점에는
  Windows에서 지원되는 사용법을 안내한다. `--help`와 `--version`은 계속 동작한다.
- `doctor`와 런타임은 같은 탐지 로직을 사용한다. `doctor`는 선택한 절대 경로 또는 설치·설정 방법을 표시한다.
  `-p`에서 Bash를 찾지 못하면 세션 생성과 모델 호출 전에 오류를 반환한다. `--json`의 오류는 기존 결과 이벤트 형식을 따른다.
- Windows에서 사용할 수 있는 인증 방법을 안내한다. `doctor`와 인증 오류는 해당 공급자의 API 키 환경 변수 또는 호환
  엔드포인트 설정을 안내한다. `doctor`의 프록시 진단은 설정 여부만 출력하고 URL이나 포함된 자격 증명을 표시하지 않는다.
- Windows CLI는 인자를 파싱한 뒤 지원 범위를 검사한다. `-p`에 재개·계속·포크 옵션을 붙인 경우도 세션을 만들거나
  기존 세션을 열기 전에 거부한다. `-p -`의 리디렉션된 stdin과 `doctor` 및 `-p`의 리디렉션된 stdout·stderr는
  UTF-8로 정의한다. Windows PowerShell 5.1에서 비ASCII 파이프 입력을 만들 때는 송신 측의 `$OutputEncoding`을
  UTF-8로 맞추는 예를 문서화한다. `--json`의 stdout에는 JSON 이벤트만 쓰고, 진단 메시지는 stderr로 보낸다.
- Windows에서 로그인 셸을 그대로 이어받는 대신 Git for Windows 설치를 찾는다. 사용자 지정 설치를 위해
  `FREEHAND_BASH`에 `bash.exe`의 절대 경로를 지정할 수 있게 한다. 값이 비어 있으면 자동 탐지를 사용하고,
  값이 잘못되면 해당 경로를 고칠 수 있도록 오류를 표시한다.

### 실행 파일과 명령 전달

1. 명시적인 `FREEHAND_BASH` 경로를 우선한다. 자동 탐지는 `PATH`의 Git for Windows `git.exe` 설치 루트와
   시스템·사용자 기본 설치 위치에서 Git의 `bin/bash.exe`를 찾는다. 동일한 위치를 중복 검사할 필요는 없다.
   이름만으로 `PATH`의 `bash.exe`를 선택하거나 WSL 런처, `git-bash.exe`, `sh.exe`로 자동 대체하지 않는다.
   [Git for Windows 래퍼](https://gitforwindows.org/git-wrapper.html)
2. `bash.exe`, `-lc`, 명령 문자열을 개별 인자로 전달한다. 자식 프로세스의 시작 디렉터리에는 세션 작업 폴더의
   Windows 절대 경로를 전달하고, 세션과 로그 경로도 Windows 파일 시스템에서 다룬다. 명령 본문에는 일괄 경로 변환을
   적용하지 않는다.
   Bash가 네이티브 프로그램을 호출할 때 수행하는 경로 변환은 대표적인 Git·Python 호출로 검증한다.
   [MSYS2 경로 변환](https://www.msys2.org/docs/filesystem-paths/)
3. 기존 stdout·stderr 통합 로그, UTF-8 디코딩, 종료 코드, 출력 길이 제한과 환경 필터 정책을 유지한다.
   Windows 프로세스 시작에 필요한 시스템 변수가 있을 경우 좁은 예외로 정의하고 테스트한다. 탐지는 부모 환경에서,
   명령 실행은 필터링된 자식 환경에서 수행한다. 환경 전체를 출력하거나 자식 환경에 복원하지 않는다.

### 프로세스 수명 주기

POSIX 경로는 현재의 `Popen`과 프로세스 그룹 처리를 사용한다. Windows에서는 동일한 대기·중단 동작을 제공하는
작은 내부 실행 경계를 두고, Windows Job Object로 Bash 래퍼와 자식 프로세스를 하나의 단위로 관리한다.
Bash가 명령을 실행하기 전에 Job에 등록한다. 이렇게 하면 등록 이전에 손자 프로세스가 생기는 경쟁 조건을 피할 수 있다.
Job 등록에 실패하면 시작 중인 프로세스와 핸들을 정리하고 실행 실패를 반환한다. 구체적인 Win32 시작 방식은 구현 계획에서
Windows CI의 Job 중첩과 표준 스트림 상속을 확인한 뒤 결정한다. 런타임의 Python 3.9 표준 라이브러리 제약을 유지한다.
[Windows Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)

타임아웃, Ctrl+C, `Agent.cancel()`은 같은 종료 경로를 통해 Job 안의 프로세스를 정리한다. 시작과 취소가 겹치거나
취소가 중복되어도 같은 실행을 한 번만 정리하고 대기를 마친다. Ctrl+C는 비대화형 CLI의 기존 종료 코드 130을 따른다.
정상 완료는 Bash 래퍼의 종료를 기준으로 한다. 기존 도구 설명은 `nohup CMD > LOG 2>&1 &`로 작업을 넘기는 동작을
안내하므로, 정상 완료 시 Bash의 종료 코드를 반환하고 Job 핸들을 닫되 남은 백그라운드 프로세스는 종료하지 않는다.
중단 시에만 Job을 명시적으로 종료한다. 정상 완료로 이미 넘긴 작업과 FreeHand 프로세스 자체가 강제 종료되는 경우는
1차 중단 보장 범위 밖이다. Job은 명령 실행 중 프로세스 정리를 위한 수단이며 권한을 제한하는 샌드박스가 아니다.

### 지원 경계

- 기존 `bash` 도구 이름, 입력 스키마, 모델 프롬프트와 컨텍스트 형식을 그대로 사용한다.
- 동시 세션 편집·재개는 Windows 잠금을 마련할 때까지 지원하지 않는다. Windows의 `doctor`는 POSIX 파일 모드만으로
  Windows ACL을 검사했다고 표시하거나 `chmod`를 해결책으로 안내하지 않는다.
- 기존 사용자 훅은 별도 실행 계약을 갖는다. 1차에서는 훅 설정이 있는 Windows 비대화형 실행을 명시적으로 거부한다.
  특히 `pre_bash`의 차단 정책이 있는 설정을 조용히 건너뛰거나 CMD 문법으로 해석하지 않는다.
- MCP 서버 설정이 있으면 첫 컨텍스트에서 `freehand mcp`를 사용하라고 안내한다. 1차에서 해당 진입점은 지원 범위 밖이므로
  MCP가 설정된 Windows 비대화형 실행은 세션 생성 전에 구체적인 오류로 거부한다. 빈 훅·MCP 설정은 정상적으로 처리한다.
- 설치 프로그램, Web 내장 터미널, 데스크톱 패키지, Windows용 인증·공유 세션의 전체 검증은 후속 단계에서 다룬다.
  1차 모델 연결은 기존 환경 변수 설정과 로컬 가짜 모델로 시험한다.

### 수용 기준

| 검증 항목 | 통과 조건 |
| --- | --- |
| 탐지 | 기본·사용자 지정 Git 설치에서 절대 경로를 고른다. WSL 런처가 `PATH` 앞에 있어도 Git Bash를 쓴다. |
| 실행 실패 | Git Bash 누락, 잘못된 경로, Job 등록 실패 시 원인을 보여준다. 누락 시 세션과 모델 요청이 생기지 않는다. |
| 진입점 | 네 셸에서 Windows Python으로 `doctor`와 `-p`를 실행한다. 재개·계속·포크는 상태 변경 전에 거부한다. |
| 설정 검사 | 활성 훅·MCP가 있으면 첫 모델 요청 전에 거부한다. 인증 누락 시 Windows에서 가능한 설정 방법을 안내한다. |
| 오프라인 한 턴 | 기존 가짜 HTTP 모델이 실제 `bash` 호출을 내보낸다. 도구 결과가 모델로 돌아가고 CLI가 최종 응답을 낸다. |
| 경로·출력 | 한글·공백 폴더, 여러 줄 명령과 인용부호, stdout·stderr, 종료 코드 0과 0이 아닌 값을 검증한다. |
| CLI 인코딩 | UTF-8 한글·이모지를 `-p -`로 전달하고, 리디렉션한 `doctor`·일반 응답·JSON Lines의 바이트를 검증한다. |
| 중단 | 타임아웃·취소·Ctrl+C 시, 준비 신호를 보낸 실제 자식·손자가 종료되는지 확인한다. |
| 백그라운드 실행 | `nohup` 명령이 Bash 종료 후에도 파일에 결과를 쓰며, FreeHand는 그 작업을 기다리지 않는다. |
| 회귀 | 기존 Linux·macOS Bash 테스트와 Python 3.9 격리 import를 통과한다. Windows CI는 실제 Bash로 대상 테스트를 실행한다. |

저장소의 `pyflakes` 검사와 직접 변경한 테스트 파일을 실행한다. CLI 테스트는 임시 FreeHand 홈과 로컬 가짜 모델을
사용하며 실제 모델 호출과 사용자 자격 증명에 의존하지 않는다. Windows CI는 실제 Git Bash를 사용하며 대상 테스트가
실행되지 않으면 실패한다. 인코딩 테스트에서는 `PYTHONUTF8`이나 `PYTHONIOENCODING`으로 Python을 미리 바꾸지 않는다.
네 셸의 시작 확인과 실제 콘솔 Ctrl+C는 Windows 11에서 검증한다. 프로세스 테스트는 준비 신호를 받은 뒤 중단을 요청하고,
5초 안에 Bash와 확인한 자식·손자가 종료되는지 검사한다. 타임아웃은 기존 문구를 도구 결과로 반환해 다음 명령을 실행할 수
있고, 취소는 턴을 중단하며, Ctrl+C는 CLI 종료 코드 130을 반환한다.

배포 문서에는 Windows Python에서 포크를 실행하는 방법, Git Bash 설치·탐지, 공급자별 환경 변수 예제를 적는다. README의
Windows 안내에 비대화형 CLI의 지원 범위를 표시하고, 릴리스 문서에는 Web과 데스크톱 배포 상태를 따로 표시한다.

## 후속 단계

1. **대화형 CLI와 Web.** `!command`, Ctrl+C, 세션 잠금과 재개를 Windows에서 검증한다. 사용자 훅의 실행 셸과
   기존 백그라운드 프로세스 동작을 따로 검증한다. Web 내장 터미널은 POSIX PTY와 독립된 ConPTY 작업으로 다루고,
   데스크톱 패키징은 Web 지원 범위가 확정된 뒤 진행한다.
   [Windows ConPTY](https://learn.microsoft.com/en-us/windows/console/pseudoconsoles)
2. **대체 Bash 배포판.** MSYS2 Bash, win-bash 순으로 명시적 경로, GNU 유틸리티, 네이티브 실행 파일 호출과
   작업 폴더를 검증한다. `FREEHAND_BASH`로 지정할 수 있다는 사실만으로 해당 배포판을 지원한다고 표시하지 않는다.
   자동 대체 탐지는 각 배포판의 실행 계약이 확인된 뒤 검토하고, 기본 우선순위는 Git Bash에 둔다.
3. **에이전트의 네이티브 셸.** `pwsh` 7, Windows PowerShell 5.1, CMD 순으로 명시적 선택을 검토한다.
   각 셸의 명령 문법, 인용, 인코딩, native exit code와 파이프라인 오류를 별도로 테스트한다. 모델에 노출되는
   도구 설명과 프롬프트 변경은 별도 설계와 검토를 거친다.
   [PowerShell 버전별 차이](https://learn.microsoft.com/en-us/powershell/scripting/whats-new/breaking-changes-ps6)
