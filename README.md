# CatTV 定制播放源 · 每周自愈优选

> 固定导入地址 + 中央/地方/港澳台/轮播四类直播分组 + 合规公开点播 + 实测稳定性与低延迟优选 + 每周自动更新

本项目为 [CatTV](https://github.com/wsh-feiyu/CatTV)（基于 [AVBox](https://github.com/XiaochangXu/AVBox) 二次开发的空壳播放器）定制一份**可持续维护的播放源配置**。不押注单个易失效地址，而是每周从多个公开清单采集直播候选、实测每条 HLS 流的可用性与延时，按评分优选主备线路并自动生成四类分组配置；点播部分仅索引中央广播电视总台央视网官网公开免费视频直链。

## 用途说明与免责声明

- **仅用于个人技术学习研究**：项目只做公开流地址的可用性探测、健康评分、线路容错与分组整理等工程实践，**不制作、上传、存储、转存或分发任何音视频内容**。
- **公开点播范围**：点播接口 `vod.json` 仅索引中央广播电视总台央视网（tv.cctv.com）官网公开免费视频的官方 HLS 播放直链，不含任何第三方影视采集站或版权不明资源；版权归央视网及内容权利方所有，请通过官方平台支持正版。
- **尊重上游与版权**：候选地址全部来自社区已公开的清单仓库，版权与维护权归各自作者及内容权利方所有；本项目不改写、不代理、不转码任何媒体流，所有播放请求均由用户设备直接向第三方源站发起。
- **授权与合规**：直播源的合法性、稳定性与授权情况由提供方及用户自行判断并承担；请遵守所在地区法律法规，支持正版及官方平台（央视影音/央视频、各卫视官方客户端等）。若某位作者不希望其地址被纳入检测清单，请提 Issue，会第一时间移除。
- **不推广、不引流、不收费**：不面向他人组织分发，没有任何变现行为。

## 快速使用（按 CatTV 实际入口填写）

CatTV → **配置管理** 有两个独立入口，**不要填反**（只需添加一次，固定地址内容由每周任务自动刷新）：

### 方式一：只看直播（推荐，最快见效）

进入 **「直播」标签 → 添加直播源**，名称任意，地址填下列任一（支持 JSON / m3u / txt 直播源）：

| 线路 | 地址 |
|---|---|
| gh-proxy 实时加速（推荐） | `https://gh-proxy.org/https://raw.githubusercontent.com/wuhui8201/cattv-autosource/main/live.json` |
| GitHub 直链备用 | `https://raw.githubusercontent.com/wuhui8201/cattv-autosource/main/live.json` |
| M3U 格式备用 | `https://cdn.jsdelivr.net/gh/wuhui8201/cattv-autosource@main/CatTV.m3u` |

保存并启用后即可看到「中央 / 地方 / 港澳台 / 轮播」四类分组。**此处不要填 `CatTV.json`**：它是点播+直播总配置，填进「直播」页会保存成功但频道列表为空。

### 方式二：点播+直播总配置（推荐完整体验）

进入 **「点播」标签 → 添加点播订阅**，地址填 `https://gh-proxy.org/https://raw.githubusercontent.com/wuhui8201/cattv-autosource/main/CatTV.json`（GitHub 直链备用：`https://raw.githubusercontent.com/wuhui8201/cattv-autosource/main/CatTV.json`），并打开 **「跟随点播源」**。

- `sites[0]` 指向 `https://gh-proxy.org/https://raw.githubusercontent.com/wuhui8201/cattv-autosource/main/vod.json`，**`type: 1`**（CatTV/AVBox 中 `0` 为 XML 接口 `ac=videolist`，`1` 为 JSON 接口 `ac=detail`；填错会导致点播页空白）。MacCMS JSON 格式，含「推荐 / 新闻 / 综合 / 财经 / 文艺 / 体育 / 电影 / 纪录 / 科教 / 戏曲 / 社会与法」11 个分类，内容为央视网官网公开免费视频，直链均经实测，点播页可直接浏览播放。
- `lives[0].url` 指向 CDN 上的 `live.json`，配合「跟随点播源」自动加载四类直播分组。
- **此处必须填 `CatTV.json`（含 `sites` 的总配置）**：`vod.json` 只是站点接口，直接填进点播订阅会因缺少 `sites` 而加载失败。
- **若此前已导入过旧版配置**：CatTV 会缓存订阅内容，请在「点播」里删除旧订阅后重新添加上述地址，再回到首页刷新，才能加载新的 `type: 1` 配置。

> 其他地址：状态报告 `https://raw.githubusercontent.com/wuhui8201/cattv-autosource/main/status.html`；全量频道明细 `https://raw.githubusercontent.com/wuhui8201/cattv-autosource/main/sources.json`。
> 注：jsDelivr 对 `live.json` / `vod.json` 的缓存更新存在明显滞后，因此全链路统一采用 `gh-proxy.org` 实时直连 raw，保证每周更新后客户端能立即拿到新内容。

> 说明：直播超时建议设为 **10~15 秒**。每个频道内置 1 条优选线路与至多 3 条备用线路，播放异常时可在播放器「线路」中手动切换。

## 频道分类

`live.json` 与 `CatTV.m3u` 的分组固定为四类，顺序不变：

| 分组 | 覆盖范围 |
|---|---|
| **中央** | CCTV 系列、CGTN 系列、中国教育电视台等中央级频道 |
| **地方** | 各省/自治区/直辖市及市县卫视、综合、新闻、生活等频道 |
| **港澳台** | 中国香港、中国澳门、中国台湾地区频道（TVB、HOY、ViuTV、澳广视、台视/中视/华视/民视/公视等） |
| **轮播** | 电影、剧场、春晚、纪录、少儿动漫、音乐等循环播放频道 |

## 优选机制

```text
11 个公开清单（Collect-IPTV / IPTV-CCTV / mrx1123 / vbskycn / 小旭 IPv6 / iptv-org / Guovin 等）
        │
        ▼
名称归一、中英文别名合并、过滤广告/赞助/点播/境外频道
        │
        ▼
四类分组 + URL 去重（单频道最多 6 条候选）
        │
        ▼
并发探测：HLS 清单 + 首个媒体切片可读性 + 节目时间新鲜度
        │
        ▼
低延迟 & 稳定性评分（首包耗时、切片时长、HTTPS、官方域名、来源优先级）
        │
        ▼
同频道优选不同主机的主备线路 -> live.json / CatTV.m3u / CatTV.json
央视网公开视频栏目 -> 官方 HLS 直链实测 -> vod.json（MacCMS 点播接口）
        │
        ▼
GitHub Actions 每周一 12:00（北京时间）自动复检并提交
```

- **稳定性**：必须返回 `#EXTM3U` 且不含 `#EXT-X-ENDLIST`（排除点播文件），首个媒体切片需可正常读取（≥512 字节）；通过 `#EXT-X-PROGRAM-DATE-TIME` 识别并剔除超过 48 小时的僵尸流，超过 6 小时扣分；过滤 `.mp4/.mkv` 等非直播资源与赞助/广告条目。
- **低延迟**：`预估端到端延时 = 清单首包耗时 + 切片首包耗时 + 一个切片时长`；评分对启播网络耗时与切片时长加权，优先选择首包快、切片短、HTTPS 且来自可信官方/运营商域名的线路。
- **容错**：同一频道保留最多 3 条不同主机的备用线路，按 `$优选` / `$备用1` / `$备用2` 命名；上游某条失效时不影响频道整体留存。
- **健康报告**：`status.html` 展示频道数量、中位延时、上游清单状态与各组低延迟优选频道；`status.json` 保存机器可读指标。

## 自动更新

### 云端（本仓库默认启用）

`.github/workflows/auto-update.yml` 每周一 `0 4 * * 1`（UTC，即北京时间 12:00）运行 `python keeper.py --ci`，完成直播探测评分、公开点播直链复核、产物生成与结构校验；内容有变化时自动提交并刷新 jsDelivr 缓存。也可在仓库 **Actions → CatTV 播放源 · 每周优选更新 → Run workflow** 手动立即刷新。

因为导入地址固定，客户端检测到配置变化后重新加载/重启即可生效；`status.html` 会显示最近一次检测时间。

### 本地手动运行

```bash
python keeper.py            # 采集、探测并重新生成全部产物
python verify_bundle.py     # 校验直播 4 分组与点播、AVBox 配置结构
```

需要 Python 3.9+，仅使用标准库，无需安装第三方依赖。

## 文件说明

| 文件 | 作用 |
|---|---|
| `CatTV.json` | 总配置入口，`sites[0]` 指向 `vod.json` + `lives[0]` 指向 `live.json`，附 EPG 地址 |
| `live.json` | AVBox/TVBox 原生四类分组数组，内含每条频道的优选与备用线路 |
| `vod.json` | MacCMS JSON 点播接口，仅索引央视网官网公开免费视频直链（每周复核） |
| `CatTV.m3u` | 等价 M3U 播放列表，供通用播放器或备用订阅使用 |
| `sources.json` | 上游清单状态与全量频道明细（评分、延时、线路数、地址） |
| `status.html` / `status.json` | 可视化健康报告与机器可读检测指标 |
| `keeper.py` | 每周自愈引擎：采集、归一分类、实测、评分与产物生成 |
| `config.json` | 上游清单、EPG、探测并发/超时与优选阈值配置 |
| `verify_bundle.py` | 产物与 AVBox 解析约定一致性校验 |
| `.github/workflows/auto-update.yml` | 每周定时更新工作流 |

## 常见配置

在 `config.json` 中可调整：

- `catalogs`：公开清单来源与优先级；`extra_sources`：追加自定义候选清单
- `probe.timeout` / `max_workers` / `max_urls`：探测超时、并发与单次上限
- `selection.max_backups` / `min_score` / `max_startup_ms` / `max_latency_ms`：备用线路数量与优选门槛
- `epg`：EPG 节目单地址（按优先级排列）

## 致谢

感谢 [央视网](https://tv.cctv.com/) 提供的公开免费视频、[CatTV](https://github.com/wsh-feiyu/CatTV)、[AVBox](https://github.com/XiaochangXu/AVBox) 以及所有公开维护 IPTV 清单的社区项目：[Collect-IPTV](https://github.com/zilong7728/Collect-IPTV)、[vbskycn/iptv](https://github.com/vbskycn/iptv)、[小旭/iptv](https://gitee.com/yuer0304/iptv)、[iptv-org/iptv](https://github.com/iptv-org/iptv)、[Guovin/iptv-api](https://github.com/Guovin/iptv-api)、[ssili126/tv](https://github.com/ssili126/tv) 等。本仓库仅做公开地址的健康检测与分组封装，不托管任何媒体资源。
