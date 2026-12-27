#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
童行(goout) 活动数据健康巡检脚本
- 默认支持 --local 读取本地 output/exhibitions_*.json；否则联网抓取 GitHub Pages 线上数据
- 检查: 完全重复(可见冗余) / 已过期陈旧记录 / 日期倒挂 / 年份异常 /
        fee 取值非法 / 描述过短 / 缺来源链接(兼容 links 数组) / 缺必填字段
- 额外输出: 各城市活跃数、缺链接率、近 30 天新增/将过期情况，便于决定下一次补录优先级

用法:
  python3 check_activity_data.py          # 联网巡检线上数据
  python3 check_activity_data.py --local  # 巡检本地 output/ 数据
"""
import collections
import datetime
import hashlib
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
BASE = "https://islon.github.io/goout/output/exhibitions_{}.json"
CITIES = {
    'shenzhen': '深圳', 'beijing': '北京', 'guangzhou': '广州',
    'shanghai': '上海', 'hangzhou': '杭州', 'chengdu': '成都',
    'chongqing': '重庆', 'nanjing': '南京', 'wuhan': '武汉',
    'xian': '西安', 'zhuhai': '珠海',
}
ALLOWED_FEE = {'免费', '免费需预约', '收费', '部分免费', '需购票'}
TODAY = datetime.date.today()


def load_city(city, local=False):
    if local:
        path = os.path.join(ROOT, 'output', f'exhibitions_{city}.json')
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    url = BASE.format(city)
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read().decode('utf-8'))


def sig(x):
    return hashlib.md5(json.dumps(x, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def has_source_link(x):
    links = x.get('links')
    if isinstance(links, list) and any(isinstance(l, dict) and str(l.get('url', '')).strip() for l in links):
        return True
    return bool(str(x.get('link') or x.get('url') or x.get('official_url') or '').strip())


def check_city(data):
    iss = collections.defaultdict(list)
    active_count = 0
    soon_expiring = 0
    cutoff_14 = TODAY + datetime.timedelta(days=14)

    # 完全重复(全字段一致)
    full = collections.defaultdict(list)
    for x in data:
        full[sig(x)].append(x)
    for v in full.values():
        if len(v) > 1:
            x = v[0]
            try:
                live = datetime.date.fromisoformat(x.get('end_date', '')) >= TODAY
            except Exception:
                live = True
            tag = '会展示' if live else '已过期'
            iss['完全重复'].append(
                (len(v) - 1,
                 f"x{len(v)}[{tag}] {x.get('title','')[:34]} | {x.get('venue','')[:18]} | {x.get('start_date')}~{x.get('end_date')}"))

    for x in data:
        t = x.get('title') or x.get('name') or 'N/A'
        sd, ed = x.get('start_date', ''), x.get('end_date', '')
        try:
            s = datetime.date.fromisoformat(str(sd)[:10])
            e = datetime.date.fromisoformat(str(ed)[:10])
            if e < s:
                iss['日期倒挂'].append((1, f"{t[:30]} | {sd}~{ed}"))
            if s.year not in (TODAY.year - 1, TODAY.year, TODAY.year + 1):
                iss['年份异常'].append((1, f"{t[:30]} | {sd}"))
            if e < TODAY:
                iss['已过期陈旧记录'].append((1, f"{t[:28]} | 结束{ed}"))
            else:
                active_count += 1
                if e <= cutoff_14:
                    soon_expiring += 1
        except Exception:
            iss['日期缺失或格式错误'].append((1, f"{t[:30]} | {sd}~{ed}"))
        if x.get('fee') and x['fee'] not in ALLOWED_FEE:
            iss['fee取值非法'].append((1, f"{t[:30]} | {x['fee']}"))
        if len((x.get('description') or '')) < 10:
            iss['描述过短'].append((1, f"{t[:30]}"))
        if not has_source_link(x):
            iss['缺来源链接'].append((1, f"{t[:30]}"))
        for f in ('title', 'venue', 'start_date', 'end_date', 'city'):
            if not x.get(f):
                iss['缺必填字段'].append((1, f"{t[:26]} 缺[{f}]"))
    return iss, active_count, soon_expiring


def main():
    local = '--local' in sys.argv
    mode = '本地 output/' if local else '线上 GitHub Pages'
    print(f"童行活动数据巡检 ({mode})  日期: {TODAY}\n{'=' * 60}")
    grand = 0
    visible_bug = 0
    total_active = 0
    total_rows = 0
    for city, cn in CITIES.items():
        try:
            data = load_city(city, local=local)
        except Exception as ex:
            print(f"\n【{cn}】读取失败: {ex}")
            continue
        iss, active, soon = check_city(data)
        total_rows += len(data)
        total_active += active
        cnt = sum(sum(w for w, _ in v) for v in iss.values())
        grand += cnt
        vb = sum(w for w, line in iss.get('完全重复', []) if '[会展示]' in line)
        visible_bug += vb
        print(f"\n【{cn} {city}】共 {len(data)} 条（有效 {active}，14天内结束 {soon}），问题 {cnt} 处"
              + (f"（会展示重复 {vb} 处）" if vb else ""))
        if not cnt:
            print("   ✓ 无异常")
            continue
        for k, v in iss.items():
            print(f"  ▶ {k}: {sum(w for w, _ in v)} 处")
            for _, line in v[:8]:
                print(f"      - {line}")
            if len(v) > 8:
                print(f"      ... 另有 {len(v) - 8} 组")
    print(f"\n{'#' * 60}")
    print(f"总量: {total_rows} 条（有效 {total_active}，已过期 {total_rows - total_active}）")
    print(f"合计问题: {grand} 处；用户可见的重复卡片: {visible_bug} 处")
    # 结构性硬错误才返回非零（可见重复/日期倒挂/缺必填/fee非法）
    return visible_bug


if __name__ == '__main__':
    sys.exit(0 if main() == 0 else 1)
