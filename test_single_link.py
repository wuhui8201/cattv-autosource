#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单链接端到端冒烟测试：严格按 CatTV/AVBox 客户端源码链路验证点播+直播。

只从 SINGLE_LINK 出发，不读取本地产物，模拟：
  ConfigLoader.fetchConfigAsync -> ApiConfig.parseJson
    ├─ ConfigParser.parseSites -> SortLoader.sortFromApi / ListLoader.listFromApi -> SourceResultParser.sortJson/json
    └─ ApiConfig.loadLiveApi -> LiveProxyLoader.load -> TxtSubscribe.parseToJsonArray -> ApiConfig.loadLives
  + 抽样实测 HLS 清单与首个媒体切片可读性、EPG 可达性
"""

import base64
import json
import re
import sys
import time
import urllib.parse
import urllib.request

SINGLE_LINK = ("https://gh-proxy.com/https://raw.githubusercontent.com/"
               "wuhui8201/cattv-autosource/main/CatTV.json")
GROUPS = ["中央", "地方", "港澳台", "轮播"]
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 CatTV-AutoSource/1.0"


def http_get(url, timeout=15, limit=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read(limit) if limit else r.read()
        return body, r.status, time.time() - t0


def fetch_json(url, timeout=20):
    body, status, elapsed = http_get(url, timeout=timeout)
    return json.loads(body.decode("utf-8-sig")), status, elapsed, len(body)


def section(title):
    print("\n== %s ==" % title)


def check(cond, label, detail=""):
    mark = "PASS" if cond else "FAIL"
    print("  [%s] %s%s" % (mark, label, (" — " + detail) if detail else ""))
    if not cond:
        raise AssertionError(label + (" " + detail if detail else ""))


def probe_hls(url, allow_endlist=False, depth=0):
    """校验 HLS 清单并读取首个媒体切片 >= 512 字节；直播链路须不含 #EXT-X-ENDLIST。"""
    body, status, elapsed = http_get(url, timeout=15, limit=1024 * 512)
    text = body.decode("utf-8", "replace")
    if not text.startswith("#EXTM3U"):
        return False, "missing #EXTM3U (%d bytes)" % len(body)
    if "#EXT-X-ENDLIST" in text and not allow_endlist:
        return False, "VOD playlist (#EXT-X-ENDLIST)"
    seg = None
    lines = [ln.strip() for ln in text.replace("\r\n", "\n").split("\n") if ln.strip()]
    # master playlist -> 跟随第一个子清单
    if "#EXT-X-STREAM-INF" in text and depth < 2:
        for i, ln in enumerate(lines):
            if ln.startswith("#EXT-X-STREAM-INF"):
                for nxt in lines[i + 1:]:
                    if not nxt.startswith("#"):
                        return probe_hls(urllib.parse.urljoin(url, nxt), allow_endlist, depth + 1)
    for i, ln in enumerate(lines):
        if ln.startswith("#EXT-X-MAP:"):
            m = re.search(r'URI="([^"]+)"', ln)
            if m:
                seg = urllib.parse.urljoin(url, m.group(1))
                break
        if ln.startswith("#EXTINF:"):
            for nxt in lines[i + 1:]:
                if not nxt.startswith("#"):
                    seg = urllib.parse.urljoin(url, nxt)
                    break
            break
    if not seg:
        return False, "no media segment in playlist"
    sbody, sstatus, selapsed = http_get(seg, timeout=12, limit=1024)
    ok = sstatus in (200, 206) and len(sbody) >= 512
    return ok, "manifest %.2fs + segment %dB/%.2fs" % (elapsed, len(sbody), selapsed)


def main():
    failures = []

    try:
        section("1. 单订阅链接拉取（ConfigLoader.fetchConfigAsync）")
        cfg, status, elapsed, size = fetch_json(SINGLE_LINK)
        print("  URL: %s" % SINGLE_LINK)
        print("  HTTP %d, %dB, %.2fs" % (status, size, elapsed))
        check(isinstance(cfg, dict), "顶层为 JSON 对象")
        check(isinstance(cfg.get("sites"), list) and len(cfg["sites"]) > 0,
              "ConfigParser.parseSites 可用", "%d 个站点" % len(cfg.get("sites", [])))
        check(isinstance(cfg.get("lives"), list) and len(cfg["lives"]) > 0,
              "ApiConfig.parseJson 检测到 lives", "%d 条直播线路" % len(cfg.get("lives", [])))
        for s in cfg["sites"]:
            check(all(k in s for k in ("key", "type", "api")), "站点字段完整 key/type/api", s.get("name"))
            check(int(s["type"]) in (0, 1, 3, 4), "站点 type 受 CatTV 支持", "type=%s" % s["type"])
        check(any(s.get("key") == "cattv_public_vod" for s in cfg["sites"]),
              "存在官方兜底站点 cattv_public_vod")
        for lv in cfg["lives"]:
            check(lv.get("url", "").startswith("https://"), "lives[].url 为 https", lv.get("name"))
            check(str(lv.get("type", 0)) in ("0", "3"), "lives[].type 受支持", "type=%s" % lv.get("type"))
        check("/main/main/" not in json.dumps(cfg), "无 /main/main/ 路径错误")

        section("2. 点播链路（SortLoader.sortFromApi + SourceResultParser.sortJson）")
        # 自定义站点由用户自行提供，端到端基线只校验本仓库的官方兜底站点
        site = next((s for s in cfg["sites"] if s.get("key") == "cattv_public_vod"),
                    cfg["sites"][0])
        sort_url = site["api"] + "?ac=detail"
        vod, status, elapsed, size = fetch_json(sort_url)
        print("  GET %s -> HTTP %d, %dB, %.2fs" % (sort_url, status, size, elapsed))
        classes = vod.get("class") or []
        vods = vod.get("list") or []
        check(len(classes) >= 5, "class 分类解析为 AbsSortJson.classes", "%d 个" % len(classes))
        check(all(isinstance(c.get("type_id"), str) and isinstance(c.get("type_name"), str)
                  for c in classes), "class[].type_id/type_name 均为 String?")
        check(len(vods) >= 20, "首页推荐 list 解析为视频列表", "%d 条" % len(vods))
        check(all(isinstance(v.get("vod_id"), str) and isinstance(v.get("type_id"), str)
                  for v in vods), "vod_id/type_id 均为字符串（AbsJsonVod）")
        check(all(v.get("vod_play_from") and v.get("vod_play_url", "").startswith("正片$https://")
                  for v in vods), "vod_play_url 可被 SourceHelper.absXml 拆分")
        back = sum(1 for v in vods if "#备用线路$https://" in v["vod_play_url"])
        print("  分类: %s" % " / ".join(c["type_name"] for c in classes))
        print("  多线路点播: %d/%d 条带官方备用线路" % (back, len(vods)))

        section("3. 点播分类列表（ListLoader.listFromApi）")
        tid = classes[1]["type_id"] if len(classes) > 1 else classes[0]["type_id"]
        list_url = site["api"] + "?ac=detail&t=%s&pg=1" % tid
        lv_vod, status, elapsed, size = fetch_json(list_url)
        check(isinstance(lv_vod.get("list"), list) and len(lv_vod["list"]) > 0,
              "分类 t=%s 返回可解析视频列表" % tid, "%d 条, %.2fs" % (len(lv_vod.get("list", [])), elapsed))

        section("4. 点播播放直链实测（SourceHelper.absXml -> 播放器）")
        # MacCMS 多剧集用 $$$ 分隔、多线路用 # 分隔，先取第一条线路
        for v in vods[:3]:
            first_line = v["vod_play_url"].split("#", 1)[0].split("$$$", 1)[0]
            url = first_line.split("$", 1)[1]
            ok, info = probe_hls(url, allow_endlist=True)
            check(ok, "HLS 可播: %s" % v["vod_name"][:30], info)
        backup_vod = next((v for v in vods if "#备用线路$https://" in v["vod_play_url"]), None)
        if backup_vod:
            burl = backup_vod["vod_play_url"].split("#备用线路$", 1)[1].split("#", 1)[0]
            ok, info = probe_hls(burl, allow_endlist=True)
            check(ok, "备用线路可播: %s" % backup_vod["vod_name"][:26], info)

        section("5. 直播单链接跟随链路（parseJson -> loadLiveApi -> LiveProxyLoader）")
        live_line = cfg["lives"][0]
        # ApiConfig.loadLiveApi: Base64 URL_SAFE NO_WRAP + 127.0.0.1:9978 proxy
        ext = base64.urlsafe_b64encode(live_line["url"].encode("utf-8")).decode("ascii").rstrip("=")
        proxy_url = "http://127.0.0.1:9978/proxy?do=live&type=txt&ext=" + ext
        # LiveProxyLoader.load: 解码 ext -> realUrl -> Http.get(realUrl)
        real_url = base64.urlsafe_b64decode(
            urllib.parse.parse_qs(urllib.parse.urlparse(proxy_url).query)["ext"][0] + "==="
        ).decode("utf-8")
        print("  代理指令: %s" % proxy_url[:100] + "...")
        print("  实际拉取: %s" % real_url)
        live_groups, status, elapsed, size = fetch_json(real_url)
        print("  HTTP %d, %dB, %.2fs" % (status, size, elapsed))
        check(isinstance(live_groups, list), "TxtSubscribe.parseToJsonArray 识别为 JSON 分组数组")
        got_groups = [g.get("group") for g in live_groups]
        check(got_groups == GROUPS, "四类分组顺序正确", str(got_groups))
        total = 0
        for g in live_groups:
            chs = g.get("channels") or []
            total += len(chs)
            check(len(chs) > 0 and all(isinstance(c.get("urls"), list) and c["urls"] for c in chs),
                  "分组「%s」频道与线路完整" % g["group"], "%d 频道" % len(chs))
        check(total >= 100, "有效频道总数", "%d 个" % total)

        section("6. 直播抽样实测（每组最多 3 个频道的优选线路）")
        for g in live_groups:
            passed = False
            details = []
            for ch in g["channels"][:3]:
                raw_url = ch["urls"][0].split("$", 1)[0]
                try:
                    ok, info = probe_hls(raw_url)
                except Exception as e:
                    ok, info = False, "%s: %s" % (type(e).__name__, e)
                details.append("%s=%s(%s)" % (ch["name"], "OK" if ok else "NO", info))
                if ok:
                    passed = True
                    break
            check(passed, "分组「%s」存在可播直播频道" % g["group"], "; ".join(details))

        section("7. EPG 节目单（仅影响节目指南，不影响播放）")
        epg = live_line.get("epg", "")
        try:
            body, status, elapsed = http_get(epg, timeout=12, limit=4096)
            ok = status == 200 and len(body) > 100
            print("  [%s] EPG 可达 — %s (%.2fs)" % ("PASS" if ok else "WARN", epg, elapsed))
        except Exception as e:
            print("  [WARN] EPG 暂不可达 — %s: %s" % (type(e).__name__, e))

        custom = [s for s in cfg["sites"] if s.get("key") != "cattv_public_vod"]
        if custom:
            section("8. 自定义点播站点连通性（config.json custom_sites）")
            for s in custom:
                ac = "videolist" if int(s["type"]) == 0 else "detail"
                u = s["api"] + ("&" if "?" in s["api"] else "?") + "ac=" + ac
                try:
                    body, status, elapsed = http_get(u, timeout=15, limit=1024 * 512)
                    text = body.decode("utf-8", "replace")
                    ok = status == 200 and any(k in text for k in ('"class"', '"list"', "<rss", "<video", "<list"))
                    print("  [%s] %s — HTTP %s, %dB, %.2fs, ac=%s" %
                          ("PASS" if ok else "WARN", s.get("name"), status, len(body), elapsed, ac))
                except Exception as e:
                    print("  [WARN] %s 暂不可达 — %s: %s" % (s.get("name"), type(e).__name__, e))
            print("  注：自定义站点由使用者自行提供与维护，连通性告警不影响本仓库基线自测。")

        section("测试结论")
        print("  单订阅链接同时满足点播与直播：%d 个站点 / %d 分类 / %d 点播 / %d 频道（4 分组）" %
              (len(cfg["sites"]), len(classes), len(vods), total))
        print("  导入地址：%s" % SINGLE_LINK)
        return 0
    except Exception as e:
        failures.append(str(e))
        print("\n测试失败：%s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
