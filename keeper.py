#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CatTV 定制直播源 · 每周自愈优选引擎

流程：公开清单采集 -> 频道归一与四类分组 -> HLS 首包/切片实测 ->
      稳定性 + 低延迟评分 -> 多线路优选 -> 生成 CatTV/AVBox 配置与状态报告。

仅使用 Python 标准库；不托管、不转存、不分发任何音视频内容。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import gzip
import html
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections import defaultdict

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 CatTV-AutoSource/1.0"

GROUPS = ["中央", "地方", "港澳台", "轮播"]

# 点播仅索引中央广播电视总台官网（tv.cctv.com）公开免费视频，不含任何第三方聚合或盗版资源
VOD_PAGES = [
    ("最新", "https://tv.cctv.com/"),
    ("新闻", "https://tv.cctv.com/cctv13/"),
    ("综合", "https://tv.cctv.com/cctv1/"),
    ("财经", "https://tv.cctv.com/cctv2/"),
    ("文艺", "https://tv.cctv.com/cctv3/"),
    ("体育", "https://tv.cctv.com/cctv5/"),
    ("电影", "https://tv.cctv.com/cctv6/"),
    ("纪录", "https://tv.cctv.com/cctv9/"),
    ("科教", "https://tv.cctv.com/cctv10/"),
    ("戏曲", "https://tv.cctv.com/cctv11/"),
    ("社会与法", "https://tv.cctv.com/cctv12/"),
    ("少儿", "https://tv.cctv.com/cctv14/"),
    ("电影", "https://tv.cctv.com/cctv6/m/"),
]

# 首页与各频道页采到的视频按官方元数据重新归类，避免大量内容堆在「最新」里
VOD_CATEGORY_RULES = [
    ("电影", r"(电影|佳片有约|影视留声机|世界电影之旅|影人|银幕|票房|首映|剧透|大片|导演|演员)"),
    ("纪录", r"(纪录|纪实|自然|考古|探秘|探索|动物|宇宙|地球|生命|非遗|舌尖|航拍|文物|国宝)"),
    ("体育", r"(体育|足球|篮球|乒乓|奥运|亚运|世界杯|赛事|田径|游泳|CBA|NBA|羽毛球|排球)"),
    ("财经", r"(财经|经济|财报|市场|消费|金融|产业|价格|GDP|投资|乡村振兴|共富)"),
    ("社会与法", r"(法治|法律|社会与法|今日说法|一线|庭审|案例|普法|平安|法律讲堂)"),
    ("戏曲", r"(戏曲|京剧|越剧|豫剧|评剧|黄梅戏|名家|梨园|曲艺)"),
    ("文艺", r"(文艺|综艺|春晚|晚会|歌舞|音乐|星光|主持人大赛|中国文艺|回声嘹亮)"),
    ("科教", r"(科教|科技|科普|健康|医学|教育|公开课|实验|创新|人工智能|AI|航天|载人)"),
    ("少儿", r"(少儿|动画|儿童|动漫|大风车|智慧树|童话)"),
    ("新闻", r"(新闻|联播|焦点访谈|访谈|直播间|东方时空|朝闻天下|共同关注|1\+1|周刊|记者|时政)"),
    ("综合", r"(综合|特别节目|系列|专题|对话|观察|解码|节目)"),
]

# iptv-org 等英文台名归一到中文常用名，避免同一频道重复出现
ALIASES = {
    "cctv1": "CCTV1", "cctv2": "CCTV2", "cctv3": "CCTV3", "cctv4": "CCTV4",
    "cctv5": "CCTV5", "cctv5+": "CCTV5+", "cctv6": "CCTV6", "cctv7": "CCTV7",
    "cctv8": "CCTV8", "cctv9": "CCTV9", "cctv10": "CCTV10", "cctv11": "CCTV11",
    "cctv12": "CCTV12", "cctv13": "CCTV13", "cctv14": "CCTV14", "cctv15": "CCTV15",
    "cctv16": "CCTV16", "cctv17": "CCTV17", "cctv4k": "CCTV4K", "cctv4k超高清": "CCTV4K",
    "cgtn": "CGTN", "cgtnenglish": "CGTN英语", "cgtnfrancais": "CGTN法语",
    "cgtnespanol": "CGTN西语", "cgtnarabic": "CGTN阿语", "cgtnrussian": "CGTN俄语",
    "cgtndocumentary": "CGTN纪录",
    "cgnt新闻频道": "CGTN新闻频道",
}

REJECT_NAME = (
    "支持作者", "赞助", "打赏", "广告", "推广", "二维码", "卡密", "测试", "解密",
    "geo-blocked", "成人", "色情", "porn", "xxx", "sex", "博彩", "赌博",
    "韩国", "日本", "韩剧", "日剧", "欧美", "俄语", "korean", "japanese", "russian",
)
REJECT_URL = (".mp4", ".mkv", ".avi", ".flv", "/audio/", "youtube.com", "bilibili.com/live")

CENTRAL_PAT = re.compile(
    r"(^|[^a-z0-9])(cctv|cgtn|cetv|央视|中央广播电视总台|中国教育(电视)?台|"
    r"中国之声|央视频)", re.I,
)
HKMT_PAT = re.compile(
    r"(香港|澳门|台湾|台港|港澳|tvb|翡翠台|明珠台|亚视|ativ|viutv|hoy\s*tv|hoy78|"
    r"港台|有线电视|now\s*tv|澳广视|tdm|台视|中视|华视|公视|民视|三立|东森|中天|"
    r"纬来|八大|年代|壹电视|tvbs|寰宇|靖天|福斯台湾|台湾台|台语|"
    r"hktv|rthk|hoystream|myvideo|catchplay)", re.I,
)
CAROUSEL_GROUP = {
    "电影频道", "影视频道", "纪录频道", "纪录人文", "春晚频道", "儿童频道",
    "少儿动漫", "音乐频道", "戏曲频道", "轮播", "轮播频道", "经典剧场",
    "电视剧场", "剧场", "怀旧频道",
}
CAROUSEL_PAT = re.compile(
    r"(轮播|轮播台|剧场|影院|电影|大片|春晚|动画|卡通|动漫|怀旧|重温|"
    r"纪录片|纪录|戏曲|相声|小品|音乐欣赏|影视|港剧|剧集|电视剧|连续剧|"
    r"疯狂动物城|喜羊羊|哆啦a梦|名侦探柯南|海绵宝宝|七龙珠|猫和老鼠|"
    r"中华小当家|灌篮高手|刘德华|周星驰|古天乐|成龙|李连杰)", re.I,
)
CN_PROVINCES = (
    "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "内蒙古",
    "广西", "西藏", "宁夏", "新疆", "兵团", "深圳", "广州", "杭州", "南京",
    "成都", "武汉", "西安", "苏州", "青岛", "大连", "厦门", "宁波", "济南",
    "福州", "昆明", "长沙", "郑州", "合肥", "南昌", "太原", "石家庄", "沈阳",
    "长春", "哈尔滨", "兰州", "银川", "西宁", "乌鲁木齐", "拉萨", "南宁",
    "海口", "呼和浩特", "贵州", "卫视", "综合", "新闻", "都市", "生活", "科教",
    "财经", "体育", "少儿", "文艺", "公共", "影视频道", "交通", "美食", "旅游",
)


def now_iso() -> str:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")


def load_config() -> dict:
    with open(os.path.join(BASE_DIR, "config.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def http_get(url: str, timeout: float = 5.0, max_bytes: int | None = None,
             range_bytes: int | None = None,
             tail_bytes: int | None = None) -> tuple[dict, bytes]:
    """返回 (元信息, 字节内容)，元信息含 status / ttfb_ms / total_ms / headers。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
        "Connection": "close",
    })
    if tail_bytes:
        req.add_header("Range", "bytes=-%d" % tail_bytes)
    elif range_bytes:
        req.add_header("Range", "bytes=0-%d" % (range_bytes - 1))
    started = time.monotonic()
    ttfb = 0.0
    # 央视网官方视频接口部分 CDN 节点仍使用旧式 TLS 重协商，OpenSSL 3 默认拒绝；
    # 仅对该已知官方域名放开这一个选项，其余请求保持默认严格校验。
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    ctx = None
    if host == "vdn.apps.cntv.cn" and hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
        ctx = ssl.create_default_context()
        ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        status = getattr(resp, "status", resp.getcode())
        headers = resp.headers
        first = resp.read(1)
        ttfb = (time.monotonic() - started) * 1000
        chunks = [first] if first else []
        size = len(first)
        while True:
            if max_bytes is not None and size >= max_bytes:
                break
            want = 16384 if max_bytes is None else min(16384, max_bytes - size)
            chunk = resp.read(want)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        body = b"".join(chunks)
    total = (time.monotonic() - started) * 1000
    enc = (headers.get("Content-Encoding") or "").lower()
    if enc == "gzip":
        try:
            body = gzip.decompress(body)
        except Exception:
            pass
    elif enc == "deflate":
        try:
            body = zlib.decompress(body)
        except Exception:
            pass
    info = {
        "status": status,
        "ttfb_ms": round(ttfb, 1),
        "total_ms": round(total, 1),
        "content_type": headers.get("Content-Type", ""),
        "bytes": len(body),
    }
    return info, body


def fetch_text(url: str, timeout: float = 12.0) -> str | None:
    for attempt in range(2):
        try:
            _, body = http_get(url, timeout=timeout)
            for enc in ("utf-8-sig", "utf-8", "gb18030"):
                try:
                    return body.decode(enc)
                except UnicodeDecodeError:
                    continue
            return body.decode("utf-8", "ignore")
        except Exception as exc:
            if attempt == 1:
                print("  [warn] 清单获取失败 %s: %s" % (url, exc), file=sys.stderr)
    return None


def norm_url(url: str) -> str:
    """去掉默认端口以便去重，保留其余查询参数。"""
    p = urllib.parse.urlsplit(url)
    host = p.hostname or ""
    port = p.port
    if port in (80, 443):
        netloc = host
        if p.username:
            netloc = p.username + ("@" + netloc)
        return urllib.parse.urlunsplit((p.scheme, netloc, p.path, p.query, p.fragment))
    return url


def attr(line: str, key: str) -> str:
    m = re.search(key + r'="([^"]*)"', line)
    return m.group(1).strip() if m else ""


def clean_name(raw: str) -> str:
    s = raw.strip()
    s = re.sub(r"\[[^\]]*\]|（[^）]*）|\([^)]*\)|【[^】]*】", "", s)
    s = re.sub(r"\b(1080P|720P|540P|4K|8K|HD|UHD|FHD|蓝光|超清|高清|标清|频道)\b",
               "", s, flags=re.I)
    s = re.sub(r"\bCGNT\b", "CGTN", s, flags=re.I)
    s = s.replace("\u3000", " ").strip(" -_·|")
    return s or raw.strip()


def canonical_key(name: str) -> str:
    key = clean_name(name).lower()
    key = ALIASES.get(key, key)
    key = re.sub(r"[\s\-_+·|()\[\]【】（）]", "", key)
    key = re.sub(r"(1080p|720p|4k|8k|hd|uhd|高清|超清|蓝光)$", "", key)
    m = re.match(r"^(cctv\d+\+?)[a-z\u4e00-\u9fff]+$", key)
    if m:
        key = m.group(1)
    return key or name.strip().lower()


STRONG_CAROUSEL_PAT = re.compile(
    r"(轮播|春晚|电影|剧场|影院|大片|怀旧|重温|经典剧|港剧|剧集|动漫|卡通|"
    r"纪录片|刘德华|周星驰|古天乐|成龙|李连杰|喜羊羊|哆啦a梦|名侦探柯南)", re.I,
)


def is_chinese_channel(name: str, tvg_id: str = "") -> bool:
    """仅保留中文频道及明确的中国官方英文标识，剔除外语国际频道。"""
    if re.search(r"[\u4e00-\u9fff]", name):
        return True
    return bool(re.search(r"^(cctv|cgtn|cetv)", name, re.I))


def classify(entry: dict) -> str | None:
    name = entry["name"]
    low = name.lower()
    if any(k in low for k in REJECT_NAME):
        return None
    group = entry.get("group", "")
    tvg_id = entry.get("tvg_id", "").lower()
    region = entry.get("region", "")
    if not is_chinese_channel(name, tvg_id):
        return None

    has_cn_prefix = any(name.startswith(p) for p in CN_PROVINCES)

    # 1. 港澳台优先（避免港澳台电影/音乐频道被误分到轮播）
    if "港澳台" in group or "港·澳·台" in group or HKMT_PAT.search(name):
        return "港澳台"

    # 2. 中央级频道（CCTV / CGTN / CETV 等）
    if CENTRAL_PAT.search(name) or "央视" in group or "央视频道" in group:
        return "中央"

    # 3. 地方省市频道（省市台名开头且非明确轮播，避免“浙江少儿”“湖南电视剧”被误判）
    if has_cn_prefix and not STRONG_CAROUSEL_PAT.search(name):
        return "地方"

    # 4. 轮播/点播循环频道
    if group in CAROUSEL_GROUP or any(k in group for k in ("电影", "剧场", "春晚", "动漫", "少儿动漫", "纪录人文")):
        return "轮播"
    if STRONG_CAROUSEL_PAT.search(name) or re.search(r"(19|20)\d{2}年春晚", name):
        return "轮播"
    if CAROUSEL_PAT.search(name) and not any(p in name for p in ("卫视", "新闻", "综合")):
        return "轮播"

    # 5. 其余中国大陆地方频道
    if any(p in name for p in CN_PROVINCES) or any(p in group for p in CN_PROVINCES):
        return "地方"
    if any(k in group for k in ("地方", "卫视", "央视", "卫视频道")) or region == "港澳台":
        return "地方" if region != "港澳台" else "港澳台"
    if re.search(r"[\u4e00-\u9fff]", name) and not re.search(r"[a-z]{4,}", low):
        return "地方"
    return None


def parse_m3u(text: str, catalog: dict) -> list[dict]:
    out: list[dict] = []
    pending: dict | None = None
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            comma = line.rfind(",")
            name = clean_name(line[comma + 1:].strip()) if comma > 0 else ""
            pending = {
                "name": name,
                "group": attr(line, "group-title"),
                "logo": attr(line, "tvg-logo"),
                "tvg_id": attr(line, "tvg-id"),
                "tvg_name": attr(line, "tvg-name"),
                "catalog": catalog["name"],
                "priority": catalog.get("priority", 50),
                "region": catalog.get("region", ""),
            }
        elif line.startswith("#"):
            continue
        elif pending and (line.startswith("http://") or line.startswith("https://")):
            item = dict(pending)
            item["url"] = line.split("|", 1)[0].strip()
            out.append(item)
            # 同一 #EXTINF 可跟多行备用地址，直到下一个 #EXTINF 为止
    return out


def parse_txt(text: str, catalog: dict) -> list[dict]:
    out: list[dict] = []
    group = ""
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith("#EXTM3U"):
            continue
        if line.endswith("#genre#"):
            group = line.split(",", 1)[0].strip()
            continue
        if "," not in line:
            continue
        name, urls = line.split(",", 1)
        for url in urls.split("#"):
            url = url.strip()
            if url.startswith(("http://", "https://")):
                out.append({
                    "name": clean_name(name),
                    "group": group,
                    "logo": "",
                    "tvg_id": "",
                    "tvg_name": "",
                    "catalog": catalog["name"],
                    "priority": catalog.get("priority", 50),
                    "region": catalog.get("region", ""),
                    "url": url,
                })
    return out


def parse_json_live(text: str, catalog: dict) -> list[dict]:
    data = json.loads(text)
    if isinstance(data, dict) and isinstance(data.get("lives"), list):
        groups = data["lives"]
    elif isinstance(data, list):
        groups = data
    else:
        return []
    out: list[dict] = []
    for obj in groups:
        if not isinstance(obj, dict):
            continue
        gname = obj.get("group", obj.get("name", ""))
        for ch in obj.get("channels", obj.get("channel", [])):
            if not isinstance(ch, dict):
                continue
            for u in ch.get("urls", []):
                u = str(u).split("$", 1)[0].strip()
                if u.startswith(("http://", "https://")):
                    out.append({
                        "name": clean_name(str(ch.get("name", ""))),
                        "group": gname,
                        "logo": ch.get("logo", ""),
                        "tvg_id": ch.get("tvg-id", ""),
                        "tvg_name": ch.get("tvg-name", ""),
                        "catalog": catalog["name"],
                        "priority": catalog.get("priority", 50),
                        "region": catalog.get("region", ""),
                        "url": u,
                    })
    return out


def collect(cfg: dict) -> tuple[list[dict], list[dict]]:
    catalogs = list(cfg["catalogs"])
    for i, url in enumerate(cfg.get("extra_sources", [])):
        catalogs.append({"name": "自定义候选%d" % (i + 1), "url": url, "priority": 95})
    entries: list[dict] = []
    report: list[dict] = []
    for cat in catalogs:
        text = fetch_text(cat["url"])
        if not text:
            report.append({"name": cat["name"], "url": cat["url"], "ok": False, "entries": 0})
            continue
        stripped = text.lstrip("\ufeff \t\r\n")
        try:
            if stripped.startswith("[") or stripped.startswith("{"):
                items = parse_json_live(stripped, cat)
            elif stripped.startswith("#EXTM3U"):
                items = parse_m3u(stripped, cat)
            else:
                items = parse_txt(stripped, cat)
        except Exception as exc:
            print("  [warn] 清单解析失败 %s: %s" % (cat["name"], exc), file=sys.stderr)
            items = []
        report.append({"name": cat["name"], "url": cat["url"], "ok": True, "entries": len(items)})
        entries.extend(items)
        print("  [catalog] %-28s %4d 条" % (cat["name"], len(items)))
    return entries, report


def parse_datetime(text: str) -> dt.datetime | None:
    try:
        s = text.strip().replace("Z", "+00:00")
        d = dt.datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d
    except Exception:
        return None


def probe_url(url: str, probe_cfg: dict) -> dict:
    """实测 HLS 清单 + 首个媒体切片，返回稳定性与延时指标。"""
    timeout = float(probe_cfg.get("timeout", 4.0))
    res = {"url": url, "ok": False, "error": "", "status": 0,
           "ttfb_ms": 0.0, "segment_ms": 0.0, "segment_ttfb_ms": 0.0,
           "startup_ms": 0.0, "network_ms": 0.0,
           "latency_ms": 0.0, "target_duration": 0.0,
           "program_date": "", "stale_hours": 0.0}
    try:
        info, body = http_get(url, timeout=timeout, max_bytes=32768)
        res["status"] = info["status"]
        res["ttfb_ms"] = info["ttfb_ms"]
        if info["status"] not in (200, 206):
            res["error"] = "http_%d" % info["status"]
            return res
        text = body.decode("utf-8", "ignore")
        if "#EXTM3U" not in text[:128]:
            res["error"] = "not_hls"
            return res
        if "#EXT-X-ENDLIST" in text:
            res["error"] = "vod_endlist"
            return res
        # 长点播清单（如整场春晚 HLS）可能超过 32KB 截断上限，#EXT-X-ENDLIST 只在尾部；
        # 补查尾部 Range，避免把静态点播文件误判为直播。
        if len(body) >= 32768:
            try:
                tinfo, tail = http_get(url, timeout=timeout, max_bytes=32768, tail_bytes=32768)
                if tinfo["status"] == 206 and b"#EXT-X-ENDLIST" in tail:
                    res["error"] = "vod_endlist"
                    return res
            except Exception:
                pass
        m = re.search(r"#EXT-X-TARGETDURATION:(\d+(?:\.\d+)?)", text)
        target = float(m.group(1)) if m else 0.0
        res["target_duration"] = target
        m = re.search(r"#EXT-X-PROGRAM-DATE-TIME:([^\r\n]+)", text)
        if m:
            res["program_date"] = m.group(1).strip()
            parsed = parse_datetime(res["program_date"])
            if parsed:
                age = (dt.datetime.now(dt.timezone.utc) - parsed).total_seconds() / 3600.0
                res["stale_hours"] = round(max(0.0, age), 2)
        lines = [ln.strip() for ln in text.replace("\r\n", "\n").split("\n") if ln.strip()]
        seg_url = ""
        for idx, ln in enumerate(lines):
            if ln.startswith("#EXTINF:"):
                for nxt in lines[idx + 1:]:
                    if nxt.startswith("#"):
                        continue
                    seg_url = urllib.parse.urljoin(url, nxt)
                    break
                break
        if not seg_url:
            # 可能是二级播放列表，取第一行 URL
            for ln in lines:
                if not ln.startswith("#") and ln.startswith("http"):
                    seg_url = ln
                    break
        if probe_cfg.get("verify_segment", True) and seg_url:
            sinfo, sbody = http_get(seg_url, timeout=timeout,
                                    max_bytes=int(probe_cfg.get("segment_bytes", 65536)),
                                    range_bytes=int(probe_cfg.get("segment_bytes", 65536)))
            res["segment_ms"] = sinfo["total_ms"]
            res["segment_ttfb_ms"] = sinfo["ttfb_ms"]
            res["segment_status"] = sinfo["status"]
            res["segment_bytes"] = sinfo["bytes"]
            if sinfo["status"] not in (200, 206) or sinfo["bytes"] < 512:
                res["error"] = "segment_%d" % sinfo["status"]
                return res
        # 启播网络耗时取首包时间（不受 Range 被忽略时整段下载影响）
        seg_wait = res["segment_ttfb_ms"] or res["segment_ms"]
        res["startup_ms"] = round(res["ttfb_ms"] + seg_wait, 1)
        res["network_ms"] = res["startup_ms"]
        # 预估端到端延时：启播网络耗时 + 一个切片时长（HLS 固有滞后）
        res["latency_ms"] = round(res["startup_ms"] + target * 1000, 1)
        res["ok"] = True
        return res
    except urllib.error.HTTPError as exc:
        res["status"] = exc.code
        res["error"] = "http_%d" % exc.code
    except Exception as exc:
        res["error"] = type(exc).__name__.lower()
    return res


def score_url(res: dict, entry: dict, probe_cfg: dict) -> float:
    if not res["ok"]:
        return 0.0
    s = 100.0
    s -= min(45.0, res["network_ms"] / 45.0)
    s -= min(22.0, res["target_duration"] * 2.6)
    s -= min(8.0, res["segment_ms"] / 400.0)
    if res["url"].startswith("https://"):
        s += 6.0
    host = urllib.parse.urlparse(res["url"]).hostname or ""
    if any(t in host for t in probe_cfg.get("trusted_hosts", [])):
        s += 9.0
    s += min(8.0, entry.get("priority", 50) * 0.07)
    hours = res.get("stale_hours", 0.0)
    if hours > float(probe_cfg.get("stale_reject_hours", 48)):
        return 0.0
    if hours > float(probe_cfg.get("stale_warn_hours", 6)):
        s -= 28.0
    elif not res.get("program_date"):
        s -= 8.0
    if res.get("segment_status") == 200 and res.get("segment_bytes", 0) > 200000:
        s -= 4.0  # Range 被忽略，首包偏大
    return round(max(0.0, min(100.0, s)), 1)


def _vod_page_info(url: str, category: str) -> dict | None:
    text = fetch_text(url, timeout=8.0)
    if not text:
        return None
    m = re.search(r'var\s+guid\s*=\s*["\']([0-9a-fA-F]{32})["\']', text)
    if not m:
        return None
    title = re.search(r"<title>(.*?)</title>", text, re.S | re.I)
    name = html.unescape(title.group(1)) if title else ""
    name = re.split(r"[_|]", name)[0].strip()
    name = re.sub(r"\s+", " ", name)
    if not name:
        return None
    date = re.search(r"/(\d{4})/(\d{2})/(\d{2})/VIDE", url)
    pubdate = "%s-%s-%s" % date.groups() if date else ""
    return {"guid": m.group(1).lower(), "name": name, "category": category,
            "page": url, "pubdate": pubdate}


def _vod_stream_info(item: dict) -> dict | None:
    """取央视网官方公开接口元数据 + 实测 HLS 主/备线路。"""
    api_url = "https://vdn.apps.cntv.cn/api/getHttpVideoInfo.do?pid=" + item["guid"]
    text = fetch_text(api_url, timeout=8.0)
    if not text:
        return None
    try:
        d = json.loads(text)
    except Exception:
        return None
    if d.get("ack") != "yes" or str(d.get("status")) != "001":
        return None
    manifest = d.get("manifest") if isinstance(d.get("manifest"), dict) else {}
    hls = (d.get("hls_url") or "").strip() or (manifest.get("hls_h5e_url") or "").strip()
    if not hls.startswith("https://"):
        return None
    info, body = http_get(hls, timeout=5.0, max_bytes=1024)
    if info.get("status") != 200 or b"#EXTM3U" not in body[:128]:
        return None
    chapters = (d.get("video") or {}).get("chapters") or []
    first = chapters[0] if chapters and isinstance(chapters[0], dict) else {}
    pic = first.get("image") or d.get("image") or ""
    backup = (manifest.get("hls_enc_url") or "").strip()
    if backup == hls or not backup.startswith("https://"):
        backup = ""
    out = dict(item)
    out["hls"] = hls
    out["backup"] = backup
    out["pic"] = pic if isinstance(pic, str) and pic.startswith("http") else ""
    out["duration"] = first.get("duration") or (d.get("video") or {}).get("totalLength") or ""
    out["official_title"] = str(d.get("title") or "").strip()
    out["tag"] = str(d.get("tag") or "").strip()
    out["column"] = str(d.get("column") or "").strip()
    out["channel"] = str(d.get("play_channel") or "").strip()
    pgmtime = str(d.get("f_pgmtime") or "").strip()
    out["pgmtime"] = pgmtime
    if not out["pubdate"] and len(pgmtime) >= 10:
        out["pubdate"] = pgmtime[:10].replace("/", "-")
    return out


def classify_vod(s: dict, default: str) -> str:
    """按官方栏目名 > 频道/栏目 > 正文标签的顺序重新归类，避免 tag 里的宽泛词误判。"""
    title = s.get("official_title") or s.get("name", "")
    channel_column = " ".join([s.get("channel", ""), s.get("column", "")])
    text = " ".join([title, s.get("tag", ""), channel_column])
    # 央视网标题普遍带 [栏目名] 或《栏目名》前缀，用它判定最可靠
    m = re.match(r"^\s*[\[《]([^\]》]{2,24})[\]》]", title)
    prefix = m.group(1) if m else ""
    for scope in (prefix, channel_column, text):
        if not scope.strip():
            continue
        for cat, pat in VOD_CATEGORY_RULES:
            if re.search(pat, scope, re.I):
                return cat
    return default if default in [c for c, _ in VOD_PAGES] else "最新"


def build_vod(max_items: int = 200) -> dict:
    """采集央视网公开免费视频，生成 MacCMS JSON 点播接口（合规直链索引）。"""
    links: dict[str, str] = {}
    for category, page_url in VOD_PAGES:
        text = fetch_text(page_url, timeout=10.0)
        if not text:
            print("  [vod] 跳过不可达栏目 %s" % page_url)
            continue
        for u in re.findall(r"https?://tv\.cctv\.com/\d{4}/\d{2}/\d{2}/VIDE[A-Za-z0-9]+\.shtml", text):
            links.setdefault(u.replace("http://", "https://"), category)
    print("  [vod] 发现公开视频页 %d 个" % len(links))
    items = list(links.items())[:max_items]
    pages: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        futs = [pool.submit(_vod_page_info, u, c) for u, c in items]
        for fut in concurrent.futures.as_completed(futs):
            try:
                res = fut.result()
            except Exception:
                res = None
            if res:
                pages.append(res)
    print("  [vod] 解析到有效页面 %d 个，开始获取官方元数据与 HLS 直链" % len(pages))
    streams: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        futs = [pool.submit(_vod_stream_info, p) for p in pages]
        for fut in concurrent.futures.as_completed(futs):
            try:
                res = fut.result()
            except Exception:
                res = None
            if res:
                streams.append(res)
    # 用官方元数据重新分类，并按「最新优先」排序后做分类配额，避免一类独大
    for s in streams:
        s["category"] = classify_vod(s, s["category"])
    streams.sort(key=lambda x: (x["pgmtime"] or x["pubdate"], x["official_title"] or x["name"]),
                 reverse=True)
    by_cat: dict[str, int] = defaultdict(int)
    picked: list[dict] = []
    for s in streams:
        if by_cat[s["category"]] >= 24:
            continue
        by_cat[s["category"]] += 1
        picked.append(s)
    picked = picked[:max_items]
    cats = list(dict.fromkeys([c for c, _ in VOD_PAGES]))
    class_list = [{"type_id": str(i + 1), "type_name": c, "type_flag": "cctv"}
                  for i, c in enumerate(cats)
                  if any(s["category"] == c for s in picked)]
    cat_id = {c["type_name"]: c["type_id"] for c in class_list}
    vods = []
    for i, s in enumerate(picked, 1):
        name = s["official_title"] or s["name"]
        try:
            minutes = int(float(s["duration"]) / 60)
            dur = "%d 分钟" % minutes if minutes > 0 else ""
        except (TypeError, ValueError):
            dur = ""
        play = "正片$%s" % s["hls"]
        if s["backup"]:
            play += "#备用线路$%s" % s["backup"]
        desc_bits = [b for b in (s["channel"], s["column"], s["tag"]) if b]
        vods.append({
            "vod_id": str(100000 + i),
            "type_id": cat_id.get(s["category"], "1"),
            "type_name": s["category"],
            "vod_name": name,
            "vod_pic": s["pic"],
            "vod_play_from": "央视网官方",
            "vod_play_url": play,
            "vod_remarks": "公开免费 · %s%s" % (s["pubdate"] or "央视网", (" · " + dur) if dur else ""),
            "vod_pubdate": s["pubdate"],
            "vod_time": s["pgmtime"],
            "vod_year": (s["pubdate"] or "")[:4],
            "vod_area": "内地",
            "vod_lang": "国语",
            "vod_duration": dur,
            "vod_score": "",
            "vod_actor": "",
            "vod_director": "",
            "vod_content": "来源：中央广播电视总台央视网公开免费视频（%s）%s" %
                           (s["page"], ("；" + " / ".join(desc_bits)) if desc_bits else ""),
        })
    print("  [vod] 有效公开点播条目 %d 个，分类 %d 个：%s" %
          (len(vods), len(class_list), dict(by_cat)))
    return {
        "code": 1,
        "page": 1,
        "pagecount": 1,
        "limit": str(max(len(vods), 100)),
        "total": len(vods),
        "class": class_list,
        "list": vods,
    }


def build_sites(cfg: dict, repo_cdn: str) -> list[dict]:
    """合并自定义点播站点与官方兜底站点，生成 CatTV.json 的 sites 数组。

    自定义站点配置在 config.json 的 custom_sites 中，由每周任务自动带入总配置；
    直接编辑 CatTV.json 的 sites 会被下一次更新覆盖。
    """
    sites: list[dict] = []
    seen = {"cattv_public_vod"}
    custom = cfg.get("custom_sites") or []
    if not isinstance(custom, list):
        print("  [sites] custom_sites 必须为数组，已忽略")
        custom = []
    for raw in custom:
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key") or "").strip()
        name = str(raw.get("name") or "").strip()
        api = str(raw.get("api") or "").strip()
        if not key or not name or not api.startswith("https://"):
            print("  [sites] 忽略无效自定义站点（需 key/name/api(https)）: %s" % raw)
            continue
        if key in seen:
            print("  [sites] 忽略重复 key: %s" % key)
            continue
        try:
            stype = int(raw.get("type", 1))
        except (TypeError, ValueError):
            stype = 1
        if stype not in (0, 1, 3, 4):
            print("  [sites] 忽略不支持的 type=%s 站点 %s" % (stype, key))
            continue
        seen.add(key)
        site = {
            "key": key,
            "name": name,
            # CatTV/AVBox: 0=XML(ac=videolist), 1=JSON(ac=detail), 3=爬虫, 4=扩展 API
            "type": stype,
            "api": api,
            "searchable": int(raw.get("searchable", 1)),
            "quickSearch": int(raw.get("quickSearch", 1)),
            "changeable": int(raw.get("changeable", 1)),
            "filterable": int(raw.get("filterable", 1)),
            "timeout": int(raw.get("timeout", 15)),
        }
        for opt in ("ua", "ext", "jar", "playerUrl", "categories"):
            if opt in raw:
                site[opt] = raw[opt]
        sites.append(site)
    if sites:
        print("  [sites] 已合并自定义点播站点 %d 个" % len(sites))
    sites.append({
        "key": "cattv_public_vod",
        "name": "官方免费视频（兜底）",
        "type": 1,
        "api": "%s/vod.json" % repo_cdn,
        "searchable": 0,
        "quickSearch": 0,
        "changeable": 0,
        "filterable": 0,
        "timeout": 12,
    })
    return sites


def main() -> int:
    ap = argparse.ArgumentParser(description="CatTV 直播源每周自愈优选引擎")
    ap.add_argument("--ci", action="store_true", help="CI 模式（提交前校验）")
    ap.add_argument("--limit", type=int, default=0, help="仅探测前 N 个候选 URL（调试用）")
    ap.add_argument("--vod-only", action="store_true", help="仅重建公开点播接口（调试用）")
    ap.add_argument("--out", default=BASE_DIR, help="产物输出目录")
    args = ap.parse_args()

    t0 = time.monotonic()
    cfg = load_config()
    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    print("== CatTV 直播源自愈检测 %s ==" % now_iso())

    if args.vod_only:
        vod_bundle = build_vod()
        write_json(os.path.join(out_dir, "vod.json"), vod_bundle)
        print("完成：点播 %d 条 / %d 分类，耗时 %.1fs" % (
            vod_bundle["total"], len(vod_bundle["class"]), time.monotonic() - t0))
        return 0

    entries, catalog_report = collect(cfg)
    print("原始条目：%d" % len(entries))

    # 归一、分组、URL 去重
    by_key: dict[str, dict] = {}
    url_seen: set[str] = set()
    candidates: list[dict] = []
    for e in entries:
        url = norm_url(e["url"])
        if not url or url in url_seen:
            continue
        low = url.lower()
        if any(k in low for k in REJECT_URL):
            continue
        if e["name"].lower() in REJECT_NAME:
            continue
        group = classify(e)
        if group is None:
            continue
        key = canonical_key(e["name"])
        if not key:
            continue
        url_seen.add(url)
        ch = by_key.get(key)
        if ch is None:
            ch = {
                "key": key, "name": clean_name(e["name"]), "group": group,
                "logo": e.get("logo", ""), "tvg_id": e.get("tvg_id", ""),
                "priority": e.get("priority", 50), "urls": [],
            }
            by_key[key] = ch
            candidates.append(ch)
        else:
            if e.get("priority", 0) > ch["priority"] and len(ch["name"]) <= len(e["name"]):
                ch["name"] = clean_name(e["name"])
                ch["priority"] = e["priority"]
            if not ch["logo"] and e.get("logo"):
                ch["logo"] = e["logo"]
            if not ch["tvg_id"] and e.get("tvg_id"):
                ch["tvg_id"] = e["tvg_id"]
        ch["urls"].append(url)

    # 优先探测核心频道（中央 / 港澳台 / 高优先级地方），控制总量
    def cand_order(c: dict) -> tuple:
        rank = {"中央": 0, "港澳台": 1, "地方": 2, "轮播": 3}[c["group"]]
        return (rank, -c["priority"], c["key"])

    candidates.sort(key=cand_order)
    max_urls = int(cfg["probe"].get("max_urls", 1800))
    tasks: list[tuple[dict, str]] = []
    for c in candidates:
        for u in c["urls"][:6]:  # 单频道最多探测 6 条候选，避免长尾拖慢
            tasks.append((c, u))
    if args.limit:
        tasks = tasks[:args.limit]
    elif len(tasks) > max_urls:
        tasks = tasks[:max_urls]
    print("频道数：%d，待测链接：%d，并发：%d" %
          (len(candidates), len(tasks), int(cfg["probe"]["max_workers"])))

    results: dict[str, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=int(cfg["probe"]["max_workers"])) as pool:
        futs = {pool.submit(probe_url, u, cfg["probe"]): (c, u) for c, u in tasks}
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            ch, url = futs[fut]
            try:
                r = fut.result()
            except Exception as exc:
                r = {"url": url, "ok": False, "error": type(exc).__name__.lower()}
            r["score"] = score_url(r, ch, cfg["probe"])
            results[url] = r
            done += 1
            if done % 200 == 0 or done == len(tasks):
                print("  已检测 %d/%d" % (done, len(tasks)))

    sel = cfg["selection"]
    min_score = float(sel.get("min_score", 45))
    max_latency = float(sel.get("max_latency_ms", 12000))
    max_startup = float(sel.get("max_startup_ms", 3500))
    max_backups = int(sel.get("max_backups", 3))

    grouped: dict[str, list[dict]] = {g: [] for g in GROUPS}
    all_metrics: list[dict] = []
    failed_hosts: dict[str, int] = defaultdict(int)
    for url, r in results.items():
        if not r["ok"]:
            failed_hosts[urllib.parse.urlparse(url).hostname or ""] += 1

    for ch in candidates:
        good = []
        for u in ch["urls"]:
            r = results.get(u)
            if (r and r["ok"] and r["score"] >= min_score
                    and r["latency_ms"] <= max_latency and r["network_ms"] <= max_startup):
                item = dict(r)
                item["source"] = ""
                good.append(item)
        good.sort(key=lambda x: (-x["score"], x["latency_ms"]))
        picked: list[dict] = []
        seen_hosts: set[str] = set()
        for item in good:
            host = urllib.parse.urlparse(item["url"]).hostname or ""
            if sel.get("distinct_hosts", True) and host in seen_hosts:
                continue
            seen_hosts.add(host)
            label = "优选" if len(picked) == 0 else "备用%d" % len(picked)
            item["source"] = label
            picked.append(item)
            if len(picked) > max_backups:
                break
        if not picked:
            continue
        all_metrics.extend(picked)
        entry = {
            "name": ch["name"],
            "group": ch["group"],
            "logo": ch["logo"],
            "tvg-id": ch["tvg_id"] or ch["key"],
            "urls": ["%s$%s" % (p["url"], p["source"]) for p in picked],
            "best_score": picked[0]["score"],
            "best_latency_ms": picked[0]["latency_ms"],
            "lines": len(picked),
        }
        grouped[ch["group"]].append(entry)

    for g in GROUPS:
        grouped[g].sort(key=lambda x: (-x["best_score"], x["best_latency_ms"], x["name"]))

    total_channels = sum(len(v) for v in grouped.values())
    ok_urls = sum(1 for r in results.values() if r["ok"])
    ts = now_iso()
    version = dt.datetime.now().strftime("%Y.%m.%d.%H%M")
    epg_url = cfg["epg"][0] if cfg.get("epg") else ""

    # 1) live.json —— AVBox/TVBox 原生直播分组数组（4 个固定分类）
    live_groups = []
    for g in GROUPS:
        channels = []
        for c in grouped[g]:
            channels.append({
                "name": c["name"],
                "logo": c["logo"],
                "tvg-id": c["tvg-id"],
                "urls": c["urls"],
            })
        live_groups.append({"group": g, "channels": channels})
    write_json(os.path.join(out_dir, "live.json"), live_groups)

    # 2) CatTV.m3u —— 兼容 M3U 播放器；同名多行在 AVBox 中会自动合并为多条线路
    repo_raw = "https://raw.githubusercontent.com/%s/%s" % (
        cfg["repository"], cfg["branch"])
    # jsDelivr 与 gh-proxy.org 均有缓存滞后（purge/加参数仍返回旧版），统一走 gh-proxy.com 实时读取
    repo_cdn = "https://gh-proxy.com/" + repo_raw
    lines = ['#EXTM3U x-tvg-url="%s"' % epg_url,
             "# Generated: %s | CatTV AutoSource" % ts]
    for g in GROUPS:
        for c in grouped[g]:
            for u in c["urls"]:
                url, label = u.rsplit("$", 1) if "$" in u else (u, "线路")
                extra = (' tvg-logo="%s"' % c["logo"]) if c["logo"] else ""
                lines.append('#EXTINF:-1 tvg-id="%s"%s group-title="%s",%s' %
                             (c["tvg-id"], extra, g, c["name"]))
                lines.append(url)
    with open(os.path.join(out_dir, "CatTV.m3u"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    # 3) vod.json —— MacCMS 格式点播接口（仅索引央视网公开免费视频直链）
    vod_bundle = build_vod()
    write_json(os.path.join(out_dir, "vod.json"), vod_bundle)

    # 4) CatTV.json —— 点播+直播总入口（自定义站点 + 本仓库官方兜底站点）
    cattv_cfg = {
        "sites": build_sites(cfg, repo_cdn),
        "lives": [{
            "name": "CatTV 优选直播",
            "type": 0,
            "url": "%s/live.json" % repo_cdn,
            "epg": epg_url,
            "timeout": 10,
            "ua": UA,
        }],
    }
    write_json(os.path.join(out_dir, "CatTV.json"), cattv_cfg)

    # 5) sources.json —— 上游清单与各组频道摘要
    sources = {
        "updated": ts,
        "version": version,
        "repository": cfg["repository"],
        "catalogs": catalog_report,
        "groups": {g: len(grouped[g]) for g in GROUPS},
        "channels": [
            {"name": c["name"], "group": c["group"], "score": c["best_score"],
             "latency_ms": c["best_latency_ms"], "lines": c["lines"],
             "urls": c["urls"]}
            for g in GROUPS for c in grouped[g]
        ],
    }
    write_json(os.path.join(out_dir, "sources.json"), sources)

    latencies = sorted(m["latency_ms"] for m in all_metrics)
    avg_latency = round(sum(latencies) / len(latencies), 1) if latencies else 0.0
    med_latency = latencies[len(latencies) // 2] if latencies else 0.0
    p90_latency = latencies[int(len(latencies) * 0.9)] if latencies else 0.0
    status = {
        "updated": ts,
        "version": version,
        "elapsed_sec": round(time.monotonic() - t0, 1),
        "total_channels": total_channels,
        "groups": {g: len(grouped[g]) for g in GROUPS},
        "candidates": len(candidates),
        "probed_urls": len(results),
        "working_urls": ok_urls,
        "selected_urls": len(all_metrics),
        "avg_latency_ms": avg_latency,
        "median_latency_ms": med_latency,
        "p90_latency_ms": p90_latency,
        "active_upstreams": sum(1 for c in catalog_report if c["ok"]),
        "vod_items": vod_bundle["total"],
        "vod_categories": len(vod_bundle["class"]),
        "catalogs": catalog_report,
        "top_failed_hosts": sorted(failed_hosts.items(), key=lambda x: -x[1])[:10],
        "changes": [],
    }
    write_json(os.path.join(out_dir, "status.json"), status)
    write_html(os.path.join(out_dir, "status.html"), status, grouped, cfg)

    print("完成：%d 个频道，中央 %d / 地方 %d / 港澳台 %d / 轮播 %d，"
          "可用链接 %d/%d，中位延时 %.0f ms；公开点播 %d 条 / %d 分类，耗时 %.1fs" % (
              total_channels, len(grouped["中央"]), len(grouped["地方"]),
              len(grouped["港澳台"]), len(grouped["轮播"]),
              ok_urls, len(results), med_latency,
              vod_bundle["total"], len(vod_bundle["class"]), status["elapsed_sec"]))
    if args.ci and (total_channels < 20 or vod_bundle["total"] < 20):
        print("[error] 有效频道过少，拒绝提交空配置", file=sys.stderr)
        return 1
    return 0


def write_json(path: str, obj) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def write_html(path: str, status: dict, grouped: dict, cfg: dict) -> None:
    repo = cfg["repository"]
    esc = html.escape
    cards = [
        ("有效频道", str(status["total_channels"]), "个（4 类分组）"),
        ("中央 / 地方", "%d / %d" % (status["groups"]["中央"], status["groups"]["地方"]), ""),
        ("港澳台 / 轮播", "%d / %d" % (status["groups"]["港澳台"], status["groups"]["轮播"]), ""),
        ("公开点播", str(status["vod_items"]), "条 / %d 分类" % status["vod_categories"]),
        ("中位预估延时", "%.0f" % status["median_latency_ms"], "ms"),
        ("可用线路 / 实测", "%d / %d" % (status["working_urls"], status["probed_urls"]), ""),
        ("生成版本", status["version"], ""),
    ]
    card_html = "".join(
        '<div class="card"><div class="k">%s</div><div class="v">%s <small>%s</small></div></div>' %
        (esc(k), esc(v), esc(u)) for k, v, u in cards
    )
    cat_rows = "".join(
        "<tr><td>%s</td><td><span class='badge %s'>%s</span></td><td>%d</td>"
        "<td class='meta'>%s</td></tr>" % (
            esc(c["name"]), "ok" if c["ok"] else "bad", "正常" if c["ok"] else "异常",
            c["entries"], esc(c["url"]))
        for c in status["catalogs"]
    )
    top_rows = []
    for g in GROUPS:
        for c in grouped[g][:12]:
            top_rows.append(
                "<tr><td><span class='chip active'>%s</span></td><td class='sname'>%s</td>"
                "<td>%.0f ms</td><td>%.1f</td><td>%d</td><td class='meta'>%s</td></tr>" % (
                    esc(g), esc(c["name"]), c["best_latency_ms"], c["best_score"],
                    c["lines"], esc(c["urls"][0].rsplit("$", 1)[0])))
    top_html = "".join(top_rows)
    doc = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CatTV 定制直播源 · 每周优选状态报告</title>
<style>
  :root { --bg:#f6f8fb; --card:#fff; --text:#1a2233; --muted:#66748c; --line:#e5eaf2; --blue:#2563eb; --green:#16a34a; --amber:#d97706; --red:#dc2626; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; }
  .wrap { max-width:1180px; margin:0 auto; padding:28px 20px 60px; }
  h1 { font-size:24px; margin:0 0 6px; }
  .sub { color:var(--muted); margin-bottom:22px; }
  .cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:14px; margin-bottom:22px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:16px 18px; }
  .card .k { color:var(--muted); font-size:12px; }
  .card .v { font-size:21px; font-weight:650; margin-top:4px; }
  .card .v small { font-size:12px; color:var(--muted); font-weight:400; }
  .panel { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:18px 20px; margin-bottom:20px; }
  .panel h2 { font-size:16px; margin:0 0 12px; }
  code { background:#eef2f8; padding:2px 6px; border-radius:5px; font-size:12px; word-break:break-all; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th,td { padding:10px; border-bottom:1px solid var(--line); text-align:left; vertical-align:middle; }
  th { color:var(--muted); font-weight:600; font-size:12px; }
  tr:last-child td { border-bottom:none; }
  .sname { font-weight:600; }
  .meta { color:var(--muted); font-size:11px; word-break:break-all; }
  .badge { display:inline-block; padding:2px 8px; border-radius:99px; font-size:11px; font-weight:600; }
  .ok { background:#dcfce7; color:#15803d; } .bad { background:#fee2e2; color:#b91c1c; }
  .chip { display:inline-block; padding:2px 8px; border-radius:5px; background:#f1f5f9; color:#475569; font-size:11px; }
  .chip.active { background:#dbeafe; color:#1d4ed8; font-weight:600; }
  ul { margin:0; padding-left:20px; color:var(--muted); }
  a { color:var(--blue); text-decoration:none; }
</style>
</head>
<body>
<div class="wrap">
  <h1>CatTV 定制直播源 · 每周优选状态报告</h1>
  <div class="sub">最近更新：__TS__ · 每周一自动复检并优选（支持手动触发） · 仅收录公开可访问流地址，不托管任何内容</div>
  <div class="cards">__CARDS__</div>
  <div class="panel">
    <h2>导入地址（固定不变，每周自动刷新）</h2>
    <p><b>唯一订阅链接（点播 + 直播已合并）</b>：配置管理 → <b>点播</b> → 添加订阅，名称任意，填入：<br><code>https://gh-proxy.com/https://raw.githubusercontent.com/__REPO__/main/CatTV.json</code><br>
    <span class="meta">保持「跟随点播源」开启（默认开启）即可同时获得点播与「中央 / 地方 / 港澳台 / 轮播」四类直播，无需再单独添加直播源。若此前导入过旧版配置或单独设置过直播源，请先删除旧订阅 / 切回「跟随点播源」再重新添加，以刷新客户端缓存。</span></p>
    <p class="meta">备用直链：<code>https://github.com/__REPO__/raw/main/CatTV.json</code>；通用 M3U（仅直播）：<code>https://cdn.jsdelivr.net/gh/__REPO__@main/CatTV.m3u</code>。每个频道内置 1 条优选线路与多条备用线路，播放失败可在「线路」中切换。建议直播超时设为 10~15 秒。</p>
    <p><b>自定义点播站点</b>：内置兜底站点只含央视网官方公开免费视频，不含最新院线电影正片。想接入自有/已授权的点播接口，编辑仓库 <code>config.json</code> 的 <code>custom_sites</code>（填写 <code>key / name / type / api</code>），每周更新会自动合并进 <code>sites</code>，在点播页切换站点即可使用；<b>不要直接改 CatTV.json</b>，会被下次更新覆盖。详见 README「自定义点播源」章节。项目不内置、不推荐任何第三方影视采集站。</p>
  </div>
  <div class="panel">
    <h2>优选规则</h2>
    <ul>
      <li>从 11 个公开清单采集直播候选，按频道名归一去重，自动过滤广告、赞助、点播文件与失效流；点播兜底站点按央视网官方栏目名归类，逐条实测官方 HLS 主/备线路并补齐时长、海报、播出时间等元数据。</li>
      <li>逐条实测 HLS 清单与首个媒体切片，校验 HTTP 状态、切片可读性与节目时间新鲜度。</li>
      <li>预估端到端延时 = 清单与切片首包耗时 + 一个切片时长；综合 HTTPS、官方域名、来源优先级评分，同频道保留不同主机的备用线路。</li>
      <li>每周一 12:00（北京时间）由 GitHub Actions 重新探测并提交；延时或可用性变化时自动更新，导入地址不变。</li>
    </ul>
  </div>
  <div class="panel">
    <h2>上游清单状态</h2>
    <table><thead><tr><th>清单</th><th>状态</th><th>原始条目</th><th>地址</th></tr></thead><tbody>__CATS__</tbody></table>
  </div>
  <div class="panel">
    <h2>各组低延迟优选频道（每组前 12）</h2>
    <table><thead><tr><th>分类</th><th>频道</th><th>预估延时</th><th>评分</th><th>线路数</th><th>优选地址</th></tr></thead><tbody>__TOPS__</tbody></table>
  </div>
  <div class="panel">
    <h2>合规说明</h2>
    <ul>
      <li>本项目仅做公开流地址的可用性探测、健康评分与分组整理，不制作、上传、存储、转存或分发任何音视频内容；内置点播仅索引央视网官网公开免费视频直链，不内置任何第三方影视采集站。</li>
      <li>所有播放请求由用户设备直接向第三方源站发起；源的合法性、稳定性与授权情况由提供方及用户自行判断。</li>
      <li>仅供个人技术学习与测试使用；请遵守所在地区法律法规，支持正版与官方平台。</li>
    </ul>
  </div>
</div>
</body>
</html>
"""
    doc = (doc.replace("__TS__", esc(status["updated"]))
              .replace("__REPO__", esc(repo))
              .replace("__CARDS__", card_html)
              .replace("__CATS__", cat_rows)
              .replace("__TOPS__", top_html))
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)


if __name__ == "__main__":
    sys.exit(main())
