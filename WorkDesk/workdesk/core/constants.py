"""거래처 관련 선택값 목록 (화면·엑셀·검증에서 공통 사용)."""

CLIENT_TYPES = ["법인", "개인", "공익법인"]
STATUSES = ["기장", "신고대리", "폐업", "이관"]
VAT_TYPES = ["일반", "간이", "면세"]
WHT_TYPES = ["미설정", "신고안함", "당월", "익월", "당월+익월", "반기", "반기(익월)"]
INCOME_TYPES = ["근로(상용)", "일용", "사업", "기타", "이자배당"]

DEFAULT_VAT = "일반"
DEFAULT_STATUS = "기장"
DEFAULT_WHT = "미설정"
DEFAULT_FISCAL_MONTH = 12
