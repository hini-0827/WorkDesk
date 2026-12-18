"""거래처 관련 선택값 목록 (화면·엑셀·검증에서 공통 사용)."""

CLIENT_TYPES = ["법인", "개인", "공익법인"]
# 사이드바 분류: 공익법인은 따로 나누지 않고 '법인'에 포함한다 (구분 값 자체는 유지)
SIDEBAR_GROUPS = [("법인", ("법인", "공익법인")), ("개인", ("개인",))]
TRANSFER_STATUS = "이관"
TRANSFER_GROUP = "이관"            # 이관한 거래처는 법인/개인 목록에서 빼고 맨 아래 따로 모아 본다
CORP_TYPES = ("법인", "공익법인")   # 법인등록번호·결산월 입력 대상
BOOKKEEPING_STATUS = "기장"          # 기장료 입력 대상 상태
MAX_BOOKKEEPING_FEE = 100_000_000
STATUSES = ["기장", "신고대리", "폐업", "이관"]
VAT_TYPES = ["일반", "간이", "면세"]
WHT_TYPES = ["미설정", "신고안함", "당월", "익월", "당월+익월", "반기", "반기(익월)"]
INCOME_TYPES = ["근로(상용)", "일용", "사업", "기타", "이자배당"]

DEFAULT_VAT = "일반"
DEFAULT_STATUS = "기장"
DEFAULT_WHT = "미설정"
DEFAULT_FISCAL_MONTH = 12
