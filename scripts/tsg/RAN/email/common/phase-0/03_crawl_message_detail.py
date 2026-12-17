#!/usr/bin/env python3
"""
ETSI 3GPP 메일 상세 + 본문 수집기

message_index.jsonl을 읽어 각 메시지의 상세 페이지를 fetch하고
본문(text/plain 우선)까지 수집하여 messages/{archive_code}/{msg_id}.json으로 저장.

Usage:
    python3 scripts/tsg/RAN/email/common/phase-0/03_crawl_message_detail.py --wg RAN2
    python3 scripts/tsg/RAN/email/common/phase-0/03_crawl_message_detail.py --wg RAN2 --limit 1
    python3 scripts/tsg/RAN/email/common/phase-0/03_crawl_message_detail.py --wg RAN2 --retry-failed
    python3 scripts/tsg/RAN/email/common/phase-0/03_crawl_message_detail.py --wg ALL --workers 15
"""

import json
import re
import unicodedata
import sys
import time
import threading
import argparse
import requests
from bs4 import BeautifulSoup

from datetime import datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from common import WG_LIST_NAMES, source_headers, BASE_URL, FETCH_FAILURE_STATUSES, positive_int, source_path

_PROJECT = next(p for p in Path(__file__).resolve().parents
                if (p / "scripts/common/common/email_message_index.py").is_file())
sys.path.insert(0, str(_PROJECT / "scripts/common/common"))
from email_message_index import archive_code_year_month  # noqa: E402
from atomic_io import write_json_atomic  # noqa: E402

# Token Bucket 레이트 리미터: 각 요청마다 토큰 소비
# capacity=10 → 최대 버스트 10, refill_rate=6.7/sec → 초당 6.7 req
_bucket_lock = threading.Lock()
_bucket_tokens = 10.0
_bucket_last = time.time()
BUCKET_RATE = 6.7   # tokens/sec (≈ 0.15초/req)
BUCKET_CAP  = 10.0


def _acquire_token():
    global _bucket_tokens, _bucket_last
    while True:
        with _bucket_lock:
            now = time.time()
            _bucket_tokens = min(BUCKET_CAP, _bucket_tokens + (now - _bucket_last) * BUCKET_RATE)
            _bucket_last = now
            if _bucket_tokens >= 1.0:
                _bucket_tokens -= 1.0
                return
        time.sleep(0.05)


def fetch_with_rate_limit(url, max_retries=3):
    """Token Bucket rate limit + retry 적용하여 URL fetch, (bytes, encoding) 반환"""
    headers = source_headers()
    for attempt in range(max_retries):
        _acquire_token()
        try:
            resp = requests.get(url, headers=headers, timeout=30)
            resp.raise_for_status()
            return resp.content, resp.encoding or 'utf-8'
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else 0
            if code == 429:
                print("  ⚠ 429 Too Many Requests, 60초 대기")
                time.sleep(60)
                continue
            if code == 503 and attempt < max_retries - 1:
                time.sleep(30 * (attempt + 1))
                continue
            return None, None
        except Exception:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
                continue
            return None, None
    return None, None


# gb2312/gbk/cp936은 GB18030의 부분집합 — 선언 charset이 이 계열이면 gb18030으로 승격
# 디코드(무손실 상위호환). gb2312로 errors='replace' 시 GBK 확장 한자가 U+FFFD로 손실되는
# 문제 방지. iso-8859-1/windows-1252 fallback은 모든 바이트를 받아 U+FFFD=0을 trivially
# 달성하지만 CJK를 글자 깨짐으로 만들므로 CJK 계열에는 절대 적용하지 않는다.
CHARSET_PROMOTE = {
    'gb2312': 'gb18030', 'gbk': 'gb18030', 'cp936': 'gb18030',
    'euc-cn': 'gb18030', 'gb_2312-80': 'gb18030', 'csgb2312': 'gb18030',
}


def normalize_charset(charset):
    cs = (charset or 'utf-8').strip().lower()
    return CHARSET_PROMOTE.get(cs, cs)


def decode_body(content, charset):
    """A3 응답의 pre 본문을 우선 사용하고 HTML 표의 셀·행 구분을 보존한다."""
    if content is None:
        return None
    cs = normalize_charset(charset)
    try:
        html = content.decode(cs, errors='replace')
    except Exception:
        html = content.decode('latin-1', errors='replace')

    try:
        soup = BeautifulSoup(html, 'html.parser')
        pre = soup.find('pre')
        if pre:
            return pre.get_text()
        body = soup.find('body')
        if body:
            # get_text()만 쓰면 인접 셀의 '1'과 '2'가 '12'로 합쳐진다.
            # 본문과 inline 태그는 그대로 두고 표 경계에만 구분자를 넣는다.
            for table in body.find_all('table'):
                table.insert_before('\n')
                table.insert_after('\n')
            for row in body.find_all('tr'):
                row.insert_before('\n')
                for cell in row.find_all(['th', 'td'], recursive=False)[1:]:
                    cell.insert_before('\t')
            return body.get_text()
        return html
    except Exception:
        return html


# 헤더 값은 raw 8-bit(주로 GBK 중국어 발신자명) 또는 euc-kr/shift_jis일 수 있다.
# 페이지 전체를 utf-8로 강제 디코드하면 이 바이트가 U+FFFD로 파괴되므로, 헤더 값만
# 아래 cascade로 디코드해 필드별 해독 실패 신호(U+FFFD · PUA) 최소 결과를 채택한다(strict 멀티바이트 코덱만
# 사용 — latin-1류는 글자 깨짐을 U+FFFD=0으로 위장하므로 제외).
# U+FFFD 0 은 「그 코덱으로 풀린다」일 뿐 「맞게 풀렸다」의 증거가 아니다. gb18030 은 UTF-8 로 쓴
# 한자·한글·라틴 악센트 바이트도 U+FFFD 없이 다른 한자로 풀고, 반대로 GBK 로 쓴 짧은 한자 값도
# strict UTF-8 로 풀린다(저장된 RAN2 발신자 값에 실제로 있다). 그래서 어느 코덱을 앞에 두어도 동률에서
# 한쪽이 깨진다. 동률은 02 목록 페이지가 따로 해독한 같은 메시지의 값(hints)과 맞는 후보로 가르고,
# 맞는 후보가 없을 때만 아래 차례를 따른다.
# 목록 페이지 값은 원 헤더 바이트를 UTF-8 로 읽은 모양이라(U+FFFD 가 든 저장 목록 값 대부분이 그렇다),
# UTF-8 이 아닌 8-bit 헤더(GBK · EUC-KR · Shift-JIS)는 목록 값이 U+FFFD 로 깨져 어느 후보와도 맞지 않는다.
# 이때는 같은 메시지의 text part 가 선언한 charset(part 링크의 T= 값)이 레거시 멀티바이트 계열이면
# 그 계열의 후보를 고른다(DECLARED_HEADER_CODECS).
# 본문이 utf-8 · us-ascii 를 선언한 메일에도 GBK 원 헤더가 있으므로 이 선언은 근거로 쓰지 않는다.
# 레거시 선언도 없으면 strict UTF-8 로 풀리고 글로 읽히는 후보(_reads_as_text)를 먼저 고른다. 목록 값과 견주는
# 기준이 이미 원 헤더 바이트를 UTF-8 로 읽은 값이므로, 같은 기준을 목록 값이 없는 필드(To · Cc · Reply To,
# 제목 · 발신자가 ASCII 인 메시지)로 넓힌 것이다. 짧은 GBK 값도 strict UTF-8 로 풀리지만 그 결과는 흔히 수식어
# 글자 · 기호를 품거나 여러 문자 체계가 섞여 글로 읽히지 않는다(GBK 时隙 → U+02B1 U+03F6). 그런 후보는
# 고르지 않고 cascade 첫 후보(gb18030)로 간다. 저장된 메일에서 동률이 실제로 갈린 값은 gb18030 이 맞았다.
# 동률 점수는 U+FFFD 수에 사용자 정의 영역(PUA, U+E000~U+F8FF) 문자 수를 더한다. UTF-8 · Big5 바이트를 gb18030 으로
# 잘못 풀면 PUA 문자가 나오고, 이름 · 제목에는 PUA 를 쓰지 않으므로 U+FFFD 와 같은 해독 실패 신호로 센다.
# 남은 한계: 목록 값이 맞지 않고 레거시 선언도 없으면 무선언 EUC-KR · Shift-JIS · EUC-JP 헤더(와 strict UTF-8 로
# 풀리지 않는 그 밖의 비 GBK 8-bit 헤더)는 gb18030 으로 읽힌다. strict UTF-8 로 푼 결과가 한 문자 체계의 글자로만
# 된 짧은 GBK 값은 UTF-8 로 읽힌다. 짧은 Big5 값은 shift_jis 도 신호 0 으로 풀어 cascade 차례상 shift_jis 로 읽힌다.
# 바이트만으로는 가를 수 없다(EUC-KR 한글 · Shift-JIS 한자 바이트 대부분이 gb18030 으로도 U+FFFD 없이 풀린다).
HEADER_CHARSET_CASCADE = ['gb18030', 'euc-kr', 'shift_jis', 'big5', 'euc-jp', 'utf-8']

# text part 가 선언한 charset → 헤더 후보 가운데 고를 코덱. iso-2022-jp 본문을 쓰는 메일 프로그램의
# 8-bit 헤더는 Shift-JIS 나 EUC-JP 이므로 둘 다 받는다(앞쪽이 먼저). iso-2022-kr 의 8-bit 형은 EUC-KR 이다.
DECLARED_HEADER_CODECS = {
    'gb2312': ('gb18030',), 'gbk': ('gb18030',), 'gb18030': ('gb18030',), 'cp936': ('gb18030',),
    'euc-cn': ('gb18030',), 'x-gbk': ('gb18030',),
    'euc-kr': ('euc-kr',), 'ks_c_5601-1987': ('euc-kr',), 'ks_c_5601': ('euc-kr',),
    'cp949': ('euc-kr',), 'iso-2022-kr': ('euc-kr',),
    'shift_jis': ('shift_jis',), 'shift-jis': ('shift_jis',), 'sjis': ('shift_jis',),
    'windows-31j': ('shift_jis',), 'cp932': ('shift_jis',),
    'euc-jp': ('euc-jp',), 'iso-2022-jp': ('shift_jis', 'euc-jp'),
    'big5': ('big5',), 'big5-hkscs': ('big5',), 'cp950': ('big5',),
}


def _extract_headers(html, header_map):
    soup = BeautifulSoup(html, 'html.parser')
    out = {}
    for td in soup.find_all('td'):
        b = td.find('b')
        if b and b.get_text(strip=True) in header_map:
            key = header_map[b.get_text(strip=True)]
            next_td = td.find_next_sibling('td')
            if next_td:
                out[key] = next_td.get_text(strip=True)
    return out


def _decode_damage(val):
    """해독 실패 신호 수: U+FFFD 와 사용자 정의 영역(PUA, U+E000~U+F8FF) 문자."""
    return sum(1 for ch in val if ch == '\ufffd' or '\ue000' <= ch <= '\uf8ff')


# 한 문자 체계로 보는 묶음: 한자 · 가나 · 한글 · 전각 글자는 한 · 중 · 일 글에서 함께 쓰인다.
_SCRIPT_GROUP = {'CJK': 'CJK', 'HIRAGANA': 'CJK', 'KATAKANA': 'CJK', 'HANGUL': 'CJK',
                 'FULLWIDTH': 'CJK', 'HALFWIDTH': 'CJK'}
# 이름 · 제목에 쓰지 않는 범주: 수식어 글자 · 수식어 기호 · 제어 · 서식 · 사용자 정의 · 대리 · 미할당.
_NOT_TEXT_CATEGORIES = frozenset({'Lm', 'Sk', 'Cc', 'Cf', 'Co', 'Cs', 'Cn'})


def _reads_as_text(val):
    """해독한 헤더 값이 사람이 쓴 이름 · 제목으로 읽히는가.

    ASCII 밖 문자에 _NOT_TEXT_CATEGORIES 범주가 없고, 그 가운데 글자(L*)가 한 문자 체계(유니코드 이름의
    첫 낱말, _SCRIPT_GROUP 으로 묶음)에 든다. 짧은 GBK 값을 strict UTF-8 로 잘못 풀면 이 조건이 자주 깨진다.
    """
    scripts = set()
    for ch in val:
        if ch < '\x80':
            continue
        cat = unicodedata.category(ch)
        if cat in _NOT_TEXT_CATEGORIES:
            return False
        if cat[0] == 'L':
            head = unicodedata.name(ch, '').split(' ')[0]
            scripts.add(_SCRIPT_GROUP.get(head, head))
    return len(scripts) <= 1


def _hint_matches(val, hint):
    """목록 페이지 값과 맞는가 — 같거나 목록 값으로 시작한다(목록 값은 잘리거나 주소가 빠진다).

    목록 페이지는 이어진 공백을 하나로 접어 보여 주므로 양쪽 공백을 접은 뒤 견준다. 접지 않으면
    맞게 풀린 후보가 공백 한 칸 차이로 떨어지고, 그다음 기준(선언 charset)이 그 값을 덮는다.
    """
    hint = ' '.join((hint or '').split())
    val = ' '.join((val or '').split())
    return bool(hint) and (val == hint or val.startswith(hint))


def _declared_header_codecs(parts):
    """text part 들이 선언한 charset 이 한 레거시 계열로 모이면 그 코덱들, 아니면 빈 tuple."""
    families = set()
    for part in parts:
        if not (part.get('mime_type') or '').lower().startswith('text/'):
            continue
        m = re.search(r'charset=["\']?([\w.:-]+)', unquote(part.get('url') or ''), re.I)
        if m:
            families.add(DECLARED_HEADER_CODECS.get(m.group(1).lower()))
    return families.pop() if len(families) == 1 and None not in families else ()


def _source_url(value, detail_url):
    url = urljoin(detail_url, value)
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.netloc != 'list.etsi.org' or parsed.fragment:
        raise ValueError('본문 링크의 ETSI 출처를 확인하세요')
    return url


def parse_detail_page(html_bytes, detail_url, hints=None):
    """메시지 상세 페이지 파싱 → 헤더 필드 + parts 목록 반환

    hints: 02 목록 페이지에서 얻은 같은 메시지의 {"subject", "sender_raw"}. 헤더 값 후보가
    해독 실패 신호 수(U+FFFD · PUA)로 갈리지 않을 때 이것과 맞는 후보를 고른다. 맞는 후보가 없는 필드는
    같은 메시지의 다른 필드(바이트와 hints)가 가려 준 코덱, 그다음 text part 가 선언한 레거시 charset
    계열, 그다음 글로 읽히는 strict UTF-8 후보를 고른다(HEADER_CHARSET_CASCADE 위 주석).
    """
    hints = hints or {}
    try:
        html = html_bytes.decode('utf-8', errors='replace')
    except Exception:
        html = html_bytes.decode('latin-1', errors='replace')

    soup = BeautifulSoup(html, 'html.parser')
    result = {
        "subject": None, "sender_raw": None, "date_str": None,
        "to_raw": None, "cc_raw": None, "reply_to_raw": None,
        "content_type": None, "parts": [],
        "iframe_src": None
    }

    header_map = {
        "Subject:": "subject",
        "From:": "sender_raw",
        "Date:": "date_str",
        "To:": "to_raw",
        "Cc:": "cc_raw",
        "Reply To:": "reply_to_raw",
        "Content-Type:": "content_type",
    }
    for td in soup.find_all('td'):
        b = td.find('b')
        if b and 'Parts' in b.get_text():
            next_td = td.find_next_sibling('td')
            if next_td:
                for a in next_td.find_all('a', href=True):
                    href = a['href']
                    query = parse_qs(urlsplit(urljoin(detail_url, href)).query, keep_blank_values=True)
                    if 'A3' not in query:
                        continue
                    if len(query['A3']) != 1 or not query['A3'][0]:
                        raise ValueError('본문 링크의 A3 신원을 확인하세요')
                    full_url = _source_url(href, detail_url)
                    mime_label = a.get_text(strip=True)

                    size_kb = None
                    size_text = a.next_sibling
                    if size_text:
                        m = re.search(r'\(([0-9.]+)\s*kB\)', str(size_text))
                        if m:
                            size_kb = float(m.group(1))

                    enc_type = None
                    if 'E=' in href:
                        enc_type = href.split('E=')[1].split('&')[0]

                    result["parts"].append({
                        "mime_type": mime_label,
                        "size_kb": size_kb,
                        "encoding": enc_type,
                        "url": full_url
                    })

    # 헤더 값: charset cascade로 필드별 해독 실패 신호(U+FFFD · PUA) 최소 후보를 모으고, 동률이면 hints →
    # 메시지의 다른 필드가 가려 준 코덱 → text part 의 레거시 charset 선언 → 글로 읽히는 strict UTF-8 →
    # cascade 첫 후보로 가른다
    declared = _declared_header_codecs(result["parts"])
    candidates = {}
    for cs in HEADER_CHARSET_CASCADE:
        try:
            hdrs = _extract_headers(html_bytes.decode(cs, errors='replace'), header_map)
        except Exception:
            continue
        for key, val in hdrs.items():
            candidates.setdefault(key, []).append((_decode_damage(val), cs, val))
    tied_by_key = {}
    for key, cands in candidates.items():
        low = min(c for c, _, _ in cands)
        tied_by_key[key] = [(cs, v) for c, cs, v in cands if c == low]
    # 한 메시지의 8-bit 헤더는 한 메일 프로그램이 한 charset 으로 쓴다. 그래서 코덱을 필드마다 따로
    # 고르지 않고, 필드마다 남는 코덱(해독 실패 신호 0 으로 푸는 코덱, 목록 값이 그중 일부와 맞으면 그 일부)의
    # 교집합으로 좁힌다. 목록 값이 없는 To · Cc · Reply To 도 제목 · 발신자의 바이트와 목록 값이 가려 준
    # 코덱을 따른다. 모든 코덱이 같게 푸는 필드(ASCII)는 근거가 아니다. 교집합이 비면(필드끼리 엇갈림)
    # 좁히지 않는다.
    message_cs = None
    for key, cands in candidates.items():
        tied = tied_by_key[key]
        if len({v for _, _, v in cands}) == 1:
            continue
        hit = {cs for cs, v in tied if _hint_matches(v, hints.get(key))}
        if not hit and min(c for c, _, _ in cands) > 0:
            continue
        kept = hit or {cs for cs, _ in tied}
        message_cs = kept if message_cs is None else message_cs & kept
    for key, tied in tied_by_key.items():
        hinted = [(cs, v) for cs, v in tied if _hint_matches(v, hints.get(key))]
        shared = [(cs, v) for cs, v in hinted if cs in (message_cs or ())]
        pick = next((v for _, v in (shared or hinted)), None)
        if pick is None:
            pool = [(cs, v) for cs, v in tied if cs in (message_cs or ())] or tied
            fallback = next((v for cs, v in pool if cs == 'utf-8' and _reads_as_text(v)), pool[0][1])
            pick = next((v for want in declared for cs, v in pool if cs == want), fallback)
        result[key] = pick

    iframe = soup.find('iframe', id='a2')
    if iframe and iframe.get('src'):
        src = iframe['src']
        result["iframe_src"] = _source_url(src, detail_url)

    return result


def select_body_url(parts, iframe_src):
    """본문 fetch URL 선택: text/plain > iframe > text/html 순"""
    for part in parts:
        if 'text/plain' in (part.get('mime_type') or ''):
            return part['url'], 'text/plain'
    if iframe_src:
        return iframe_src, 'iframe'
    for part in parts:
        if 'text/html' in (part.get('mime_type') or ''):
            return part['url'], 'text/html'
    return None, None


def _message_path(msg_record, out_dir):
    code, msg_id = msg_record.get('archive_code'), msg_record.get('msg_id')
    if (archive_code_year_month(code) is None or code != code.upper()
            or not isinstance(msg_id, str) or not msg_id.strip()
            or any(ord(char) < 32 or ord(char) == 127 or char in '/\\' for char in msg_id)):
        raise ValueError('메시지의 archive_code/msg_id 신원을 확인하세요')
    path = out_dir / code / f'{msg_id}.json'
    if out_dir.is_symlink() or path.parent.is_symlink() or path.is_symlink():
        raise ValueError('메시지 출력은 일반 디렉터리와 파일을 사용해야 합니다')
    return path


def process_message(msg_record, out_dir):
    """메시지 1개 처리: 상세 fetch → 본문 fetch → JSON 저장"""
    msg_id = msg_record["msg_id"]
    detail_url = msg_record["detail_url"]
    archive_code = msg_record["archive_code"]

    out_path = _message_path(msg_record, out_dir)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    content, enc = fetch_with_rate_limit(detail_url)
    if content is None:
        result = {**msg_record, "fetch_status": "detail_failed",
                  "crawled_at": datetime.now().isoformat()}
        write_json_atomic(out_path, result)
        return "detail_failed"

    parsed = parse_detail_page(content, detail_url,
                               hints={"subject": msg_record.get("subject"),
                                      "sender_raw": msg_record.get("sender_raw")})
    if (not any(parsed.get(key) for key in ('subject', 'sender_raw', 'date_str'))
            and not parsed['parts'] and not parsed['iframe_src']):
        result = {**msg_record, 'fetch_status': 'detail_failed',
                  'crawled_at': datetime.now().isoformat()}
        write_json_atomic(out_path, result)
        return 'detail_failed'

    body_url, body_type = select_body_url(parsed["parts"], parsed["iframe_src"])
    body_plain = None
    fetch_status = "ok"

    if body_url:
        body_content, body_resp_enc = fetch_with_rate_limit(body_url)
        if body_content:
            charset = body_resp_enc or 'utf-8'
            if 'charset' in body_url.lower():
                try:
                    cs = body_url.split('charset')[1].split('&')[0].lstrip('=').lstrip('%3D')
                    charset = unquote(cs)
                except Exception:
                    pass
            body_plain = decode_body(body_content, charset)
            if body_plain is None:
                fetch_status = "body_failed"
        else:
            fetch_status = "body_failed"
    else:
        fetch_status = "no_body_url"

    result = {
        "wg": msg_record.get("wg"),
        "archive_code": archive_code,
        "msg_id": msg_id,
        "subject": parsed["subject"] or msg_record.get("subject"),
        "sender_raw": parsed["sender_raw"] or msg_record.get("sender_raw"),
        "date_str": parsed["date_str"] or msg_record.get("date_str"),
        "to_raw": parsed["to_raw"],
        "cc_raw": parsed["cc_raw"],
        "reply_to_raw": parsed["reply_to_raw"],
        "content_type": parsed["content_type"],
        "parts": parsed["parts"],
        "body_plain": body_plain,
        "body_type": body_type,
        "body_fetch_url": body_url,
        "detail_url": detail_url,
        "crawled_at": datetime.now().isoformat(),
        "fetch_status": fetch_status
    }

    write_json_atomic(out_path, result)
    return fetch_status


def crawl_details_for_wg(wg_key, workers=15, limit=None, retry_failed=False):
    """특정 WG의 메시지 상세 + 본문 수집

    반환값: 입력이 있고 이번 실행에서 가져오기 실패가 없으면 True. 호출부가 종료 코드로 옮긴다.
    종료 코드에 넣는 실패는 가져오기 실패(common.FETCH_FAILURE_STATUSES)뿐이고, 04_verify.py 와
    retry_until_done.sh 도 같은 상수를 기준으로 쓴다. 실패한 메시지는 messages/ 의 JSON 에
    fetch_status 로 남으므로 --retry-failed 가 그 값을 읽어 다시 가져온다.
    """
    if workers < 1 or (limit is not None and limit < 1):
        raise ValueError("workers와 limit은 1 이상이어야 합니다")
    index_path = source_path(wg_key) / "message_index.jsonl"
    out_dir = source_path(wg_key) / "messages"

    if not index_path.exists():
        print(f"  ✗ [{wg_key}] message_index.jsonl 없음 → 02_crawl_messages.py 먼저 실행")
        return False

    all_messages = []
    seen = set()
    with open(index_path, encoding='utf-8') as f:
        for line_number, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                message = json.loads(line)
                if not isinstance(message, dict) or not all(message.get(k) for k in ("msg_id", "archive_code")):
                    raise ValueError("msg_id/archive_code가 있는 객체가 필요합니다")
                path = _message_path(message, out_dir)
                if (path in seen or not isinstance(message.get('detail_url'), str)
                        or not message['detail_url'].strip()
                        or message.get('wg', wg_key) != wg_key):
                    raise ValueError('중복 메시지·detail URL·WG 신원을 확인하세요')
                url = urlsplit(message['detail_url'])
                query = parse_qs(url.query, keep_blank_values=True)
                keys = [key for key in query if key.upper() == 'A2']
                values = query[keys[0]] if len(keys) == 1 else []
                identity = values[0].split(';', 1) if len(values) == 1 else []
                if (url.scheme != 'https' or url.netloc != 'list.etsi.org'
                        or url.path != '/scripts/wa.exe' or url.fragment or len(keys) != 1
                        or len(identity) != 2 or identity[0].upper() != WG_LIST_NAMES[wg_key].upper()
                        or identity[1] != message['msg_id']):
                    raise ValueError('detail URL이 선택한 WG와 메시지 신원을 가리키는지 확인하세요')
                seen.add(path)
                all_messages.append(message)
            except (ValueError, TypeError) as exc:
                print(f"  ✗ [{wg_key}] {index_path}:{line_number}: {exc}")
                return False
    if not all_messages:
        print(f'  ✗ [{wg_key}] 메시지 인덱스가 비어 있습니다')
        return False

    # 이미 처리된 파일 목록을 한 번만 glob으로 수집
    done_paths = {p for p in out_dir.rglob("*.json")} if out_dir.exists() else set()

    def is_done(msg):
        p = _message_path(msg, out_dir)
        if p not in done_paths:
            return False
        try:
            data = json.loads(p.read_text(encoding='utf-8'))
            if (not isinstance(data, dict) or data.get('archive_code') != msg['archive_code']
                    or data.get('msg_id') != msg['msg_id']):
                return False
        except (OSError, ValueError):
            return False
        status = data.get('fetch_status')
        if not isinstance(status, str) or status not in ('ok', 'no_body_url', *FETCH_FAILURE_STATUSES):
            return False
        return not retry_failed or status in {'ok', 'no_body_url'}

    pending = [m for m in all_messages if not is_done(m)]
    if limit is not None:
        pending = pending[:limit]

    print(f"\n{'='*60}")
    print(f"[{wg_key}] 메시지 상세 + 본문 수집")
    print(f"  전체: {len(all_messages)}, 대기: {len(pending)}, workers: {workers}")
    print(f"  rate: {BUCKET_RATE} req/s (burst={BUCKET_CAP})")
    print(f"{'='*60}")

    if not pending:
        print(f"  ✓ [{wg_key}] 모두 처리됨")
        return True

    stats = {"ok": 0, "detail_failed": 0, "body_failed": 0, "no_body_url": 0}

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(process_message, m, out_dir): m for m in pending}
        done = 0
        for future in as_completed(futures):
            status = future.result()
            stats[status] = stats.get(status, 0) + 1
            done += 1
            if done % 100 == 0:
                print(f"  [{wg_key}] 진행: {done}/{len(pending)} | {stats}")

    n_fetch_failed = sum(stats.get(s, 0) for s in FETCH_FAILURE_STATUSES)
    mark = "✓" if n_fetch_failed == 0 else "✗"
    print(f"\n  {mark} [{wg_key}] 끝: {stats}")
    if n_fetch_failed:
        print(f"  ⚠ 다시 가져오기: --wg {wg_key} --retry-failed")
    return n_fetch_failed == 0


def main():
    parser = argparse.ArgumentParser(description='ETSI 메일 상세 + 본문 수집')
    parser.add_argument('--wg', default='ALL',
                        help='수집할 WG (예: RAN2, RAN1,RAN3, ALL)')
    parser.add_argument('--workers', type=positive_int, default=15,
                        help='병렬 workers 수 (기본: 15)')
    parser.add_argument('--limit', type=positive_int, default=None,
                        help='테스트용: 메시지 처리 개수 제한')
    parser.add_argument('--retry-failed', action='store_true',
                        help='미완료·실패 메시지 재시도(ok/no_body_url은 완료로 보존)')
    args = parser.parse_args()

    if args.wg.upper() == 'ALL':
        targets = list(WG_LIST_NAMES.keys())
    else:
        targets = [w.strip().upper() for w in args.wg.split(',')]

    invalid = [w for w in targets if w not in WG_LIST_NAMES]
    if invalid:
        print(f"✗ 잘못된 WG 이름: {invalid}")
        return 2

    failed_wgs = []
    for wg in targets:
        if not crawl_details_for_wg(wg, workers=args.workers, limit=args.limit,
                                    retry_failed=args.retry_failed):
            failed_wgs.append(wg)

    if failed_wgs:
        print(f"✗ 실패가 있는 WG: {failed_wgs}")
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
