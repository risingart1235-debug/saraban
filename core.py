"""core.py — สมองของระบบลงรับหนังสือ (ไม่ผูกกับหน้าจอ)

ใช้ร่วมกันทั้งเวอร์ชันเดสก์ท็อป (bot3.py) และเวอร์ชันเว็บ (web/main.py)
ในไฟล์นี้ต้องไม่มี tkinter และต้องไม่มีอะไรที่ใช้ได้เฉพาะ Windows
เพื่อให้รันบนเซิร์ฟเวอร์ Linux / Docker ได้ด้วย
"""
import os
import re
import json
import math
import time
import threading
import importlib
from datetime import datetime, timedelta, timezone

# ==========================================
# เวลาราชการไทยเสมอ ไม่ว่าเครื่องที่รันจะตั้งโซนเวลาอะไรไว้
# ==========================================
# hosting ต่างประเทศ (Render) ตั้งเครื่องเป็น UTC ถ้าอ่านเวลาเครื่องตรงๆ
# ตรายางเลขรับจะพิมพ์เวลาผิดไป ๗ ชั่วโมง และถ้าลงรับก่อน ๐๗:๐๐ น.
# "วันที่" จะเพี้ยนไปหนึ่งวันด้วย — เป็นเอกสารราชการที่แก้ทีหลังยาก
# รวมถึงชื่อโฟลเดอร์รายวันที่เก็บไฟล์ก็จะแยกคนละวันกับเครื่องที่โรงเรียน
#
# ไทยไม่มี DST และใช้ UTC+7 มาตลอด จึงตรึงค่าไว้ได้เลย
# ไม่ต้องพึ่งฐานข้อมูลโซนเวลาของเครื่อง (Windows ไม่มีมาให้ ต้องลง tzdata เพิ่ม)
THAI_TZ = timezone(timedelta(hours=7))


def now_th():
    """เวลาปัจจุบันตามเวลาไทย — ใช้แทน datetime.now() ทุกที่ที่ผู้ใช้เห็นผล"""
    return datetime.now(THAI_TZ)

# ==========================================
# ๐. โหลดไลบรารีหนักแบบ "ใช้เมื่อไหร่ค่อยโหลด" (Lazy Import)
# ==========================================
# ไลบรารีชุดนี้รวมกันกินเวลาเปิดโปรแกรมประมาณ ๖ วินาที แต่ไม่มีตัวไหนจำเป็น
# ตอนวาดหน้าต่างเลย จึงเลื่อนไปโหลดจริงตอนถูกเรียกใช้ครั้งแรก
# (และมี _preload_heavy_libs() แอบโหลดไว้เบื้องหลังให้อีกชั้น เวลาใช้จริงจะไม่หน่วง)

class _LazyModule:
    """ตัวแทนโมดูล — แตะใช้ครั้งแรกเมื่อไหร่ ค่อย import จริงตอนนั้น"""
    def __init__(self, name):
        self._name = name
        self._mod = None
    def __getattr__(self, attr):
        if self._mod is None:
            self._mod = importlib.import_module(self._name)
        return getattr(self._mod, attr)

class _LazyFunc:
    """ตัวแทนฟังก์ชัน/คลาสในโมดูลหนัก — เรียกครั้งแรกเมื่อไหร่ ค่อย import จริงตอนนั้น"""
    def __init__(self, module, attr):
        self._module = module
        self._attr = attr
        self._real = None
    def __call__(self, *args, **kwargs):
        if self._real is None:
            self._real = getattr(importlib.import_module(self._module), self._attr)
        return self._real(*args, **kwargs)

requests          = _LazyModule('requests')
genai             = _LazyModule('google.genai')
# PIL เป็นโค้ดเนทีฟ — iOS โหลดไม่ได้ ทำเป็น lazy เพื่อให้ sppweb (ที่ import core)
# รันบนมือถือได้ ส่วนเรนเดอร์ภาพไม่เคยถูกเรียกบนมือถือ จึงไม่โหลด PIL เลย
Image             = _LazyModule('PIL.Image')
ImageDraw         = _LazyModule('PIL.ImageDraw')
ImageFont         = _LazyModule('PIL.ImageFont')
BeautifulSoup     = _LazyFunc('bs4', 'BeautifulSoup')
PdfMerger         = _LazyFunc('PyPDF2', 'PdfMerger')
PdfReader         = _LazyFunc('PyPDF2', 'PdfReader')
Workbook          = _LazyFunc('openpyxl', 'Workbook')
load_workbook     = _LazyFunc('openpyxl', 'load_workbook')
word_tokenize     = _LazyFunc('thaiwords', 'tokenize')   # เบากว่า pythainlp ๑๐ เท่า

def _preload_heavy_libs():
    """แอบโหลดไลบรารีหนักไว้เบื้องหลังหลังหน้าต่างขึ้นแล้ว
    ผู้ใช้จะได้เห็นหน้าต่างทันที ส่วนตอนกดใช้งานจริงก็ไม่ต้องรอโหลด"""
    for name in ('requests', 'openpyxl', 'PyPDF2', 'pymupdf', 'bs4',
                 'thaiwords', 'google.genai'):
        try:
            importlib.import_module(name)
        except Exception:
            pass

# ==========================================
# ซ่อนหน้าต่าง Console สีดำ (เฉพาะ Windows) — ให้เห็นแต่หน้าต่างโปรแกรม
# ==========================================
def _hide_console():
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # 0 = SW_HIDE
    except Exception:
        pass
# (_hide_console ใช้เฉพาะเวอร์ชันเดสก์ท็อป — bot3.py เรียกเอง)

# ==========================================
# ๑. ส่วนตั้งค่า (Configurations)
# ==========================================
NEWS_URL = 'https://office.sakonarea1.go.th/index.php?option=book&task=main/receive_mobile&saraban_index=19'
PDF_RENDER_DPI = 200
SCHOOL = "โรงเรียนบ้านโพนทองประชาอุทิศ"     # ทะเบียน (store) และโหมดไฮไลท์ชื่อโรงเรียนใช้ชื่อนี้

# --- ค่าเริ่มต้นภายในโปรแกรม (ค่าสำรอง / fallback) ---
# หมายเหตุ: ค่าจริงทั้งหมดย้ายไปเก็บที่ไฟล์ config.json แล้ว
# ค่าด้านล่างนี้เว้นว่างไว้ (ใช้เป็นค่าสำรองเฉพาะกรณี config.json หาย/ว่าง)
DEFAULT_LINE_ACCESS_TOKEN = ''
DEFAULT_LINE_GROUP_ID = ''
DEFAULT_IMGBB_API_KEY = ''
DEFAULT_GEMINI_API_KEY = ''

# --- ค่าที่ใช้งานจริง (โหลดจาก config.json ผ่าน apply_config) ---
LINE_ACCESS_TOKEN = DEFAULT_LINE_ACCESS_TOKEN
LINE_GROUP_ID = DEFAULT_LINE_GROUP_ID
IMGBB_API_KEY = DEFAULT_IMGBB_API_KEY
GEMINI_API_KEY = DEFAULT_GEMINI_API_KEY

# ที่อยู่ไฟล์เซฟ API Key (อยู่โฟลเดอร์เดียวกับสคริปต์)
try:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
except NameError:
    _BASE_DIR = os.getcwd()

def _p(name):
    """เติมโฟลเดอร์ของสคริปต์ให้ชื่อไฟล์ — ทุกไฟล์ที่โปรแกรมอ่าน/เขียนต้องผ่านตัวนี้
    ถ้าใช้ชื่อไฟล์เปล่าๆ Python จะไปหาที่ 'โฟลเดอร์ปัจจุบัน' (cwd) ซึ่งเวลาเปิดโปรแกรม
    จากช็อตคัตหน้าจอ/เมนู Start ที่ตั้ง 'Start in' เป็นโฟลเดอร์อื่น จะหาไฟล์ไม่เจอ
    (เช่น ฟอนต์ไทยหาย → ตรายางกลายเป็นสี่เหลี่ยม, ไฟล์ชั่วคราวไปโผล่ผิดที่)"""
    return os.path.join(_BASE_DIR, name)

CONFIG_FILE = _p("config.json")

# โฟลเดอร์สำหรับไฟล์ที่โปรแกรมเขียนตอนทำงาน (log, ไฟล์ชั่วคราว, ตำแหน่งตรายาง)
# บนเครื่องนี้ = โฟลเดอร์โปรแกรม เหมือนเดิม
# บน hosting โฟลเดอร์โปรแกรมมักเขียนไม่ได้ ให้ตั้ง SARABAN_WORK=/tmp หรือ /data
WORK_DIR = os.environ.get("SARABAN_WORK") or _BASE_DIR
try:
    os.makedirs(WORK_DIR, exist_ok=True)
except Exception:
    WORK_DIR = _BASE_DIR

def _w(name):
    """ที่อยู่ไฟล์ที่ต้องเขียนได้จริง"""
    return os.path.join(WORK_DIR, name)


# ความลับที่ตั้งไว้บน hosting อยู่แล้ว เอามาแปลงเป็นกุญแจของเซิร์ฟเวอร์ ไม่ต้องตั้งตัวแปรเพิ่ม
# (ไม่ใช้โทเคนมือถือ เพราะโทเคนนั้นถูกคัดลอกไปไว้ในมือถือ ไม่ควรเป็นกุญแจของเว็บได้)
_SERVER_SECRET_ENV = ("SARABAN_SESSION_SECRET", "SARABAN_SA_JSON", "SARABAN_DRIVE_OAUTH",
                      "SARABAN_GEMINI_API_KEY", "SARABAN_LINE_ACCESS_TOKEN")


def server_key(purpose):
    """กุญแจลับของเซิร์ฟเวอร์สำหรับงานหนึ่งๆ (คุกกี้ล็อกอิน, ลิงก์รูปที่ส่ง LINE)

    ต้องได้ค่าเดิมทุกครั้งที่เซิร์ฟเวอร์บูตใหม่ ไม่งั้นของที่เซ็นไว้ก่อนเริ่มใหม่ใช้ไม่ได้หมด
    ๑. SARABAN_SESSION_SECRET ถ้าตั้งไว้ / ๒. ความลับที่ตั้งไว้บน hosting อยู่แล้ว
    ๓. เครื่องในโรงเรียน: สุ่มครั้งแรกแล้วเก็บเป็นไฟล์ session.key ไว้ใช้ต่อ
    แต่ละงานได้กุญแจคนละดอก (แปลงด้วยชื่องาน) รู้ดอกหนึ่งก็ปลอมของอีกงานไม่ได้
    """
    import hashlib
    import hmac
    label = purpose.encode() if isinstance(purpose, str) else purpose
    for name in _SERVER_SECRET_ENV:
        v = os.environ.get(name, "").strip()
        if v:
            return hmac.new(v.encode(), label, hashlib.sha256).digest()
    return hmac.new(_local_secret(), label, hashlib.sha256).digest()


def _local_secret():
    import secrets
    path = _w("session.key")
    try:
        with open(path, "rb") as f:
            key = f.read()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_bytes(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key)
    except OSError:
        pass          # เขียนไฟล์ไม่ได้ ใช้กุญแจสุ่มไปก่อน (เริ่มใหม่แล้วของที่เซ็นไว้ใช้ไม่ได้ แบบเดิม)
    return key

# ที่เก็บไฟล์งาน — ตั้งผ่านตัวแปรระบบ SARABAN_OUTPUT ได้
# เครื่องที่ทำงานอยู่ใช้ C:\แฟ้มเสนอ_ผอ เหมือนเดิม ส่วนเซิร์ฟเวอร์ Linux ตั้งเป็นที่อื่น
OUTPUT_ROOT = os.environ.get("SARABAN_OUTPUT") or (
    r"C:\แฟ้มเสนอ_ผอ" if os.name == "nt" else os.path.join(_BASE_DIR, "แฟ้มเสนอ_ผอ")
)
REGISTRY_XLSX = os.path.join(OUTPUT_ROOT, "ทะเบียนหนังสือรับ.xlsx")

def load_config():
    """อ่านค่า API Key ที่เซฟไว้ คืนค่าเป็น dict (ค่าเริ่มต้นว่างทุกช่อง)"""
    cfg = {'line_access_token': '', 'line_group_id': '', 'imgbb_api_key': '', 'gemini_api_key': '',
           'login_user': '', 'login_pass': '',
           'drive_url': '',   # ลิงก์โฟลเดอร์ Google Drive ที่แบ็กอัพไฟล์ไว้
           'store_mode': '',  # ว่าง/local = เก็บเป็นไฟล์ในเครื่อง | sheets = Google Sheets
           'sheet_id': '',    # รหัสสเปรดชีต (เอามาจาก URL)
           'sa_file': '',     # ที่อยู่ไฟล์กุญแจ service account (.json)
           'drive_upload': '', # on = อัป PDF ขึ้น Drive ผ่าน API (จำเป็นเมื่อรันบน hosting)
           'drive_folder_id': '',  # โฟลเดอร์ปลายทางบน Drive
           # สิทธิ์ OAuth ของบัญชี Google คนจริง (JSON บรรทัดเดียว) — ได้มาจาก
           # setup_drive_oauth.py  ต้องใช้แทน service account เพราะ Google เลิกให้
           # พื้นที่เก็บกับ service account แล้ว (403 "do not have storage quota")
           'drive_oauth': ''}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update({k: (data.get(k) or '') for k in cfg})
        except Exception:
            pass

    # ตัวแปรระบบมาก่อนไฟล์เสมอ — บนเซิร์ฟเวอร์จะไม่มี config.json
    # (ไฟล์นั้นมีรหัสผ่านจริง จึงถูกกันไม่ให้ขึ้น GitHub)
    # ความลับบน hosting จึงต้องส่งผ่านตัวแปรระบบแทน เช่น SARABAN_GEMINI_API_KEY
    for k in cfg:
        v = os.environ.get('SARABAN_' + k.upper(), '').strip()
        if v:
            cfg[k] = v
    return cfg

def save_config(cfg):
    """เซฟค่า API Key ลงไฟล์ config.json

    บน hosting ค่าพวกนี้มาจากตัวแปรระบบและมักเขียนไฟล์ไม่ได้
    จึงโยน error ที่อ่านรู้เรื่องแทนที่จะพังแบบงงๆ
    """
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError as e:
        raise RuntimeError(
            "บันทึกการตั้งค่าลงไฟล์ไม่ได้ (บนเซิร์ฟเวอร์ให้ตั้งผ่านตัวแปรระบบแทน): "
            f"{e}") from e

# --- ตำแหน่งตรายางบนกระดาษเปล่า (โหมดที่ ๓) ---
# เก็บแยกไฟล์ เพราะ load_config จะกรอง key ที่ไม่รู้จักทิ้ง
# เก็บเป็น "เซนติเมตรจากขอบกระดาษ" ไม่ใช่พิกเซล จะได้ไม่เพี้ยนถ้าเปลี่ยน DPI ทีหลัง
STAMP_POS_FILE = _w("stamp_pos.json")
STAMP_DEFAULT_RIGHT_CM = 1.0   # ตรายางห่างขอบขวา
STAMP_DEFAULT_TOP_CM = 1.5     # ตรายางห่างขอบบน (เผื่อขอบที่เครื่องปริ้นปริ้นไม่ถึง)

def load_stamp_pos():
    """ตำแหน่ง/ขนาดตรายางที่ใช้ครั้งล่าสุด คืน (ห่างซ้าย ซม., ห่างบน ซม., ขนาด %) หรือ None"""
    try:
        with open(STAMP_POS_FILE, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return float(d['left_cm']), float(d['top_cm']), int(d['size_pct'])
    except Exception:
        return None

def save_stamp_pos(left_cm, top_cm, size_pct):
    """จำตำแหน่งไว้ ครั้งหน้าเปิดมาจะอยู่ที่เดิมเลย ไม่ต้องลากใหม่ทุกครั้ง"""
    try:
        with open(STAMP_POS_FILE, 'w', encoding='utf-8') as f:
            json.dump({'left_cm': round(left_cm, 2), 'top_cm': round(top_cm, 2),
                       'size_pct': int(size_pct)}, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def apply_config():
    """โหลด config มาใช้งานจริง ช่องไหนว่างให้ใช้ค่าเริ่มต้นภายในโปรแกรมแทน"""
    global LINE_ACCESS_TOKEN, LINE_GROUP_ID, IMGBB_API_KEY, GEMINI_API_KEY, client
    cfg = load_config()
    LINE_ACCESS_TOKEN = cfg.get('line_access_token') or DEFAULT_LINE_ACCESS_TOKEN
    LINE_GROUP_ID = cfg.get('line_group_id') or DEFAULT_LINE_GROUP_ID
    IMGBB_API_KEY = cfg.get('imgbb_api_key') or DEFAULT_IMGBB_API_KEY
    GEMINI_API_KEY = cfg.get('gemini_api_key') or DEFAULT_GEMINI_API_KEY
    client = None   # ล้างของเดิม เดี๋ยวสร้างใหม่ตอนเรียก AI ครั้งถัดไป (ดู get_ai_client)
    return cfg

client = None


def vertex_api_key():
    """API Key ของ Vertex AI (express mode) — ตั้งไว้ใช้ Gemini ผ่าน Google Cloud แทน Gemini API ตรง

    ธ.ค. ๒๕๖๙ Gemini API ตอบ "User location is not supported" ให้เซิร์ฟเวอร์ Render สิงคโปร์
    (ทั้งที่ผูก billing แล้ว — Google ระบุตำแหน่ง IP ของ Render ผิด) Vertex AI เป็นบริการคลาวด์
    ตั้ง SARABAN_VERTEX_API_KEY แล้วใช้ตัวนี้ก่อน ลบทิ้งก็กลับไปใช้ SARABAN_GEMINI_API_KEY เหมือนเดิม"""
    return os.environ.get("SARABAN_VERTEX_API_KEY", "").strip()


def ai_configured() -> bool:
    return bool(vertex_api_key() or GEMINI_API_KEY)


def get_ai_client():
    """สร้าง Gemini client ตอนจะใช้จริงครั้งแรกเท่านั้น
    (เดิมสร้างตอนเปิดโปรแกรม ทำให้ต้องรอโหลด google.genai ~๒ วินาทีทุกครั้ง)"""
    global client
    if client is None and ai_configured():
        try:
            vkey = vertex_api_key()
            if vkey:
                # ไม่บอกโปรเจกต์ Google เลือกภูมิภาคให้เอง (asia-southeast1) ซึ่งไม่มีรุ่นใหม่ — Gemini 3.x
                # อยู่แค่ "global" และ 2.5 ถูกปิดบน Vertex แล้ว (ต.ค. ๒๕๖๙) จะใช้ global ต้องบอกเลขโปรเจกต์ด้วย
                project = os.environ.get("SARABAN_VERTEX_PROJECT", "").strip()
                where = ({"project": project,
                          "location": os.environ.get("SARABAN_VERTEX_LOCATION", "").strip() or "global"}
                         if project else {})
                client = genai.Client(vertexai=True, api_key=vkey, **where)
            else:
                client = genai.Client(api_key=GEMINI_API_KEY)
        except Exception:
            client = None
    return client

# โหลดค่าจาก config.json มาใช้ทันทีตอนเปิดโปรแกรม (ยังไม่สร้าง AI client)
apply_config()

# ==========================================
# ๒. ฟังก์ชันสนับสนุนพื้นฐาน (Helper Functions)
# ==========================================
def to_thai_digits(text):
    if text is None: return ""
    thai_map = str.maketrans('0123456789', '๐๑๒๓๔๕๖๗๘๙')
    return str(text).translate(thai_map)

def to_arabic_digits(text):
    if text is None: return ""
    arabic_map = str.maketrans('๐๑๒๓๔๕๖๗๘๙', '0123456789')
    return str(text).translate(arabic_map)

def check_link(url, headers):
    try:
        r = requests.head(url, headers=headers, timeout=5, allow_redirects=True)
        return r.status_code == 200
    except: return False

def format_scraped_date(raw_date):
    if not raw_date or raw_date == "-": return "-"
    clean_str = raw_date.replace('/', ' ').replace('.', '')
    parts = clean_str.split()
    if len(parts) >= 3:
        day, month_raw, year = parts[0], parts[1], parts[2]
        month_map = {"มค": "ม.ค.", "กพ": "ก.พ.", "มีค": "มี.ค.", "เมย": "เม.ย.", "พค": "พ.ค.", "มิย": "มิ.ย.", "กค": "ก.ค.", "สค": "ส.ค.", "กย": "ก.ย.", "ตค": "ต.ค.", "พย": "พ.ย.", "ธค": "ธ.ค."}
        month_std = month_map.get(month_raw, month_raw)
        return f"{to_thai_digits(day)} {month_std} {to_thai_digits(year)}"
    return to_thai_digits(raw_date) 

THAI_MONTHS_ABBR = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
THAI_MONTHS_FULL = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
                    "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]


def day_folder(when=None) -> str:
    """ที่เก็บไฟล์ของวันนั้น เป็น path ย่อยใต้ OUTPUT_ROOT — เช่น "๒๕๖๙/๐๘ สิงหาคม/๒๘"

    เดิมทุกวันเป็นโฟลเดอร์เดียวกองรวมกันที่ชั้นบนสุด ปีหนึ่งได้ ๒๐๐ กว่าโฟลเดอร์
    เลื่อนหาลำบากมากบน Google Drive จึงซอยเป็น ปี/เดือน/วัน
    ชั้นบนสุดจะเหลือแค่ปีละ ๑ โฟลเดอร์

    ใช้เลขไทยให้เข้ากับที่อื่นในระบบ และเรียงลำดับได้ถูกต้อง
    เพราะรหัสอักขระเลขไทย ๐-๙ เรียงติดกันเหมือนเลขอารบิก
    (เติมศูนย์หน้าเดือน/วันด้วย ไม่งั้น "๑๐" จะมาก่อน "๙")

    คั่นด้วย "/" เสมอ (ไม่ใช่ os.sep) เพราะค่านี้ถูกเอาไปต่อเป็น URL ดาวน์โหลดด้วย
    ส่วนการอ่าน/เขียนไฟล์ Python รับ "/" ได้ทั้งบน Windows และ Linux
    """
    now = when or now_th()
    return "/".join((
        to_thai_digits(str(now.year + 543)),
        to_thai_digits(f"{now.month:02d}") + " " + THAI_MONTHS_FULL[now.month - 1],
        to_thai_digits(f"{now.day:02d}"),
    ))

# รูปหน้าที่ส่ง LINE เก็บในโฟลเดอร์ย่อยของวันนั้น — เดิมวางข้างไฟล์ PDF โฟลเดอร์วันเดียวกัน
# เรื่องหนึ่งเลยแตกเป็น PDF + รูปอีกหลายไฟล์ ไล่หาหนังสือในไดร์ฟลำบาก
LINE_IMG_SUBDIR = "รูปที่ส่ง LINE"

def make_output_dir(rel: str, wait: float = 20.0) -> str:
    """สร้างโฟลเดอร์ใต้ OUTPUT_ROOT (เช่น day_folder()) แล้วคืนที่อยู่ในเครื่อง

    คอมที่ Drive for Desktop ซิงก์โฟลเดอร์นี้ ให้ไดร์ฟสร้างก่อนแล้วรอซิงก์ลงมา (ดู drive.premake)
    ไม่งั้นเซิร์ฟเวอร์มองไม่เห็นโฟลเดอร์ที่คอมสร้าง แล้วสร้างอีกอันชื่อเดียวกันซ้อนไว้
    """
    try:
        import drive
        drive.premake(rel, wait)
    except Exception as e:      # ไม่มีแพ็กเกจ Google / เน็ตหลุด — สร้างในเครื่องเหมือนเดิม
        print(f"เตรียมโฟลเดอร์บนไดร์ฟไม่สำเร็จ: {type(e).__name__}: {e}")
    path = os.path.join(OUTPUT_ROOT, *[p for p in rel.split("/") if p])
    os.makedirs(path, exist_ok=True)
    return path

def make_output_dir_later(rel: str):
    """เปิดเรื่องแล้ว ให้ไดร์ฟเตรียมโฟลเดอร์ไว้ล่วงหน้า กดบันทึกจะได้ไม่ต้องรอซิงก์"""
    try:
        import drive
        drive.premake_later(rel)
    except Exception as e:
        print(f"เตรียมโฟลเดอร์บนไดร์ฟไม่สำเร็จ: {type(e).__name__}: {e}")

def get_thai_date():
    now = now_th()
    thai_year = now.year + 543
    month_name = THAI_MONTHS_ABBR[now.month - 1]
    date_str = f"{now.day} {month_name} {thai_year}"
    return to_thai_digits(date_str)

def normalize_typed_date(raw):
    """แปลงวันที่ที่ผู้ใช้พิมพ์เองให้เป็นวันที่ไทยมาตรฐาน
    รองรับ '๑๕ ก.ค. ๒๕๖๙' | '15 ก.ค. 2569' | '15/7/2569' | '15-7-2026' | '๑๕/๗/๒๕๖๙'
    และ '2026-08-31' (รูปแบบที่ช่องปฏิทินของเบราว์เซอร์ส่งมา — ปีมาก่อน)"""
    raw = (raw or "").strip()
    if not raw:
        return ""
    if any(m in raw for m in THAI_MONTHS_ABBR):
        return to_thai_digits(raw)              # พิมพ์เป็นวันที่ไทยมาแล้ว ใส่ตรงๆ
    parts = [p for p in re.split(r"[/\-.\s]+", to_arabic_digits(raw)) if p]
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        # ช่องปฏิทิน (input type=date) ส่งมาเป็น ปี-เดือน-วัน ต้องสลับก่อน
        # ไม่งั้น '2026-08-31' จะถูกอ่านเป็นวันที่ ๒๐๒๖ แล้วแปลงไม่ออก
        if len(parts[0]) == 4 and int(parts[0]) > 31:
            parts = [parts[2], parts[1], parts[0]]
        d, m, y = int(parts[0]), int(parts[1]), int(parts[2])
        if 1 <= m <= 12 and 1 <= d <= 31:
            if y < 100: y += 2500               # พิมพ์ปีสองหลัก เช่น 69 → ๒๕๖๙
            elif y < 2400: y += 543             # พิมพ์เป็น ค.ศ. → แปลงเป็น พ.ศ.
            try:
                datetime(y - 543, m, d)         # มีวันนี้จริงไหม (กัน ๓๐ ก.พ.)
            except ValueError:
                return to_thai_digits(raw)      # ไม่มีจริง — คืนตามที่พิมพ์ ไม่เดาให้
            return to_thai_digits(f"{d} {THAI_MONTHS_ABBR[m-1]} {y}")
        # ตัวเลขไม่สมเหตุผล (เดือน ๑๓, วันที่ ๐/๓๒) — คืนตามที่พิมพ์มา
        # แปลงเลขเป็นไทยให้หมด จะได้ไม่ปนไทย/อารบิก อย่างที่ตัวแปลงเดิมทำ
        return to_thai_digits(raw)
    return format_scraped_date(raw)             # รูปแบบอื่น (เดือนเป็นตัวหนังสือ) ให้ตัวเดิมจัดการ

def get_thai_time_rounded():
    """เวลาลงรับแบบปัดเข้าครึ่งชั่วโมงที่ใกล้ที่สุด (ลงท้ายด้วย ๐๐ หรือ ๓๐ เท่านั้น)
    เช่น ๐๙:๑๔ → ๐๙:๐๐ | ๐๙:๒๐ → ๐๙:๓๐ | ๐๙:๕๐ → ๑๐:๐๐"""
    now = now_th()
    slot = (((now.hour * 60 + now.minute) + 15) // 30) * 30
    slot %= 24 * 60          # ถ้าเลย ๒๓:๔๕ แล้วปัดขึ้น ให้วนกลับเป็น ๐๐:๐๐
    return to_thai_digits(f"{slot // 60:02d}:{slot % 60:02d}")

def append_excel_registry(receipt_no_thai, doc_no, doc_date, sender, doc_title):
    """(ของเดิม) เขียนแถวทะเบียนโดยระบุเลขรับมาเอง — ใช้ตอนจองเลขไว้ก่อนแล้ว"""
    return _store().register_with_no(receipt_no_thai, doc_no, doc_date, sender, doc_title)


def append_excel_receipt_only(receipt_no_thai, doc_no="", doc_date="", sender="", doc_title="", receive_date=""):
    """(ของเดิม) แบบลงเฉพาะเลขรับ — ช่องที่ไม่ได้กรอกเว้นว่างไว้"""
    return _store().register_with_no(receipt_no_thai, doc_no, doc_date, sender, doc_title, receive_date)


def _store():
    import store
    return store.get_store()


def get_next_receipt_no():
    """เลขรับถัดไป (ดูเฉยๆ ยังไม่จอง)"""
    return _store().peek_receipt_no()


def register_document(doc_no="", doc_date="", sender="", doc_title="", receive_date=""):
    """จองเลขรับ + เขียนแถวทะเบียน ในจังหวะเดียวแบบกันชนกัน คืนเลขรับที่ได้"""
    return _store().register(doc_no, doc_date, sender, doc_title, receive_date)


def reserve_receipt_once(state, register_fn=register_document, **fields):
    """จองเลขรับครั้งเดียวต่อหนึ่งงาน แล้วนำเลขเดิมกลับมาใช้เมื่อ retry.

    ``state`` ต้องเป็น dict ที่อยู่ตลอดอายุของงานนั้น การบันทึกเลขลง state
    เกิดทันทีหลังที่ store ยืนยันว่าลงทะเบียนสำเร็จ ดังนั้นความผิดพลาดในขั้น
    สร้าง PDF ภายหลังจะไม่ทำให้การลองใหม่ไปกินเลขรับถัดไปอีกเลขหนึ่ง
    """
    reserved = state.get("reserved_receipt_no")
    if reserved:
        return reserved
    reserved = register_fn(**fields)
    state["reserved_receipt_no"] = reserved
    return reserved


def upload_to_imgbb(image_path):
    """อัปรูปขึ้น imgbb คืน URL — ไม่สำเร็จคืน None แต่ต้องบอกเหตุผลไว้ใน log ด้วย

    เดิมเขียน except เปล่าๆ แล้วคืน None เงียบสนิท พอรูปไม่ไปกับ LINE จึงไม่มี
    อะไรบอกเลยว่าเพราะอะไร (ที่เจอจริง: ลืมตั้ง SARABAN_IMGBB_API_KEY บนเซิร์ฟเวอร์
    ข้อความเข้ากลุ่มปกติแต่รูปหาย ไล่หาสาเหตุอยู่นานเพราะ log ว่างเปล่า)
    """
    if not IMGBB_API_KEY:
        print("อัปรูปขึ้น imgbb ไม่ได้: ยังไม่ได้ตั้งกุญแจ (ตัวแปรระบบ SARABAN_IMGBB_API_KEY)")
        return None
    try:
        with open(image_path, "rb") as img:
            res = requests.post("https://api.imgbb.com/1/upload",
                                data={"key": IMGBB_API_KEY}, files={"image": img}, timeout=60)
        d = res.json()
        if res.status_code != 200 or not d.get("success"):
            print(f"อัปรูปขึ้น imgbb ไม่สำเร็จ {res.status_code}: {str(d)[:200]}")
            return None
        return d["data"]["url"]
    except Exception as ex:
        print(f"อัปรูปขึ้น imgbb ไม่สำเร็จ: {type(ex).__name__}: {ex}")
        return None

LINE_MAX_IMAGES = 4    # ข้อความ ๑ + รูป ๔ = ๕ ชิ้น เต็มเพดานต่อการส่งหนึ่งครั้งของ LINE


def line_pages(last_page):
    """เลขหน้าที่จะส่งรูปเข้า LINE: หน้าแรกถึงหน้าที่ลงเกษียณ/ลายเซ็นไว้

    เกษียณหน้า ๒ ส่ง ๒ หน้า หน้า ๓ ส่ง ๓ หน้า คนในกลุ่มจะได้เห็นคำเกษียณด้วย
    ไม่ใช่เห็นแค่หน้าแรกที่มีตรายาง — ไกลกว่าเพดาน ๔ รูป ส่งหน้าแรก (ตรายาง)
    กับหน้าท้ายๆ จนถึงหน้าที่ลงเกษียณ (ใช้ทั้งหน้าเว็บและโปรแกรมบนคอม)
    """
    if last_page <= LINE_MAX_IMAGES:
        return list(range(1, last_page + 1))
    return [1] + list(range(last_page - LINE_MAX_IMAGES + 2, last_page + 1))


def page_order(total, blank_after=None):
    """ลำดับหน้าในไฟล์ PDF ที่บันทึก เป็นเลขหน้าเดิม 1..total (หน้ากระดาษเปล่า = total+1)

    หน้ากระดาษเปล่าที่วางคำเกษียณ แทรกต่อจากหน้าที่มีลายเซ็นผู้ส่ง (blank_after) ไม่ใช่ต่อท้ายเล่ม
    เดิมไปต่อหลังสิ่งที่ส่งมาด้วยทั้งหมด คำเกษียณเลยห่างลายเซ็นไปหลายหน้า
    blank_after=None = ไม่มีหน้ากระดาษเปล่า (ใช้ทั้งหน้าเว็บและโปรแกรมบนคอม)
    """
    order = list(range(1, total + 1))
    if blank_after is not None:
        order.insert(max(1, min(int(blank_after), total)), total + 1)
    return order


def auto_line_pages(used, order):
    """หน้าที่ส่ง LINE ถ้าไม่ได้เลือกเอง: หน้าแรกถึงหน้าสุดท้ายที่มีของวาง (line_pages) — ปกติคือถึงหน้าที่มี
    ลายเซ็นผู้ส่ง หน้าหลังจากนั้น (สิ่งที่ส่งมาด้วย หน้าที่ไฮไลท์ชื่อโรงเรียน) ผู้ใช้ติ๊กส่งเอง
    นับตามลำดับหน้าจริงในไฟล์ (page_order) — หน้ากระดาษเปล่าต่อจากหน้าลายเซ็นก็นับตรงนั้น"""
    last = max([order.index(n) + 1 for n in used if n in order] or [1])
    return [order[i - 1] for i in line_pages(last)]


def chosen_line_pages(chosen, total, has_blank, order=None):
    """หน้าที่ผู้ใช้เลือกส่งเข้า LINE บนหน้าจอ — เอาเฉพาะหน้าที่มีจริงในไฟล์ ไม่ซ้ำ เรียงตามหน้า
    ไม่เกินเพดานของ LINE (หน้ากระดาษเปล่า = total+1 มีเมื่อวางของไว้เท่านั้น)
    order = ลำดับหน้าจริงในไฟล์ (page_order) ไม่ส่งมาก็เรียงตามเลขหน้า
    ใช้ทั้งหน้าเว็บและโปรแกรมบนคอม"""
    valid = set(range(1, total + 1)) | ({total + 1} if has_blank else set())
    pages = {int(n) for n in chosen if str(n).isdigit() and int(n) in valid}
    order = order or sorted(valid)
    return sorted(pages, key=lambda n: order.index(n) if n in order else len(order) + n
                  )[:LINE_MAX_IMAGES]


def pages_with_items(item_spans, page_spans):
    """เลขหน้าจริงที่มีของวางทับอยู่ — สำหรับผืนตัวอย่างที่เรียงหน้าต่อกันลงมา (โปรแกรมบนคอม)

    item_spans: [(บนสุด, ความสูง)] ของตรายาง/กล่องคำเกษียณ
    page_spans: [(บนสุด, ความสูง, เลขหน้าจริง)] ของแต่ละหน้าบนผืน
    ชิ้นไหนคร่อมสองหน้า นับทั้งสองหน้า ชิ้นที่อยู่ในช่องว่างระหว่างหน้าไม่นับ
    """
    return {n for top, h in item_spans for y0, ph, n in page_spans
            if top < y0 + ph and top + h > y0}


def send_line_with_image(text, image_url=None):
    """ส่งข้อความ + รูป เข้ากลุ่ม LINE — image_url เป็น URL เดียว หรือรายการ URL ก็ได้

    LINE รับได้ไม่เกิน ๕ ชิ้นต่อการส่งหนึ่งครั้ง (ข้อความ ๑ + รูป ๔) ส่งรวดเดียว
    นับโควตาเป็นข้อความเดียว เท่ากับส่งรูปเดียว
    """
    headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {LINE_ACCESS_TOKEN}'}
    urls = image_url if isinstance(image_url, (list, tuple)) else [image_url]
    messages = ([{'type': 'text', 'text': text}] + [
        {'type': 'image', 'originalContentUrl': u, 'previewImageUrl': u} for u in urls if u])[:5]
    payload = {'to': LINE_GROUP_ID, 'messages': messages}
    try:
        r = requests.post('https://api.line.me/v2/bot/message/push', headers=headers, json=payload, timeout=30)
        if r.status_code != 200:
            print(f"LINE ส่งไม่สำเร็จ {r.status_code}: {r.text[:200]}")
            return False
        return True
    except Exception as ex:
        print(f"LINE ส่งไม่สำเร็จ: {ex}")
        return False

# ==========================================
# ๓. ฟังก์ชัน AI
# ==========================================
# รุ่นของ Gemini ที่ใช้อ่านหนังสือ — Google ปิดรุ่นเก่าเป็นระยะ ของเดิมเขียนตายตัวไว้ gemini-2.5-flash
# พอ Google เริ่มปิดรุ่นนั้น (ต.ค. ๒๕๖๙) ทุกเรื่องขึ้น "AI ผิดพลาด: ไม่พบโมเดล" จึงลองตามลำดับ
#   ๑. SARABAN_GEMINI_MODEL ถ้าตั้งไว้ (คั่นด้วย , ได้หลายรุ่น)
#   ๒. gemini-flash-latest — ชื่อกลางที่ Google ชี้ไปรุ่น Flash ล่าสุดให้เอง  ๓. gemini-2.5-flash
#   ๔. ถูกปิดหมดทุกตัว ถาม Google ว่าตอนนี้มีรุ่นไหนให้ใช้ แล้วเลือกรุ่น Flash ใหม่สุดเอง
GEMINI_MODELS = ("gemini-flash-latest", "gemini-2.5-flash")
_ai_model = None          # รุ่นที่ใช้ได้ล่าสุด เรื่องถัดไปลองตัวนี้ก่อน ไม่ต้องไล่ลองใหม่ทุกเรื่อง
AI_RETRY_WAIT = (3, 8)    # วินาทีที่รอก่อนลองซ้ำ ตอน Google บอกว่าไม่ว่าง (503 คนใช้เยอะ)
# รุ่นที่ไม่ได้ไว้อ่านเอกสารแล้วตอบเป็นข้อความ (ทำรูป เสียง คุยสด ฯลฯ) ไม่เลือกมาใช้
_NOT_FOR_READING = ("lite", "image", "tts", "audio", "live", "embed", "thinking", "exp",
                    "learnlm", "robotics", "computer", "native")


def ai_error_kind(e) -> str:
    """ชนิดความผิดพลาดจาก Gemini: gone (รุ่นถูกปิด) busy (ไม่ว่าง ลองใหม่ได้) quota auth location other

    ของเดิมเหมาว่าข้อความไหนมีคำว่า model คือ "ไม่พบโมเดล" ทั้งที่ 503
    "The model is overloaded" (คนใช้เยอะ รอแป๊บเดียวก็หาย) ก็มีคำนั้น
    """
    code = getattr(e, "code", None)
    status = str(getattr(e, "status", "") or "").upper()
    text = str(e).lower()
    if "location is not supported" in text:
        return "location"        # Google ไม่ให้ใช้ Gemini จากประเทศ/ที่ตั้งของเครื่องที่เรียก (400 FAILED_PRECONDITION)
    if "no longer available" in text or (
            "model" in text and ("not available" in text or "not supported" in text)):
        return "gone"
    by_code = {404: "gone", 429: "quota", 401: "auth", 403: "auth",
               500: "busy", 502: "busy", 503: "busy", 504: "busy"}
    if code in by_code:
        return by_code[code]
    by_status = {"NOT_FOUND": "gone", "RESOURCE_EXHAUSTED": "quota", "PERMISSION_DENIED": "auth",
                 "UNAUTHENTICATED": "auth", "UNAVAILABLE": "busy", "INTERNAL": "busy",
                 "DEADLINE_EXCEEDED": "busy"}
    if status in by_status:
        return by_status[status]
    if "not found" in text:
        return "gone"
    if "quota" in text or "resource_exhausted" in text or "rate limit" in text:
        return "quota"
    if "api key" in text or "api_key" in text or "permission" in text or "unauthenticated" in text:
        return "auth"
    if any(w in text for w in ("overloaded", "unavailable", "timed out", "timeout", "connection")):
        return "busy"
    return "other"


def _model_candidates() -> list:
    env = [m.strip() for m in os.environ.get("SARABAN_GEMINI_MODEL", "").split(",") if m.strip()]
    out = []
    for m in [_ai_model] + env + list(GEMINI_MODELS):
        if m and m not in out:
            out.append(m)
    return out


def _discover_models(ai) -> list:
    """ถาม Google ว่าตอนนี้มีรุ่นไหนให้ใช้ — ตระกูล Flash ที่ตอบเป็นข้อความได้ รุ่นจริงใหม่สุดก่อน รุ่นทดลองไว้ท้าย"""
    found = set()
    vertex = bool(getattr(ai, "vertexai", False))
    for m in ai.models.list():
        name = str(getattr(m, "name", "") or "").split("/")[-1]
        actions = getattr(m, "supported_actions", None) or []
        # Vertex ไม่บอก supported_actions ของรุ่นพื้นฐาน — ถือว่ารุ่น Flash ตอบข้อความได้
        if ("generateContent" in actions or (vertex and not actions)) and "flash" in name \
                and not any(x in name for x in _NOT_FOR_READING):
            found.add(name)

    def rank(name):                    # รุ่นจริงก่อนรุ่นทดลอง (ทดลองถูกถอนเร็วกว่า) แล้วใหม่สุดก่อน
        v = re.search(r"(\d+(?:\.\d+)?)", name)
        return ("preview" in name, -(float(v.group(1)) if v else 0.0), len(name), name)
    return sorted(found, key=rank)


def _ai_call(fn):
    """เรียก Google ซ้ำได้ตอนไม่ว่าง (503) — รอ AI_RETRY_WAIT แล้วลองใหม่ ยังไม่ว่างก็ส่งต่อให้คนเรียก"""
    for wait in AI_RETRY_WAIT + (None,):
        try:
            return fn()
        except Exception as e:
            if wait is None or ai_error_kind(e) != "busy":
                raise
            time.sleep(wait)


def _ai_generate(ai, contents):
    """ให้ Gemini อ่าน — รุ่นที่ถูกปิด/ไม่ว่าง/โควต้าหมด ข้ามไปลองรุ่นถัดไป (คนละรุ่นคนละโควต้าคนละคิว)
    ถูกปิดหมดทุกตัวก็ถาม Google ว่ามีรุ่นไหนเหลือ ส่วน API Key ผิดหรือไฟล์มีปัญหา ลองรุ่นอื่นก็ไม่หาย หยุดเลย"""
    global _ai_model
    queue_, tried, last, discovered = _model_candidates(), set(), None, False
    while True:
        if not queue_:
            if discovered or last is None or ai_error_kind(last) != "gone":
                raise last
            discovered = True
            try:
                found = _discover_models(ai)
                print(f"AI หารุ่นที่ยังเปิดอยู่: {', '.join(found) or '(ไม่เจอรุ่น Flash)'}", flush=True)
                queue_ = [m for m in found if m not in tried][:4]
            except Exception as e:
                print(f"AI ถามรายชื่อรุ่นไม่สำเร็จ: {type(e).__name__}: {str(e)[:300]}", flush=True)
                raise last
            if not queue_:
                raise last
        model = queue_.pop(0)
        if model in tried:
            continue
        tried.add(model)
        try:
            response = _ai_call(lambda: ai.models.generate_content(model=model, contents=contents))
        except Exception as e:
            last = e
            if ai_error_kind(e) in ("auth", "location", "other"):
                raise
            continue
        if model != _ai_model:
            print(f"AI อ่านหนังสือด้วยรุ่น {model} ผ่าน {'Vertex AI' if getattr(ai, 'vertexai', False) else 'Gemini API'}",
                  flush=True)
        _ai_model = model
        return response


_AI_REASON = {
    "gone": "รุ่น AI ที่ใช้ถูก Google ปิดแล้ว และหารุ่นอื่นแทนไม่ได้ — ตั้ง SARABAN_GEMINI_MODEL เป็นรุ่นที่ยังเปิดอยู่",
    "busy": "AI ของ Google ไม่ว่าง (คนใช้เยอะ) — รอสักครู่แล้วให้ AI อ่านใหม่",
    "quota": "โควต้า/วงเงินของ Gemini หมด — ตรวจสอบที่ Google AI Studio/Cloud Billing",
    "auth": "API Key ไม่ถูกต้อง/ไม่มีสิทธิ์ — ตรวจสอบที่ ⚙️ ตั้งค่า",
    "location": "Google ไม่ให้ใช้ Gemini จากที่ตั้งของเซิร์ฟเวอร์ — ผูกบัญชีจ่ายเงิน (billing) ให้ API Key "
                "ที่ Google AI Studio หรือย้ายเซิร์ฟเวอร์ไปภูมิภาค Singapore",
}


def generate_kasien_text(pdf_path):
    try:
        ai = get_ai_client()
        if ai is None:
            raise RuntimeError("ยังไม่ได้ตั้ง API Key ของ Gemini")
        if getattr(ai, "vertexai", False):
            # Vertex ไม่มีที่ฝากไฟล์ (files.upload) แบบ Gemini API — ส่ง PDF ไปในคำขอเลย (หนังสือไม่กี่ MB)
            from google.genai import types as _gt
            with open(pdf_path, "rb") as f:
                sample_file = _gt.Part.from_bytes(data=f.read(), mime_type="application/pdf")
        else:
            sample_file = _ai_call(lambda: ai.files.upload(file=pdf_path))
        prompt = """
        อ่านหนังสือราชการฉบับนี้ แล้วทำหน้าที่เป็นผู้ช่วยธุรการโรงเรียน โดยต้องวิเคราะห์และสกัดข้อมูลดังนี้:
        
        บังคับให้ส่งคืนข้อความในรูปแบบ 9 บรรทัดเป๊ะๆ ดังนี้ (ไม่ต้องพิมพ์เว้นวรรคย่อหน้า และไม่ต้องมีคำอธิบายอื่นเพิ่ม):
        บรรทัดที่ 1: เรียน ผอ.โรงเรียนบ้านโพนทองประชาอุทิศ
        บรรทัดที่ 2: [สรุปใจความสำคัญของเอกสาร กระชับ อ่านรู้เรื่อง บังคับให้จบภายใน 1 บรรทัดเท่านั้น ***หากมีตัวเลขในบรรทัดนี้ ให้ใช้เลขไทย (๑, ๒, ๓) เท่านั้น***]
        บรรทัดที่ 3: [เลือกข้อความใดข้อความหนึ่งจาก 3 ตัวเลือกนี้เท่านั้น: "เพื่อโปรดทราบ" หรือ "เพื่อพิจารณาสั่งการ" หรือ "เพื่อพิจารณาอนุมัติ"]
        บรรทัดที่ 4: [ระบุตัวเลขหน้าของเอกสารที่มีลายเซ็นผู้ส่งหรือผู้อำนวยการเขตพื้นที่ฯ ตอบแค่ตัวเลข เช่น 1 หรือ 2]
        บรรทัดที่ 5: [สกัดเลขที่หนังสือ (ที่) เช่น ศธ 04137/123 ถ้าหาไม่พบให้ตอบ -]
        บรรทัดที่ 6: [สกัดเรื่องของหนังสือ ถ้าหาไม่พบให้ตอบ -]
        บรรทัดที่ 7: [สกัดวันที่ลงในหนังสือ เช่น 15 มกราคม 2567 ถ้าหาไม่พบให้ตอบ -]
        บรรทัดที่ 8: [สกัดชื่อหน่วยงานผู้ส่ง/จากใคร เช่น สพป.สกลนคร เขต 1 ถ้าหาไม่พบให้ตอบ -]
        บรรทัดที่ 9: [สกัดบรรทัด "เรียน" ของหนังสือต้นฉบับว่าส่งถึงใคร — ตอบเฉพาะข้อความผู้รับ ไม่ต้องมีคำว่า "เรียน" เช่น "ผู้อำนวยการโรงเรียนในสังกัดทุกแห่ง" หรือ "ผู้อำนวยการโรงเรียนในสังกัด (โรงเรียนมาตรฐานสากล)" หรือ "ผู้อำนวยการโรงเรียนในโครงการพระราชดำริฯ ทั้ง 27 โรงเรียน" ถ้าหาไม่พบให้ตอบ -]
        """
        response = _ai_generate(ai, [sample_file, prompt])
        lines = [line.strip() for line in response.text.strip().split('\n') if line.strip()]
        
        sig_page = 1
        ai_no, ai_title, ai_date, ai_sender, ai_recipient = "-", "-", "-", "-", "-"
        if len(lines) >= 8:
            try: sig_page = int(re.search(r'\d+', lines[3]).group())
            except: pass

            def clean_ai_line(txt):
                return re.sub(r'^บรรทัดที่ \d+:\s*', '', txt).replace('[', '').replace(']', '').strip()

            ai_no = clean_ai_line(lines[4])
            ai_title = clean_ai_line(lines[5])
            ai_date = clean_ai_line(lines[6])
            ai_sender = clean_ai_line(lines[7])
            if len(lines) >= 9:
                ai_recipient = clean_ai_line(lines[8])

            text_out = "\n".join([clean_ai_line(l) for l in lines[:3]])
        else:
            text_out = "\n".join(lines[:3]) if len(lines) >= 3 else response.text.strip()

        for phrase in ["เพื่อโปรดทราบ", "เพื่อพิจารณาสั่งการ", "เพื่อพิจารณาอนุมัติ"]:
            if phrase in text_out:
                text_out = text_out.split(phrase)[0].strip() + "\n" + phrase
                break

        return to_thai_digits(text_out), sig_page, ai_no, ai_title, ai_date, ai_sender, ai_recipient
    except Exception as e:
        # บันทึก error เต็ม (traceback) ลงไฟล์ ai_error.log เพื่อตรวจสาเหตุได้ภายหลัง
        try:
            import traceback
            with open(_w("ai_error.log"), "a", encoding="utf-8") as logf:
                logf.write("\n[" + now_th().strftime("%Y-%m-%d %H:%M:%S") + "]\n")
                logf.write(traceback.format_exc())
        except Exception:
            pass
        # ข้อความเต็มขึ้นใน log ของ Render ด้วย (ai_error.log อยู่ในเครื่อง เปิดดูจากข้างนอกไม่ได้)
        via = "Vertex AI" if vertex_api_key() else "Gemini API"
        print(f"AI อ่านหนังสือไม่สำเร็จ [{via}] ({ai_error_kind(e)}) {type(e).__name__}: "
              + str(e).replace("\n", " ")[:400], flush=True)
        reason = _AI_REASON.get(ai_error_kind(e)) or str(e).replace("\n", " ")[:90]
        return (f"เรียน ผอ.โรงเรียนบ้านโพนทองประชาอุทิศ\n({AI_FAILED} {reason})\nเพื่อโปรดทราบ",
                1, "-", "-", "-", "-", "-")


AI_FAILED = "AI ผิดพลาด:"      # ขึ้นต้นบรรทัดสองของคำเกษียณตอน AI อ่านไม่สำเร็จ (หน้าจัดเอกสารดูคำนี้)

# =====================================================================
# ๓.๑ ตรวจบรรทัด "เรียน" ในเครื่อง (ไม่ใช้ AI) เพื่อคัดกรองก่อนลงรับ
# =====================================================================
def extract_recipient_line(pdf_path):
    """ดึงบรรทัด 'เรียน...' จากหน้าแรกของ PDF ด้วย text layer (ไม่เรียก AI)
    คืนค่าเป็นข้อความบรรทัดเรียน หรือ None ถ้าอ่านไม่ได้ (เช่น เป็นรูปสแกน)"""
    try:
        reader = PdfReader(pdf_path)
        text = reader.pages[0].extract_text() or ""
    except Exception:
        return None
    if not text.strip():
        return None
    # หาบรรทัดที่ขึ้นต้นด้วย "เรียน"
    for line in text.split('\n'):
        s = line.strip()
        if s.startswith("เรียน"):
            return s
    # เผื่อ extract_text รวมเป็นบรรทัดเดียว ใช้ regex ดึงช่วงหลัง "เรียน"
    m = re.search(r'เรียน[ \t]*([^\n]+)', text)
    if m:
        return "เรียน " + m.group(1).strip()
    return None

# คำที่บ่งบอกว่าเป็น "กลุ่มโรงเรียนเฉพาะ" แม้จะมีคำว่า ในสังกัด/ทุกแห่ง ก็ต้องตรวจก่อน
# (เพิ่ม/แก้รายการนี้ได้ตามที่เจอบ่อย)
SPECIFIC_GROUP_KEYWORDS = (
    "ขยายโอกาส",        # โรงเรียนขยายโอกาสทางการศึกษา
    "มาตรฐานสากล",      # โรงเรียนมาตรฐานสากล
    "คุณภาพ",           # โรงเรียนคุณภาพ
    "พระราชดำริ",       # โครงการพระราชดำริ
    "โครงการ",          # ในโครงการ...
    "ขนาดเล็ก",         # โรงเรียนขนาดเล็ก
    "ขนาดใหญ่",
    "อนุบาลประจำ",
)

def classify_recipient(recipient_line):
    """จัดประเภทผู้รับจากบรรทัด 'เรียน'
       'auto'    = เรียนถึงทุกหน่วยในสังกัด → ลงรับอัตโนมัติ
       'check'   = มีรายชื่อแนบท้าย/ผู้รับเฉพาะ/กลุ่มเฉพาะ/อื่นๆ → ต้องให้ผู้ใช้ตรวจ
       'unknown' = อ่านบรรทัดเรียนไม่ได้ (อาจเป็นรูปสแกน) → ต้องให้ผู้ใช้ตรวจ"""
    if not recipient_line:
        return 'unknown'
    txt = recipient_line.replace(" ", "")
    # ๑) มี "รายชื่อ...แนบท้าย" = เฉพาะบางหน่วย → ต้องตรวจ (เช็คก่อนเสมอ)
    if ("แนบท้าย" in txt) or ("รายชื่อ" in txt and "แนบ" in txt):
        return 'check'
    # ๒) มีวงเล็บกำกับกลุ่มผู้รับ เช่น (โรงเรียนมาตรฐานสากล), (โรงเรียนคุณภาพ)
    #    = เจาะจงเฉพาะบางกลุ่ม → ต้องตรวจ   (ยกเว้นวงเล็บที่บอกว่า "ทุก..." = ทุกแห่ง)
    m = re.search(r'\(([^)]*)\)', txt)
    if m and ("ทุก" not in m.group(1)):
        return 'check'
    # ๓) มีคำบ่งชี้ "กลุ่มโรงเรียนเฉพาะ" เช่น ขยายโอกาส/มาตรฐานสากล/คุณภาพ → ต้องตรวจ
    #    แม้จะลงท้ายด้วย "ในสังกัดทุกแห่ง" ก็ตาม
    if any(k in txt for k in SPECIFIC_GROUP_KEYWORDS):
        return 'check'
    # ๔) เรียนถึงทุกหน่วยในสังกัด → ลงรับอัตโนมัติ
    #    รองรับหลายสำนวน เช่น "ในสังกัด", "ในสังกัดทุกแห่ง", "ทุกโรงเรียนในสังกัด", "ทุกแห่ง"
    if ("ในสังกัด" in txt) or ("ทุกโรงเรียน" in txt) or ("ทุกแห่ง" in txt):
        return 'auto'
    return 'check'


# PyMuPDF ใช้พร้อมกันหลายเธรดไม่ได้ (เอกสารของ PyMuPDF บอกไว้) ทุกจุดที่เรนเดอร์ต้องผ่านล็อกนี้
PDF_LOCK = threading.Lock()


def release_pdf_cache():
    """คืนแรมที่ PyMuPDF เก็บภาพที่ถอดรหัสแล้วไว้ในแคช — เรียกในล็อก PDF_LOCK หลังปิดเอกสาร

    ปิดเอกสารแล้วของในแคชก็ยังค้างอยู่ และเอาไปใช้กับเอกสารที่เปิดใหม่ไม่ได้ด้วย
    เรนเดอร์เอกสาร ๒๐ หน้าแล้วค้างไว้ราว ๒๐๐ MB (เครื่องฟรีบน Render มีแค่ 512 MB)
    """
    import pymupdf
    pymupdf.TOOLS.store_shrink(100)


def render_pdf_page(pdf_path, page_number=1, dpi=PDF_RENDER_DPI):
    """เรนเดอร์หน้า PDF เป็น PIL Image ด้วย PyMuPDF โดยไม่ต้องติดตั้ง Poppler.

    ``page_number`` เริ่มนับจาก 1 ให้ตรงกับเลขหน้าที่ผู้ใช้และ AI เห็น
    ส่วน ``dpi`` ระบุชัดเจนเพื่อรักษาขนาดกระดาษเมื่อบันทึกกลับเป็น PDF
    """
    if page_number < 1:
        raise ValueError("page_number must start at 1")
    if dpi <= 0:
        raise ValueError("dpi must be greater than zero")

    import pymupdf

    with PDF_LOCK:
        document = pymupdf.open(pdf_path)
        try:
            if page_number > document.page_count:
                raise IndexError(
                    f"PDF has {document.page_count} page(s); page {page_number} was requested")
            page = document.load_page(page_number - 1)
            pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
            return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        finally:
            document.close()
            release_pdf_cache()


def combine_attachments(main_pdf, extras, dest):
    """รวมไฟล์แนบทุกไฟล์ของหนังสือเรื่องเดียวกันเป็นเล่มเดียว: หนังสือนำ (ไฟล์แรก) ตามด้วยไฟล์แนบ
    ตามลำดับบนเว็บ สพป. — หน้าจอจะได้เห็นทุกหน้า และไฟล์ที่บันทึกมีสิ่งที่ส่งมาด้วยครบ

    PDF ต่อหน้าเดิมทั้งหน้า (ตัวหนังสือในไฟล์ยังค้น/ไฮไลท์ได้) รูป JPG/PNG วางเป็นหน้า A4
    ไฟล์ที่เปิดไม่ได้ (เสีย/ติดรหัส) ข้ามไป ยังมีลิงก์ในข้อความ LINE
    คืนจำนวนหน้าของหนังสือนำ — AI อ่านแค่ส่วนนี้เหมือนเดิม (ดู pdf_head)
    """
    import pymupdf
    part = dest + ".part"
    with PDF_LOCK:
        out = pymupdf.open(main_pdf)
        try:
            main_pages = out.page_count
            for path in extras:
                try:
                    with pymupdf.open(path) as src:
                        if src.needs_pass:
                            raise ValueError("ไฟล์ติดรหัสผ่าน")
                        if src.is_pdf:
                            out.insert_pdf(src)
                            continue
                        size = src[0].rect                     # รูปภาพ: วางให้พอดีหน้า A4 แนวเดียวกับรูป
                    w, h = (842, 595) if size.width > size.height else (595, 842)
                    page = out.new_page(width=w, height=h)
                    page.insert_image(page.rect + (18, 18, -18, -18), filename=path)
                except Exception as e:
                    print(f"รวมไฟล์แนบไม่ได้ ข้ามไป ({os.path.basename(path)}): {type(e).__name__}: {e}")
            out.save(part, garbage=1, deflate=True)
        finally:
            out.close()
            release_pdf_cache()
    os.replace(part, dest)
    return main_pages


def page_sizes(pdf_path, dpi=PDF_RENDER_DPI):
    """ขนาดภาพของทุกหน้า {เลขหน้า: (กว้าง, สูง)} ที่ dpi นี้ — ไม่ต้องเรนเดอร์ (หน้าที่ตั้งหมุนไว้ก็กลับด้านให้)"""
    import pymupdf
    zoom = dpi / 72.0
    with PDF_LOCK:
        doc = pymupdf.open(pdf_path)
        try:
            return {i + 1: (round(p.rect.width * zoom), round(p.rect.height * zoom))
                    for i, p in enumerate(doc)}
        finally:
            doc.close()
            release_pdf_cache()


def pdf_head(pdf_path, pages, dest):
    """สำเนาเฉพาะ pages หน้าแรก (หนังสือนำที่ไฟล์แนบต่อท้ายไว้) ไว้ให้ AI อ่าน — คืนที่อยู่ไฟล์
    ไม่มีไฟล์แนบต่อท้าย (หรือไม่รู้จำนวนหน้า) คืนไฟล์เดิมเลย ไม่ต้องสำเนา"""
    import pymupdf
    with PDF_LOCK:
        doc = pymupdf.open(pdf_path)
        try:
            if not pages or pages >= doc.page_count:
                return pdf_path
            doc.select(range(int(pages)))
            doc.save(dest, garbage=1, deflate=True)
        finally:
            doc.close()
            release_pdf_cache()
    return dest


def save_image_as_pdf(pil_image, output_path, dpi=PDF_RENDER_DPI):
    """บันทึกภาพเป็น PDF โดยรักษาสเกลพิกเซลตาม DPI ที่ระบุ."""
    if dpi <= 0:
        raise ValueError("dpi must be greater than zero")
    pil_image.convert("RGB").save(output_path, "PDF", resolution=float(dpi))


def image_to_a4_pdf(src, dest, dpi=PDF_RENDER_DPI):
    """รูปที่นำเข้า (JPG/PNG) -> PDF หน้า A4 หน้าเดียว คืน dest

    ตรายางกับคำเกษียณวาดขนาดจริงบนกระดาษ A4 (ตัวอักษร ๔๖ จุดที่ 200 DPI) — เดิมรูปกลายเป็นหน้ากระดาษ
    ใหญ่ตามจำนวนจุดของรูป รูปจากกล้องมือถือกว้าง ๓๐๒๔ จุดได้หน้ากว้าง ๓๘ ซม. ตรายาง/คำเกษียณเลยเล็กจิ๋ว
    (โปรแกรมบนคอมเซฟที่ 72 DPI หน้ากว้างเป็นเมตร) รูปเล็กกลับกัน ตัวโตล้นหน้า
    รูปตั้งได้ A4 แนวตั้ง รูปนอนได้ A4 แนวนอน ย่อ/ขยายเต็มหน้าโดยไม่บิดสัดส่วน วางกลางหน้า ที่เหลือ
    (และส่วนที่โปร่งใส) เป็นกระดาษขาว — รูปจากกล้องที่เก็บตะแคงแล้วบอกทิศไว้ใน EXIF หมุนให้ตั้งก่อน
    ไม่งั้นได้หน้าแนวนอนที่ตัวหนังสือนอน
    """
    from PIL import ImageOps
    a4_w, a4_h = (round(mm / 25.4 * dpi) for mm in (210, 297))      # ๑๖๕๔ x ๒๓๓๙ จุดที่ 200 DPI
    with Image.open(src) as img:
        turned = img.getexif().get(0x0112, 1) in (5, 6, 7, 8)       # EXIF Orientation: หมุน ๙๐° ตอนแสดง
        w0, h0 = (img.height, img.width) if turned else img.size
        page_w, page_h = (a4_h, a4_w) if w0 > h0 else (a4_w, a4_h)
        scale = min(page_w / w0, page_h / h0)
        w, h = max(1, round(w0 * scale)), max(1, round(h0 * scale))
        size = (h, w) if turned else (w, h)                          # ขนาดก่อนหมุนตาม EXIF
        img.draft("RGB", size)            # JPEG ใหญ่ถอดรหัสแบบย่อมาเลย ไม่กินแรมเต็มรูป
        alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
        if img.mode not in ("RGB", "RGBA", "L", "LA"):              # พาเลต/ขาวดำ ๑ บิต/CMYK แปลงก่อนย่อ
            img = img.convert("RGBA" if alpha else "RGB")
        # ย่อก่อนแล้วค่อยหมุนรูปเล็ก ไม่ต้องสำเนารูปเต็มขนาด (เครื่องฟรีบน Render มีแรม 512 MB)
        img = img.resize(size, Image.LANCZOS)
    img = ImageOps.exif_transpose(img).convert("RGBA" if alpha else "RGB")
    page = Image.new("RGB", (page_w, page_h), "white")
    page.paste(img, ((page_w - w) // 2, (page_h - h) // 2), img if alpha else None)
    page.save(dest, "PDF", resolution=float(dpi))
    return dest

# =====================================================================
# ๔. ระบบสแกนอัจฉริยะ (Auto-Scan Functions)
# =====================================================================
def find_stamp_pos(pil_img, stamp_w, stamp_h):
    gray = pil_img.convert('L')
    W, H = gray.size
    # ระยะห่างจากขอบขวา: เพิ่มขึ้นเล็กน้อยเพื่อขยับตรายางมาทางซ้าย
    # กันกรอบลงเลขรับตกขอบกระดาษเวลาปริ้น
    RIGHT_MARGIN = 70
    threshold = (stamp_w * stamp_h) * 0.005
    for y in range(20, min(300, H), 20):
        for x in range(W - stamp_w - RIGHT_MARGIN, int(W * 0.5), -40):
            box = (x, y, x + stamp_w, y + stamp_h)
            try:
                region = gray.crop(box)
                dark = 0
                for p in region.getdata():
                    if p < 200:
                        dark += 1
                        if dark >= threshold:
                            break       # บริเวณนี้มีตัวอักษรเยอะ ข้ามไปจุดถัดไป
                else:
                    return x, y          # วนจบโดยไม่ทะลุ threshold = บริเวณว่างพอ
            except: pass
    return W - stamp_w - RIGHT_MARGIN, 20

# --- ที่วางคำเกษียณ: ชิดลายเซ็นผู้ส่ง ขนาดเท่าที่ตั้งไว้ ---
# เดิมดูแค่แถบซ้ายกว้าง ๔๒% ของหน้า ไม่มีช่องสูงพอเมื่อไหร่ หน้าเว็บโยนคำเกษียณไปหน้ากระดาษเปล่า
# ท้ายเล่ม (หลังสิ่งที่ส่งมาด้วยทั้งหมด) ห่างลายเซ็นไปหลายหน้า แต่บางทีก็นับว่าว่างทั้งที่ทับ
# "ขอแสดงความนับถือ" กับลายเซ็นอยู่ครึ่งตัว เพราะไม่นับตัวหนังสือที่ล้นเข้ามาไม่ถึง ๖ จุด
# ตอนนี้หาได้ทั้งหน้า เอาที่ว่างจริงที่ชิดลายเซ็นที่สุด — ไม่ย่อตัวอักษร ไม่บีบกล่อง (ผู้ใช้ขอ ๑๐๐%
# เหมือนเดิม) ข้างลายเซ็นไม่มีที่ว่างก็ยังวางข้างลายเซ็น ทับตัวหนังสือบ้างได้ ผู้ใช้ลากย้ายเอง
# ดีกว่าไปไกลหรือไปหน้ากระดาษเปล่า
OVERLAP_CM = 3.0                       # ทับตัวหนังสือ = เหมือนห่างลายเซ็นเพิ่ม ๓ ซม. (ที่ว่างไกลกว่านั้นไม่เอา)
INK_CELLS_PER_CM = 100                 # ทับหมึกเพิ่มทุก ๑ ตร.ซม. = ห่างเพิ่ม ๑ ซม. (ทับน้อยดีกว่าทับมาก)
CROWD_CM = 0.5                         # ไม่ทับแต่ชิดตัวหนังสือไม่ถึง ๓ มม. = ห่างเพิ่มครึ่งเซนต์
NEAR_TIE_CM = 0.5                      # ใกล้พอๆ กัน (ต่างไม่ถึงครึ่งเซนต์) เอาที่ชิดซ้าย แล้วที่สูงกว่า
_CELL = 8                              # ตารางหมึกช่องละ ๘ จุด (๑ มม. ที่ 200 DPI)


def _ink_grid(pil_img):
    """ตารางหมึกของหน้า ช่องละ _CELL จุด: 1 = มีหมึก (ตัวหนังสือ เส้น ลายเซ็น ตราประทับ)

    เข้มกว่า 180 นับเป็นหมึก (ลายน้ำ/พื้นเทาอ่อนของงานสแกนไม่นับ) และต้องมีอย่างน้อย ๓ จุด
    ใน ๖๔ จุดของช่อง จุดฝุ่นจุดเดียวจากเครื่องสแกนจะได้ไม่ทำให้ทั้งแถบใช้ไม่ได้
    คืน (ตาราง 1/0 เรียงทีละแถว, จำนวนช่องตามกว้าง, ตามสูง)
    """
    gray = pil_img.convert('L')
    gw, gh = gray.width // _CELL, gray.height // _CELL
    ink = gray.crop((0, 0, gw * _CELL, gh * _CELL)).point(lambda p: 255 if p < 180 else 0)
    return [1 if v >= 12 else 0 for v in ink.reduce(_CELL).tobytes()], gw, gh


def _ink_counter(grid, gw, gh):
    """ตารางผลรวมสะสม — คืนฟังก์ชันนับช่องหมึกในสี่เหลี่ยม (ซ้าย, บน, ขวา, ล่าง) ได้ในครั้งเดียว"""
    w1 = gw + 1
    s = [0] * (w1 * (gh + 1))
    for r in range(gh):
        acc, above, here = 0, r * w1, (r + 1) * w1
        for c in range(gw):
            acc += grid[r * gw + c]
            s[here + c + 1] = s[above + c + 1] + acc
    return lambda c0, r0, c1, r1: s[r1 * w1 + c1] - s[r0 * w1 + c1] - s[r1 * w1 + c0] + s[r0 * w1 + c0]


def _text_lines(grid, gw, r_from, r_to):
    """บรรทัดที่มีหมึกในแถว [r_from, r_to) — [(แถวบน, แถวล่าง, ซ้ายสุด, ขวาสุด)] หน่วยช่อง
    (ล่าง/ขวาไม่นับรวม) ไม่ดูขอบกระดาษ ๔% เผื่อเงาขอบกระดาษจากเครื่องสแกน"""
    edge = gw // 25
    lines, cur = [], None
    for r in range(r_from, r_to):
        row = grid[r * gw + edge:(r + 1) * gw - edge]
        if sum(row) >= 2:
            x0, x1 = edge + row.index(1), edge + len(row) - row[::-1].index(1)
            cur = [cur[0], r + 1, min(cur[2], x0), max(cur[3], x1)] if cur else [r, r + 1, x0, x1]
        elif cur:
            lines.append(tuple(cur))
            cur = None
    if cur:
        lines.append(tuple(cur))
    return lines


def _signature_block(lines, gw, cell_cm):
    """กรอบลายเซ็นผู้ส่ง (ซ้าย, บน, ขวา, ล่าง) หน่วยช่อง หรือ None ถ้าหาไม่เจอ

    ตามระเบียบงานสารบรรณ คำลงท้าย ลายมือชื่อ และชื่อเต็มในวงเล็บ เริ่มราวกึ่งกลางหน้า ส่วนเนื้อความ
    กับส่วนราชการเจ้าของเรื่องชิดซ้าย จึงเอากลุ่มบรรทัดที่เริ่มเลยกึ่งกลางกลุ่มล่างสุด (ช่องลายเซ็น
    เว้นว่างได้ถึง ๒.๕ ซม.) แล้วต่อด้วยบรรทัดตำแหน่งที่จัดกึ่งกลางไว้ใต้ชื่อ
    cell_cm = จำนวนช่องต่อ ๑ ซม.
    """
    shifted = [i for i, ln in enumerate(lines) if ln[2] >= gw * 0.40]
    if not shifted:
        return None
    top = end = shifted[-1]
    while (top > 0 and lines[top - 1][2] >= gw * 0.40
           and lines[top][0] - lines[top - 1][1] <= 2.5 * cell_cm):
        top -= 1
    mid = (min(ln[2] for ln in lines[top:end + 1]) + max(ln[3] for ln in lines[top:end + 1])) / 2
    while (end + 1 < len(lines) and lines[end + 1][0] - lines[end][1] <= 1.2 * cell_cm
           and abs((lines[end + 1][2] + lines[end + 1][3]) / 2 - mid) <= 2.5 * cell_cm):
        end += 1
    block = lines[top:end + 1]
    return (min(ln[2] for ln in block), block[0][0], max(ln[3] for ln in block), block[-1][1])


def _page_ink(page_img, avoid=()):
    """ตารางหมึกของหน้า + ตัวนับ — ของที่วางไว้แล้ว (avoid) ถือเป็นหมึกด้วย"""
    if avoid:
        page_img = page_img.convert('RGB')
        draw = ImageDraw.Draw(page_img)
        for box in avoid:
            draw.rectangle([int(v) for v in box], fill="black")
    grid, gw, gh = _ink_grid(page_img)
    return grid, gw, gh, _ink_counter(grid, gw, gh)


def _footprint(text, size, wrap, indent_pct, bg, border, below, base_w, dpi):
    """ภาพคำเกษียณ, ขอบหมึก และขอบทั้งแผ่น (ซ้าย บน ขวา ล่าง) เทียบมุมซ้ายบนของภาพ

    below = (กว้าง, สูง) ลายเซ็นผู้ลงรับกึ่งกลางใต้กล่อง ห่าง ๒ มม. แบบเดียวกับปุ่มแทรกลายเซ็น
    นับรวมเป็นหมึกด้วย / ขอบหมึกเป็น None ถ้าไม่มีข้อความ"""
    img = render_transparent_kasien(text, max(10, int(base_w * 0.42 * wrap / 100.0)),
                                    size, indent_pct, bg, border)
    ink = img.getchannel('A').getbbox()
    if not ink:
        return img, None, None
    ink, whole = list(ink), [0, 0, img.width, img.height]   # ทั้งแผ่นรวมขอบใส ต้องอยู่ในกระดาษ
    if below:
        bw, bh = int(below[0]), int(below[1])
        sx, sy = (img.width - bw) // 2, img.height + round(0.2 * dpi / 2.54)
        ink = [min(ink[0], sx), ink[1], max(ink[2], sx + bw), sy + bh]
        whole = [min(0, sx), 0, max(img.width, sx + bw), sy + bh]
    return img, ink, whole


def kasien_clear_at(page_img, text, x, y, *, indent_pct=100, size_pct=100, wrap_pct=100,
                    bg=False, border=False, below=None, avoid=(), base_w=None,
                    dpi=PDF_RENDER_DPI):
    """คำเกษียณ (กับลายเซ็นใต้กล่อง ถ้ามี) ที่มุมซ้ายบน x, y ไม่ทับหมึกบนหน้าและของที่วางไว้แล้ว
    และอยู่ในกระดาษทั้งหมด — ไว้ดูว่าที่เดิมใช้ต่อได้ไหม ก่อนจะย้ายไปหาที่ใหม่"""
    W, H = page_img.size
    x, y = int(x), int(y)
    _, ink, whole = _footprint(text, size_pct, wrap_pct, indent_pct, bg, border, below,
                               base_w or W, dpi)
    if ink is None:
        return True
    if x + whole[0] < 0 or y + whole[1] < 0 or x + whole[2] > W or y + whole[3] > H:
        return False
    _, gw, gh, inked = _page_ink(page_img, avoid)
    c0, r0 = max(0, (x + ink[0]) // _CELL), max(0, (y + ink[1]) // _CELL)
    c1, r1 = min(gw, -(-(x + ink[2]) // _CELL)), min(gh, -(-(y + ink[3]) // _CELL))
    return inked(c0, r0, c1, r1) <= 2 + (c1 - c0) * (r1 - r0) // 1000


def place_kasien(page_img, text, *, indent_pct=100, size_pct=100, wrap_pct=100, bg=False,
                 border=False, below=None, avoid=(), first_page=False, base_w=None,
                 dpi=PDF_RENDER_DPI):
    """หาที่วางคำเกษียณบนหน้าที่มีลายเซ็นผู้ส่ง: ชิดลายเซ็นที่สุด ขนาดและความกว้างตามที่ตั้งไว้

    ไม่ย่อตัวอักษร ไม่บีบ/ขยายกล่อง (ผู้ใช้ขอ ๑๐๐% เหมือนเดิม) — เอาที่ว่างจริง (ไม่ทับหมึก)
    ที่ใกล้ลายเซ็นที่สุด แต่ถ้าที่ว่างอยู่ไกลกว่าที่ติดลายเซ็นเกิน OVERLAP_CM ก็วางติดลายเซ็น
    ตรงที่ทับตัวหนังสือน้อยที่สุดแทน ผู้ใช้ลากย้ายเอง (ดีกว่าไปไกล หรือไปหน้ากระดาษเปล่า)
    below = (กว้าง, สูง) ลายเซ็นผู้ลงรับที่วางกึ่งกลางใต้กล่อง ห่าง ๒ มม. นับเป็นส่วนหนึ่งของกล่อง
    avoid = [(ซ้าย, บน, ขวา, ล่าง)] ของที่วางไว้แล้วบนหน้านี้ (ตรายาง กล่องอื่น) นับเป็นหมึก
    first_page = หน้าแรก (ครึ่งบนเป็นหัวหนังสือกับตรายางเลขรับ ไม่วางตรงนั้น)
    base_w = ความกว้างที่ใช้คิดความกว้างกล่อง (๔๒% แบบเดียวกับตอนวาดจริง) ไม่ส่งมา = กว้างของหน้านี้

    คืน (x, y, ขนาด%, ความกว้าง%) เสมอ — x, y = พิกเซลมุมซ้ายบนของภาพคำเกษียณบนหน้านี้
    ขนาด/ความกว้างคือค่าที่ส่งมา (ทับตัวหนังสือหรือเปล่า ถามต่อได้ที่ kasien_clear_at)
    """
    W, H = page_img.size
    base_w = base_w or W
    cell_cm = dpi / 2.54 / _CELL
    size = max(20, min(300, int(size_pct)))
    wrap = max(30, min(250, int(wrap_pct)))
    grid, gw, gh, inked = _page_ink(page_img, avoid)
    r_top, r_bot = int(gh * (0.40 if first_page else 0.15)), int(gh * 0.96)
    # ซ้ายเว้นที่เจาะรู/เย็บแฟ้ม ขวาเว้นขอบที่เครื่องพิมพ์พิมพ์ไม่ถึง (เท่าตรายาง)
    c_left, c_right = int(gw * 0.08), (W - 70) // _CELL
    _, ink, whole = _footprint(text, size, wrap, indent_pct, bg, border, below, base_w, dpi)
    if ink is None:                       # ไม่มีข้อความ วางตรงไหนก็ได้
        return c_left * _CELL, r_top * _CELL, size, wrap
    # ต่ำกว่า ๙๓% เป็นท้ายกระดาษ (คำขวัญ ที่อยู่เว็บ) ไม่ใช่ลายเซ็น
    lines = _text_lines(grid, gw, r_top, int(gh * 0.93))
    sig = _signature_block(lines, gw, cell_cm)
    if sig is None and lines:             # หาลายเซ็นไม่เจอ ก็ให้ชิดท้ายเนื้อความไว้
        sig = (lines[-1][2], lines[-1][0], lines[-1][3], lines[-1][1])
    clear = max(1, round(0.3 * cell_cm))  # ห่างหมึกบนหน้ารอบด้านราว ๓ มม.
    iw, ih = -(-(ink[2] - ink[0]) // _CELL), -(-(ink[3] - ink[1]) // _CELL)  # ปัดขึ้น
    cw, ch = iw + 2 * clear, ih + 2 * clear
    tol = 2 + cw * ch // 1000             # ยอมจุดเปื้อนไม่กี่ช่อง (งานสแกน)
    # ภาพทั้งแผ่นต้องอยู่ในกระดาษ ไม่งั้นตอนวางจริงถูกดันเข้ามาจนคลาดจากที่หาไว้
    c_min = max(c_left, -(-(ink[0] - whole[0]) // _CELL) - clear)
    c_max = max(c_min, min(c_right - cw, (W - whole[2] + ink[0]) // _CELL - clear))
    r_max = max(r_top, min(r_bot - ch, (H - whole[3] + ink[1]) // _CELL - clear))

    low, near = None, []
    for r0 in range(r_top, r_max + 1, 2):
        for c0 in range(c_min, c_max + 1, 2):
            kx, ky = c0 + clear, r0 + clear
            cost = 0.0
            if sig:
                dx = max(0, sig[0] - (kx + iw), kx - sig[2])
                dy = max(0, sig[1] - (ky + ih), ky - sig[3])
                cost = math.hypot(dx, dy) / cell_cm
            hit = inked(kx, ky, kx + iw, ky + ih)
            if hit > 2 + iw * ih // 1000:        # ทับตัวหนังสือ — ยิ่งทับมากยิ่งไม่เอา
                cost += OVERLAP_CM + hit / INK_CELLS_PER_CM
            elif inked(c0, r0, c0 + cw, r0 + ch) > tol:
                cost += CROWD_CM               # ไม่ทับ แต่ชิดตัวหนังสือเกินไป
            if low is None or cost < low:
                low = cost
                near = [f for f in near if f[0] <= low + NEAR_TIE_CM]
            if cost <= low + NEAR_TIE_CM:
                near.append((cost, c0, r0))

    def room(c0, r0, dc, dr, most):
        """ขยายรอบกล่องออกไปได้อีกกี่ช่องโดยไม่ทับหมึก (ไม่เกิน most) — dc/dr = ขยายแนวนอน/ตั้ง"""
        for i in range(1, most + 1):
            if inked(max(0, c0 - dc * i), max(0, r0 - dr * i),
                     min(gw, c0 + cw + dc * i), min(gh, r0 + ch + dr * i)) > tol:
                return i - 1
        return most

    # ใกล้ลายเซ็นพอๆ กัน: เอาที่มีที่ว่างรอบตัวพอ (ข้างละ ๑ ซม. บน-ล่างเพิ่มอีก ๓ มม.) ก่อน
    # ไม่งั้นคำเกษียณจะไปเบียดติดส่วนราชการเจ้าของเรื่อง อ่านเหมือนเป็นข้อความเดียวกัน
    # แล้วค่อยเอาที่ชิดซ้าย (ที่ลงเกษียณตามธรรมเนียม) และที่สูงกว่า (ใกล้ลายเซ็นกว่า)
    side, extra = round(1.0 * cell_cm), round(0.3 * cell_cm)
    _, c0, r0 = min(near, key=lambda f: (-room(f[1], f[2], 1, 0, side),
                                         -room(f[1], f[2], 0, 1, extra), f[1], f[2]))
    return (c0 + clear) * _CELL - ink[0], (r0 + clear) * _CELL - ink[1], size, wrap


# --- โหมดไฮไลท์ชื่อโรงเรียน (เปิด/ปิดได้ที่ตั้งค่าบัญชีบนหน้าเว็บ) ---
# ธุรการเอาปากกาเน้นข้อความป้ายชื่อโรงเรียนเราในบัญชีรายชื่อแนบท้าย ผอ. จะได้เห็นทันทีว่าเกี่ยวกับเรา
# ระบบหาชื่อจากตัวหนังสือในไฟล์ PDF แล้วป้ายสีให้ — ไฟล์สแกนเป็นภาพล้วนไม่มีตัวหนังสือให้ค้น หาเองไม่ได้
MARK_RGB = (255, 235, 59)      # สีปากกาเน้นข้อความ วาดแบบคูณสี พื้นขาวเป็นเหลือง ตัวหนังสือยังดำชัด

# ฟอนต์อย่าง TH SarabunPSK เก็บสระ/วรรณยุกต์ตัวที่ขยับที่ไว้ย่าน Private Use (U+F700–U+F71A)
# PDF ที่ส่งออกจาก Word จึงให้ "บ\uf714าน" แทน "บ้าน" — ตัวที่เป็นพยัญชนะมีแค่ ฐ กับ ญ ไม่มีเชิง
# ที่เหลือเป็นสระบน/ล่างกับวรรณยุกต์ ซึ่งตัดทิ้งตอนเทียบอยู่แล้ว
_THAI_PUA = {0xF700: "ฐ", 0xF70F: "ญ"}


def _name_key(ch):
    """ตัวอักษรที่ใช้เทียบชื่อ — ตัดสระบน/ล่าง วรรณยุกต์ และช่องว่างทิ้ง
    (ใน PDF ตัวพวกนี้เพี้ยนบ่อย: เป็นตัว Private Use, สลับลำดับ, มีเว้นวรรคแทรกกลางคำ)"""
    o = ord(ch)
    if 0xF700 <= o <= 0xF71A:
        return _THAI_PUA.get(o, "")
    if ch == "ำ":
        return "า"                     # บางไฟล์แยกเป็น นิคหิต + า
    if o == 0x0E31 or 0x0E34 <= o <= 0x0E3A or 0x0E47 <= o <= 0x0E4E:
        return ""
    if ch.isspace() or o in (0x200B, 0x200C, 0x200D, 0xFEFF, 0x00AD):
        return ""
    return ch


def _key(text):
    return "".join(map(_name_key, text))


def _name_core(name=SCHOOL):
    """ส่วนของชื่อที่ต้องมีเสมอ (เป็นตัวอักษรที่ใช้เทียบ) และมีคำว่า "บ้าน" นำหน้าได้ไหม
    ตัด "โรงเรียน" กับ "บ้าน" ออก — แต่ถ้าที่เหลือสั้นเกินไป (ชนชื่อโรงเรียนอื่นง่าย) ให้ "บ้าน" เป็นส่วนที่ต้องมี"""
    base = name[len("โรงเรียน"):] if name.startswith("โรงเรียน") else name
    if base.startswith("บ้าน") and len(_key(base[len("บ้าน"):])) >= 6:
        return _key(base[len("บ้าน"):]), True
    return _key(base), False


def _name_pattern(name=SCHOOL):
    """ชื่อโรงเรียนแบบที่เจอในบัญชีรายชื่อ: มี "โรงเรียน"/"รร." นำหน้าหรือไม่ก็ได้ "บ้าน"/"บ." ก็ได้
    ส่วนหลังคำว่าบ้าน (โพนทองประชาอุทิศ) ต้องมีเสมอ — แค่ "บ้านโพนทอง" คือโรงเรียนอื่น"""
    core_key, baan = _name_core(name)
    head = "(?:%s|%s)?" % (re.escape(_key("บ้าน")), re.escape("บ.")) if baan else ""
    return re.compile("(?:%s|%s?)?" % (re.escape(_key("โรงเรียน")), re.escape("รร."))
                      + head + re.escape(core_key))


def _looks_scanned(page, nchars):
    """หน้านี้เป็นภาพสแกนไหม (ไม่พบชื่อในหน้านี้ก็ยังบอกว่า "ไม่มี" ไม่ได้) — รูปกินพื้นที่เกินครึ่งหน้า
    และตัวหนังสือในไฟล์มีไม่มาก (บางไฟล์มีตราลงรับอิเล็กทรอนิกส์พิมพ์ทับภาพสแกนไว้นิดหน่อย)
    หน้าที่ตัวหนังสือน้อยแต่ไม่มีรูป เช่น หน้าลายเซ็น หน้าท้ายบัญชีรายชื่อ ไม่ใช่ภาพสแกน
    เครื่องสแกนบางรุ่นอ่านภาพแล้วซ่อนตัวหนังสือไว้ใต้ภาพ (PDF ค้นหาได้) ส่วนมากอ่านภาษาไทยเพี้ยน
    ตัวหนังสือที่มองไม่เห็นพวกนี้ไม่นับ หน้านั้นยังเป็นภาพสแกนที่ต้องกด 🔎 สแกน"""
    area = page.rect.width * page.rect.height
    covered = sum((i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1])
                  for i in page.get_image_info())
    if covered < 0.5 * area:
        return False
    if nchars >= 400:
        nchars = sum(len(s["chars"]) for s in page.get_texttrace() if s["type"] != 3)   # 3 = ซ่อนไว้
    return nchars < 400


def _mark_box(chars):
    """กรอบป้ายสีของตัวอักษรชุดหนึ่งในบรรทัดเดียวกัน (หน่วยจุดของ PDF ก่อนหมุนหน้า)
    เป็นแถบรอบตัวหนังสือ ไม่ใช่ความสูงบรรทัดเต็มของฟอนต์ ไม่งั้นแถวที่ชิดกันในตารางโดนป้ายไปด้วย"""
    xs0, ys0, xs1, ys1 = [], [], [], []
    for flat, c in chars:
        x0, y0, x1, y1 = c["bbox"]
        if flat:                       # แนวนอน: ตัดที่ว่างเหนือวรรณยุกต์/ใต้สระล่างที่ฟอนต์เผื่อไว้ออก
            base = c["origin"][1]
            y0, y1 = base - 0.85 * (base - y0), base + 0.55 * (y1 - base)
        xs0.append(x0); ys0.append(y0); xs1.append(x1); ys1.append(y1)
    pad = 0.12 * (max(ys1) - min(ys0))
    return min(xs0) - pad, min(ys0), max(xs1) + pad, max(ys1)


def find_name_marks(pdf_path, page_numbers, dpi=PDF_RENDER_DPI, name=SCHOOL):
    """หาชื่อโรงเรียนจากตัวหนังสือในไฟล์ PDF สำหรับป้ายสีไฮไลท์

    คืน (marks, scans)
      marks = {เลขหน้า: [(x0, y0, x1, y1), ...]} พิกัดบนภาพหน้าที่เรนเดอร์ที่ dpi นี้
              ชื่อที่ขึ้นบรรทัดใหม่กลางชื่อได้กรอบแยกบรรทัดละกรอบ
      scans = เลขหน้าที่เป็นภาพสแกน หาชื่อไม่ได้ (ไม่พบชื่อในหน้าพวกนี้ไม่ได้แปลว่าไม่มี)
    """
    import pymupdf
    pat = _name_pattern(name)
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    zoom = dpi / 72.0
    marks, scans = {}, set()
    with PDF_LOCK:
        doc = pymupdf.open(pdf_path)
        try:
            for n in page_numbers:
                if not 1 <= n <= doc.page_count:
                    continue
                page = doc[n - 1]
                text, at = [], []      # ตัวอักษรที่ใช้เทียบ กับตัวอักษรจริงในไฟล์ (บรรทัดที่, แนวนอนไหม, ตัวอักษร)
                lines = (l for b in page.get_text("rawdict", flags=flags)["blocks"]
                         for l in b.get("lines", ()))
                for li, line in enumerate(lines):
                    flat = abs(line["dir"][1]) < 0.01
                    for span in line["spans"]:
                        for c in span["chars"]:
                            k = _name_key(c["c"])
                            if k:
                                text.append(k)
                                at.append((li, flat, c))
                for m in pat.finditer("".join(text)):
                    rows = {}
                    for li, flat, c in at[m.start():m.end()]:
                        rows.setdefault(li, []).append((flat, c))
                    for row in rows.values():
                        r = pymupdf.Rect(_mark_box(row)) * page.rotation_matrix   # หน้าที่ตั้งหมุนไว้
                        marks.setdefault(n, []).append(
                            (r.x0 * zoom, r.y0 * zoom, r.x1 * zoom, r.y1 * zoom))
                if n not in marks and _looks_scanned(page, len(text)):
                    scans.add(n)
        finally:
            doc.close()
            release_pdf_cache()
    return marks, scans


# --- อ่านหน้าที่เป็นภาพสแกนด้วย Tesseract (ปุ่ม 🔎 สแกน ในหน้าจัดเอกสาร) ---
# ไฟล์สแกนไม่มีตัวหนังสือในไฟล์ให้ค้น — Tesseract เป็นตัวอ่านภาพฟรี (โอเพนซอร์ส อ่านภาษาไทยได้) รันในเครื่องเราเอง
# ไม่ใช้ AI ไม่กินโควตา แต่ช้า (เครื่องฟรีของ Render หน้าละราว ๑๕ วินาที) จึงอ่านเฉพาะหน้าที่ผู้ใช้เลือก
# ลองกับหน้าสแกนบัญชีรายชื่อแล้ว: ๒๐๐ DPI + ปรับความคม + โหมดคอลัมน์เดียว (psm 4) เจอทุกแบบที่ลอง
# รวมสแกนจาง ๑๕๐ DPI เอียง ๒ องศา (โหมดตารางทั้งก้อน psm 6 พลาดหน้าจาง และช้ากว่า)
OCR_ERRORS = 2                 # อ่านผิดได้กี่ตัวในชื่อ (๑๔ ตัว) — "บ้านโพนทอง" (โรงเรียนอื่น) ยังไม่ผ่าน
OCR_PAGE_SEC = 180             # อ่านหน้าเดียวนานเกินนี้ถือว่าค้าง
_TESSERACT = None              # ที่อยู่ตัวอ่านที่หาเจอ ("" = เครื่องนี้ยังไม่มี)
_TESSERACT_AT = 0.0            # หาล่าสุดเมื่อไหร่ — ยังไม่เจอ หาใหม่ทุกนาที (เพิ่งลงโปรแกรม ไม่ต้องปิดเปิดใหม่)


def _no_window():
    """Windows: เรียก Tesseract (โปรแกรมจอดำ) จากโปรแกรมบนคอมที่ไม่มีจอดำ (bot3.pyw)
    ไม่งั้นจอดำเด้งขึ้นมาแวบหนึ่งทุกหน้าที่สแกน — เครื่องอื่นไม่มีค่านี้ (= 0)"""
    import subprocess
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def tesseract_cmd():
    """ที่อยู่โปรแกรม Tesseract ที่มีภาษาไทย หรือ "" ถ้าเครื่องนี้ไม่มี (เจอแล้วจำไว้)
    บนเซิร์ฟเวอร์ลงไว้ใน Dockerfile / เครื่อง Windows ลงตัวติดตั้งของ UB Mannheim แล้วติ๊กภาษาไทย
    (ลงให้ทุกคนหรือเฉพาะผู้ใช้นี้ก็หาเจอ) หรือบอกที่อยู่เองด้วยตัวแปร SARABAN_TESSERACT"""
    global _TESSERACT, _TESSERACT_AT
    if _TESSERACT is None or (not _TESSERACT and time.time() - _TESSERACT_AT > 60):
        import shutil
        import subprocess
        found = ""
        for cmd in (os.environ.get("SARABAN_TESSERACT", ""), shutil.which("tesseract") or "",
                    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
                    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR",
                                 "tesseract.exe") if os.environ.get("LOCALAPPDATA") else ""):
            if not cmd or not os.path.exists(cmd):
                continue
            try:
                out = subprocess.run([cmd, "--list-langs"], capture_output=True, timeout=30,
                                     creationflags=_no_window())
            except (OSError, subprocess.SubprocessError):
                continue
            if "tha" in (out.stdout + out.stderr).decode("utf-8", "replace").split():
                found = cmd
                break
        _TESSERACT, _TESSERACT_AT = found, time.time()
    return _TESSERACT


def _ocr_page(img, dpi):
    """อ่านภาพหน้าเดียว — คืน [(บรรทัด, ข้อความ, (x0, y0, x1, y1))] ตามลำดับที่อ่าน
    Tesseract ภาษาไทยแยกออกมาเกือบทีละตัวอักษร พร้อมกรอบของแต่ละตัว แถบสีจึงวางตรงชื่อพอดี"""
    import csv
    import io
    import subprocess
    import tempfile
    from PIL import ImageOps
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "page.png")
        ImageOps.autocontrast(img.convert("L"), cutoff=1).save(src)
        out = subprocess.run([tesseract_cmd(), src, "stdout", "-l", "tha", "--dpi", str(int(dpi)),
                              "--psm", "4", "tsv"], capture_output=True, timeout=OCR_PAGE_SEC,
                             env=dict(os.environ, OMP_THREAD_LIMIT="1"),   # เครื่องเล็ก หลายเธรดไม่ได้เร็วขึ้น
                             creationflags=_no_window())
    if out.returncode:
        raise RuntimeError("Tesseract อ่านภาพไม่สำเร็จ: " + out.stderr.decode("utf-8", "replace")[-200:])
    pieces = []
    for r in csv.DictReader(io.StringIO(out.stdout.decode("utf-8", "replace")), delimiter="\t",
                            quoting=csv.QUOTE_NONE):
        text = (r.get("text") or "").strip()
        if text and r.get("level") == "5":
            x, y, w, h = (int(r[k]) for k in ("left", "top", "width", "height"))
            pieces.append(((r["block_num"], r["par_num"], r["line_num"]), text, (x, y, x + w, y + h)))
    return pieces


def _fuzzy_find(text, pat, errors):
    """ช่วง [ต้น, ปลาย) ใน text ที่ใกล้ pat ที่สุด ผิดได้ไม่เกิน errors ตัว (ขาด/เกิน/ผิดตัว) หรือ None
    ตัวอ่านภาพอ่านพลาดได้บ้าง เทียบตรงเป๊ะแบบไฟล์ที่มีตัวหนังสือจะหลุดง่าย"""
    m, n = len(pat), len(text)
    if not m or n + errors < m:
        return None
    d = [[0] * (n + 1)]                        # แถวแรกเป็น ๐ = ชื่อเริ่มตรงไหนของบรรทัดก็ได้
    for i in range(1, m + 1):
        row = [i] + [0] * n
        for j in range(1, n + 1):
            row[j] = min(d[i - 1][j - 1] + (pat[i - 1] != text[j - 1]), d[i - 1][j] + 1, row[j - 1] + 1)
        d.append(row)
    end = min(range(n + 1), key=lambda j: d[m][j])
    if d[m][end] > errors:
        return None
    i, j = m, end
    while i:
        if j and d[i][j] == d[i - 1][j - 1] + (pat[i - 1] != text[j - 1]):
            i, j = i - 1, j - 1
        elif d[i][j] == d[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return j, end


def _ocr_marks(pieces, name=SCHOOL):
    """กรอบแถบสีของชื่อโรงเรียนจากผลอ่านภาพ (ทีละบรรทัด) — คำว่า "บ้าน"/"โรงเรียน" หน้าชื่อที่อ่านได้ ป้ายด้วย"""
    core_key, baan = _name_core(name)
    prefixes = ((("บาน", "บ."),) if baan else ()) + (("โรงเรยน", "รร.", "รร"),)
    lines = {}
    for line, text, box in pieces:
        lines.setdefault(line, []).append((text, box))
    marks = []
    for row in lines.values():
        key, owner = "", []                    # ตัวอักษรที่ใช้เทียบ กับชิ้นที่ตัวนั้นมาจาก
        for i, (text, _) in enumerate(row):
            k = _key(text)
            key += k
            owner += [i] * len(k)
        start = 0
        while True:
            hit = _fuzzy_find(key[start:], core_key, OCR_ERRORS)
            if not hit:
                break
            s, e = hit[0] + start, hit[1] + start
            for options in prefixes:
                s -= len(next((p for p in options if key[:s].endswith(p)), ""))
            boxes = [box for _, box in row[owner[s]:owner[e - 1] + 1]]
            x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
            x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
            pad = 0.15 * (y1 - y0)
            marks.append((x0 - pad, y0 - pad / 2, x1 + pad, y1 + pad / 2))
            start = e
    return marks


def ocr_name_marks(pdf_path, page_no, dpi=PDF_RENDER_DPI, name=SCHOOL):
    """อ่านหน้า page_no ด้วย Tesseract หาชื่อโรงเรียน — คืนกรอบแถบสี [(x0, y0, x1, y1)]
    พิกัดบนภาพหน้าที่ dpi นี้ (แบบเดียวกับ find_name_marks) ชื่อที่ขึ้นบรรทัดใหม่กลางชื่อยังหาไม่เจอ"""
    if not tesseract_cmd():
        raise RuntimeError("เครื่องนี้ยังไม่มีตัวอ่านภาพ Tesseract (ภาษาไทย)")
    return _ocr_marks(_ocr_page(render_pdf_page(pdf_path, page_no, dpi), dpi), name)


def scan_name_pages(pdf_path, pages, dpi=PDF_RENDER_DPI, *, on_page, stop=lambda: False,
                    workers=None, name=SCHOOL):
    """อ่านหน้าภาพสแกนทีละหลายหน้าพร้อมกันหาชื่อโรงเรียน (โปรแกรมบนคอมสแกนทั้งเรื่องเองตอนเปิดเรื่อง)

    Tesseract หนึ่งหน้าใช้คอร์เดียว คอมหลายคอร์จึงอ่านพร้อมกันได้หลายหน้า เร็วขึ้นเกือบเท่าตัวต่อคอร์
    (ใช้ครึ่งหนึ่งของคอร์ที่มี ไม่เกิน ๔ — เหลือแรงให้หน้าจอลื่น)
    on_page(n, boxes, error) ทีละหน้าที่อ่านเสร็จ ตามลำดับที่เสร็จ — เรียกจากเธรดที่อ่าน ส่งต่อเข้าหน้าจอเอง
    stop() เป็นจริงเมื่อไหร่ เลิกอ่านหน้าที่เหลือ (ปิดหน้าต่าง/บันทึกไปแล้ว) — คืนเมื่ออ่านครบหรือหยุด
    """
    import queue
    todo = queue.Queue()
    for n in pages:
        todo.put(n)
    if workers is None:
        workers = max(1, min(4, (os.cpu_count() or 2) // 2))

    def work():
        while not stop():
            try:
                n = todo.get_nowait()
            except queue.Empty:
                return
            try:
                boxes, error = ocr_name_marks(pdf_path, n, dpi, name), None
            except Exception as e:
                boxes, error = [], e
            if not stop():
                on_page(n, boxes, error)

    threads = [threading.Thread(target=work, name="saraban-scan", daemon=True)
               for _ in range(min(workers, len(pages)))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def paint_marks(img, boxes, color=MARK_RGB):
    """ป้ายสีปากกาเน้นข้อความลงภาพหน้าเอกสาร (แก้ภาพนี้เลย) — ต้องป้ายก่อนวางตรายาง/คำเกษียณ
    ของที่วางทับจะได้ไม่ติดสีเหลืองไปด้วย"""
    from PIL import ImageChops
    for x0, y0, x1, y1 in boxes:
        box = (max(0, int(x0)), max(0, int(y0)),
               min(img.width, math.ceil(x1)), min(img.height, math.ceil(y1)))
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        part = img.crop(box)
        ink = Image.new(part.mode, part.size, tuple(color) + ((255,) if part.mode == "RGBA" else ()))
        img.paste(ImageChops.multiply(part, ink), box[:2])
    return img


# =====================================================================
# ๕. ระบบ Render รูปภาพ
# =====================================================================
# --- Cache เพื่อความเร็ว (ใช้ซ้ำแทนการสร้าง/โหลดใหม่ทุกครั้ง) ---
_FONT_CACHE = {}          # เก็บฟอนต์ตามขนาด ไม่ต้องโหลดไฟล์ซ้ำ
_TOKENIZE_CACHE = {}      # เก็บผลตัดคำภาษาไทยตามข้อความ ไม่ต้องตัดซ้ำ
_MEASURE_DRAW = None      # ตัววัดความกว้าง สร้างตอนใช้ครั้งแรก (ไม่สร้างตอน import เพราะ PIL เป็น lazy)

def _measure_draw():
    global _MEASURE_DRAW
    if _MEASURE_DRAW is None:
        _MEASURE_DRAW = ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    return _MEASURE_DRAW

def get_font(font_size, path="THSarabunNew.ttf"):
    """โหลดฟอนต์แบบ cache — โหลดจากไฟล์แค่ครั้งเดียวต่อขนาด
    ชื่อไฟล์เปล่าๆ ให้หาในโฟลเดอร์เดียวกับสคริปต์เสมอ (ดู _p) ไม่ใช่โฟลเดอร์ปัจจุบัน
    ถ้าโหลดไม่ได้จะตกไปใช้ฟอนต์เริ่มต้นซึ่งไม่มีตัวอักษรไทย ข้อความจะกลายเป็นสี่เหลี่ยม"""
    key = (path, font_size)
    font = _FONT_CACHE.get(key)
    if font is None:
        full_path = path if os.path.isabs(path) else _p(path)
        try:
            font = ImageFont.truetype(full_path, font_size)
        except Exception:
            font = ImageFont.load_default()
        _FONT_CACHE[key] = font
    return font

def cached_tokenize(line):
    """ตัดคำภาษาไทยแบบ cache — ข้อความเดิมไม่ต้องตัดซ้ำ"""
    toks = _TOKENIZE_CACHE.get(line)
    if toks is None:
        toks = word_tokenize(line)
        _TOKENIZE_CACHE[line] = toks
    return toks

def get_text_w(txt, font):
    try: return _measure_draw().textlength(txt, font=font)
    except: return font.getsize(txt)[0]

def render_transparent_stamp(receipt_no, percent_size, date_str=None, time_str=None):
    """date_str / time_str: ไม่ส่งมา = ใช้วันที่-เวลาจริงตอนนี้ (ส่งมาคือแก้เอง เช่น ลงรับย้อนหลัง)"""
    base_font_size = 46
    font_size = max(10, int(base_font_size * (percent_size / 100.0)))
    stamp_font = get_font(font_size)

    l1_txt = "โรงเรียนบ้านโพนทองประชาอุทิศ"
    line2_txt = "เลขที่รับ............................................"
    line3_txt = "วันที่.................................................."
    line4_txt = "เวลา...............................................น."
    
    padding = max(5, int(15 * (font_size / 46.0)))
    step = int(font_size * 1.2)
    stamp_w = int(get_text_w(l1_txt, stamp_font) + (80 * (font_size / 46.0)))
    stamp_h = (padding * 2) + (step * 4) 
    
    img = Image.new('RGBA', (stamp_w, stamp_h), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    text_color = (0, 51, 153, 255) 
    
    draw.rectangle([0, 0, stamp_w-1, stamp_h-1], outline=text_color, width=max(1, int(3 * (font_size / 46.0))))
    y_lines = [padding + (step * i) for i in range(4)]
    
    draw.text(((stamp_w - get_text_w(l1_txt, stamp_font))/2, y_lines[0]), l1_txt, font=stamp_font, fill=text_color)
    draw.text((padding, y_lines[1]), line2_txt, font=stamp_font, fill=text_color)
    draw.text((padding, y_lines[2]), line3_txt, font=stamp_font, fill=text_color)
    draw.text((padding, y_lines[3]), line4_txt, font=stamp_font, fill=text_color)
    
    float_y = int(-12 * (font_size / 46.0))
    
    if receipt_no:
        w_label = get_text_w("เลขที่รับ", stamp_font)
        w_total = get_text_w(line2_txt, stamp_font)
        cx = padding + w_label + ((w_total - w_label) / 2)
        draw.text((cx - get_text_w(str(receipt_no), stamp_font)/2, y_lines[1] + float_y), str(receipt_no), font=stamp_font, fill=text_color)
    
    date_str = date_str or get_thai_date()
    w_label = get_text_w("วันที่", stamp_font)
    w_total = get_text_w(line3_txt, stamp_font)
    cx = padding + w_label + ((w_total - w_label) / 2)
    draw.text((cx - get_text_w(date_str, stamp_font)/2, y_lines[2] + float_y), date_str, font=stamp_font, fill=text_color)
    
    time_str = time_str or get_thai_time_rounded()
    w_label = get_text_w("เวลา", stamp_font)
    w_total = get_text_w("เวลา...............................................", stamp_font)
    cx = padding + w_label + ((w_total - w_label) / 2)
    draw.text((cx - get_text_w(time_str, stamp_font)/2, y_lines[3] + float_y), time_str, font=stamp_font, fill=text_color)
    
    return img

def render_transparent_kasien(text, max_w_orig, percent_size, indent_pct=100, draw_bg=False, draw_border=False):
    base_font_size = 46 
    font_size = max(10, int(base_font_size * (percent_size / 100.0)))
    font = get_font(font_size)
    
    step = int(font_size * 1.2)
    max_w_orig = max(10, max_w_orig)
    
    base_indent = get_text_w("        ", font)
    indent_px = max(0, int(base_indent * (indent_pct / 100.0)))
    
    arranged_lines = []
    actual_w = 0 
    
    for raw in text.split('\n'):
        line = raw.strip()
        if not line:
            continue
        # ย่อหน้า (indent_pct > 0): ทุกย่อหน้าเว้นต้นบรรทัด ยกเว้นบรรทัด "เรียน ผอ."
        # ชิดขอบ (indent_pct = 0): ชิดทุกบรรทัด เว้นแต่บรรทัดที่พิมพ์เว้นวรรคนำหน้าไว้เอง
        # จะย่อหน้าบางบรรทัด ชิดขอบบางบรรทัดในกล่องเดียวกัน ก็ใช้แบบชิดขอบแล้วเคาะเว้นวรรค
        if indent_px:
            first = 0 if line.startswith("เรียน ผอ.") else indent_px
        else:
            first = int(base_indent) if raw[:1].isspace() else 0   # เท่าย่อหน้าปกติ 100% พอดี
        if line.startswith("เรียน ผอ."):
            arranged_lines.append((line, first))
            tw = get_text_w(line, font) + first
            if tw > actual_w: actual_w = tw
        else:
            words = cached_tokenize(line)
            current_text = ""
            cur_indent = first
            for w in words:
                avail = max_w_orig - cur_indent
                if get_text_w(current_text + w, font) > avail and current_text.strip():
                    arranged_lines.append((current_text, cur_indent))
                    tw = get_text_w(current_text, font) + cur_indent
                    if tw > actual_w: actual_w = tw
                    current_text = w
                    cur_indent = 0 
                else:
                    current_text += w
            if current_text.strip():
                arranged_lines.append((current_text, cur_indent))
                tw = get_text_w(current_text, font) + cur_indent
                if tw > actual_w: actual_w = tw
                
    pad = int(15 * (font_size / 46.0))
    # ระยะกันตัวอักษรขาด: ข้อความถูกวาดเลื่อนขวา pad/2 จึงต้องเผื่อขอบขวาเพิ่ม
    # และเผื่อขอบล่างสำหรับสระล่าง/วรรณยุกต์ของบรรทัดสุดท้าย
    left_margin = int(pad / 2)
    right_safe = max(8, int(font_size * 0.45))
    bottom_safe = int(font_size * 0.35)
    needed_w = int(actual_w + left_margin + right_safe)   # ความกว้างจริงที่ต้องใช้วาดให้ครบ
    canvas_w = max(max_w_orig, needed_w)
    box_w = min(canvas_w, needed_w)
    required_h = max(10, len(arranged_lines) * step + pad + bottom_safe)

    img = Image.new('RGBA', (canvas_w, required_h), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)

    if draw_bg:
        draw.rectangle([0, 0, box_w, required_h], fill=(255, 255, 255, 235))
    if draw_border:
        draw.rectangle([0, 0, box_w-1, required_h-1], outline=(0, 51, 153, 255), width=max(1, int(2 * font_size / 46.0)))

    cy = int(pad / 2)
    for line, xoff in arranged_lines:
        draw.text((xoff + left_margin, cy), line, font=font, fill=(0, 51, 153, 255))
        cy += step

    return img

