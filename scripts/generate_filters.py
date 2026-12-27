#!/usr/bin/env python3
"""
generate_filters.py — 从 venue_info.json 生成小程序精简 filters.js

瘦身说明：
  - 早期版本把 5746 个场馆的 5 张巨型映射表（venuesByCity / venueAddressMap /
    sourceChineseToDistrict / sourceToVenue / districtMapping，共 ~1.1MB）
    静态打包进 filters.js，导致小程序主包逼近微信 2MB 上限。
  - 现改为只保留轻量的筛选定义与城市/区县人口字典（~15KB）；
    场馆级映射改由 miniprogram/utils/helpers.js 在运行时从 globalData.venues 动态构建。
  - 所有字符串输出使用 json.dumps，杜绝引号/换行导致的 JS 语法错误。

用法：
    python3 scripts/generate_filters.py
"""

import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
OUTPUT_DIR = os.path.join(PROJECT_ROOT, 'output')
VENUE_INFO_PATH = os.path.join(OUTPUT_DIR, 'venue_info.json')
FILTERS_OUT_PATH = os.path.join(PROJECT_ROOT, 'miniprogram', 'data', 'filters.js')

# 各区县常住人口(2020 七普, 万人) —— 区县筛选按人口降序排序的依据。
DISTRICT_POPULATION = {
    # 深圳
    '宝安区': 447, '龙岗区': 397, '龙华区': 253, '南山区': 180, '福田区': 156,
    '罗湖区': 114, '光明区': 110, '坪山区': 55, '盐田区': 21, '大鹏新区': 15,
    # 广州
    '白云区': 374, '番禺区': 266, '天河区': 224, '海珠区': 182, '花都区': 170,
    '增城区': 146, '黄埔区': 126, '荔湾区': 123, '越秀区': 116, '南沙区': 84, '从化区': 71,
    # 上海
    '浦东新区': 568, '闵行区': 265, '宝山区': 223, '松江区': 191, '嘉定区': 184,
    '杨浦区': 131, '青浦区': 130, '普陀区': 129, '徐汇区': 111, '奉贤区': 114,
    '静安区': 98, '金山区': 82, '虹口区': 76, '长宁区': 69, '黄浦区': 66,
    # 北京
    '朝阳区': 345, '海淀区': 313, '昌平区': 227, '丰台区': 202, '大兴区': 199,
    '通州区': 184, '顺义区': 132, '房山区': 131, '西城区': 110, '东城区': 92,
    '石景山区': 57, '密云区': 46, '平谷区': 46, '怀柔区': 41, '门头沟区': 39, '延庆区': 23,
    # 杭州
    '萧山区': 205, '上城区': 133, '余杭区': 122, '临平区': 117, '富阳区': 83,
    '西湖区': 81, '钱塘区': 80, '建德市': 78, '桐庐县': 75, '拱墅区': 109,
    '临安区': 64, '滨江区': 53, '淳安县': 51,
    # 成都
    '郫都区': 167, '新都区': 156, '双流区': 146, '龙泉驿区': 135, '温江区': 99,
    '金牛区': 126, '武侯区': 121, '成华区': 96, '青羊区': 96, '锦江区': 90,
    '高新区': 130, '天府新区': 90, '都江堰市': 71,
    # 南京
    '江宁区': 156, '浦口区': 117, '鼓楼区': 94, '栖霞区': 98, '六合区': 94,
    '玄武区': 61, '秦淮区': 74, '建邺区': 48, '雨花台区': 46, '溧水区': 50, '高淳区': 43,
    # 武汉
    '洪山区': 172, '江夏区': 147, '武昌区': 128, '黄陂区': 115, '蔡甸区': 92,
    '东西湖区': 88, '硚口区': 83, '江汉区': 73, '汉阳区': 67, '江岸区': 71,
    '新洲区': 86, '青山区': 49,
    # 西安
    '雁塔区': 204, '长安区': 164, '未央区': 160, '碑林区': 76, '莲湖区': 71,
    '新城区': 62, '灞桥区': 70, '临潼区': 68, '高陵区': 30, '阎良区': 28, '鄠邑区': 39,
    # 重庆
    '渝北区': 219, '九龙坡区': 153, '沙坪坝区': 148, '南岸区': 120, '巴南区': 118,
    '江北区': 91, '北碚区': 84, '璧山区': 76, '渝中区': 58, '大渡口区': 43,
    # 珠海
    '香洲区': 112, '斗门区': 61, '金湾区': 44,
}


def load_venues():
    with open(VENUE_INFO_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)


def load_manual_cities():
    """从现有 filters.js 读取手动维护的城市列表（兼容单双引号与 JSON 格式）"""
    if not os.path.exists(FILTERS_OUT_PATH):
        return None
    try:
        content = open(FILTERS_OUT_PATH, 'r', encoding='utf-8').read()
        m = re.search(r'const cities = \[(.*?)\];', content, re.DOTALL)
        if not m:
            return None
        cities = []
        pattern = re.compile(r"\{\s*[\"']?key[\"']?:\s*[\"']([^\"']+)[\"']\s*,\s*[\"']?name[\"']?:\s*[\"']([^\"']+)[\"']\s*\}")
        for match in pattern.finditer(m.group(1)):
            cities.append({'key': match.group(1), 'name': match.group(2)})
        return cities or None
    except Exception as e:
        print(f'⚠️  读取现有 cities 失败: {e}')
        return None


def generate_compact_mappings(venues):
    districts_by_city = {}
    district_keywords_set = set()

    for v in venues:
        city = v.get('city', '')
        district = v.get('district', '')
        if not city or not district:
            continue
        districts_by_city.setdefault(city, set()).add(district)
        district_keywords_set.add(district)

    for city in districts_by_city:
        districts_by_city[city] = ['全部区县'] + sorted(
            districts_by_city[city],
            key=lambda d: -DISTRICT_POPULATION.get(d, 0),
        )

    district_keywords = sorted(
        [[kw, kw] for kw in district_keywords_set],
        key=lambda x: -len(x[0]),
    )

    return {
        'districtsByCity': districts_by_city,
        'districtPopulation': DISTRICT_POPULATION,
        'districtKeywords': district_keywords,
    }


def dump_js(val):
    """安全序列化为合法 JS 字面量（防引号/换行语法错误）"""
    return json.dumps(val, ensure_ascii=False, indent=2)


def render_filters_js(cities, mappings):
    time_filters = [
        {'key': 'upcoming', 'name': '最近活动'},
        {'key': 'today', 'name': '今天'},
        {'key': 'tomorrow', 'name': '明天'},
        {'key': 'threedays', 'name': '近三天'},
        {'key': 'week', 'name': '本周'},
        {'key': 'month', 'name': '本月'},
        {'key': 'next_month', 'name': '下月'},
        {'key': 'all', 'name': '全部活动'},
    ]
    family_filters = [
        {'key': 'all', 'name': '全部活动'},
        {'key': 'family', 'name': '适合亲子'},
        {'key': 'other', 'name': '其他活动'},
    ]
    type_filters = [
        {'key': 'all', 'name': '全部类型'},
        {'key': '展览', 'name': '展览'},
        {'key': '讲座阅读', 'name': '讲座阅读'},
        {'key': '科普活动', 'name': '科普活动'},
        {'key': '演出', 'name': '演出'},
        {'key': '影视放映', 'name': '影视放映'},
        {'key': '体育赛事', 'name': '体育赛事'},
        {'key': '亲子活动', 'name': '亲子活动'},
    ]
    fee_filters = [
        {'key': 'all', 'name': '全部'},
        {'key': 'free', 'name': '免费'},
        {'key': 'paid', 'name': '收费'},
    ]
    duration_filters = [
        {'key': 'all', 'name': '全部时长活动'},
        {'key': 'week', 'name': '1周内'},
        {'key': '3months', 'name': '3个月内'},
        {'key': 'long', 'name': '3个月以上'},
    ]

    parts = [
        '// 童行小程序 - 筛选器配置（精简版，已移除巨型静态场馆映射，运行期从 globalData.venues 动态构建）',
        '// 自动生成：由 scripts/generate_filters.py 从 venue_info.json 生成',
        '',
        '// 城市列表（手动维护，新增城市需确认）',
        f'const cities = {dump_js(cities)};',
        '',
        f'const timeFilters = {dump_js(time_filters)};',
        f'const familyFilters = {dump_js(family_filters)};',
        f'const typeFilters = {dump_js(type_filters)};',
        f'const feeFilters = {dump_js(fee_filters)};',
        f'const durationFilters = {dump_js(duration_filters)};',
        '',
        '// 按城市分组区县（按常住人口降序）',
        f'const districtsByCity = {dump_js(mappings["districtsByCity"])};',
        '',
        '// 区县常住人口(2020 七普, 万人)',
        f'const districtPopulation = {dump_js(mappings["districtPopulation"])};',
        '',
        '// 区县关键字兜底（按长度降序）',
        f'const districtKeywords = {dump_js(mappings["districtKeywords"])};',
        '',
        'module.exports = {',
        '  cities,',
        '  timeFilters,',
        '  familyFilters,',
        '  typeFilters,',
        '  feeFilters,',
        '  durationFilters,',
        '  districtsByCity,',
        '  districtPopulation,',
        '  districtKeywords',
        '};',
        '',
    ]
    return '\n'.join(parts)


def main():
    print('=' * 60)
    print('生成小程序精简 filters.js')
    print('=' * 60)

    if not os.path.exists(VENUE_INFO_PATH):
        print(f'❌ 场馆数据不存在: {VENUE_INFO_PATH}')
        sys.exit(1)

    venues = load_venues()
    cities = load_manual_cities()
    if not cities:
        print('❌ 无法读取现有 cities，请确认 miniprogram/data/filters.js 存在')
        sys.exit(1)

    mappings = generate_compact_mappings(venues)
    content = render_filters_js(cities, mappings)
    os.makedirs(os.path.dirname(FILTERS_OUT_PATH), exist_ok=True)
    with open(FILTERS_OUT_PATH, 'w', encoding='utf-8') as f:
        f.write(content)

    size_kb = os.path.getsize(FILTERS_OUT_PATH) / 1024
    print(f'✅ 已写入 {FILTERS_OUT_PATH} ({size_kb:.1f} KB, 城市 {len(cities)}, 区县 {len(mappings["districtKeywords"])})')


if __name__ == '__main__':
    main()
