# 童行（goout）活动发现与更新策略

> 将「随缘搜活动」升级为「**分层发现 + 缺口驱动 + 强校验入库**」的闭环方案，确保每次更新效率高、数据真实、11 城均衡覆盖。

---

## 一、三层活动发现架构

| 层级 | 渠道 | 适用城市/场景 | 特点 |
|---|---|---|---|
| **L1 自动抓取** | `scraper_szlib`、`scraper_nslib`、`scraper_culture_cloud`（均已纳入 [weekly_activity_refresh.py](scripts/weekly_activity_refresh.py)） | 深圳图书馆、南山图书馆、全市文化馆云平台 | 稳定、字段齐、带官方详情链接；已改为动态滚动窗口（上月~未来3个月） |
| **L2 缺口驱动检索** | 运行 [discover_activities.py](scripts/discover_activities.py) 生成优先级榜单与精准检索词 | 珠海 + 非深圳 10 城 + 深圳重点博物馆/美术馆/科技馆 | 按「有效活动少 + 缺链接率高 + 14 天内将结束」自动排序，只补最缺的锚点场馆 |
| **L3 官方核验入库** | 核实官方公告/小程序，统一写入 `scripts/manual_data.json` | 跨年特展、寒暑假研学、重磅临展 | **禁止伪造日期**、**禁止写入搜索跳转 URL**、保留原始官方来源链接 |

---

## 二、为什么以前的方案不好用（已修复）

1. **`scraper_szlib.py` 硬编码年月**：原代码写死 `2026-07 ~ 2027-02`，跨年后自动漏抓；现改为动态滚动窗口。
2. **`multi_city_scraper.py` 存在伪造日期风险**：原代码用 `hash(title) % 90 + 1` 编造活动日期；现改为**只保留真实可解析出日期且带链接的条目**。
3. **缺少「该先找哪座城」的量化指导**：导致深圳不断堆叠、珠海长期只有 ~10 条；现通过 `discover_activities.py` 量化缺口并列出锚点场馆清单。
4. **`weekly_activity_refresh.py` 缺预览与手动合并能力**：现新增 `--dry-run`、`--no-push`、`--include-manual`，并接入 `scraper_culture_cloud` 和 `generate_filters.py`。
5. **`check_activity_data.py` 只能联网且误报缺链接**：现支持 `--local` 并兼容新 schema 的 `links` 数组。

---

## 三、标准更新 SOP（5 分钟闭环）

```bash
# 1. 生成本期补录优先级清单（先看哪座城、哪些场馆最缺）
python3 scripts/discover_activities.py --write

# 2. 按 output/discovery_plan.md 的检索词搜集核实新活动，写入 scripts/manual_data.json
#    必填：title, venue, city, district, start_date, end_date, category, fee, description, links

# 3. 预览合并差异（不改文件、不推送）
python3 scripts/weekly_activity_refresh.py --include-manual --dry-run

# 4. 正式写入并自动同步全套双端产物
python3 scripts/weekly_activity_refresh.py --include-manual --no-push

# 5. 本地健康巡检（确保可见重复=0、无日期倒挂、场馆三处一致）
python3 check_activity_data.py --local
```

---

## 四、数据质量红线

- `fee` 白名单：`免费` / `免费需预约` / `收费` / `部分免费` / `需购票`
- `category` 标准类：`展览` / `讲座阅读` / `科普活动` / `演出` / `体育赛事` / `亲子活动` / `影视放映` / `其他`
- `links` 规范：`[{"url": "https://...", "label": "活动详情" | "官方网站" | "官方小程序" | "新闻报道"}]`
- **绝对不要**直接手改 `output/*.json` 或运行会把 11 城覆盖成单城的 `update_all.py` / `data_pipeline.main()`。
