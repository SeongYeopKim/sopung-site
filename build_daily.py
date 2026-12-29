#!/usr/bin/env python3
"""코스마다의 날씨와 근처 축제를 docs/v1/daily.json 하나로 만든다. 표준 라이브러리만 쓴다.

    DATA_GO_KR_KEY=... python3 build_daily.py

키와 키가 든 주소는 어디에도 찍지 않는다. 예외 글에는 주소가 섞일 수 있어
예외의 종류만 말한다.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))

WEATHER_URL = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
FESTIVAL_URLS = {
    "ko": "https://apis.data.go.kr/B551011/KorService2/searchFestival2",
    "en": "https://apis.data.go.kr/B551011/EngService2/searchFestival2",
}
WINDOW_DAYS = 14
RADIUS_KM = 20.0
MAX_FESTIVALS = 3
BASE_HOURS = (2, 5, 8, 11, 14, 17, 20, 23)
DAYTIME = range(6, 22)
SKY = {1: "clear", 3: "cloudy", 4: "overcast"}
SKY_ORDER = ("clear", "cloudy", "overcast")
PRECIP = {1: "rain", 2: "sleet", 3: "snow", 4: "rain"}
# 연달아 이만큼 실패하면 남은 격자는 부르지 않는다(키가 막힌 때 오래 붙잡지 않게)
GIVE_UP_AFTER = 5


class ApiError(Exception):
    """글에는 주소도 서버가 준 문장도 넣지 않는다."""


def http_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as reply:
        return reply.read()


def call(url: str, key: str, get, **params) -> dict:
    """data.go.kr 요청 한 번. 답의 body를 준다."""
    query = urllib.parse.urlencode({"serviceKey": key, **params})
    for attempt in (1, 2):
        try:
            raw = get(f"{url}?{query}")
            break
        except urllib.error.HTTPError as error:
            error.close()
            raise ApiError(f"HTTP {int(error.code)}") from None
        except Exception as error:  # noqa: BLE001
            if attempt == 2:
                raise ApiError(f"연결 실패({type(error).__name__})") from None
    try:
        response = json.loads(raw.decode("utf-8"))["response"]
        code = str(response["header"]["resultCode"])
        if code not in ("00", "0000"):
            safe = code if re.fullmatch(r"[0-9]{1,4}", code) else "?"
            raise ApiError(f"결과 코드 {safe}")
        body = response["body"]
        if not isinstance(body, dict):
            raise TypeError
        return body
    except (ValueError, KeyError, TypeError):
        # 키 오류·한도 초과는 JSON을 달라고 해도 XML로 온다
        raise ApiError("뜻밖의 답(활용신청·키·한도 확인)") from None


def items_of(body: dict) -> list[dict]:
    """0건이면 items가 빈 글로 온다."""
    items = body.get("items")
    if not items:
        return []
    found = items.get("item", []) if isinstance(items, dict) else []
    found = found if isinstance(found, list) else [found]
    return [item for item in found if isinstance(item, dict)]


# --- 날씨 -------------------------------------------------------------------

def to_grid(lat: float, lng: float) -> tuple[int, int]:
    """위경도를 기상청 5km 격자로 바꾼다(기상청 단기예보 활용가이드의 LCC 식)."""
    re_ = 6371.00877 / 5.0
    slat1, slat2 = math.radians(30.0), math.radians(60.0)
    olon, olat = math.radians(126.0), math.radians(38.0)
    xo, yo = 43, 136

    def t(phi: float) -> float:
        return math.tan(math.pi * 0.25 + phi * 0.5)

    sn = math.log(math.cos(slat1) / math.cos(slat2)) / math.log(t(slat2) / t(slat1))
    sf = t(slat1) ** sn * math.cos(slat1) / sn
    ro = re_ * sf / t(olat) ** sn
    ra = re_ * sf / t(math.radians(lat)) ** sn
    theta = math.radians(lng) - olon
    if theta > math.pi:
        theta -= 2 * math.pi
    if theta < -math.pi:
        theta += 2 * math.pi
    theta *= sn
    return (int(math.floor(ra * math.sin(theta) + xo + 0.5)),
            int(math.floor(ro - ra * math.cos(theta) + yo + 0.5)))


def base_of(now: dt.datetime) -> tuple[str, str]:
    """지금 받을 수 있는 마지막 발표 시각. 발표 뒤 15분을 기다린다."""
    ready = now.astimezone(KST) - dt.timedelta(minutes=15)
    for hour in reversed(BASE_HOURS):
        if ready.hour >= hour:
            return ready.strftime("%Y%m%d"), f"{hour:02d}00"
    return (ready - dt.timedelta(days=1)).strftime("%Y%m%d"), "2300"


def number(value) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    # 900 이상·-900 이하는 「값 없음」
    return parsed if math.isfinite(parsed) and -900 < parsed < 900 else None


def whole(value: float | None):
    if value is None:
        return None
    return int(value) if value == int(value) else value


def daily_weather(items: list[dict], today: str) -> list[dict]:
    """예보 항목을 날짜별로 묶는다. 하늘·비는 06~21시를 본다."""
    days: dict[str, dict] = {}
    for item in items:
        date, time = str(item.get("fcstDate", "")), str(item.get("fcstTime", ""))
        category, value = item.get("category"), number(item.get("fcstValue"))
        if len(date) != 8 or date < today or not time[:2].isdigit() or value is None:
            continue
        day = days.setdefault(date, {"TMN": None, "TMX": None, "SKY": [], "PTY": [], "POP": [], "WSD": []})
        if category in ("TMN", "TMX"):
            day[category] = value
        elif category in ("SKY", "PTY", "POP", "WSD") and int(time[:2]) in DAYTIME:
            day[category].append(value)

    result = []
    for date in sorted(days):
        day = days[date]
        skies = Counter(SKY[int(v)] for v in day["SKY"] if int(v) in SKY)
        # 가장 잦은 하늘. 같으면 더 흐린 쪽
        sky = max(skies, key=lambda s: (skies[s], SKY_ORDER.index(s))) if skies else None
        kinds = {PRECIP[int(v)] for v in day["PTY"] if int(v) in PRECIP}
        if not day["PTY"]:
            precip = None
        elif not kinds:
            precip = "none"
        elif len(kinds) == 1:
            precip = kinds.pop()
        else:
            precip = "sleet"
        row = {
            "date": f"{date[:4]}-{date[4:6]}-{date[6:]}",
            "sky": sky,
            "precip": precip,
            "tmin": whole(day["TMN"]),
            "tmax": whole(day["TMX"]),
            "pop": whole(max(day["POP"], default=None)),
            "wind_ms": whole(max(day["WSD"], default=None)),
        }
        # 자정 한 칸만 걸친 마지막 날은 버린다
        if any(row[k] is not None for k in ("sky", "precip", "tmin", "tmax")):
            result.append(row)
    return result


def grid_weather(nx: int, ny: int, key: str, now: dt.datetime, get) -> list[dict]:
    today = now.astimezone(KST).strftime("%Y%m%d")

    def fetch(base_date: str, base_time: str) -> list[dict]:
        body = call(WEATHER_URL, key, get, pageNo=1, numOfRows=1500, dataType="JSON",
                    base_date=base_date, base_time=base_time, nx=nx, ny=ny)
        found = items_of(body)
        if not found:
            raise ApiError("예보가 비었음")
        return found

    base_date, base_time = base_of(now)
    days = daily_weather(fetch(base_date, base_time), today)
    iso = f"{today[:4]}-{today[4:6]}-{today[6:]}"
    first = next((d for d in days if d["date"] == iso), None)
    # 낮에 낸 발표에는 오늘 최저·최고가 없다. 새벽 발표에서 그것만 가져온다
    if (first and (first["tmin"] is None or first["tmax"] is None)
            and base_date == today and base_time != "0200"):
        try:
            early = daily_weather(fetch(today, "0200"), today)
        except ApiError:
            early = []
        for day in early:
            if day["date"] == iso:
                for name in ("tmin", "tmax"):
                    if first[name] is None:
                        first[name] = day[name]
    return days


def center(points: list[list[float]]) -> tuple[float, float]:
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def all_weather(places: dict, key: str, now: dt.datetime, get) -> tuple[dict, int, int]:
    """(코스 id → 날씨, 성공한 격자 수, 실패한 격자 수). 같은 격자는 한 번만 부른다."""
    grids = {cid: to_grid(*center(points)) for cid, points in places.items() if points}
    found: dict[tuple[int, int], list] = {}
    ok = failed = streak = 0
    for grid in sorted(set(grids.values())):
        if streak >= GIVE_UP_AFTER:
            failed += 1
            continue
        try:
            found[grid] = grid_weather(*grid, key, now, get)
            ok += 1
            streak = 0
        except ApiError as error:
            warn(f"날씨 {grid[0]},{grid[1]}: {error}")
            failed += 1
            streak += 1
    return {cid: found.get(grids.get(cid), []) for cid in places}, ok, failed


# --- 축제 -------------------------------------------------------------------

def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def day_of(value) -> dt.date | None:
    try:
        return dt.datetime.strptime(str(value), "%Y%m%d").date()
    except ValueError:
        return None


def parse_festivals(items: list[dict], today: dt.date) -> list[dict]:
    """오늘부터 14일 안에 열리고 좌표가 있는 것만."""
    last = today + dt.timedelta(days=WINDOW_DAYS - 1)
    result = []
    for item in items:
        name = str(item.get("title") or "").strip()
        start, end = day_of(item.get("eventstartdate")), day_of(item.get("eventenddate"))
        lat, lng = number(item.get("mapy")), number(item.get("mapx"))
        if not name or not start or not end or start > last or end < today:
            continue
        if not lat or not lng:
            continue
        result.append({
            "name": name,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "place": str(item.get("addr1") or "").strip() or None,
            "at": (lat, lng),
        })
    return result


def fetch_festivals(url: str, key: str, today: dt.date, get) -> list[dict]:
    rows: list[dict] = []
    for page in range(1, 11):
        # 몇 달 전에 시작해 아직 여는 것도 받도록 시작일을 한 해 앞으로 둔다
        body = call(url, key, get, MobileOS="ETC", MobileApp="sopung", _type="json",
                    numOfRows=1000, pageNo=page,
                    eventStartDate=(today - dt.timedelta(days=365)).strftime("%Y%m%d"))
        found = items_of(body)
        rows.extend(found)
        if not found or len(rows) >= int(number_or_zero(body.get("totalCount"))):
            break
    return parse_festivals(rows, today)


def number_or_zero(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0


def near(points: list[list[float]], festivals: list[dict]) -> list[dict]:
    """코스의 어느 지점에서든 20km 안, 가까운 순 셋."""
    if not points:
        return []
    scored = []
    for festival in festivals:
        km = min(distance_km((p[0], p[1]), festival["at"]) for p in points)
        if km <= RADIUS_KM:
            scored.append((km, festival["start"], festival["name"], festival))
    scored.sort(key=lambda row: row[:3])
    result, names = [], set()
    for km, _, name, festival in scored:
        if name in names:
            continue
        names.add(name)
        result.append({**{k: festival[k] for k in ("name", "start", "end", "place")},
                       "distance_km": round(km, 1)})
        if len(result) == MAX_FESTIVALS:
            break
    return result


# --- 모으기 -----------------------------------------------------------------

def warn(message: str) -> None:
    print(f"::warning::{message}", file=sys.stderr)


def build(places: dict, key: str, now: dt.datetime, get=http_get) -> dict | None:
    """성공한 것만 싣는다. 날씨가 하나도 없으면 None: 있던 파일의 날씨를 지우지 않는다."""
    weather, grids_ok, _ = all_weather(places, key, now, get)
    if not grids_ok:
        return None
    today = now.astimezone(KST).date()
    festivals: dict[str, list] = {}
    for language, url in FESTIVAL_URLS.items():
        try:
            festivals[language] = fetch_festivals(url, key, today, get)
        except ApiError as error:
            warn(f"축제 {language}: {error}")
    return {
        "schema_version": 1,
        "generated_at": now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "courses": {
            cid: {
                "weather": weather[cid],
                "festivals": {
                    language: near(points, festivals.get(language, []))
                    for language in FESTIVAL_URLS
                },
            }
            for cid, points in sorted(places.items())
        },
    }


def read_key(environ) -> str:
    key = environ.get("DATA_GO_KR_KEY", "").strip()
    # 포털의 「Encoding」 키를 넣어도 두 번 감싸지지 않게
    return urllib.parse.unquote(key) if "%" in key else key


def run(places_path: Path, out: Path, environ=os.environ, get=http_get, now=None) -> int:
    key = read_key(environ)
    if not key:
        print("DATA_GO_KR_KEY가 없다", file=sys.stderr)
        return 1
    places = json.loads(places_path.read_text(encoding="utf-8"))["courses"]
    result = build(places, key, now or dt.datetime.now(KST), get)
    if result is None:
        print("날씨를 받지 못해 파일을 바꾸지 않았다", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n",
                    encoding="utf-8")
    temp.replace(out)
    print(f"코스 {len(places)}개를 {out.name}에 썼다")
    return 0


def main() -> int:
    try:
        return run(ROOT / "places.json", ROOT / "docs/v1/daily.json")
    except Exception as error:  # noqa: BLE001
        # 추적 글에는 키가 든 주소가 섞일 수 있다
        print(f"실패: {type(error).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
