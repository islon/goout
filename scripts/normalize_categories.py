#!/usr/bin/env python3
"""分类规范化：把活动 category 收敛到 7 个标准分类，提升筛选可发现性。

为什么做：
  - category='其他' 或空值的活动，在小程序端 typeFilters 没有对应按钮（只有 7 个标准类），
    用户无法按类型找到这些活动；前端虽有"其他"按钮但体验也差。
  - 部分历史数据用了非标准值（博览展会/休闲展览/市集），同样落在筛选器之外。
  - 回填依据均为数据里已有的真实字段（type / 场馆库 type / 标题关键词），不伪造。

回填优先级：
  1. 非标准值归并：博览展会/休闲展览→展览，市集→亲子活动（幂等映射表）
  2. 活动自身 type 字段（真实来源）→ 标准分类（研学→科普活动，讲座→讲座阅读）
  3. 场馆库(venue_info_{city}.json) 中登记的场馆 type → 标准分类
  4. 标题+描述关键词（与 data_pipeline.CATEGORY_KEYWORDS 一致）
  5. 以上都没有 → 保留 '其他'

用法：
    python3 scripts/normalize_categories.py
幂等：重复运行结果一致；已是标准分类且非归并项的活动不动。
"""

import glob
import json
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_DIR = os.path.join(PROJECT_ROOT, 'output')
EXHIBITIONS_FILE = os.path.join(OUTPUT_DIR, 'exhibitions.json')

# 小程序/前端筛选器的 7 个标准分类
STANDARD = ['展览', '讲座阅读', '科普活动', '演出', '影视放映', '体育赛事', '亲子活动']
STD_SET = set(STANDARD)

# 非标准历史取值 → 标准分类
NONSTD_MERGE = {
    '博览展会': '展览',
    '休闲展览': '展览',
    '市集': '亲子活动',
}

# 活动 type / 场馆 type → 标准分类
TYPE_TO_CATEGORY = {
    '亲子活动': '亲子活动', '展览': '展览', '演出': '演出',
    '讲座阅读': '讲座阅读', '科普活动': '科普活动',
    '影视放映': '影视放映', '体育赛事': '体育赛事',
    '研学': '科普活动', '讲座': '讲座阅读',
}

# 关键词表：与 scripts/data_pipeline.py 的 CATEGORY_KEYWORDS 保持一致（内联以免依赖 urllib3）
CATEGORY_KEYWORDS = {
    '展览': ['展', '展览', '博览会', '艺术展', '书画展', '摄影展', '特展', '沉浸展', '推理展', '侨批', '珍品展', '爱丽丝漫游奇境'],
    '讲座阅读': ['讲座', '沙龙', '分享会', '读书', '阅读', '绘本', '故事会', '论坛', '讲', '分享', '签售', '作家', '诗词', '朗诵', '书海探底', '走进图书馆', '参访', '法律', '咨询', '心理', '荟', '悦读', '思辨', '普法', '疗愈', '不被定义', '书法', '合唱', '培训'],
    '科普活动': ['科普', '科学', '实验', '机器人', '编程', '3D打印', 'VR', '创客', '科技', '天文', '探索', 'AI', '科技馆', '博物馆', '延时开放', '夜间开放', '科幻'],
    '演出': ['音乐会', '歌剧', '话剧', '戏曲', '舞蹈', '演唱会', '演出', '音乐剧', '儿童剧', '演奏', '剧场', '音乐赏析', '聆赏', '民乐', '声音舞台', '乐队节', '形体'],
    '体育赛事': ['足球', '篮球', '羽毛球', '乒乓球', '网球', '马拉松', '游泳', '比赛', '赛事', '体育', '运动', '中超', '粤BA'],
    '亲子活动': ['亲子', '儿童', '少儿', '宝宝', '家庭', '手工', '烘焙', '露营', '儿童剧', '绘本', '故事会', '少年', '暑期', '非遗', '体验', '培育', '提升', '公益', '古典舞'],
    '影视放映': ['电影', '放映', '观影', '她影', '书影', '原声带', '心迷宫', '楚门', '妖猫传', '风暴', '海上花', '美丽新世界', '小说家', '1917', '东方幻境', '照明商店', '侍神令', '沙丘', '明日战纪', '明日之战', '749局', '月球陨落', '流浪地球', '蜘蛛侠'],
}


def load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')


def build_venue_type_map():
    """从分城市场馆文件建立 场馆名 → 标准分类（仅取确认为活动类型的场馆）。"""
    vmap = {}
    for f in glob.glob(os.path.join(OUTPUT_DIR, 'venue_info_*.json')):
        try:
            arr = load_json(f)
        except Exception:
            continue
        arr = arr if isinstance(arr, list) else arr.get('venues', [])
        for v in arr:
            if not isinstance(v, dict):
                continue
            name = (v.get('name') or '').strip()
            cat = TYPE_TO_CATEGORY.get((v.get('type') or '').strip())
            if name and cat and name not in vmap:
                vmap[name] = cat
    return vmap


def categorize_by_keywords(title, description):
    text = (title or '') + (description or '')
    scores = {}
    for cat, keywords in CATEGORY_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in text)
        if score:
            scores[cat] = score
    return max(scores, key=scores.get) if scores else None


def normalize_one(e, venue_type_map):
    """返回规范化后的 category；无法判断时返回原值。"""
    cat = (e.get('category') or '').strip()

    # 1) 非标准历史值归并
    if cat in NONSTD_MERGE:
        return NONSTD_MERGE[cat]

    # 已是标准分类 → 不动
    if cat in STD_SET:
        return cat

    # 2) 活动自身 type
    cat2 = TYPE_TO_CATEGORY.get((e.get('type') or '').strip())
    if cat2:
        return cat2

    # 3) 场馆库 type
    cat3 = venue_type_map.get((e.get('venue') or '').strip())
    if cat3:
        return cat3

    # 4) 标题关键词
    cat4 = categorize_by_keywords(e.get('title'), e.get('description'))
    if cat4:
        return cat4

    # 5) 保留其他
    return cat or '其他'


def normalize_file(path, venue_type_map, label):
    if not os.path.exists(path):
        return
    arr = load_json(path)
    if not isinstance(arr, list):
        return
    changed = 0
    before = {}
    after = {}
    for e in arr:
        if not isinstance(e, dict):
            continue
        old = (e.get('category') or '').strip()
        new = normalize_one(e, venue_type_map)
        before[old or '<空>'] = before.get(old or '<空>', 0) + 1
        if new != old:
            e['category'] = new
            changed += 1
        after[(e.get('category') or '').strip() or '<空>'] = after.get((e.get('category') or '').strip() or '<空>', 0) + 1
    save_json(path, arr)
    other_before = before.get('其他', 0) + before.get('<空>', 0)
    other_after = after.get('其他', 0) + after.get('<空>', 0)
    print(f'[{label}] {len(arr)} 条，改写 category {changed} 条；其他/空 {other_before} → {other_after}')


def main():
    print('=== 开始分类规范化 ===')
    venue_type_map = build_venue_type_map()
    print(f'场馆库 type 映射: {len(venue_type_map)} 个')

    # 主文件
    normalize_file(EXHIBITIONS_FILE, venue_type_map, '主文件')

    # 全部分城市/快照文件（exhibitions_*.json），网页版与小程序快照共用同一 category 口径
    for path in sorted(glob.glob(os.path.join(OUTPUT_DIR, 'exhibitions_*.json'))):
        if os.path.abspath(path) == os.path.abspath(EXHIBITIONS_FILE):
            continue
        normalize_file(path, venue_type_map, os.path.basename(path))

    print('=== 完成 ===')


if __name__ == '__main__':
    main()
