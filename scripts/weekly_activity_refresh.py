#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
weekly_activity_refresh.py — 每周安全增量更新活动数据（只增不覆盖）

设计原则（重要，勿改为全量覆盖）：
  - 绝不能调用 data_pipeline.main() / update_all.py：那会把 11 城数据
    全量覆盖成深圳单城（REAL_SCRAPERS 仅含深圳源），破坏线上数据。
  - 只从「验证真实有效的源」增量抓取近期活动，规范化、去重后追加，
    保留现有全部数据。
  - 支持 --dry-run（只预览不写入）和 --no-push（写入并同步但不推送）。
  - 抓取源包含：深圳图书馆、南山图书馆、深圳市文化馆云平台（curl）。
    如需补充非深圳城市活动，可配合 scripts/discover_activities.py 生成检索清单，
    核实后写入 scripts/manual_data.json 并带 --include-manual 合并。

用法：
  python3 scripts/weekly_activity_refresh.py                  # 增量更新并推送
  python3 scripts/weekly_activity_refresh.py --no-push        # 更新并同步，不推送
  python3 scripts/weekly_activity_refresh.py --dry-run        # 仅预览差异
  python3 scripts/weekly_activity_refresh.py --include-manual # 同时合并 manual_data.json
"""

import collections
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)

EXH = os.path.join(ROOT, 'output', 'exhibitions.json')
MANUAL_FILE = os.path.join(SCRIPT_DIR, 'manual_data.json')
ALLOWED_FEE = {'免费', '免费需预约', '收费', '部分免费', '需购票'}
TODAY = datetime.date.today()
LOOKBACK_DAYS = 90  # 只纳入近 90 天内开始的活动（含未来）


def run(msg, script):
    print(f'\n=== {msg} ===', flush=True)
    r = subprocess.run(['python3', script], cwd=ROOT, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = r.stdout or ''
    print('\n'.join(out.splitlines()[-6:]), flush=True)
    if r.returncode != 0:
        raise RuntimeError(f'{script} 失败(退出码 {r.returncode}):\n{out[-1000:]}')


def ident(a):
    def n(t):
        return re.sub(r'[\s\-\—－:：·、（）()《》"\'，,。！!？?]', '', str(t or '')).lower()
    return (n(a.get('title') or a.get('name')),
            n(a.get('venue')),
            str(a.get('start_date', ''))[:10],
            str(a.get('end_date', ''))[:10])


def parse_date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except Exception:
        return None


def print_gap_hint(items):
    """输出简洁的城市新鲜度缺口提示，便于下一次定向补录"""
    by_city = collections.Counter()
    no_link = collections.Counter()
    for a in items:
        c = a.get('city') or 'unknown'
        ed = parse_date(a.get('end_date'))
        if ed and ed >= TODAY:
            by_city[c] += 1
        links = a.get('links')
        has_link = (isinstance(links, list) and any(isinstance(l, dict) and l.get('url') for l in links)) \
            or bool(a.get('link') or a.get('url'))
        if not has_link:
            no_link[c] += 1
    low = sorted(by_city.items(), key=lambda kv: kv[1])[:4]
    print('\n[coverage] 当前有效活动最少的城市: ' + ', '.join(f'{c}={n}' for c, n in low), flush=True)
    worst_link = sorted(no_link.items(), key=lambda kv: -kv[1])[:4]
    if worst_link:
        print('[coverage] 缺链接最多的城市: ' + ', '.join(f'{c}={n}' for c, n in worst_link), flush=True)
    print('[tip] 运行 `python3 scripts/discover_activities.py` 生成下一轮定向检索清单。', flush=True)


def normalize_safe(raw):
    """优先复用 data_pipeline.normalize_activity；缺少 requests 等依赖时走轻量兜底规范化"""
    try:
        from data_pipeline import normalize_activity
        return normalize_activity(raw)
    except Exception:
        title = (raw.get('title') or raw.get('name') or '').strip()
        sd = str(raw.get('start_date') or '')[:10]
        ed = str(raw.get('end_date') or sd)[:10]
        if not title or not sd:
            return None
        fee = str(raw.get('fee') or '免费').strip()
        if fee not in ALLOWED_FEE:
            fee = '免费需预约' if '预约' in fee else ('收费' if any(k in fee for k in ('元', '票', '收费', '付费')) else '免费')
        link = (raw.get('link') or raw.get('url') or '').strip()
        links = raw.get('links') if isinstance(raw.get('links'), list) else []
        links = [l for l in links if isinstance(l, dict) and l.get('url')]
        if not links and link:
            links = [{'url': link, 'label': '活动详情'}]
        if not link and links:
            link = links[0]['url']
        desc = (raw.get('description') or f'{title}。详情请查看官方链接。').strip()
        return {
            'title': title,
            'name': title,
            'venue': (raw.get('venue') or '').strip(),
            'city': (raw.get('city') or '').strip(),
            'district': (raw.get('district') or '').strip(),
            'start_date': sd,
            'end_date': ed,
            'link': link,
            'url': link,
            'links': links,
            'description': desc,
            'category': (raw.get('category') or '展览').strip(),
            'fee': fee,
            'contact': (raw.get('contact') or '').strip(),
            'family_friendly': bool(raw.get('family_friendly', True)),
            'source': (raw.get('source') or '').strip(),
        }


def fetch_all_sources(include_manual=False):
    raws = []
    sources = [
        ('scraper_szlib', 'fetch_szlib_activities', '深圳图书馆'),
        ('scraper_nslib', 'fetch_nslib_activities', '南山图书馆'),
        ('scraper_culture_cloud', 'fetch_culture_cloud_activities', '深圳文化馆云平台'),
    ]
    for mod, func, label in sources:
        try:
            m = __import__(mod)
            r = getattr(m, func)()
            raws += (r or [])
            print(f'[fetch] {label}: {len(r or [])} 条', flush=True)
        except Exception as e:
            print(f'[fetch] {label} 跳过/失败: {e}', flush=True)

    if include_manual and os.path.exists(MANUAL_FILE):
        try:
            manual = json.load(open(MANUAL_FILE, encoding='utf-8'))
            if isinstance(manual, list):
                raws += manual
                print(f'[fetch] manual_data.json: {len(manual)} 条', flush=True)
        except Exception as e:
            print(f'[fetch] manual_data.json 读取失败: {e}', flush=True)

    return raws


def main():
    dry_run = '--dry-run' in sys.argv
    no_push = '--no-push' in sys.argv
    include_manual = '--include-manual' in sys.argv

    print(f'[weekly-refresh] 开始 {TODAY} (dry_run={dry_run}, no_push={no_push}, include_manual={include_manual})', flush=True)
    cur = json.load(open(EXH, encoding='utf-8'))
    baseline = len(cur)
    print(f'[baseline] 现有 {baseline} 条', flush=True)

    # 1. 抓取真实源
    raws = fetch_all_sources(include_manual=include_manual)

    # 2. 规范化 + 去重 + 过滤历史/无效
    seen = {ident(a) for a in cur}
    cutoff = (TODAY - datetime.timedelta(days=LOOKBACK_DAYS)).isoformat()
    added = []
    skipped_old = skipped_dup = skipped_bad = 0
    for raw in raws:
        sd = str(raw.get('start_date', ''))[:10]
        ed = str(raw.get('end_date', sd))[:10]
        # 保留近 90 天开始，或仍在展出中的跨期大展
        if sd < cutoff and ed < TODAY.isoformat():
            skipped_old += 1
            continue
        norm = normalize_safe(raw)
        if not norm or not norm.get('title') or not norm.get('venue'):
            skipped_bad += 1
            continue
        k = ident(norm)
        if k in seen:
            skipped_dup += 1
            continue
        seen.add(k)
        added.append(norm)
    print(f'[merge] 抓取{len(raws)} / 跳过历史{skipped_old} 重复{skipped_dup} 无效{skipped_bad} / 新增{len(added)}', flush=True)

    if not added:
        print('[result] 本次无新增真实活动，不改动数据、不推送。', flush=True)
        print_gap_hint(cur)
        print(f'REPORT|{TODAY}|{baseline}|{baseline}|0|0|NO_CHANGE', flush=True)
        return

    if dry_run:
        print('[dry-run] 预览前 10 条拟新增活动：', flush=True)
        for a in added[:10]:
            print(f'  + [{a.get("city")}] {a.get("title")} @ {a.get("venue")} ({a.get("start_date")}~{a.get("end_date")})', flush=True)
        print_gap_hint(cur + added)
        return

    # 3. 备份 + 写入
    bdir = os.path.join('/tmp', 'goout_weekly_backup_' + TODAY.strftime('%Y%m%d'))
    os.makedirs(bdir, exist_ok=True)
    shutil.copy2(EXH, os.path.join(bdir, 'exhibitions.json'))
    print(f'[backup] {bdir}', flush=True)

    merged = cur + added
    tmp = EXH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    os.replace(tmp, EXH)
    print(f'[write] {baseline} -> {len(merged)} 条', flush=True)

    # 4. 下游链路
    run('分城市活动', 'scripts/generate_city_exhibitions.py')
    run('分层快照', 'scripts/generate_tiered.py')
    run('场馆单文件兜底', 'scripts/generate_city_venues.py')
    run('data_meta', 'scripts/generate_data_meta.py')
    run('小程序兜底同步', 'scripts/sync_miniprogram_data.py')
    run('精简 filters.js', 'scripts/generate_filters.py')
    run('城市ICS', 'scripts/generate_city_ics.py')

    # 5. 校验
    d = json.load(open(EXH, encoding='utf-8'))
    bad_fee = sum(1 for a in d if a.get('fee') not in ALLOWED_FEE)
    bad_date = 0
    missing = 0
    for a in d:
        s, e = parse_date(a.get('start_date')), parse_date(a.get('end_date'))
        if s and e and s > e:
            bad_date += 1
        if not a.get('title') or not a.get('start_date') or not a.get('venue'):
            missing += 1
    c = collections.Counter(ident(a) for a in d)

    def visible(a):
        s, e = parse_date(a.get('start_date')), parse_date(a.get('end_date'))
        return bool(s and e and s <= TODAY <= e)
    vis_dup = sum(cnt - 1 for k, cnt in c.items()
                  if cnt > 1 and any(visible(a) for a in d if ident(a) == k))

    single = len(json.load(open(os.path.join(ROOT, 'output', 'venue_info.json'), encoding='utf-8')))
    citytot = sum(len(json.load(open(fp, encoding='utf-8')))
                  for fp in glob.glob(os.path.join(ROOT, 'output', 'venue_info_*.json')))
    meta = json.load(open(os.path.join(ROOT, 'output', 'data_meta.json'), encoding='utf-8'))

    print(f'[check] 总数{len(d)} fee非法{bad_fee} 倒挂{bad_date} 缺必填{missing} '
          f'可见重复{vis_dup} 场馆{single}/{citytot}/{meta["venues"]}', flush=True)
    print_gap_hint(d)

    fail = []
    if bad_fee or bad_date or missing or vis_dup:
        fail.append('结构性校验失败')
    if not (single == citytot == meta['venues']):
        fail.append('场馆三处不一致')
    if len(d) < baseline:
        fail.append('总数下降(疑似数据丢失)')
    if fail:
        print(f'[ABORT] {"; ".join(fail)}，不推送。本地已保留结果。', flush=True)
        print(f'REPORT|{TODAY}|{baseline}|{len(d)}|{len(added)}|{vis_dup}|FAILED:{";".join(fail)}', flush=True)
        return

    if no_push:
        print('[no-push] 已完成本地更新与校验，跳过 git 提交推送。', flush=True)
        print(f'REPORT|{TODAY}|{baseline}|{len(d)}|{len(added)}|{vis_dup}|LOCAL_OK', flush=True)
        return

    # 6. 提交推送
    commit_msg = f'chore: 每周增量更新真实近期活动{len(added)}条 & 同步双端 {TODAY}'
    g = lambda *args: subprocess.run(['git', *args], cwd=ROOT, text=True,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    g('add', 'output/', 'miniprogram/data/exhibitions.js', 'miniprogram/data/venues.js', 'miniprogram/data/filters.js')
    r = g('commit', '-m', commit_msg)
    print('[commit] ' + (r.stdout or '').strip().splitlines()[-1], flush=True)
    r = g('push', 'origin', 'main')
    print('[push] ' + (r.stdout or '').strip().splitlines()[-1], flush=True)
    if r.returncode != 0:
        print(f'[ABORT] 推送失败: {r.stdout}', flush=True)
        print(f'REPORT|{TODAY}|{baseline}|{len(d)}|{len(added)}|{vis_dup}|PUSH_FAILED', flush=True)
        return

    print(f'REPORT|{TODAY}|{baseline}|{len(d)}|{len(added)}|{vis_dup}|PUSHED', flush=True)


if __name__ == '__main__':
    main()
