import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

# PowerShell에서도 한글을 UTF-8로 출력합니다.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

BASE = Path(__file__).resolve().parent
LICENSES = {
    "CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
    "CC BY-SA 3.0": "https://creativecommons.org/licenses/by-sa/3.0/",
}


def required_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 항목이 없거나 비어 있습니다.")
    return value.strip()


def build_message(data):
    # 출처와 라이선스는 필드 아래의 Embed 바닥글에 배치합니다.
    title = required_text(data.get("title"), "제목")
    source = required_text(data.get("source_name"), "출처 이름")
    source_url = required_text(data.get("source_url"), "출처 링크")
    items = data.get("items")
    if not isinstance(items, list) or len(items) != 5:
        raise ValueError("수집 항목은 정확히 5건이어야 합니다.")
    fields = []
    for item in items:
        name = required_text(item.get("title"), "항목 제목")
        detail = required_text(item.get("detail"), "항목 설명")
        url = required_text(item.get("url"), "항목 링크")
        value = f"{detail}\n{url}"
        if len(name) > 256 or len(value) > 1024:
            raise ValueError("Discord 필드의 글자 수 제한을 초과했습니다.")
        fields.append({"name": name, "value": value, "inline": False})
    content = f"출처: {source}\n{source_url}"
    license_name = data.get("license")
    if license_name is not None:
        if license_name not in LICENSES:
            raise ValueError("확인되지 않은 라이선스입니다.")
        content += f"\n데이터 가공 · {license_name}\n{LICENSES[license_name]}"
    if len(title) > 256 or len(content) > 2048 or len(title) + len(content) + sum(len(f['name']) + len(f['value']) for f in fields) > 6000:
        raise ValueError("Discord 메시지의 글자 수 제한을 초과했습니다.")
    payload = {"embeds": [{"title": title, "fields": fields, "footer": {"text": content}}], "allowed_mentions": {"parse": []}}
    if len(payload["embeds"]) != 1 or len(fields) != len(items) or any(f["inline"] for f in fields):
        raise ValueError("Embed 또는 필드 수가 올바르지 않습니다.")
    return payload


def webhook_value():
    # .env가 있으면 해당 파일만 사용하고 없을 때만 환경 변수를 사용합니다.
    env_path = BASE / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == "DISCORD_WEBHOOK_URL":
                return value.strip().strip('"').strip("'")
        return ""
    return os.environ.get("DISCORD_WEBHOOK_URL", "").strip()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send(payload):
    url = webhook_value()
    if not url:
        print("전송 실패: .env에 DISCORD_WEBHOOK_URL을 설정해 주세요.")
        return 1
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in ("discord.com", "discordapp.com") or not parsed.path.startswith("/api/webhooks/") or parsed.query or parsed.fragment:
        print("전송 실패: Webhook 주소 형식을 확인해 주세요.")
        return 1
    request = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "cnc-discord-notifier/1.0"}, method="POST")
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
            if response.status == 204:
                print("전송 요청 성공 (HTTP 204). Discord 채널에서 표시를 확인해 주세요.")
                return 0
            print(f"전송 결과 확인 필요: HTTP {response.status}. 자동 재전송하지 않습니다.")
            return 1
    except urllib.error.HTTPError as error:
        if error.code in (401, 404):
            print(f"전송 실패 (HTTP {error.code}): 새 Webhook을 만들어 설정해 주세요.")
        elif error.code == 429:
            retry = error.headers.get("Retry-After", "")
            try:
                if not retry:
                    retry = json.loads(error.read().decode("utf-8")).get("retry_after", "")
                seconds = float(retry)
                if not (0 <= seconds < 1000000):
                    raise ValueError
                print(f"전송 제한 (HTTP 429): {seconds:g}초 기다려 주세요. 자동 재전송하지 않습니다.")
            except (ValueError, TypeError, AttributeError, UnicodeError):
                print("전송 제한 (HTTP 429): 대기 시간을 확인할 수 없습니다. 자동 재전송하지 않습니다.")
        else:
            print(f"전송 실패 (HTTP {error.code}). 자동 재전송하지 않습니다.")
        return 1
    except (OSError, ValueError):
        print("전송 결과를 확인할 수 없습니다. Discord 채널을 확인해 주세요. 자동 재전송하지 않습니다.")
        return 1


def main():
    parser = argparse.ArgumentParser(description="Discord 알림 미리보기와 전송")
    parser.add_argument("--send", action="store_true", help="Discord에 메시지를 한 번 전송")
    args = parser.parse_args()
    try:
        data = json.loads((BASE / "collected.json").read_text(encoding="utf-8-sig"))
        payload = build_message(data)
        if args.send:
            return send(payload)
        print("미리보기 (전송하지 않음):")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        print("검증 완료: Embed 1개, 필드 5개, 출처 및 라이선스 표시 확인")
        return 0
    except (OSError, ValueError, TypeError, AttributeError, json.JSONDecodeError):
        print("구성 실패: collected.json 또는 설정 파일을 확인해 주세요.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
