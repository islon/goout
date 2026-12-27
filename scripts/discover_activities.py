#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
discover_activities.py — 智能活动发现计划生成器

目的：
  把「盲目翻网站」升级为「按数据缺口排序的定向采集」：
  1. 扫描 11 城当前有效活动量、14 天内将结束数、来源链接缺失率；
  2. 为每城自动计算补录优先级分（缺口越严重越靠前）；
  3. 结合 output/venue_info_{city}.json 中的高价值核心场馆与官方网址，
     生成可直接复制到搜索引擎 / AI 搜索的精准检索词与录入门槛提醒；
  4. 输出结构化 JSON/Markdown 报告到 output/discovery_plan.md（可选 --write）。

用法：
  python3 scripts/discover_activities.py           # 打印发现计划
  python3 scripts/discover_activities.py --write   # 同时写入 output/discovery_plan.md
"""
import collections
import datetime
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
OUTPUT_DIR = os.path.join(ROOT, 'output')

CITIES = {
    'shenzhen': '深圳', 'beijing': '北京', 'guangzhou': '广州',
    'shanghai': '上海', 'hangzhou': '杭州', 'chengdu': '成都',
    'chongqing': '重庆', 'nanjing': '南京', 'wuhan': '武汉',
    'xian': '西安', 'zhuhai': '珠海',
}

# 各城高频出新展/亲子活动的锚点场馆（优先级最高）
ANCHOR_VENUES = {
    'shenzhen': ['深圳图书馆', '南山图书馆', '南山博物馆', '深圳博物馆', '深圳美术馆', '何香凝美术馆', '深圳科学技术馆', '宝安图书馆'],
    'zhuhai': ['珠海博物馆', '珠海市图书馆', '珠海大剧院', '珠海市古元美术馆', '横琴文化艺术中心'],
    'beijing': ['中国国家博物馆', '中国科学技术馆', '首都博物馆', '北京天文馆', '国家自然博物馆'],
    'shanghai': ['上海博物馆', '上海科技馆', '上海自然博物馆', '上海天文馆', '上海图书馆'],
    'guangzhou': ['广东省博物馆', '南越王博物院', '广州图书馆', '广东科学中心', '广州美术馆'],
    'hangzhou': ['浙江省博物馆', '中国丝绸博物馆', '浙江省科技馆', '良渚博物院', '浙江自然博物院'],
    'chengdu': ['成都博物馆', '四川科技馆', '四川省图书馆', '成都自然博物馆'],
    'chongqing': ['重庆中国三峡博物馆', '重庆科技馆', '重庆图书馆', '重庆自然博物馆'],
    'nanjing': ['南京博物院', '南京图书馆', '江苏省科技馆', '六朝博物馆'],
    'wuhan': ['湖北省博物馆', '武汉科技馆', '湖北省科技馆', '湖北省图书馆'],
    'xian': ['陕西历史博物馆', '西安碑林博物馆', '西安博物院', '陕西科学技术馆'],
}


def parse_date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except Exception:
        return None


def has_link(a):
    links = a.get('links')
    if isinstance(links, list) and any(isinstance(l, dict) and str(l.get('url', '')).strip() for l in links):
        return True
    return bool(str(a.get('link') or a.get('url') or a.get('official_url') or '').strip())


def build_plan(today):
    next_month = (today.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    time_window = f"{today.year}年{today.month}月 {next_month.year}年{next_month.month}月"
    soon_cutoff = today + datetime.timedelta(days=14)

    rows = []
    for city, cn in CITIES.items():
        ex_path = os.path.join(OUTPUT_DIR, f'exhibitions_{city}.json')
        vn_path = os.path.join(OUTPUT_DIR, f'venue_info_{city}.json')
        acts = json.load(open(ex_path, encoding='utf-8')) if os.path.exists(ex_path) else []
        venues = json.load(open(vn_path, encoding='utf-8')) if os.path.exists(vn_path) else []

        active = 0
        expiring_soon = 0
        missing_links = 0
        venue_active = collections.Counter()
        for a in acts:
            ed = parse_date(a.get('end_date'))
            if ed and ed >= today:
                active += 1
                venue_active[a.get('venue', '')] += 1
                if ed <= soon_cutoff:
                    expiring_soon += 1
            if not has_link(a):
                missing_links += 1

        link_miss_rate = (missing_links / len(acts)) if acts else 1.0
        # 优先级评分：有效活动少 + 缺链接率高 + 即将到期占比高
        priority = round(
            max(0, 400 - active) * 0.25
            + link_miss_rate * 40
            + (expiring_soon / max(active, 1)) * 30,
            1,
        )

        # 查找锚点场馆官方链接与当前空缺
        anchor_info = []
        for name in ANCHOR_VENUES.get(city, []):
            url = ''
            for v in venues:
                vn = v.get('name', '')
                if name in vn or vn in name:
                    ls = v.get('links') or []
                    if isinstance(ls, list) and ls and isinstance(ls[0], dict):
                        url = ls[0].get('url', '')
                    elif v.get('url'):
                        url = v['url']
                    if url:
                        break
            cur_cnt = sum(cnt for vn, cnt in venue_active.items() if name in vn or vn in name)
            anchor_info.append({'name': name, 'active': cur_cnt, 'url': url})

        stale_anchors = [x['name'] for x in anchor_info if x['active'] < 2][:4]
        kw_venues = ' '.join(stale_anchors or ANCHOR_VENUES.get(city, [])[:3])
        queries = [
            f"{kw_venues} {time_window} 新展 特展 亲子 活动",
            f"{cn} 博物馆 图书馆 科技馆 {time_window} 展览 免费 预约",
        ]
        rows.append({
            'city': city,
            'cn': cn,
            'total': len(acts),
            'active': active,
            'expiring_soon': expiring_soon,
            'missing_links': missing_links,
            'link_miss_rate': round(link_miss_rate * 100, 1),
            'priority': priority,
            'anchors': anchor_info,
            'queries': queries,
        })

    rows.sort(key=lambda r: -r['priority'])
    return time_window, rows


def render_markdown(today, time_window, rows):
    lines = [
        f"# 童行活动发现计划（{today}）",
        "",
        f"> 目标时间窗：**{time_window}**（自动按「有效活动缺口 + 缺链接率 + 14 天内到期占比」降序排序）",
        "",
        "## 一、城市补录优先级",
        "",
        "| 优先级 | 城市 | 总量 | 有效 | 14天内结束 | 缺链接率 | 得分 |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(rows, 1):
        lines.append(
            f"| P{i} | {r['cn']} ({r['city']}) | {r['total']} | {r['active']} | {r['expiring_soon']} | {r['link_miss_rate']}% | {r['priority']} |"
        )
    lines += [
        "",
        "## 二、定向检索词与官方入口（按优先级）",
        "",
    ]
    for r in rows:
        lines.append(f"### {r['cn']}（有效 {r['active']} 条，缺链接率 {r['link_miss_rate']}%）")
        lines.append("- 推荐检索词：")
        for q in r['queries']:
            lines.append(f"  - `{q}`")
        lines.append("- 锚点场馆现状：")
        for a in r['anchors']:
            u = f" — {a['url']}" if a['url'] else ""
            lines.append(f"  - {a['name']}：当前有效 **{a['active']}** 条{u}")
        lines.append("")
    lines += [
        "## 三、录入与同步标准流程",
        "",
        "1. 仅录入**真实可验证**的官方渠道活动，严禁伪造日期或使用搜索跳转链接；",
        "2. 统一追加到 `scripts/manual_data.json`（保留 `links: [{url, label}]`、`fee` 白名单、`category` 7 大类）；",
        "3. 执行：`python3 scripts/weekly_activity_refresh.py --include-manual --no-push`；",
        "4. 执行：`python3 check_activity_data.py --local` 确认 `可见重复=0`、结构无报错后再推送。",
        "",
    ]
    return "\n".join(lines)


def main():
    today = datetime.date.today()
    time_window, rows = build_plan(today)
    md = render_markdown(today, time_window, rows)
    print(md)
    if '--write' in sys.argv:
        out_path = os.path.join(OUTPUT_DIR, 'discovery_plan.md')
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(md)
        print(f"\n✅ 已写入 {out_path}")


if __name__ == '__main__':
    main()
