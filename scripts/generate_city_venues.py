#!/usr/bin/env python3
"""从权威的分城市场馆文件生成小程序的单文件兜底。"""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

OUTPUT_DIR = Path(__file__).resolve().parents[1] / 'output'

CITY_ORDER = ['beijing', 'shanghai', 'guangzhou', 'shenzhen', 'hangzhou',
              'chengdu', 'chongqing', 'nanjing', 'wuhan', 'xian', 'zhuhai']


def load_city_venues(output_dir):
    output_dir = Path(output_dir)
    cities_path = output_dir / 'cities.json'
    keys = list(CITY_ORDER)
    if cities_path.exists():
        cities = json.loads(cities_path.read_text(encoding='utf-8'))
        keys = list(dict.fromkeys([city['key'] for city in cities if city.get('key')] + keys))

    per_city = {}
    for key in keys:
        path = output_dir / f'venue_info_{key}.json'
        records = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(records, list) or any(not isinstance(v, dict) for v in records):
            raise ValueError(f'{path} 必须是场馆对象数组')
        per_city[path] = records
    if not any(per_city.values()):
        raise ValueError('分城市场馆数据全部为空')
    return per_city


def write_venue_file(path, records):
    content = json.dumps(records, ensure_ascii=False, indent=2)
    if path.exists() and path.read_text(encoding='utf-8') == content:
        return

    with NamedTemporaryFile(dir=path.parent, encoding='utf-8', mode='w', delete=False) as tmp:
        temporary = Path(tmp.name)
        try:
            tmp.write(content)
            tmp.close()
            if path.exists():
                temporary.chmod(path.stat().st_mode & 0o777)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    per_city = load_city_venues(OUTPUT_DIR)
    merged = [record for records in per_city.values() for record in records]
    write_venue_file(OUTPUT_DIR / 'venue_info.json', merged)
    print(f'单文件场馆兜底已同步：{len(merged)} 条 / {len(per_city)} 城')


if __name__ == '__main__':
    main()
