# Windows 네이티브 명령 셸 설계 검토안

2026-12-06 · [Windows 지원 전체 설계](2026-12-06-windows-support-design.md)의 4단계

## 선택과 세션

- Windows의 에이전트 명령 셸은 기본적으로 Git Bash이며, 사용자가 PowerShell 7, Windows PowerShell 5.1,
  CMD를 명시적으로 선택할 수 있게 한다. 지금 Freehand를 시작한 셸과 에이전트가 쓰는 셸은 독립적이다.
- 새 세션은 선택한 셸을 저장한다. 기존 세션 및 재개는 저장된 설정을 사용하며, 셸 필드가 없으면 해당
  세션의 기존 Bash 계약을 사용한다. 실행 파일을 찾지 못하면 첫 명령 전에 설치 또는 설정 오류를 표시한다.
- 사용자 `!command`, 훅 및 Web 내장 터미널은 각 기능의 명령 언어와 취소 계약을 정의한 다음 별도로 연결한다.
  특히 이미 작성된 `pre_bash` 훅은 Bash 계약으로 실행한다. 권한 있는 훅이 해당 실행 전에 적용되는지 시험한다.

## 실행기

1. PowerShell 7. `pwsh.exe`를 명시적으로 찾아 프로필 없이 실행한다. 명령은 UTF-16LE의
   `-EncodedCommand`로 전달하고 UTF-8 stdout·stderr를 검증한다. PowerShell 종료와 네이티브 프로그램의
   종료 상태에서 각각 대표 케이스를 고정한다. 명령문이 설정한 오류 동작과 명시적 `exit`를 보존한다.
2. Windows PowerShell 5.1. 시스템의 `powershell.exe` 버전을 검증한다. 콘솔과 파이프, PowerShell 내장
   출력과 네이티브 도구 출력의 차이를 확인한 뒤 공통 출력 경계에서 디코딩한다. BOM과 UTF-16LE 기본값을
   포함한 파일 쓰기 동작은 PowerShell 언어의 동작으로 문서화한다.
3. CMD. 신뢰할 수 있는 시스템 경로의 `cmd.exe`를 선택한다. `/d`로 AutoRun을 끄고 인용·이스케이프, 여러 줄,
   퍼센트·느낌표·캐럿, 파이프, `%ERRORLEVEL%` 및 한글 경로를 실제 실행기로 검증한다. 배치 파일과 `/c`
   명령 문자열은 테스트 결과의 언어 계약에 따라 선택한다.
4. 공통 수명 주기는 Win32 Job Object를 재사용한다. 취소, 타임아웃, Ctrl+C, 정상 종료 및 별도 백그라운드
   인계에서 자식·손자의 상태를 확인한다. Windows CI에서 실제 각 실행기로 검증하고 Linux·macOS CI도 통과시킨다.

## 모델 계약 검토

기존 `bash` 도구 설명은 Bash 문법과 GNU 도구를 안내한다. PowerShell 7과 5.1을 선택한 세션에는
`powershell`을 제공하고 버전에 맞는 인용, 경로, 오류 처리를 안내한다. CMD를 선택한 세션에는 `cmd`를
제공한다. 세 도구는 기존의 `command`와 `timeout_s` 입력을 사용한다. Bash를 선택한 세션과 기존 Bash
세션의 재개는 현재의 `bash` 도구 및 설명을 유지한다.
모델에 표시되는 문구나 도구 계약 변경은 저장소의 지침에 따라 별도 승인을 받는다. 구현 후 각 셸로
가짜 모델의 명령 실행, 결과 반환 및 세션 재개를 검증한다.

## 자체 검토

- Windows 프로세스 생성은 명령행 길이에 제한이 있다. 긴 PowerShell 명령도 지원하도록 임시 스크립트 경로를
  시험하고, 5.1에서 비ASCII가 들어 있는 스크립트의 BOM, 종료 코드, 정리 시점을 함께 검증한다.
- PowerShell은 `$LASTEXITCODE`, PowerShell 오류, 명시적 `exit`를 각기 다룬다. 순수 PowerShell, 마지막
  명령이 네이티브인 경우와 비종료 오류에 대한 결과를 각각 고정한다.
- CMD에는 빈 인자, 캐럿, 백슬래시 및 따옴표에서 Microsoft C 런타임과 다른 인용 규칙이 있다. 현재 Bash
  인자 전달을 그대로 적용하지 않고 확인한 Windows 명령 문자열 경계를 사용한다.
- 네이티브 셸을 선택한 세션에 Bash 명령 형식을 안내하면 모델이 명령을 잘못 작성한다. 실제 노출 계약은
  저장소 지침에 따른 승인 이후에 변경하며, 이전 Bash 세션을 새 계약으로 조용히 바꾸지 않는다.

## 참고 문서

[PowerShell의 문자 인코딩][ps-encoding] · [CMD 실행 옵션과 인용 규칙][cmd-reference]

[ps-encoding]: https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_character_encoding
[cmd-reference]: https://learn.microsoft.com/windows-server/administration/windows-commands/cmd
