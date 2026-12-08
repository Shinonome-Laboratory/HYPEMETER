<div align="center">

<h1>📈 HYPEMETER <code>舆情热度仪</code></h1>

<p><b>Daily sentiment-heat index for market themes</b> — turns public trending lists and news into a backtestable 0–100 index for China, Japan and the US</p>

<p><img src="https://img.shields.io/badge/python-3.12-3776ab" alt="python 3.12"> <img src="https://img.shields.io/badge/pipeline-GitHub%20Actions-2088ff" alt="pipeline GitHub Actions"> <img src="https://img.shields.io/badge/deploy-GitHub%20Pages-222222" alt="deploy GitHub Pages"> <img src="https://img.shields.io/badge/frontend-Vanilla%20JS-c9a400" alt="frontend Vanilla JS"> <img src="https://img.shields.io/badge/regions-CN%20%7C%20JP%20%7C%20US-2ea44f" alt="regions CN | JP | US"> <img src="https://img.shields.io/badge/prices-Yahoo%20Finance-6001d2" alt="prices Yahoo Finance"> <img src="https://img.shields.io/badge/test-23%20unittest-e05d9f" alt="test 23 unittest"></p>

<p><a href="https://github.com/Shinonome-Laboratory/HYPEMETER/actions/workflows/update-index.yml"><img src="https://github.com/Shinonome-Laboratory/HYPEMETER/actions/workflows/update-index.yml/badge.svg" alt="update-index"></a>
<a href="https://shinonome-laboratory.github.io/HYPEMETER/"><img src="https://img.shields.io/badge/live-shinonome--laboratory.github.io%2FHYPEMETER-ff4d6d" alt="live page"></a></p>

</div>

<details>
<summary><h3>🇨🇳 中文</h3></summary>

### 简介

HYPEMETER 每天定时抓取公开热榜和新闻，按主题统计讨论热度，给每个主题打出 0–100 的指数，再把“热度见顶”与相关股票、基金、期货随后的走势逐一对账，检验“全民热议 → 见顶回落”是否真的成立。

- **三个地区**：中国大陆、日本、美国各用当地数据源，页面右上角切换语言即切换地区。
- **主题自动选出**：每个地区维护一份主题词库，系统每次全部打分，按近期热度自动决定监测哪些主题。
- **全自动更新**：GitHub Actions 每天运行 4 次，抓取、打分、拉行情、发布一条龙。
- **只用真实数据**：历史不够的指标显示“积累中”，不做填充或模拟。
- **新闻回溯 + 回测**：用 Google 新闻补回每个主题过去一年的新闻，算一条“新闻口径”指数，可直接在页面上回测信号。
- **深色 / 浅色主题**，界面支持中文、日本語、English。

> 研究工具。指数衡量的是公开讨论热度，输出是统计关联而非因果，不构成投资建议。

### 三个地区

| 界面语言 | 地区 | 数据源 | 主题词库 | 同时监测 |
|---|---|---|---|---|
| 中文 | 中国大陆 | 百度热搜、今日头条热榜、B 站热搜与热门视频、东方财富 7×24 快讯 | 38 组 | 最多 18 个 |
| 日本語 | 日本 | Google 急上昇、はてなブックマーク、Google ニュース、Yahoo!ニュース（総合・経済）、NHK（主要・経済） | 42 组 | 最多 15 个 |
| English | 美国 | Google Trends、Bluesky 热门话题、Google News、CNBC、Yahoo Finance、MarketWatch、NYT Business | 42 组 | 最多 15 个 |

日本和美国版还会对每个主题每天检索一次 Google 新闻，补充热榜覆盖不到的报道。

### 主题如何选出

1. **全部打分**：每次运行，词库里的所有主题都会计算当天的提及量和指数。
2. **按近期热度排名**：取近 7 天的提及量，越近的日子权重越大（每往前一天乘以 0.85）。
3. **自动上线**：排名靠前、近期至少出现 2 天、并且有可交易标的的主题进入监测。
4. **延迟下线**：掉出前列后保留 14 天，期间仍在前 2 倍名次内就继续监测；历史数据始终保留。
5. **发现新词**：热榜里新出现的词（日文片假名、英文专有名词、中文里的英文品牌）会去 Yahoo Finance 查找对应公司；公司名与这个词完全一致时自动加入词库，并用最近 7 天的原始样本补算历史。
6. **人工干预**：配置里的 `pinned` 固定监测，`blacklist` 永不监测。

方法论页的“主题自动发现”面板列出全部候选主题、排名和状态。

### 指数怎么算

每个主题的指数由五项构件加权合成：

| 构件 | 权重 | 含义 |
|---|---|---|
| 提及量强度 | 30% | 当天加权提及量，饱和曲线 `100 × (1 − e^(−M/k))` |
| 跨平台扩散 | 20% | 有多少个数据源同时出现该主题 |
| 专业视角 | 20% | 财经媒体或专业用语所占比例 |
| 情绪强度 | 20% | 强 / 弱情绪词的密度 |
| 商业链路 | 10% | 涉及价格、开店、加盟、回收等商业行为的比例 |

- **刻度是绝对的**：不按当天排名归一，不同日期可以直接比较。`k` 在中国版为 6，日美版为 8。
- **来源权重**：热榜条目按排名计 1–2；日美的新闻和财经源每条计 0.5；Google 新闻检索每条计 0.2；东方财富快讯量大且偏财经，每条只计 0.15，避免挤掉消费类主题。
- **无样本**：当天没有命中的主题显示“无样本”，不参与综合指数和各项统计。
- **综合指数**：有样本主题的加权平均。中国版使用词库里给每个主题设的权重 `w`，日美版等权。

### 预警分档

| 指数 | 档位 |
|---|---|
| 0 – 50 | 冷 |
| 50 – 70 | 正常 |
| 70 – 85 | 警戒 |
| 85 – 95 | 高危 |
| 95 – 100 | 极端区 |

- **信号**：主题指数上穿 85 记一次信号，同一主题 30 天内不重复记录。
- **对账**：信号后 30 个交易日内，映射标的回撤达到 10% 记为“命中”，否则到期记为“背离”。页面统计命中率和平均滞后天数。
- **预判**：根据近 14 天走势外推，估算未来 7 / 15 / 30 天触及极端区的概率。

### 页面模块

| 模块 | 内容 |
|---|---|
| 01 指数看板 · 事件对账 | 各主题指数、7 / 30 日变化、历史分位、五项构件、今日命中的原文；信号的命中 / 背离记录 |
| 02 股 / 基 / 期货映射 | 每个主题对应的标的，最新收盘、近 20 日涨跌、信号后最大回撤 |
| 03 阈值 · 爆发预判 | 各档位后续 7 / 30 日的回撤概率、临界提及量换算器、6 个爆发触发器 |
| 04 未来 7 / 15 / 30 天 | 触及极端区的概率、催化剂日历、行动清单 |
| 05 危机雷达 | 高位且加速的主题、板块共振提示、共同暴露的标的 |
| 06 数据接入 · 方法论 | 主题自动发现、抓取排程、数据源运行状态、权重、手动样本 |
| 07 历史 · 下载 | 按日期和主题导出指数历史与行情（CSV / JSON）、按天下载原始样本、月度存档入口 |
| 08 回测 | 选指数口径和阈值规则，看信号后的涨跌、命中率与基准对比、按档位的后续表现、信号后做空的累计收益 |

### 自动更新流程

GitHub Actions 每天北京时间 08:05 / 14:05 / 21:05 / 23:05 运行（东京时间 09:05 / 15:05 / 22:05 / 00:05），依次处理三个地区：

1. **抓取**：拉取各数据源，与当天已有样本合并去重。单个源失败不影响其他源。
2. **发现**：提取新词，查找对应标的，更新词库。
3. **打分**：所有主题计算当天指数，写入历史表；在时间预算内回溯一部分历史新闻，重算新闻口径指数。
4. **选题**：按近 7 天热度决定上线 / 下线。
5. **行情**：从 Yahoo Finance 拉取标的日线，东方财富作为备用；6 小时内更新过的直接用缓存。
6. **发布**：生成页面数据，连同历史提交回仓库；生成下载用的导出文件，把当月原始样本存档到 GitHub Releases，然后部署到 GitHub Pages。

修改配置或代码后推送，工作流会用已保存的原始样本重新计算全部历史并重新部署。

### 历史积累

| 运行天数 | 解锁的内容 |
|---|---|
| 第 1 天 | 指数、构件、命中原文、行情 |
| 第 7 天 | 7 日变化、概率预判、自动选题完全生效 |
| 第 30 天 | 30 日变化、历史分位 |
| 约 7 周 | 阈值统计、命中率（几个月后才有统计意义） |

### 历史数据 · 保存与下载

| 数据 | 保存位置 | 保留多久 |
|---|---|---|
| 指数历史（每天每个主题的指数、五项构件、提及量、来源） | 仓库 `daily.csv` | 永久，主题下线后仍保留 |
| 标的日线行情 | 仓库 `data/prices/` | 永久 |
| 原始样本（每天抓到的全部条目） | 仓库 `raw/` | 最近 120 天，用于修改配置后重算 |
| 新闻回溯条目（日期、主题、标题、媒体）与新闻口径指数 | 仓库 `backfill/`、`daily_bf.csv` | 永久 |
| 月度存档（当月全部地区的原始样本 + 指数历史） | [GitHub Releases · data-archive](https://github.com/Shinonome-Laboratory/HYPEMETER/releases/tag/data-archive) | 永久，每次运行覆盖当月文件 |

页面的 **07 历史 · 下载** 按当前地区提供：
- **指数历史**：选日期范围和主题（全部 / 仅上线 / 单个），导出 CSV 或 JSON。
- **行情**：映射标的的日线收盘价，同样可按日期和主题筛选。
- **原始样本**：按天下载，CSV 由浏览器即时转换，也可下载原始 `.jsonl.gz`。
- **存档入口**：月度存档、整个仓库 ZIP、GitHub 上的 `daily.csv`。

导出的 CSV 带 BOM，可以直接用 Excel 打开。Google 新闻检索的条目只保存标题，不存跳转链接，以控制仓库体积。

### 新闻回溯与回测

热榜只能拿到当下的榜单，补不回过去；新闻可以。系统用 Google 新闻的按日期搜索，为三个地区每个主题补回过去一年每天的新闻，算一条**新闻口径指数**：

- **查询方式**：每个主题按周查询；一周结果达到约 100 条上限（说明被截断）时改为按天查。
- **进度**：每次定时运行每个地区最多花约 5 分钟，最新的先补，一般两三天补满一年；之后每天继续更新。
- **指数**：五项构件与实时指数相同，但“跨平台扩散”改为当天报道该主题的媒体家数，“专业视角”同时参考财经媒体名单。只为查过的日子写数据，没查过不等于热度为 0。
- **与实时指数分开**：两者口径不同，不拼接。主图上实时指数为实线，新闻口径为蓝色虚线。

**08 回测**页在浏览器里即时计算，参数可调：

| 参数 | 说明 |
|---|---|
| 指数口径 | 新闻口径（约一年）或实时指数（从 2026-12-04 开始） |
| 信号阈值 | “自身分位”：上穿该主题过去 N 天的某个分位，只用信号日之前的数据；或固定值 |
| 冷却期、观察窗口、命中回撤线 | 同一主题冷却期内不重复；窗口内篮子回撤达到命中线记为命中 |
| 策略持有 | 信号后做空对应标的篮子的持有天数 |

输出包括：信号数和命中率（与“随便哪天”的基准对比）、信号后 5 / 10 / 20 日涨跌、窗口内最大回撤、命中前的平均领先天数、按档位的后续表现、信号后做空的累计收益曲线（未计交易成本）、信号明细（可导出 CSV）。入场价取信号日的下一个交易日收盘，避免用到当天还不知道的信息。

### 快速开始

**部署自己的一份**

1. Fork 本仓库（免费版 GitHub Pages 需要公开仓库）。
2. **Settings → Pages → Source** 选择 **GitHub Actions**。
3. **Settings → Actions → General → Workflow permissions** 选择 **Read and write permissions**。
4. 在 **Actions → update-index → Run workflow** 手动运行第一次。

**本地运行**（Python 3.12）

```bash
pip install -r requirements.txt
python -m xhs_index.run --region cn        # cn / jp / us，输出到 site/data/
python -m xhs_index.run --region jp --no-market   # 跳过行情
python -m xhs_index.run --region us --rebuild     # 用已保存的原始样本重算历史
python -m unittest discover -s tests -t .  # 离线测试
python -m xhs_index.calibrate              # 查看各构件分布，用于调参
python -m xhs_index.export --out site/data/export   # 生成页面下载用的导出文件
```

### 配置

| 文件 | 内容 |
|---|---|
| `config/themes.yaml` | 中国版：主题词库、映射标的、构件权重、刻度、阈值、来源权重、自动发现参数、催化剂、行动清单 |
| `config/regions/jp.yaml` | 日本版：数据源、情绪 / 专业 / 商业词典、主题词库、自动发现参数 |
| `config/regions/us.yaml` | 美国版：同上 |
| `data/manual/*.txt` | 中国版手动样本，每行一条标题或链接 |

标的代码沿用东方财富格式（`1.` 沪市、`0.` 深市、`116.` 港股、`105.` 纳斯达克、`106.` 纽交所），会自动换算为 Yahoo 代码；只在 Yahoo 上有的写成 `yf.代码`，例如 `yf.MC.PA`、`yf.GC=F`。

### 目录结构

```
config/                 主题词库与参数（中国 + regions/ 下的日本、美国）
xhs_index/
  sources.py            中国数据源
  feeds.py              日美 RSS 数据源、Google 新闻检索、Yahoo 代码搜索
  discover.py           新词发现、标的映射、自动选题
  scoring.py            五项构件与指数
  market.py             行情（Yahoo Finance / 东方财富）
  analytics.py          分档、信号对账、预判、雷达
  store.py              原始样本与历史表
  backfill.py           新闻回溯（Google 新闻按日期搜索）与新闻口径指数
  run.py                单个地区的完整流程
  export.py             下载用导出文件、月度存档
data/                   中国版的原始样本、历史表、行情缓存
regions/{jp,us}/data/   日本、美国版的数据
site/                   单页前端；site/data/latest*.json 为页面数据，site/data/export/ 为部署时生成的下载文件
tests/                  离线测试与样本
```

### 局限与声明

- 热榜偏好冲突和极端事件，平稳上涨的主题会被低估；对政策或流动性驱动的资产解释力有限。
- 消费类小众主题在热榜上出现频率低，经常显示“无样本”。
- 数据源均为网页端公开接口，格式可能变化；部分站点会对云服务器限流。各源的运行状态显示在 06 页。
- 命中率需要数月的信号积累才有意义。输出是统计关联而非因果，不构成投资建议。

</details>

<details>
<summary><h3>🇬🇧 English</h3></summary>

### Overview

HYPEMETER collects public trending lists and news on a fixed schedule, measures how much each theme is being talked about, and scores every theme from 0 to 100. It then checks each peak in heat against what the related stocks, funds and futures did next, to test whether "everyone is talking about it → it tops out" really holds.

- **Three regions**: mainland China, Japan and the US, each with local sources. Switching the language at the top right switches the region.
- **Themes chosen automatically**: each region keeps a theme dictionary; every run scores all of it and recent heat decides what gets monitored.
- **Fully automatic updates**: GitHub Actions runs four times a day to collect, score, fetch prices and publish.
- **Real data only**: metrics that need more history show "collecting"; the live index is never back-filled or simulated.
- **News backfill + backtest**: a year of Google News coverage per theme is rebuilt into a separate news index you can backtest signals on, right in the page.
- **Dark / light themes**; interface in 中文, 日本語 and English.

> A research tool. The index measures public discussion, its outputs are statistical associations rather than causation, and nothing here is investment advice.

### Three regions

| Interface | Region | Sources | Dictionary | Monitored at once |
|---|---|---|---|---|
| 中文 | Mainland China | Baidu trending, Toutiao hot list, bilibili trending searches and popular videos, Eastmoney 7×24 newsflash | 38 themes | up to 18 |
| 日本語 | Japan | Google Trends JP, Hatena Bookmark, Google News, Yahoo! News (top and business), NHK (top and business) | 42 themes | up to 15 |
| English | United States | Google Trends, Bluesky trending topics, Google News, CNBC, Yahoo Finance, MarketWatch, NYT Business | 42 themes | up to 15 |

The Japan and US editions also run one Google News search per theme per day, to catch coverage the trending lists miss.

### How themes are chosen

1. **Score everything**: every run computes today's mentions and index for every theme in the dictionary.
2. **Rank by recent heat**: mentions over the last 7 days, with recent days weighted more (each earlier day × 0.85).
3. **Go live**: top-ranked themes that appeared on at least 2 recent days and map to tradable tickers are monitored.
4. **Grace period**: a theme that drops out keeps being monitored for 14 days as long as it stays within twice the cut-off rank. History is always kept.
5. **Discover new terms**: new terms on trending lists (katakana in Japanese, English proper nouns, English brand names inside Chinese text) are looked up on Yahoo Finance. When a company name matches the term exactly, the term joins the dictionary and its last 7 days are back-scored from stored raw samples.
6. **Manual control**: `pinned` themes are always monitored; `blacklist` themes never are.

The "Auto theme discovery" panel on the methodology page lists every candidate with its rank and status.

### How the index is computed

Each theme's index is a weighted blend of five components:

| Component | Weight | Meaning |
|---|---|---|
| Mention volume | 30% | Weighted mentions today, on a saturation curve `100 × (1 − e^(−M/k))` |
| Cross-platform spread | 20% | How many sources carry the theme |
| Expert involvement | 20% | Share from financial media or with professional vocabulary |
| Emotional intensity | 20% | Density of strong and mild emotion words |
| Commercial links | 10% | Share mentioning prices, store openings, franchising, resale and the like |

- **Absolute scale**: nothing is normalised against the day's ranking, so days are directly comparable. `k` is 6 for China and 8 for Japan and the US.
- **Per-source weights**: trending-list items count 1–2 by rank; news and finance items in Japan and the US count 0.5; Google News search results count 0.2. Eastmoney newsflashes are numerous and finance-heavy, so each counts only 0.15 to keep consumer themes from being crowded out.
- **No data**: a theme with no matches that day shows "no data" and is left out of the composite and the statistics.
- **Composite**: a weighted average of the themes with data. China uses the per-theme weight `w` set in its dictionary; Japan and the US weight themes equally.

### Alert zones

| Index | Zone |
|---|---|
| 0 – 50 | Cold |
| 50 – 70 | Normal |
| 70 – 85 | Watch |
| 85 – 95 | High risk |
| 95 – 100 | Extreme |

- **Signal**: logged when a theme index crosses above 85; the same theme is not logged again for 30 days.
- **Check**: if the mapped tickers fall 10% within 30 trading days of a signal it counts as a hit; otherwise it matures as diverged. The page reports the hit rate and average lag.
- **Outlook**: the last 14 days' trend is extrapolated to estimate the odds of reaching the extreme zone within 7, 15 and 30 days.

### Page modules

| Module | What it shows |
|---|---|
| 01 Index board · Event check | Index, 7/30-day change, historical percentile and five components per theme; today's matched headlines; hit / divergence record of signals |
| 02 Stocks / funds / futures | Tickers mapped to each theme with last close, 20-day move and max drawdown since the last signal |
| 03 Thresholds · Burst outlook | Drawdown odds by zone over 7/30 days, a critical-mention converter, six burst triggers |
| 04 Next 7/15/30 days | Odds of reaching the extreme zone, catalyst calendar, action checklist |
| 05 Crisis radar | Themes that are high and accelerating, sector resonance, shared exposure |
| 06 Data · Methodology | Auto theme discovery, run schedule, per-source status, weights, manual samples |
| 07 History · Download | Export index history and prices by date range and theme (CSV / JSON), raw samples by day, monthly archive |
| 08 Backtest | Pick an index and threshold rule; see moves after signals, hit rate against a baseline, outcomes by zone, and a short-after-signal equity curve |

### Automatic update pipeline

GitHub Actions runs daily at 00:05 / 06:05 / 13:05 / 15:05 UTC (08:05 / 14:05 / 21:05 / 23:05 Beijing, 09:05 / 15:05 / 22:05 / 00:05 Tokyo) and processes the three regions in turn:

1. **Collect**: fetch every source and merge with today's earlier samples, removing duplicates. One failing source does not stop the others.
2. **Discover**: extract new terms, look up tickers and update the dictionary.
3. **Score**: compute today's index for every theme and write it to the history table; spend a time budget backfilling past news and re-score the news index.
4. **Select**: decide which themes go live or drop out based on 7-day heat.
5. **Prices**: daily bars from Yahoo Finance, with Eastmoney as backup; tickers refreshed within 6 hours use the cache.
6. **Publish**: build the page data and commit it with the history; write the download files, archive the month's raw samples to GitHub Releases, then deploy to GitHub Pages.

Pushing a change to the configuration or code re-scores the full history from stored raw samples and redeploys.

### Metrics unlock as history builds

| Days running | Unlocked |
|---|---|
| Day 1 | Index, components, matched headlines, prices |
| Day 7 | 7-day change, probability outlook, auto theme selection fully active |
| Day 30 | 30-day change, historical percentile |
| About 7 weeks | Threshold statistics and hit rate (months before they mean much) |

### History data · storage and download

| Data | Where | Kept for |
|---|---|---|
| Index history (daily index, components, mentions and sources per theme) | `daily.csv` in the repository | Permanently, including themes no longer live |
| Daily ticker prices | `data/prices/` in the repository | Permanently |
| Raw samples (every item collected each day) | `raw/` in the repository | Last 120 days, used to re-score after a configuration change |
| News backfill items (date, theme, title, outlet) and the news index | `backfill/` and `daily_bf.csv` in the repository | Permanently |
| Monthly archive (raw samples + index history for all regions) | [GitHub Releases · data-archive](https://github.com/Shinonome-Laboratory/HYPEMETER/releases/tag/data-archive) | Permanently; the current month is overwritten on every run |

Page **07 History · Download** offers, for the region on screen:
- **Index history**: pick a date range and themes (all / live only / one), export as CSV or JSON.
- **Prices**: daily closes of the mapped tickers, filtered the same way.
- **Raw samples**: one file per day, converted to CSV in the browser or downloaded as the stored `.jsonl.gz`.
- **Archive links**: the monthly archive, the whole repository as ZIP, and `daily.csv` on GitHub.

Exported CSV files include a BOM so they open directly in Excel. Google News search results are stored as titles only, without their redirect links, to keep the repository small.

### News backfill and backtest

Trending lists only show what is trending now, so they cannot be rebuilt; news can. Google News date-restricted search is used to rebuild a year of daily coverage for every theme in all three regions, producing a **news index**:

- **Queries**: one query per theme per week; when a week hits the ~100-result cap (meaning it was truncated), that week is re-queried day by day.
- **Progress**: each scheduled run spends up to about 5 minutes per region, newest weeks first, so a full year usually fills in within two or three days and then keeps updating daily.
- **Index**: the same five components as the live index, except that spread counts the outlets covering the theme that day and expert involvement also uses a list of financial outlets. Only days that have been queried get a value; an unqueried day is not treated as zero heat.
- **Kept separate from the live index**: the two are measured differently and are not spliced. On the main chart the live index is solid and the news index is a dashed blue line.

The **08 Backtest** page computes everything in the browser with adjustable settings:

| Setting | Meaning |
|---|---|
| Index | News index (about a year) or the live index (from 2026-12-04) |
| Signal threshold | Own percentile: crossing the theme's N-day percentile, using only data before the signal day; or a fixed level |
| Cooldown, window, hit drawdown | No repeat signals for a theme within the cooldown; a hit is the basket falling to the hit line within the window |
| Strategy holding | Days to hold a short position in the mapped basket after each signal |

Outputs: signal count and hit rate against an any-day baseline, moves 5 / 10 / 20 days after, max drawdown in the window, average lead before the hit, outcomes by zone, a short-after-signal equity curve (before costs), and a signal list you can export as CSV. Entry is the close on the next trading day, so nothing unknown on the signal day is used.

### Getting started

**Deploy your own copy**

1. Fork this repository (free GitHub Pages needs a public repository).
2. **Settings → Pages → Source**: choose **GitHub Actions**.
3. **Settings → Actions → General → Workflow permissions**: choose **Read and write permissions**.
4. **Actions → update-index → Run workflow** to run it the first time.

**Run locally** (Python 3.12)

```bash
pip install -r requirements.txt
python -m xhs_index.run --region us        # cn / jp / us, output in site/data/
python -m xhs_index.run --region jp --no-market   # skip prices
python -m xhs_index.run --region us --rebuild     # re-score history from stored raw samples
python -m unittest discover -s tests -t .  # offline tests
python -m xhs_index.calibrate              # inspect component distributions to tune parameters
python -m xhs_index.export --out site/data/export   # build the page's download files
```

### Configuration

| File | Contents |
|---|---|
| `config/themes.yaml` | China: theme dictionary, mapped tickers, component weights, scaling, thresholds, per-source weights, discovery settings, catalysts, checklist |
| `config/regions/jp.yaml` | Japan: sources, emotion / expert / commerce vocabularies, theme dictionary, discovery settings |
| `config/regions/us.yaml` | United States: same as above |
| `data/manual/*.txt` | Manual samples for China, one headline or link per line |

Tickers use the Eastmoney format (`1.` Shanghai, `0.` Shenzhen, `116.` Hong Kong, `105.` NASDAQ, `106.` NYSE) and are converted to Yahoo symbols automatically; Yahoo-only symbols are written `yf.SYMBOL`, for example `yf.MC.PA` or `yf.GC=F`.

### Project layout

```
config/                 theme dictionaries and parameters (China, plus Japan and the US under regions/)
xhs_index/
  sources.py            China sources
  feeds.py              Japan / US RSS feeds, Google News search, Yahoo symbol search
  discover.py           new-term discovery, ticker mapping, automatic theme selection
  scoring.py            the five components and the index
  market.py             prices (Yahoo Finance / Eastmoney)
  analytics.py          zones, signal checks, outlook, radar
  store.py              raw samples and the history table
  backfill.py           news backfill (Google News date search) and the news index
  run.py                the full pipeline for one region
  export.py             download files and monthly archive
data/                   China raw samples, history table and price cache
regions/{jp,us}/data/   Japan and US data
site/                   single-page front end; site/data/latest*.json is the page data, site/data/export/ holds download files built at deploy time
tests/                  offline tests and fixtures
```

### Limitations and disclaimer

- Trending lists favour conflict and extreme events, so themes that rise quietly are under-weighted; the index says little about assets driven by policy or liquidity.
- Niche consumer themes rarely reach trending lists and often show "no data".
- All sources are public web endpoints whose formats can change, and some sites rate-limit cloud servers. Per-source status is shown on page 06.
- The hit rate needs months of signals before it means anything. Outputs are statistical associations, not causation, and not investment advice.

</details>

<details>
<summary><h3>🇯🇵 日本語</h3></summary>

### 概要

HYPEMETER は公開されている急上昇ランキングやニュースを毎日定時に取得し、テーマごとの話題量を 0〜100 の指数にします。さらに「熱度のピーク」と関連する株式・ファンド・先物のその後の値動きを照合し、「誰もが話題にする → 天井を付けて下落」という経験則が本当に成り立つかを検証します。

- **3 地域**：中国本土・日本・米国でそれぞれ現地の情報源を使用。画面右上で言語を切り替えると地域も切り替わります。
- **テーマを自動選定**：地域ごとのテーマ辞書をすべて採点し、直近の熱度から監視対象を自動で決めます。
- **全自動更新**：GitHub Actions が 1 日 4 回、取得・採点・株価取得・公開までを実行します。
- **実データのみ**：履歴が足りない指標は「蓄積中」と表示し、補完やシミュレーションは行いません。
- **ニュース遡及 + バックテスト**：Google ニュースから各テーマの過去 1 年分の報道を取得して別建ての「ニュース指数」を算出し、ページ上でシグナルをバックテストできます。
- **ダーク / ライトテーマ**、表示言語は中文・日本語・English。

> 研究用ツールです。指数が測るのは公開された話題の熱度で、出力は統計的な関連であり因果ではなく、投資助言ではありません。

### 3 つの地域

| 表示言語 | 地域 | 情報源 | テーマ辞書 | 同時監視 |
|---|---|---|---|---|
| 中文 | 中国本土 | Baidu 急上昇、Toutiao 急上昇、bilibili 急上昇ワードと人気動画、東方財富 7×24 速報 | 38 件 | 最大 18 |
| 日本語 | 日本 | Google 急上昇、はてなブックマーク、Google ニュース、Yahoo!ニュース（総合・経済）、NHK（主要・経済） | 42 件 | 最大 15 |
| English | 米国 | Google Trends、Bluesky トレンド、Google News、CNBC、Yahoo Finance、MarketWatch、NYT Business | 42 件 | 最大 15 |

日本版と米国版は、ランキングで拾えない報道を補うため、テーマごとに 1 日 1 回 Google ニュースも検索します。

### テーマの選び方

1. **すべて採点**：実行のたびに、辞書の全テーマについて当日の言及量と指数を計算します。
2. **直近の熱度で順位付け**：直近 7 日の言及量を、新しい日ほど重く（1 日さかのぼるごとに 0.85 倍）合計します。
3. **自動で監視開始**：上位で、直近 2 日以上出現し、取引可能な銘柄があるテーマを監視します。
4. **猶予付きで終了**：上位から外れても 14 日間は、順位が上限の 2 倍以内なら監視を続けます。履歴は常に保持します。
5. **新語の発見**：ランキングに新しく現れた語（カタカナ語、英字の固有名詞、中国語中の英字ブランド）を Yahoo Finance で検索し、社名が完全に一致すれば辞書に追加。直近 7 日の生データで履歴も補算します。
6. **手動調整**：設定の `pinned` は常に監視、`blacklist` は監視しません。

方法論ページの「テーマ自動発見」パネルで、全候補の順位と状態を確認できます。

### 指数の計算

各テーマの指数は 5 つの構成要素の加重合成です。

| 構成要素 | ウェイト | 内容 |
|---|---|---|
| 言及量 | 30% | 当日の加重言及量。飽和曲線 `100 × (1 − e^(−M/k))` |
| クロスプラットフォーム拡散 | 20% | そのテーマが出現した情報源の数 |
| 専門家の関与 | 20% | 経済メディアや専門用語の割合 |
| 感情強度 | 20% | 強い / 弱い感情語の密度 |
| 商業導線 | 10% | 価格・出店・フランチャイズ・買取など商業行為の割合 |

- **絶対尺度**：当日の順位で正規化しないため、日付をまたいで比較できます。`k` は中国版 6、日米版 8。
- **情報源ごとの重み**：ランキング項目は順位に応じて 1〜2、日米のニュース・経済ソースは 1 件 0.5、Google ニュース検索は 0.2。東方財富の速報は件数が多く金融寄りのため 1 件 0.15 とし、消費系テーマが埋もれないようにしています。
- **サンプルなし**：当日ヒットのないテーマは「サンプルなし」と表示し、総合指数と統計から除外します。
- **総合指数**：サンプルのあるテーマの加重平均。中国版は辞書でテーマごとに設定したウェイト `w`、日米版は均等。

### 警戒ゾーン

| 指数 | ゾーン |
|---|---|
| 0 – 50 | 低調 |
| 50 – 70 | 正常 |
| 70 – 85 | 警戒 |
| 85 – 95 | 高リスク |
| 95 – 100 | 極端ゾーン |

- **シグナル**：テーマ指数が 85 を上抜けると記録。同じテーマは 30 日間再記録しません。
- **照合**：シグナル後 30 営業日以内に対応銘柄が 10% 下落すれば「的中」、届かなければ期限到来で「乖離」。的中率と平均ラグを表示します。
- **予測**：直近 14 日のトレンドを外挿し、今後 7 / 15 / 30 日に極端ゾーンへ達する確率を推定します。

### 画面構成

| モジュール | 内容 |
|---|---|
| 01 指数ボード · イベント照合 | 各テーマの指数、7 / 30 日変化、過去分位、5 つの構成要素、本日ヒットした原文；シグナルの的中 / 乖離 |
| 02 株・ファンド・先物マッピング | テーマごとの対応銘柄、直近終値、20 日騰落、シグナル後の最大下落 |
| 03 閾値 · バースト予測 | ゾーン別の 7 / 30 日下落確率、臨界言及量コンバーター、6 つのバーストトリガー |
| 04 今後 7 / 15 / 30 日 | 極端ゾーン到達確率、カタリストカレンダー、アクションリスト |
| 05 危機レーダー | 高水準かつ加速中のテーマ、セクター共振、共通エクスポージャー |
| 06 データ · 方法論 | テーマ自動発見、取得スケジュール、情報源の稼働状況、ウェイト、手動サンプル |
| 07 履歴 · ダウンロード | 期間・テーマを指定して指数履歴と株価を書き出し（CSV / JSON）、生データの日別ダウンロード、月次アーカイブ |
| 08 バックテスト | 指数と閾値ルールを選び、シグナル後の騰落、的中率とベースラインの比較、ゾーン別のその後、シグナル後ショートの累積リターンを表示 |

### 自動更新の流れ

GitHub Actions が毎日日本時間 09:05 / 15:05 / 22:05 / 00:05（北京時間 08:05 / 14:05 / 21:05 / 23:05）に 3 地域を順に処理します。

1. **取得**：各情報源から取得し、当日分と統合・重複除去。1 つが失敗しても他は継続します。
2. **発見**：新語を抽出し、対応銘柄を探して辞書を更新します。
3. **採点**：全テーマの当日指数を計算して履歴表に書き込み、時間枠内で過去のニュースを一部取得してニュース指数を再計算します。
4. **選定**：直近 7 日の熱度で監視の開始 / 終了を決めます。
5. **株価**：Yahoo Finance から日足を取得し、東方財富を予備に使用。6 時間以内に更新済みならキャッシュを使います。
6. **公開**：ページ用データを生成して履歴とともにリポジトリへコミット。ダウンロード用ファイルを書き出し、当月の生データを GitHub Releases にアーカイブしてから GitHub Pages にデプロイします。

設定やコードを変更してプッシュすると、保存済みの生データから全履歴を再計算して再デプロイします。

### 履歴に応じて増える指標

| 稼働日数 | 表示される内容 |
|---|---|
| 1 日目 | 指数、構成要素、ヒット原文、株価 |
| 7 日目 | 7 日変化、確率予測、テーマ自動選定が本格稼働 |
| 30 日目 | 30 日変化、過去分位 |
| 約 7 週間 | 閾値統計、的中率（統計的に意味を持つには数か月） |

### 履歴データ · 保存とダウンロード

| データ | 保存場所 | 保存期間 |
|---|---|---|
| 指数履歴（テーマごとの日次指数・構成要素・言及量・情報源） | リポジトリ `daily.csv` | 永久（監視終了後も保持） |
| 銘柄の日足 | リポジトリ `data/prices/` | 永久 |
| 生データ（その日に取得した全項目） | リポジトリ `raw/` | 直近 120 日（設定変更時の再計算用） |
| ニュース遡及の項目（日付・テーマ・見出し・媒体）とニュース指数 | リポジトリ `backfill/`・`daily_bf.csv` | 永久 |
| 月次アーカイブ（当月の全地域の生データ＋指数履歴） | [GitHub Releases · data-archive](https://github.com/Shinonome-Laboratory/HYPEMETER/releases/tag/data-archive) | 永久（実行のたびに当月分を上書き） |

ページの **07 履歴 · ダウンロード** では、表示中の地域について次を提供します。
- **指数履歴**：期間とテーマ（全テーマ / 監視中のみ / 1 テーマ）を指定して CSV または JSON で書き出し。
- **株価**：対応銘柄の日足終値。同じく期間とテーマで絞り込めます。
- **生データ**：日別にダウンロード。CSV はブラウザで変換し、元の `.jsonl.gz` も取得できます。
- **アーカイブ**：月次アーカイブ、リポジトリ全体の ZIP、GitHub 上の `daily.csv`。

書き出す CSV は BOM 付きで、Excel でそのまま開けます。Google ニュース検索の項目は見出しのみを保存し、転送用リンクは保存しません（リポジトリ容量の抑制のため）。

### ニュース遡及とバックテスト

ランキングは現在のものしか取得できず、過去には戻れません。ニュースなら可能です。Google ニュースの日付指定検索で、3 地域の各テーマについて過去 1 年の日ごとの報道を取得し、**ニュース指数**を算出します。

- **取得方法**：テーマごとに週単位で検索し、1 週間の結果が上限の約 100 件に達した（切り捨てられた）場合は日単位に分けて検索します。
- **進捗**：定時実行ごとに各地域で最大約 5 分を使い、新しい週から順に取得。2〜3 日で 1 年分そろい、その後も毎日更新します。
- **指数**：構成要素はリアルタイム指数と同じですが、「拡散」はその日に報じた媒体数、「専門家の関与」は経済メディアのリストも参照します。取得済みの日だけを記録し、未取得の日を熱度 0 とは扱いません。
- **リアルタイム指数とは別建て**：算出方法が異なるため接続しません。メインチャートではリアルタイム指数を実線、ニュース指数を青い破線で表示します。

**08 バックテスト**はブラウザ内で即時計算し、条件を変えられます。

| 条件 | 内容 |
|---|---|
| 指数 | ニュース指数（約 1 年）またはリアルタイム指数（2026-12-04 から） |
| シグナル閾値 | 「過去分位」：そのテーマの直近 N 日の分位を上抜け（シグナル日より前のデータのみ使用）、または固定値 |
| クールダウン・観察期間・的中ライン | 同じテーマはクールダウン中は再記録しない。期間内にバスケットが的中ラインまで下落すれば的中 |
| 戦略の保有期間 | シグナル後に対応銘柄バスケットを空売りする日数 |

出力：シグナル数と的中率（任意の日を基準にしたベースラインとの比較）、シグナル後 5 / 10 / 20 日の騰落、期間内の最大下落、的中までの平均リード、ゾーン別のその後、シグナル後ショートの累積リターン（取引コスト除く）、シグナル一覧（CSV 出力可）。エントリーはシグナル日の翌営業日の終値とし、当日に知り得ない情報は使いません。

### はじめかた

**自分の環境にデプロイ**

1. このリポジトリを Fork（GitHub Pages の無料版は公開リポジトリが必要）。
2. **Settings → Pages → Source** で **GitHub Actions** を選択。
3. **Settings → Actions → General → Workflow permissions** で **Read and write permissions** を選択。
4. **Actions → update-index → Run workflow** で初回を手動実行。

**ローカル実行**（Python 3.12）

```bash
pip install -r requirements.txt
python -m xhs_index.run --region jp        # cn / jp / us、出力は site/data/
python -m xhs_index.run --region jp --no-market   # 株価取得を省略
python -m xhs_index.run --region us --rebuild     # 保存済み生データから履歴を再計算
python -m unittest discover -s tests -t .  # オフラインテスト
python -m xhs_index.calibrate              # 構成要素の分布を確認してパラメータ調整
python -m xhs_index.export --out site/data/export   # ページのダウンロード用ファイルを生成
```

### 設定

| ファイル | 内容 |
|---|---|
| `config/themes.yaml` | 中国版：テーマ辞書、対応銘柄、構成要素のウェイト、尺度、閾値、情報源の重み、自動発見パラメータ、カタリスト、アクションリスト |
| `config/regions/jp.yaml` | 日本版：情報源、感情 / 専門 / 商業の語彙、テーマ辞書、自動発見パラメータ |
| `config/regions/us.yaml` | 米国版：同上 |
| `data/manual/*.txt` | 中国版の手動サンプル（1 行 1 件、見出しまたはリンク） |

銘柄コードは東方財富形式（`1.` 上海、`0.` 深圳、`116.` 香港、`105.` NASDAQ、`106.` NYSE）で書き、Yahoo のコードに自動変換されます。Yahoo にしかない銘柄は `yf.コード`（例：`yf.MC.PA`、`yf.GC=F`）と書きます。

### ディレクトリ構成

```
config/                 テーマ辞書とパラメータ（中国 + regions/ 以下に日本・米国）
xhs_index/
  sources.py            中国の情報源
  feeds.py              日米の RSS、Google ニュース検索、Yahoo コード検索
  discover.py           新語の発見、銘柄マッピング、テーマ自動選定
  scoring.py            5 つの構成要素と指数
  market.py             株価（Yahoo Finance / 東方財富）
  analytics.py          ゾーン、シグナル照合、予測、レーダー
  store.py              生データと履歴表
  backfill.py           ニュース遡及（Google ニュース日付検索）とニュース指数
  run.py                1 地域分の全処理
  export.py             ダウンロード用ファイル、月次アーカイブ
data/                   中国版の生データ、履歴表、株価キャッシュ
regions/{jp,us}/data/   日本版・米国版のデータ
site/                   単一ページのフロントエンド。site/data/latest*.json がページ用データ、site/data/export/ はデプロイ時に生成するダウンロード用ファイル
tests/                  オフラインテストとサンプル
```

### 制約と免責

- ランキングは対立や極端な出来事を好むため、静かに上昇するテーマは過小評価されます。政策や流動性が主導する資産には弱い面があります。
- ニッチな消費系テーマはランキングに出にくく、「サンプルなし」の日が多くなります。
- 情報源はすべて Web 版の公開インターフェースで、仕様が変わる可能性があります。一部のサイトはクラウドサーバーからのアクセスを制限します。稼働状況は 06 ページに表示されます。
- 的中率が意味を持つには数か月分のシグナルが必要です。出力は統計的な関連であり因果ではなく、投資助言ではありません。

</details>
