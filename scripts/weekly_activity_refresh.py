#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
weekly_activity_refresh.py — 每周安全增量更新活动数据（只增不覆盖）

设计原则（重要，勿改为全量覆盖）：
  - 绝不能调用 data_pipeline.main() / update_all.py：那会把 11 城数据
    全量覆盖成深圳单城（REAL_SCRAPERS 仅含深圳源），破坏线上数据。
  - 只从「验证真实有效的源」增量抓取近期活动，规范化、去重后追加，
    保留现有全部数据。
  - 抓取源经 2026-12-02 实测：scraper_szlib（深圳图书馆，稳定）、
    scraper_nslib（南山图书馆，稳定）有效；其余 30+ 源因 SSL/站点改版失效。
  - 只追加 start_date >= 上一次运行前90天内的活动（近期+未来），
    不把海量历史条目反复灌入。

流程：
  1. 备份 exhibitions.json 到 /tmp
  2. 抓取真实源 → normalize_activity 规范化 → 按身份键去重 → 追加
  3. 依次重跑下游：分城市 → 分层快照 → 场馆单文件兜底 → data_meta
     → 小程序兜底 → ICS
  4. 本地校验（fee/日期/必填/重复/一致性）
  5. 校验通过则 git add + commit + push；失败则不推送并报告

用法：python3 scripts/weekly_activity_refresh.py
"""

import sys, os, json, re, subprocess, datetime, shutil

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)

from data_pipeline import normalize_activity

EXH = os.path.join(ROOT, 'output', 'exhibitions.json')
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


def main():
    print(f'[weekly-refresh] 开始 {TODAY}', flush=True)
    cur = json.load(open(EXH, encoding='utf-8'))
    baseline = len(cur)
    print(f'[baseline] 现有 {baseline} 条', flush=True)

    # 1. 备份
    bdir = os.path.join('/tmp', 'goout_weekly_backup_' + TODAY.strftime('%Y%m%d'))
    os.makedirs(bdir, exist_ok=True)
    shutil.copy2(EXH, os.path.join(bdir, 'exhibitions.json'))
    print(f'[backup] {bdir}', flush=True)

    # 2. 抓取真实源
    raws = []
    for mod, func, label in [
        ('scraper_szlib', 'fetch_szlib_activities', '深圳图书馆'),
        ('scraper_nslib', 'fetch_nslib_activities', '南山图书馆'),
    ]:
        try:
            m = __import__(mod)
            r = getattr(m, func)()
            raws += (r or [])
            print(f'[fetch] {label}: {len(r or [])} 条', flush=True)
        except Exception as e:
            print(f'[fetch] {label} 失败: {e}', flush=True)

    # 3. 规范化 + 去重 + 追加
    seen = {ident(a) for a in cur}
    cutoff = (TODAY - datetime.timedelta(days=LOOKBACK_DAYS)).isoformat()
    added = []
    skipped_old = skipped_dup = skipped_bad = 0
    for raw in raws:
        sd = str(raw.get('start_date', ''))[:10]
        if sd < cutoff:
            skipped_old += 1
            continue
        norm = normalize_activity(raw)
        if not norm or not norm.get('title'):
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
        print('[result] 本周无新增真实活动，不改动数据、不推送。', flush=True)
        print(f'REPORT|{TODAY}|{baseline}|{baseline}|{len(added)}|0|NO_CHANGE', flush=True)
        return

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
    from collections import Counter
    c = Counter(ident(a) for a in d)

    def visible(a):
        s, e = parse_date(a.get('start_date')), parse_date(a.get('end_date'))
        return bool(s and e and s <= TODAY <= e)
    vis_dup = sum(cnt - 1 for k, cnt in c.items()
                  if cnt > 1 and any(visible(a) for a in d if ident(a) == k))

    single = len(json.load(open(os.path.join(ROOT, 'output', 'venue_info.json'), encoding='utf-8')))
    citytot = 0
    import glob
    for fp in glob.glob(os.path.join(ROOT, 'output', 'venue_info_*.json')):
        citytot += len(json.load(open(fp, encoding='utf-8')))
    meta = json.load(open(os.path.join(ROOT, 'output', 'data_meta.json'), encoding='utf-8'))

    recent = [a for a in d if (parse_date(a.get('start_date')) and
              (0 <= (parse_date(a.get('start_date')) - TODAY).days <= 7 or
               (parse_date(a.get('end_date')) and
                parse_date(a.get('start_date')) <= TODAY <= parse_date(a.get('end_date')))))]
    venues = set(a.get('venue') for a in recent if a.get('venue'))

    print(f'[check] 总数{len(d)} fee非法{bad_fee} 倒挂{bad_date} 缺必填{missing} '
          f'可见重复{vis_dup} 场馆{single}/{citytot}/{meta["venues"]}', flush=True)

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

    # 6. 提交推送
    commit_msg = f'chore: 每周增量更新真实近期活动{len(added)}条 & 同步双端 {TODAY}'
    g = lambda *args: subprocess.run(['git', *args], cwd=ROOT, text=True,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    g('add', 'output/', 'miniprogram/data/exhibitions.js', 'miniprogram/data/venues.js')
    r = g('commit', '-m', commit_msg)
    print('[commit] ' + (r.stdout or '').strip().splitlines()[-1], flush=True)
    r = g('push', 'origin', 'main')
    print('[push] ' + (r.stdout or '').strip().splitlines()[-1], flush=True)
    if r.returncode != 0:
        print(f'[ABORT] 推送失败: {r.stdout}', flush=True)
        print(f'REPORT|{TODAY}|{baseline}|{len(d)}|{len(added)}|{vis_dup}|PUSH_FAILED', flush=True)
        return

    print(f'REPORT|{TODAY}|{baseline}|{len(d)}|{len(added)}|{vis_dup}|PUSHED|近期{len(recent)}|场馆{len(venues)}', flush=True)


if __name__ == '__main__':
    main()
