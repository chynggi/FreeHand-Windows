# Windows 대체 Bash 배포판 지원 설계 및 구현 계획

2026-12-06 · [Windows 지원 전체 설계](2026-12-06-windows-support-design.md)의 3단계

## 설치 탐지와 선택

- `FREEHAND_BASH`의 절대 경로를 선택하면 그 경로가 우선한다. 형식 오류나 실행 파일 부재는 해당 설정 오류로
  보고한다. 자동 탐지는 Git for Windows, MSYS2, win-bash 순서다. 특정 배포판을 알아볼 수 있는 설치
  구조나 사용자가 명시한 경로를 사용한다. WSL 별칭과 출처를 판별할 수 없는 PATH의 `bash.exe`는 건너뛴다.
- `doctor`, 에이전트 명령, 사용자 명령과 훅은 같은 선택 결과를 사용한다. 내장 터미널에서도 선택한 배포판으로
  실제 입출력과 종료를 검증한다. 배포판별 차이는 실행 플래그와 환경에서 처리하고 기존 모델 도구 계약을 유지한다.
- MSYS2는 공식 설치의 `usr/bin/bash.exe`를 사용한다. 로그인 스크립트가 시작 디렉터리를 바꾸지 않도록 하고,
  환경에서 MSYS2를 선택하는 데 필요한 변수만 넘긴다. Windows 네이티브 도구에 대한 MSYS2 경로 변환을 시험한다.
  [MSYS2 런처](https://www.msys2.org/wiki/Launchers/) · [MSYS2 파일 경로](https://www.msys2.org/docs/filesystem-paths/)
- win-bash는 프로젝트에서 제공한 아카이브와 동봉 유틸리티를 기준으로 버전과 실행 플래그를 고정해 검증한다.
  해당 실행 파일이 제공하는 GNU 도구, 문자열 인용, 경로 처리, 출력 인코딩은 MSYS2와 별개로 확인한다.
  [win-bash 프로젝트](https://win-bash.sourceforge.net/) · [공식 배포 파일](https://sourceforge.net/projects/win-bash/files/)

## 구현과 검증 순서

1. Bash 설치 두 개 이상이 있는 조건에서 Git Bash 우선 및 명시적 재지정, WSL·알 수 없는 경로 거부를 단위
   테스트한다. 적격한 기본 셸이 없을 때 `doctor`와 CLI가 같은 안내를 반환하는지 확인한다.
2. MSYS2를 연결한다. Windows CI에서 공식 배포판으로 가짜 모델의 도구 호출과 사용자 명령, 훅을 검증한다.
   공백과 한글 작업 폴더, 여러 줄과 인용, 표준 출력·오류, 비정상 종료, 취소, 정상 백그라운드 인계를 확인한다.
   실제 설치에서 Git Bash와 MSYS2가 둘 다 보일 때 Git Bash가 기본인지 검사하고 커밋한다.
3. win-bash를 별도 연결한다. 공식 아카이브의 배포 방식과 해시를 기록하고 에이전트 도구 호출, 경로·입출력,
   종료 코드, 자식·손자 취소를 동일한 기준으로 검증한다. 필요한 GNU 도구는 아카이브의 목록과 실제 동작으로
   확인한다. 동일 계약으로 제공할 수 없는 동작은 재현 근거와 범위를 기록한다.
4. 각 배포판을 쓰는 ConPTY에서 시작, 입력, 중단, 출력 인코딩과 닫기를 검증한다. Git Bash의 기존 CLI·Web
   검사와 Linux·macOS·Python 3.9 CI를 통과시킨다. 검증한 선택 방식과 동작을 사용자 문서에 추가한다.

## 자체 검토

- PATH에 단순히 Bash가 있다고 특정 배포판이라고 판단하면 WSL 런처나 다른 구현을 잘못 고를 수 있다.
  명시적 경로 또는 배포판별 설치 구조를 확인한 후보만 순서대로 고려한다.
- MSYS2의 로그인 초기화와 Windows·POSIX 경로 변환이 같은 Bash 명령의 결과에 영향을 준다. 런처를 그대로
  실행해 창을 여는 대신 배포판에 필요한 환경을 설정하고 Windows CI에서 실제 작업 경로를 검사한다.
- win-bash의 문법과 실행 플래그는 최신 Git Bash에서 역으로 추론할 수 없다. 실제 바이너리 테스트를 통과한
  실행 경로를 기본 후보로 등록한다. 취소와 백그라운드 인계는 CLI 종료 코드 검사와 별도로 확인한다.

Windows CI verifies the win-bash 1.1 archive against its published SHA-256, then checks the executable's command and
exit status. The CI log records the executable hash and size for identification in the Windows resolver.
