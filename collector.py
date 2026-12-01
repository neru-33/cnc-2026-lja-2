import json
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

# 한글 출력과 요청 식별 정보를 설정합니다.
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
BASE = Path(__file__).resolve().parent
OUTPUT = BASE / 'collected.json'
FEED = 'https://news.hada.io/rss/news'
UA = 'cnc-collector/1.0 (https://github.com/neru-33/cnc-2026-lja-2)'
KST = timezone(timedelta(hours=9))

# 요청 제한 응답은 지정된 시간 이후 한 번만 재시도합니다.
def fetch(url):
    for attempt in range(2):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt or not error.headers.get('Retry-After'):
                raise
            retry = error.headers['Retry-After']
            try:
                delay = float(retry)
            except ValueError:
                delay = (parsedate_to_datetime(retry) - datetime.now(timezone.utc)).total_seconds()
            time.sleep(max(0, delay))

# 피드의 필수 항목만 추출하고 중복 없이 최신순으로 정렬합니다.
def collect():
    robot = urllib.robotparser.RobotFileParser()
    robot.parse(fetch('https://news.hada.io/robots.txt').decode('utf-8').splitlines())
    if not robot.can_fetch(UA, FEED):
        raise RuntimeError('robots.txt에서 RSS 접근을 허용하지 않습니다.')
    root = ET.fromstring(fetch(FEED))
    ns = {'a': 'http://www.w3.org/2005/Atom'}
    if root.tag != '{http://www.w3.org/2005/Atom}feed':
        raise ValueError('Atom 피드가 아닙니다.')
    entries = []
    for entry in root.findall('a:entry', ns):
        title = (entry.findtext('a:title', default='', namespaces=ns) or '').strip()
        link = entry.find('a:link', ns)
        url = link.get('href', '').strip() if link is not None else ''
        published = entry.findtext('a:published', namespaces=ns) or entry.findtext('a:updated', namespaces=ns)
        if not title or not url or not published:
            raise ValueError('피드에 필수 항목이 없습니다.')
        date = datetime.fromisoformat(published.replace('Z', '+00:00'))
        if date.tzinfo is None:
            raise ValueError('게시 시각에 시간대가 없습니다.')
        date = date.astimezone(KST)
        entries.append((date, title, url))
    entries.sort(key=lambda item: item[0], reverse=True)
    items = []
    seen = set()
    for date, title, url in entries:
        if url in seen:
            continue
        seen.add(url)
        stamp = date.strftime('%Y-%m-%d %H:%M')
        items.append({'title': title, 'detail': '게시 시각: ' + stamp + ' KST', 'url': url, 'date_kst': stamp})
        if len(items) == 5:
            break
    if len(items) != 5:
        raise ValueError(f'중복을 제외한 글이 {len(items)}건으로 5건 미만입니다.')
    return {'source_id': 'geeknews', 'title': 'GeekNews 최신 개발 뉴스', 'source_name': 'GeekNews', 'source_url': FEED, 'license': None, 'collected_at': datetime.now(timezone.utc).isoformat(), 'items': items}

# 저장된 결과가 있으면 네트워크 요청 없이 재사용합니다.
def main():
    if OUTPUT.exists():
        result = json.loads(OUTPUT.read_text(encoding='utf-8'))
    else:
        result = collect()
        OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, ET.ParseError, RuntimeError) as error:
        print(f'수집 실패: {error}', file=sys.stderr)
        sys.exit(1)
