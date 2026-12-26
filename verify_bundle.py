#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验 CatTV/AVBox 配置产物是否符合客户端解析约定。"""

import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
GROUPS = ["中央", "地方", "港澳台", "轮播"]


def main() -> int:
    errors = []

    # 1. CatTV.json 总配置
    with open(os.path.join(BASE, "CatTV.json"), "r", encoding="utf-8") as f:
        main_cfg = json.load(f)
    sites = main_cfg.get("sites")
    if not isinstance(sites, list) or not sites:
        errors.append("CatTV.json 缺少非空 sites 数组")
        sites = []
    else:
        keys = []
        for s in sites:
            if not all(k in s for k in ("key", "type", "api")):
                errors.append("CatTV.json sites 项缺少 key/type/api: %s" % s)
                continue
            keys.append(s["key"])
            api = str(s["api"])
            if not api.startswith("https://"):
                errors.append("CatTV.json sites.api 必须为 https 地址: %s" % api)
            elif "/main/main/" in api or "@main@main" in api:
                errors.append("CatTV.json sites.api 路径重复: %s" % api)
            if int(s["type"]) not in (0, 1, 3, 4):
                errors.append("CatTV.json sites.type 取值非法: %s" % s["type"])
            # 官方兜底站点固定为本仓库的静态 JSON 接口，必须是 JSON 型（ac=detail）
            if s["key"] == "cattv_public_vod":
                if int(s["type"]) != 1:
                    errors.append("官方兜底站点 type 必须为 1（JSON 接口），当前为 %s" % s["type"])
                if not (api.endswith("/main/vod.json") or api.endswith("@main/vod.json")):
                    errors.append("官方兜底站点 api 必须指向本仓库 vod.json: %s" % api)
        if len(keys) != len(set(keys)):
            errors.append("CatTV.json sites.key 存在重复: %s" % keys)
        if "cattv_public_vod" not in keys:
            errors.append("CatTV.json 缺少官方兜底站点 cattv_public_vod")
    with open(os.path.join(BASE, "config.json"), "r", encoding="utf-8") as f:
        cfg = json.load(f)
    custom = cfg.get("custom_sites", [])
    if not isinstance(custom, list):
        errors.append("config.json custom_sites 必须为数组")
    else:
        cfg_keys = [str(s.get("key")) for s in custom if isinstance(s, dict)]
        online_keys = [s.get("key") for s in sites]
        for k in cfg_keys:
            if k not in online_keys:
                errors.append("config.json 自定义站点未出现在 CatTV.json: %s" % k)
    lives = main_cfg.get("lives")
    if not isinstance(lives, list) or not lives:
        errors.append("CatTV.json 缺少 lives 数组")
    else:
        for item in lives:
            if item.get("type", 0) not in (0, "0") or not item.get("url", "").startswith("https://"):
                errors.append("CatTV.json lives 项不符合 type=0 + https url 约定: %s" % item)
            elif not (item["url"].endswith("/main/live.json")
                      or item["url"].endswith("@main/live.json")) or "/main/main/" in item["url"]:
                errors.append("CatTV.json lives 导入地址路径异常: %s" % item["url"])

    # 2. live.json 必须为顶层分组数组（AVBox: TxtSubscribe.parseToJsonArray -> LiveChannelParser.parse）
    with open(os.path.join(BASE, "live.json"), "r", encoding="utf-8") as f:
        live_groups = json.load(f)
    if not isinstance(live_groups, list):
        errors.append("live.json 顶层必须是数组")
        live_groups = []
    actual = [g.get("group") for g in live_groups if isinstance(g, dict)]
    if actual != GROUPS:
        errors.append("live.json 分组不符合预期 %s，实际 %s" % (GROUPS, actual))

    total = 0
    for g in live_groups:
        chs = g.get("channels", [])
        if not isinstance(chs, list):
            errors.append("分组 %s 缺少 channels 数组" % g.get("group"))
            continue
        total += len(chs)
        for ch in chs:
            if not ch.get("name"):
                errors.append("存在无名称频道")
            urls = ch.get("urls", [])
            if not isinstance(urls, list) or not urls:
                errors.append("频道 %s 缺少 urls" % ch.get("name"))
                continue
            for u in urls:
                if not isinstance(u, str) or not u.startswith(("http://", "https://")):
                    errors.append("频道 %s 存在非法 URL: %s" % (ch.get("name"), u))
    if total < 20:
        errors.append("有效频道数过少：%d" % total)

    # 3. CatTV.m3u
    with open(os.path.join(BASE, "CatTV.m3u"), "r", encoding="utf-8") as f:
        m3u = f.read()
    if not m3u.startswith("#EXTM3U"):
        errors.append("CatTV.m3u 缺少 #EXTM3U 头")
    for g in GROUPS:
        if ('group-title="%s"' % g) not in m3u:
            errors.append("CatTV.m3u 缺少分组 %s" % g)

    # 4. vod.json —— MacCMS JSON 点播接口（仅索引央视网公开免费视频直链）
    with open(os.path.join(BASE, "vod.json"), "r", encoding="utf-8") as f:
        vod = json.load(f)
    if not isinstance(vod.get("class"), list) or not vod["class"]:
        errors.append("vod.json 缺少 class 分类数组")
    elif any(not isinstance(c.get("type_id"), str) for c in vod["class"]):
        errors.append("vod.json class[].type_id 必须为字符串（AbsSortJson.AbsJsonClass.type_id: String?）")
    vods = vod.get("list")
    if not isinstance(vods, list) or len(vods) < 20:
        errors.append("vod.json 点播条目过少：%d" % (len(vods) if isinstance(vods, list) else 0))
    else:
        for v in vods:
            if not v.get("vod_name") or not v.get("vod_play_url", "").startswith("正片$https://"):
                errors.append("点播条目字段异常: %s" % v.get("vod_name"))
                break
            if not all(k in v for k in ("vod_id", "type_id", "vod_play_from")):
                errors.append("点播条目缺少必要字段: %s" % v.get("vod_name"))
                break
            if not isinstance(v["vod_id"], str) or not isinstance(v["type_id"], str):
                errors.append("点播条目 vod_id/type_id 必须为字符串（AbsJson.AbsJsonVod: String?）: %s" % v.get("vod_name"))
                break

    # 5. status.json / sources.json
    for name in ("status.json", "sources.json"):
        with open(os.path.join(BASE, name), "r", encoding="utf-8") as f:
            obj = json.load(f)
        if not obj.get("updated"):
            errors.append("%s 缺少 updated 字段" % name)

    if errors:
        print("校验失败：")
        for e in errors[:20]:
            print("  - " + e)
        return 1
    print("校验通过：4 个固定分组 %d 个频道 + %d 条合规公开点播，CatTV.json / live.json / vod.json / CatTV.m3u / status.json / sources.json 均符合 AVBox 约定" % (total, len(vods)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
