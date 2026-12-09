# OFFICE (업무데스크 · WorkDesk)

세무회계 사무소용 데스크톱 프로그램입니다. HOME 탭(캘린더·할 일)과 거래처 탭으로 구성됩니다.

## 실행 파일 받기 (Python 설치 불필요)

1. 저장소 위쪽 **Actions** 탭 → **Windows 빌드 (WorkDesk.exe)** 를 누릅니다.
2. 초록색 체크 표시가 붙은 가장 최근 실행을 엽니다.
3. 아래쪽 **Artifacts**에서 `WorkDesk-windows`를 내려받아 압축을 풀면 `WorkDesk.exe`가 나옵니다.

`main` 브랜치에 코드가 올라갈 때마다 자동으로 빌드됩니다. Actions 화면의 **Run workflow** 버튼으로 직접 실행할 수도 있습니다.
`v1.0.0`처럼 `v`로 시작하는 태그를 만들면 **Releases**에 exe가 첨부되며, 이렇게 받은 exe는 기한 없이 보관됩니다.

## 데이터와 보안

- 거래처, 일정, 할 일 데이터는 사용자가 고른 위치(동기화 폴더 등)의 `.db` 파일 하나에만 저장되고, **이 저장소에는 올라가지 않습니다.** `.gitignore`가 `.db` 파일과 엑셀 파일을 모두 제외합니다.
- 대표자 주민번호는 시작할 때 입력하는 비밀번호에서 만든 키로 AES-256-GCM 암호화해 저장합니다.

사용법은 [사용설명서.md](사용설명서.md)를 보세요.

## 개발

- `workdesk/core`: 저장, 암호화, 검증, 엑셀 처리
- `workdesk/ui`: 화면 (PySide6)
- 테스트: `python -m unittest discover -s tests`
