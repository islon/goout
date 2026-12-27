// 童行小程序 - 工具函数
const { districtKeywords, districtsByCity, districtPopulation } = require('../data/filters.js');

// 运行期场馆索引缓存：从 globalData.venues 动态构建，取代原本 1.1MB 的静态 filters.js 映射表
var _venueIndex = null;
var _venueIndexCount = -1;

function _ensureVenueIndex() {
  var venues = [];
  try {
    var app = getApp();
    venues = (app && app.globalData && app.globalData.venues) || [];
  } catch (e) {}
  if (_venueIndex && _venueIndexCount === venues.length) return _venueIndex;
  var sourceToVenue = {};
  var sourceToDistrict = {};
  var nameToDistrict = {};
  var nameToAddress = {};
  var sourceToAddress = {};
  for (var i = 0; i < venues.length; i++) {
    var v = venues[i];
    if (!v) continue;
    var name = v.name || '';
    var src = v.source || '';
    var dist = v.district || '';
    var addr = (v.address && v.address !== '待补充') ? v.address : '';
    if (src && name) sourceToVenue[src] = name;
    if (src && dist) sourceToDistrict[src] = dist;
    if (name && dist) nameToDistrict[name] = dist;
    if (name && addr) nameToAddress[name] = addr;
    if (src && addr) sourceToAddress[src] = addr;
  }
  _venueIndex = { sourceToVenue: sourceToVenue, sourceToDistrict: sourceToDistrict, nameToDistrict: nameToDistrict, nameToAddress: nameToAddress, sourceToAddress: sourceToAddress };
  _venueIndexCount = venues.length;
  return _venueIndex;
}

function resetVenueMaps() {
  _venueIndex = null;
  _venueIndexCount = -1;
}

function getVenueAddress(venueName, source) {
  var idx = _ensureVenueIndex();
  if (venueName && idx.nameToAddress[venueName]) return idx.nameToAddress[venueName];
  if (source && idx.sourceToAddress[source]) return idx.sourceToAddress[source];
  return '';
}

// 城市映射缓存：从 globalData.cities 动态构建，支持中文名/英文key/拼音缩写互转
var _cityKeyMap = null;
var _cityNameMap = null;

function buildCityMaps() {
  var app = getApp();
  var cities = (app && app.globalData && app.globalData.cities) || [];
  _cityKeyMap = {};
  _cityNameMap = {};
  for (var i = 0; i < cities.length; i++) {
    var c = cities[i];
    var key = c.key;
    var name = c.name;
    _cityKeyMap[key] = key;
    _cityKeyMap[name] = key;
    _cityKeyMap[name.toLowerCase()] = key;
    _cityNameMap[key] = name;
  }
}

function normalizeCity(city) {
  if (!city) return 'shenzhen';
  var c = String(city).toLowerCase().trim();
  // 动态映射：从 globalData.cities 构建
  if (!_cityKeyMap) buildCityMaps();
  if (_cityKeyMap) {
    // 精确匹配（中文原名、英文key、小写）
    if (_cityKeyMap[c]) return _cityKeyMap[c];
    if (_cityKeyMap[city]) return _cityKeyMap[city];
  }
  // 兜底：如果输入本身就是某个城市的 key（英文），直接返回
  return c;
}

function getDistrict(input) {
  // 已预计算则直接返回（见 precomputeDerived），避免重复字符串扫描
  if (input && typeof input === 'object' && input._district) return input._district;
  // input 可为活动对象或老的 source 字符串，统一处理
  var source = null, venue = null, dataDistrict = null;
  if (input && typeof input === 'object') {
    dataDistrict = input.district;
    source = input.source;
    venue = input.venue;
  } else {
    source = input;
  }
  // 1) 优先使用数据层已算好的 district 字段（exhibitions.json / exhibitions.js 均已含 district）
  if (dataDistrict && dataDistrict !== '其他') return dataDistrict;
  // 2) 回退：从运行期场馆索引匹配（兼容老数据）
  var vIdx = _ensureVenueIndex();
  if (source && vIdx.sourceToDistrict[source]) return vIdx.sourceToDistrict[source];
  if (source && vIdx.nameToDistrict[source]) return vIdx.nameToDistrict[source];
  if (venue && vIdx.nameToDistrict[venue]) return vIdx.nameToDistrict[venue];
  // 3) 关键字兜底：源名/场馆名里含区县关键字直接归该区
  if (districtKeywords) {
    var text = [source, venue].filter(Boolean).join(' ');
    for (var i = 0; i < districtKeywords.length; i++) {
      if (text.indexOf(districtKeywords[i][0]) >= 0) {
        return districtKeywords[i][1];
      }
    }
  }
  return '其他';
}

// 将区县列表按常住人口(万人)降序排列，人口多的排在前面；'全部区县' 始终置顶，未收录的排末尾
function sortDistrictsByPopulation(list) {
  const body = list.filter(function(d) { return d !== '全部区县'; });
  // 防御：districtPopulation 可能因数据层未导出而缺失，缺失时退化为配置顺序（不崩溃）
  const pop = (typeof districtPopulation !== 'undefined' && districtPopulation) ? districtPopulation : null;
  body.sort(function(a, b) { return ((pop && pop[b]) || 0) - ((pop && pop[a]) || 0); });
  return ['全部区县'].concat(body);
}

// 返回某城市当前数据中"实际有活动"的区县列表（'全部区县' 始终在前）
// 这样区县筛选里不会出现一堆 0 活动的空区县
// 若该城市未配置 districtsByCity（新城市），则直接按数据里实际出现的区县动态生成，
// 保证"往 filters.cities 加一个城市"即可自动拥有区县筛选，无需手工补 districtsByCity
function getPresentDistricts(city, exhibitions) {
  const configured = districtsByCity[city];
  const found = {};
  (exhibitions || []).forEach(function(e) {
    if ((e._cityKey || normalizeCity(e.city)) !== city) return;
    const d = getDistrict(e);
    if (d && d !== '其他') found[d] = true;
  });
  var result;
  if (configured && configured.length) {
    result = configured.filter(function(d) { return d === '全部区县' || found[d]; });
  } else {
    // 未配置：从数据动态生成（全部区县 + 实际出现的区县）
    result = ['全部区县'].concat(Object.keys(found));
  }
  // 防御保底：确保「全部区县」永远存在、结果永不为空
  if (result.indexOf('全部区县') < 0) result.unshift('全部区县');
  if (result.length === 0) result = ['全部区县'];
  return sortDistrictsByPopulation(result);
}

function matchSource(exhibition, sourceKey) {
  if (exhibition.source === sourceKey) return true;
  const venueName = _ensureVenueIndex().sourceToVenue[sourceKey];
  if (venueName && exhibition.venue && exhibition.venue.indexOf(venueName) >= 0) return true;
  // 数据驱动：地点筛选直接以场馆名（e.venue）作为 key 时，按场馆名精确/包含匹配
  // （新增城市/真实场馆名场景，sourceKey 即中文场馆名）
  if (exhibition.venue && sourceKey && exhibition.venue === sourceKey) return true;
  if (exhibition.venue && sourceKey && exhibition.venue.indexOf(sourceKey) >= 0) return true;
  return false;
}

function getFeeType(exhibition) {
  if (exhibition && exhibition._feeType) return exhibition._feeType;
  const name = exhibition.name || '';
  const desc = exhibition.description || '';
  const venue = exhibition.venue || '';

  const freeKeywords = ['免费', '公益', '免门票', '免费开放', '免费参与'];
  const paidKeywords = ['收费', '门票', '购票', '票价', '预售', '报名费用', '￥', '元'];

  for (let i = 0; i < freeKeywords.length; i++) {
    if (name.indexOf(freeKeywords[i]) >= 0 || desc.indexOf(freeKeywords[i]) >= 0) return 'free';
  }
  for (let i = 0; i < paidKeywords.length; i++) {
    if (name.indexOf(paidKeywords[i]) >= 0 || desc.indexOf(paidKeywords[i]) >= 0) return 'paid';
  }

  const freeVenues = ['图书馆', '宝安科技馆', '湾区之眼'];
  for (let i = 0; i < freeVenues.length; i++) {
    if (venue.indexOf(freeVenues[i]) >= 0) return 'free';
  }
  const paidVenues = ['会展中心', '体育馆', '体育场', '体育中心'];
  for (let i = 0; i < paidVenues.length; i++) {
    if (venue.indexOf(paidVenues[i]) >= 0) return 'paid';
  }
  return 'unknown';
}

function getActivityType(exhibition) {
  if (exhibition && exhibition._activityType) return exhibition._activityType;
  // 老格式活动用 category；新格式（分城市文件）用 type；二者都没有再按名称关键字推断
  var t = exhibition.category || exhibition.type;
  if (t) return t;
  const name = exhibition.name || '';
  const venue = exhibition.venue || '';

  if (venue.indexOf('体育') >= 0 || name.indexOf('比赛') >= 0 || name.indexOf('健身') >= 0 ||
    name.indexOf('运动') >= 0 || name.indexOf('足球') >= 0 || name.indexOf('篮球') >= 0 ||
    name.indexOf('羽毛球') >= 0 || name.indexOf('乒乓球') >= 0 || name.indexOf('网球') >= 0 ||
    name.indexOf('游泳') >= 0 || name.indexOf('田径') >= 0 || name.indexOf('马拉松') >= 0 ||
    name.indexOf('瑜伽') >= 0 || name.indexOf('舞蹈') >= 0 || name.indexOf('武术') >= 0) {
    return '体育赛事';
  }

  if (venue.indexOf('科技馆') >= 0 || name.indexOf('科学') >= 0 || name.indexOf('科普') >= 0 ||
    name.indexOf('科技') >= 0 || name.indexOf('机器人') >= 0 || name.indexOf('编程') >= 0 ||
    name.indexOf('3D打印') >= 0 || name.indexOf('VR') >= 0 || name.indexOf('创客') >= 0) {
    return '科普活动';
  }

  if (venue.indexOf('湾区之眼') >= 0 || name.indexOf('艺术') >= 0 || name.indexOf('展览') >= 0 ||
    name.indexOf('画展') >= 0 || name.indexOf('摄影') >= 0 || name.indexOf('雕塑') >= 0) {
    return '展览';
  }

  if (venue.indexOf('图书馆') >= 0 || name.indexOf('讲座') >= 0 || name.indexOf('故事会') >= 0 ||
    name.indexOf('阅读') >= 0 || name.indexOf('沙龙') >= 0 || name.indexOf('分享') >= 0) {
    return '讲座阅读';
  }

  if (name.indexOf('亲子') >= 0 || name.indexOf('儿童') >= 0 || name.indexOf('手工') >= 0 ||
    name.indexOf('夏令营') >= 0 || name.indexOf('嘉年华') >= 0) {
    return '亲子活动';
  }

  if (name.indexOf('音乐会') >= 0 || name.indexOf('演唱会') >= 0 || name.indexOf('话剧') >= 0 ||
    name.indexOf('歌剧') >= 0 || name.indexOf('演出') >= 0 || name.indexOf('演奏') >= 0) {
    return '演出';
  }

  if (name.indexOf('电影') >= 0 || name.indexOf('放映') >= 0 || name.indexOf('观影') >= 0) {
    return '影视放映';
  }

  if (name.indexOf('展览') >= 0 || name.indexOf('展') >= 0) return '展览';

  return '展览';
}

function formatDate(dateStr) {
  const date = new Date(dateStr);
  const month = date.getMonth() + 1;
  const day = date.getDate();
  const weekDays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  const weekDay = weekDays[date.getDay()];
  return month + '月' + day + '日 ' + weekDay;
}

function getDuration(startDate, endDate) {
  if (startDate === endDate) return '1天';
  const start = new Date(startDate);
  const end = new Date(endDate);
  const days = Math.floor((end - start) / (1000 * 60 * 60 * 24)) + 1;
  return days + '天';
}

function formatLocalDate(date) {
  return date.getFullYear() + '-' + String(date.getMonth() + 1).padStart(2, '0') +
    '-' + String(date.getDate()).padStart(2, '0');
}

function getDateBadge(startDate) {
  const now = new Date();
  const today = formatLocalDate(now);
  const tomorrow = new Date(now);
  tomorrow.setDate(now.getDate() + 1);
  const tomorrowStr = formatLocalDate(tomorrow);

  if (startDate === today) return 'today';
  if (startDate === tomorrowStr) return 'tomorrow';

  const diffDays = Math.floor((new Date(startDate) - now) / (1000 * 60 * 60 * 24));
  if (diffDays >= 0 && diffDays <= 7) return 'upcoming';

  return '';
}

function getFilteredExhibitions(allExhibitions, filters) {
  const now = new Date();
  const currentYear = now.getFullYear();
  const currentMonth = now.getMonth();
  const today = formatLocalDate(now);

  let filtered = allExhibitions.filter(function(e) {
    return (e._cityKey || normalizeCity(e.city)) === filters.city;
  });

  if (filters.search) {
    var query = filters.search.toLowerCase();
    filtered = filtered.filter(function(e) {
      return (e.name || '').toLowerCase().indexOf(query) >= 0 ||
        (e.venue || '').toLowerCase().indexOf(query) >= 0 ||
        (e.description || '').toLowerCase().indexOf(query) >= 0;
    });
  }

  if (filters.district !== 'all') {
    filtered = filtered.filter(function(e) { return getDistrict(e) === filters.district; });
  }

  if (filters.source !== 'all') {
    filtered = filtered.filter(function(e) { return matchSource(e, filters.source); });
  }

  if (filters.fee !== 'all') {
    filtered = filtered.filter(function(e) { return getFeeType(e) === filters.fee; });
  }

  if (filters.type !== 'all') {
    filtered = filtered.filter(function(e) { return getActivityType(e) === filters.type; });
  }

  if (filters.family === 'family') {
    // 老格式用 family_friendly 字段；新格式（分城市文件）无该字段，按 type=亲子活动 兜底识别
    filtered = filtered.filter(function(e) { return e.family_friendly === true || getActivityType(e) === '亲子活动'; });
  } else if (filters.family === 'other') {
    filtered = filtered.filter(function(e) { return e.family_friendly !== true && getActivityType(e) !== '亲子活动'; });
  }

  // 活动持续时长筛选（按 end_date - start_date + 1 天数判断）
  // week=1周内(≤7) / 3months=3月内(≤90) / long=3月以上(>90) / all=不过滤
  if (filters.duration && filters.duration !== 'all') {
    filtered = filtered.filter(function(e) {
      if (!e.start_date || !e.end_date) return false;
      var days = Math.floor((new Date(e.end_date) - new Date(e.start_date)) / 86400000) + 1;
      if (filters.duration === 'week') return days <= 7;
      if (filters.duration === '3months') return days <= 90;
      if (filters.duration === 'long') return days > 90;
      return true;
    });
  }

  switch (filters.time) {
    case 'today':
      return filtered.filter(function(e) {
        return e.start_date === today || (e.start_date <= today && e.end_date >= today);
      });
    case 'tomorrow':
      var tomorrow2 = new Date(now);
      tomorrow2.setDate(now.getDate() + 1);
      var tomorrowStr2 = formatLocalDate(tomorrow2);
      return filtered.filter(function(e) {
        return e.start_date === tomorrowStr2 || (e.start_date <= tomorrowStr2 && e.end_date >= tomorrowStr2);
      });
    case 'week':
      var weekLater = new Date(now);
      weekLater.setDate(now.getDate() + 7);
      var weekLaterStr = formatLocalDate(weekLater);
      return filtered.filter(function(e) { return e.start_date <= weekLaterStr && e.end_date >= today; });
    case 'threedays': {
      const lastDay = formatLocalDate(new Date(currentYear, currentMonth, now.getDate() + 3));
      return filtered.filter(function(e) { return e.start_date <= lastDay && e.end_date >= today; });
    }
    case 'upcoming':
      return filtered.filter(function(e) { return e.start_date >= today; });
    case 'month':
    case 'next_month': {
      const month = currentMonth + (filters.time === 'next_month' ? 1 : 0);
      const start = formatLocalDate(new Date(currentYear, month, 1));
      const end = formatLocalDate(new Date(currentYear, month + 1, 0));
      return filtered.filter(function(e) { return e.start_date <= end && e.end_date >= start; });
    }
    case 'all':
    default:
      return filtered;
  }
}

// 预计算派生字段并写回每条活动对象（带 _done 标记，避免重复计算）。
// 这是性能关键优化：getFilteredExhibitions / updateFilterAvailability / buildDisplayItems
// 原本每条活动都要重复跑 getActivityType / getFeeType / getDistrict 的字符串扫描，
// 一次 loadData 在数千条数据上会跑数十万次；预计算后这些读取变成 O(1) 属性访问。
// 注意：dateBadge 依赖"今天"，不在此预计算，仍在 buildDisplayItems 动态算。
function precomputeDerived(exhibitions) {
  if (!Array.isArray(exhibitions)) return exhibitions;
  for (var i = 0; i < exhibitions.length; i++) {
    var e = exhibitions[i];
    if (!e || e._done) continue;
    var sd = e.start_date || '';
    var ed = e.end_date || sd;
    e._feeType = getFeeType(e);
    e._activityType = getActivityType(e);
    e._district = getDistrict(e);
    e._cityKey = normalizeCity(e.city || '');
    e._dateDisplay = sd ? ((sd === ed) ? formatDate(sd) : (sd.substring(5) + ' ~ ' + ed.substring(5))) : '';
    e._duration = (sd && ed) ? getDuration(sd, ed) : '';
    e._monthLabel = sd.length >= 7 ? (sd.substring(0, 4) + '年' + parseInt(sd.substring(5, 7)) + '月') : '';
    e._cardId = e.id || (e.source + '-' + (e.title || e.name || '') + '-' + sd);
    e._done = true;
  }
  return exhibitions;
}

// 构建展示用的活动列表（添加 feeType, activityType, dateBadge 等）
// 优先用预计算字段（O(1)）；若数据未预计算则回退实时计算，保证健壮性。
function buildDisplayItems(exhibitions) {
  return exhibitions.map(function(e, idx) {
    return Object.assign({}, e, {
      feeType: (e._feeType !== undefined) ? e._feeType : getFeeType(e),
      activityType: (e._activityType !== undefined) ? e._activityType : getActivityType(e),
      dateBadge: getDateBadge(e.start_date),
      dateDisplay: (e._dateDisplay !== undefined) ? e._dateDisplay : ((e.start_date === e.end_date) ? formatDate(e.start_date) : e.start_date.substring(5) + ' ~ ' + e.end_date.substring(5)),
      duration: (e._duration !== undefined) ? e._duration : getDuration(e.start_date, e.end_date),
      district: (e._district !== undefined) ? e._district : getDistrict(e),
      monthLabel: (e._monthLabel !== undefined) ? e._monthLabel : (e.start_date.substring(0, 4) + '年' + parseInt(e.start_date.substring(5, 7)) + '月'),
      cardId: (e._cardId !== undefined) ? e._cardId : (e.id || (e.source + '-' + e.name + '-' + e.start_date))
    });
  });
}

function buildVenueMap(venues) {
  const map = {};
  for (let i = 0; i < venues.length; i++) {
    const v = venues[i];
    if (v && v.name) {
      map[v.name] = v;
    }
  }
  return map;
}

function findVenue(venueName, venueMap) {
  if (!venueName || !venueMap) return null;
  const name = String(venueName).trim();
  if (!name) return null;
  if (venueMap[name]) return venueMap[name];

  // 模糊匹配：活动 venue 可能是"深圳博物馆（市民中心馆）"，场馆库只有"深圳博物馆"
  let bestMatch = null;
  let bestScore = 0;
  for (const key in venueMap) {
    const v = venueMap[key];
    const vn = v.name;
    if (name.indexOf(vn) >= 0 || vn.indexOf(name) >= 0) {
      const score = vn.length;
      if (score > bestScore) {
        bestScore = score;
        bestMatch = v;
      }
    }
  }
  return bestMatch;
}

function buildVenueActivityCounts(venues, exhibitions) {
  if (!Array.isArray(venues) || !Array.isArray(exhibitions)) return {};
  const venueMap = buildVenueMap(venues);
  const counts = {};
  for (let i = 0; i < exhibitions.length; i++) {
    const e = exhibitions[i];
    const venue = findVenue(e.venue, venueMap);
    if (venue && venue.name) {
      counts[venue.name] = (counts[venue.name] || 0) + 1;
    }
  }
  return counts;
}

// 城市列表更新后调用，清除缓存让 normalizeCity 重建映射
function resetCityMaps() {
  _cityKeyMap = null;
  _cityNameMap = null;
}

module.exports = {
  normalizeCity,
  resetCityMaps,
  resetVenueMaps,
  getVenueAddress,
  getDistrict,
  getPresentDistricts,
  matchSource,
  getFeeType,
  getActivityType,
  formatDate,
  getDuration,
  getDateBadge,
  getFilteredExhibitions,
  buildDisplayItems,
  precomputeDerived,
  buildVenueMap,
  findVenue,
  buildVenueActivityCounts
};
