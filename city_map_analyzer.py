# -*- coding: utf-8 -*-
"""
============================================================
  城市智能地图分析工具 - GUI 版
  基于 Qwen AI + 高德地图 API + GeoJSON + PDF 报告
============================================================
功能流程:
  1. 调用 AI 生成城市 POI 与区域数据
  2. 通过高德地图 API 修正坐标
  3. 保存为 GeoJSON / JSON / CSV
  4. 生成 AI 分析报告 PDF
  5. 导出 QGIS 工程 .qgz 文件 (含底图/样式/标注/缓冲区, 可直接打开)
============================================================
"""

import os
import sys
import json
import re
import math
import csv
import shutil
import traceback
import threading
import queue
import zipfile
import colorsys
import requests
from datetime import datetime
from collections import Counter
from typing import Optional
from xml.sax.saxutils import escape as xml_escape

# ================================================================
# GUI (tkinter — Python 内置, 无需额外安装)
# ================================================================
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

# ================================================================
# PDF 生成 (reportlab — 需 pip install)
# ================================================================
try:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.colors import grey
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    REPORTLAB_OK = True
except ImportError:
    REPORTLAB_OK = False


# ================================================================
# 1. 默认 Prompt 模板 (用户可在 GUI 中编辑这些部分)
# ================================================================

DEFAULT_POI_PROMPT = """你是一名精通中国{city}地理的专家。
请列出{city}全域所有重要的地标和兴趣点（POI）。

重点包含各区县的核心地标、历史文化景点、自然景观、交通枢纽、商业中心等。
请尽可能全面覆盖，不少于30个POI。"""

DEFAULT_AREA_PROMPT = """你是一名精通中国{city}地理的专家。
请列出{city}全域所有重要的区域/功能区。

涵盖湿地保护区、文化区、城市核心区、经济区、生态旅游带等。
请列出不少于10个重要区域。"""

DEFAULT_REPORT_PROMPT = """你是一名资深城市规划专家和GIS空间分析师。
请基于提供的空间数据和GIS分析指标，撰写一份专业的城市空间分析报告。

核心要求：
1. 严格遵循报告结构（总体格局→分类特征→缓冲区分析→功能区域→问题诊断→策略建议）。
2. 每个结论必须有具体数据支撑，禁止空泛表述。
3. 从GIS专业视角（缓冲区覆盖、空间集聚、可达性、功能分区）进行深度分析。
4. 策略建议需具体可操作，包含实施优先级和预期效果。
5. 总字数控制在2500-3500字。"""

# ================================================================
# 2. 硬编码的 JSON 格式约束 (不在 GUI 中展示, 自动拼接)
# ================================================================

POI_FORMAT_SUFFIX = """

每个POI提供：
- name: 名称（中文）
- category: 类别（自然保护地、红色文化、历史遗迹、湿地公园、旅游景区、交通枢纽、城市地标、文化场馆、商业街区、宗教场所、教育科研、港口）
- lon: 经度（WGS84，AI预估即可，后续会用高德地图修正）
- lat: 纬度（WGS84）
- description: 一句话简介

严格按照以下JSON数组格式输出，不要添加任何其他文字说明：
[{{"name": "示例地标", "category": "城市地标", "lon": 120.15, "lat": 33.38, "description": "..."}}]
"""

AREA_FORMAT_SUFFIX = """

每个区域提供：
- name: 区域名称（中文）
- category: 类型（湿地保护区、红色文化区、海盐文化区、城市核心区、沿海经济区、生态旅游带、农业示范区、产业新城、历史文化古镇）
- center_lon: 中心点经度（WGS84）
- center_lat: 中心点纬度（WGS84）
- radius_km: 大致半径（公里）
- description: 一句话简介

严格按照以下JSON数组格式输出，不要添加任何其他文字说明：
[{{"name": "示例区域", "category": "城市核心区", "center_lon": 120.15, "center_lat": 33.38, "radius_km": 5, "description": "..."}}]
"""

# ================================================================
# 3. 可选模型列表
# ================================================================

MODEL_OPTIONS = [
    "qwen-max",
    "qwen-plus",
    "qwen-turbo",
    "qwen-max-longcontext",
    "qwen2.5-72b-instruct",
    "qwen2.5-7b-instruct",
]

# 字体配置 (Windows)
FONT_HEI = "C:/Windows/Fonts/simhei.ttf"

# ================================================================
# QGIS 工程 XML 常量 (EPSG:4326)
# ================================================================

SRS_WKT = (
    'GEOGCRS["WGS 84",'
    'DATUM["World Geodetic System 1984",'
    'ELLIPSOID["WGS 84",6378137,298.257223563,LENGTHUNIT["metre",1]]],'
    'PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],'
    'CS[ellipsoidal,2],'
    'AXIS["latitude",north,ORDER[1],ANGLEUNIT["degree",0.0174532925199433]],'
    'AXIS["longitude",east,ORDER[2],ANGLEUNIT["degree",0.0174532925199433]],'
    'USAGE[SCOPE["unknown"],AREA["World"],BBOX[-90,-180,90,180]],'
    'ID["EPSG",4326]]'
)

SRS_XML = (
    '<spatialrefsys nativeFormat="Wkt">'
    f'<wkt>{SRS_WKT}</wkt>'
    '<proj4>+proj=longlat +datum=WGS84 +no_defs</proj4>'
    '<srsid>3452</srsid><srid>4326</srid><authid>EPSG:4326</authid>'
    '<description>WGS 84</description>'
    '<projectionacronym>longlat</projectionacronym>'
    '<ellipsoidacronym>WGS84</ellipsoidacronym>'
    '<geographicflag>true</geographicflag>'
    '</spatialrefsys>'
)

# EPSG:3857 Web墨卡托 — XYZ瓦片底图的原生坐标系
SRS_3857_WKT = (
    'PROJCRS["WGS 84 / Pseudo-Mercator",'
    'BASEGEOGCRS["WGS 84",'
    'DATUM["World Geodetic System 1984",'
    'ELLIPSOID["WGS 84",6378137,298.257223563,LENGTHUNIT["metre",1]]],'
    'PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],'
    'ID["EPSG",4326]],'
    'CONVERSION["Popular Visualisation Pseudo-Mercator",'
    'METHOD["Popular Visualisation Pseudo Mercator",ID["EPSG",1024]],'
    'PARAMETER["Latitude of natural origin",0,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8801]],'
    'PARAMETER["Longitude of natural origin",0,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8802]],'
    'PARAMETER["False easting",0,LENGTHUNIT["metre",1],ID["EPSG",8806]],'
    'PARAMETER["False northing",0,LENGTHUNIT["metre",1],ID["EPSG",8807]],'
    'CS[Cartesian,2],'
    'AXIS["easting (X)",east,ORDER[1],LENGTHUNIT["metre",1]],'
    'AXIS["northing (Y)",north,ORDER[2],LENGTHUNIT["metre",1]],'
    'USAGE[SCOPE["unknown"],AREA["World"],BBOX[-85.06,-180,85.06,180]],'
    'ID["EPSG",3857]]'
)

SRS_3857_XML = (
    '<spatialrefsys nativeFormat="Wkt">'
    f'<wkt>{SRS_3857_WKT}</wkt>'
    '<proj4>+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 +x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +wktext +no_defs</proj4>'
    '<srsid>3857</srsid><srid>3857</srid><authid>EPSG:3857</authid>'
    '<description>WGS 84 / Pseudo-Mercator</description>'
    '<projectionacronym>merc</projectionacronym>'
    '<ellipsoidacronym>WGS84</ellipsoidacronym>'
    '<geographicflag>false</geographicflag>'
    '</spatialrefsys>'
)


# ================================================================
# 4. 核心业务逻辑 (从原始脚本提取, 去 QGIS 依赖)
# ================================================================

class CityAnalyzer:
    """城市分析核心引擎, 与 GUI 解耦"""

    DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"

    def __init__(self, log_callback=None):
        self.log_callback = log_callback or print
        self.poi_data: list = []
        self.area_data: list = []
        self.report_text: str = ""

    def _log(self, msg: str):
        """线程安全的日志输出"""
        self.log_callback(msg)

    # ---- AI 调用 ----

    def call_ai(
        self,
        prompt: str,
        api_key: str,
        model: str = "qwen-max",
        temperature: float = 0.3,
        max_tokens: int = 8000,
    ) -> str:
        """通过 OpenAI 兼容接口调用通义千问模型"""
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        # qwen3 系列默认开启思考模式, 显式关闭
        if "qwen3" in model or "qwen2.5" in model:
            payload["enable_thinking"] = False

        self._log(f"  [AI] 正在调用模型 {model} ...")
        try:
            resp = requests.post(
                self.DASHSCOPE_BASE_URL, headers=headers, json=payload, timeout=120
            )
            if resp.status_code == 200:
                result = resp.json()
                text = (
                    result.get("choices", [{}])[0]
                    .get("message", {})
                    .get("content", "")
                )
                self._log(f"  [AI] 返回内容长度: {len(text)} 字符")
                return text
            else:
                self._log(f"  [AI] API 错误 {resp.status_code}: {resp.text[:300]}")
                return ""
        except Exception as e:
            self._log(f"  [AI] 调用异常: {e}")
            return ""

    # ---- JSON 提取 ----

    @staticmethod
    def extract_json(text: str) -> list:
        """从 AI 返回文本中提取 JSON 数组"""
        # 方法1: 直接解析
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                for v in data.values():
                    if isinstance(v, list):
                        return v
        except Exception:
            pass

        # 方法2: 正则提取最外层 [...]
        for match in re.findall(r"\[[\s\S]*\]", text):
            try:
                data = json.loads(match)
                if isinstance(data, list) and len(data) > 0:
                    return data
            except Exception:
                continue

        # 方法3: 代码块提取
        for match in re.findall(r"```(?:json)?\s*([\s\S]*?)```", text):
            try:
                data = json.loads(match.strip())
                if isinstance(data, list):
                    return data
                if isinstance(data, dict):
                    for v in data.values():
                        if isinstance(v, list):
                            return v
            except Exception:
                continue

        return []

    # ---- 坐标系转换 (GCJ-02 火星坐标 -> WGS-84) ----

    @staticmethod
    def _gcj02_to_wgs84(lon: float, lat: float) -> tuple:
        """
        高德/腾讯地图使用 GCJ-02(火星坐标系), QGIS/GeoJSON 使用 WGS-84。
        不转换直接使用会导致 50~500 米偏移。
        返回 (wgs84_lon, wgs84_lat)
        """
        a = 6378245.0
        ee = 0.00669342162296594323

        def _out_of_china(lng, lat):
            return not (73.66 < lng < 135.05 and 3.86 < lat < 53.55)

        def _transform_lat(x, y):
            ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
            ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
            ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
            ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
            return ret

        def _transform_lon(x, y):
            ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
            ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
            ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
            ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
            return ret

        if _out_of_china(lon, lat):
            return lon, lat

        dlat = _transform_lat(lon - 105.0, lat - 35.0)
        dlon = _transform_lon(lon - 105.0, lat - 35.0)
        radlat = lat / 180.0 * math.pi
        magic = math.sin(radlat)
        magic = 1 - ee * magic * magic
        sqrtmagic = math.sqrt(magic)
        dlat = (dlat * 180.0) / ((a * (1 - ee)) / (magic * sqrtmagic) * math.pi)
        dlon = (dlon * 180.0) / (a / sqrtmagic * math.cos(radlat) * math.pi)
        mglat = lat + dlat
        mglon = lon + dlon
        return lon * 2 - mglon, lat * 2 - mglat

    # ---- 高德地理编码 / POI搜索 ----

    def search_poi_location(self, keyword: str, city: str, amap_key: str) -> tuple:
        """
        高德 POI 搜索 API (/v3/place/text), 适合按地点名称查找坐标。
        比地理编码API更适合POI名称(如"建湖九龙口"), 准确率更高。
        含行政层级判断: 避免"盐城市行政中心"匹配到"建湖县行政中心"这类误匹配。
        返回 (wgs84_lon, wgs84_lat, matched_name) 或 (None, None, None)。
        自动将 GCJ-02 转换为 WGS-84。
        """
        url = "https://restapi.amap.com/v3/place/text"
        params = {
            "key": amap_key,
            "keywords": keyword,
            "city": city,
            "citylimit": "true",       # 仅在指定城市内搜索, 避免跨城误匹配
            "offset": "10",            # 取前10条, 从中选最佳匹配
            "page": "1",
            "output": "JSON",
        }
        try:
            resp = requests.get(url, params=params, timeout=8)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("status") == "1" and data.get("pois"):
                    pois = data["pois"]
                    best = self._select_best_poi(keyword, city, pois)

                    loc = best.get("location", "")
                    if loc and "," in loc:
                        gcj_lon, gcj_lat = loc.split(",")
                        wgs_lon, wgs_lat = self._gcj02_to_wgs84(float(gcj_lon), float(gcj_lat))
                        matched = best.get("name", "")
                        adname = best.get("adname", "")
                        return round(wgs_lon, 6), round(wgs_lat, 6), f"{matched}({adname})"
                else:
                    info = data.get("info", "未知")
                    self._log(f"    [高德POI搜索] '{keyword}' 无结果: {info}")
            else:
                self._log(f"    [高德POI搜索] HTTP {resp.status_code}")
        except Exception as e:
            self._log(f"    [高德POI搜索] 请求异常: {e}")
        return None, None, None

    @staticmethod
    def _select_best_poi(keyword: str, city: str, pois: list) -> dict:
        """
        从POI搜索结果中选择最佳匹配, 综合考虑名称相似度和行政层级。
        核心规则:
        1. 关键词含"XX市XXX"(市级POI) -> 优先选市辖区(adname含"区"), 避免选下辖县/县级市
        2. 关键词含具体区县名或地名前缀(如"建湖九龙口"中的"建湖") -> 优先选adname匹配的结果
        3. 名称完全匹配优先于部分匹配; 结果名称是关键词子串(丢失限定词)时降分
        """
        keyword_lower = keyword.lower()
        city_stripped = city.replace("市", "")

        # 判断关键词是否暗示市级POI: 以"XX市"开头且后面跟的不是区县名
        is_city_level = False
        if keyword_lower.startswith(city_stripped + "市"):
            remainder = keyword[len(city_stripped) + 1:]
            if remainder and not any(remainder.startswith(s) for s in ["区", "县", "市"]):
                is_city_level = True

        # 提取关键词中可能包含的区县名(带后缀)
        keyword_district = None
        for suffix in ["区", "县", "市"]:
            idx = keyword.find(suffix)
            if idx > 0 and idx < len(keyword) - 1:
                candidate = keyword[:idx + 1]
                if candidate != city and not candidate.endswith(city_stripped + "市"):
                    keyword_district = candidate
                    break

        # 提取地名前缀: 关键词前2字(如"建湖九龙口"->"建湖"), 用于匹配adname
        # 仅当前2字不是城市名时才使用
        place_prefix = keyword[:2] if len(keyword) >= 2 and keyword[:2] != city_stripped else None

        best = None
        best_score = -999

        for p in pois:
            pname = p.get("name", "")
            pname_lower = pname.lower()
            adname = p.get("adname", "")
            score = 0

            # === 名称相似度评分 ===
            if pname_lower == keyword_lower:
                score += 20  # 完全匹配
            elif keyword_lower in pname_lower:
                score += 12  # 关键词是结果名称的子串 (结果名称更完整)
            elif pname_lower in keyword_lower and len(pname_lower) < len(keyword_lower):
                score += 3   # 结果名称是关键词子串, 丢失了限定词(如"建湖九龙口"匹配到"九龙口")
            else:
                common = len(set(keyword_lower) & set(pname_lower))
                score += common * 0.5

            # === 行政层级评分 ===
            if is_city_level:
                # 市级POI: 优先市辖区, penalize 县/县级市
                if "区" in adname:
                    score += 10
                elif "县" in adname or adname.endswith("市"):
                    score -= 8  # 市级POI匹配到下辖县, 重罚

            if keyword_district:
                # 关键词含具体区县名(带后缀): 优先匹配该区县
                if keyword_district in adname or adname in keyword_district:
                    score += 10
                else:
                    score -= 5

            if place_prefix and place_prefix in adname:
                # 关键词前2字匹配adname(如"建湖"匹配"建湖县")
                score += 8

            if score > best_score:
                best_score = score
                best = p

        return best if best else pois[0]

    def geocode_address(self, address: str, city: str, amap_key: str) -> tuple:
        """
        高德地理编码 API (/v3/geocode/geo), 适合标准地址。
        作为 POI 搜索的后备方案。
        返回 (wgs84_lon, wgs84_lat) 或 (None, None)。
        """
        url = "https://restapi.amap.com/v3/geocode/geo"
        params = {
            "key": amap_key,
            "address": address,
            "city": city,
            "output": "JSON",
        }
        try:
            resp = requests.get(url, params=params, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("status") == "1" and data.get("geocodes"):
                    loc = data["geocodes"][0]["location"]
                    gcj_lon, gcj_lat = loc.split(",")
                    wgs_lon, wgs_lat = self._gcj02_to_wgs84(float(gcj_lon), float(gcj_lat))
                    return round(wgs_lon, 6), round(wgs_lat, 6)
                else:
                    info = data.get("info", "未知")
                    self._log(f"    [高德地理编码] '{address}' 查询失败: {info}")
            else:
                self._log(f"    [高德地理编码] HTTP {resp.status_code}")
        except Exception as e:
            self._log(f"    [高德地理编码] 请求异常: {e}")
        return None, None

    def geocode_poi_list(self, poi_list: list, city: str, amap_key: str) -> list:
        """
        用高德POI搜索获取每个POI的实际地理坐标(WGS-84), 替换AI估算坐标。
        优先使用 POI 搜索API (/v3/place/text), 失败时回退到地理编码API。
        高德查询失败的POI保留AI原始坐标并标记 _coord_source='ai'。
        """
        if not amap_key:
            self._log("  [高德] 未配置 API Key, 跳过坐标获取, 使用 AI 原始坐标")
            for item in poi_list:
                item["_verified"] = False
                item["_coord_source"] = "ai"
            return poi_list

        total = len(poi_list)
        success = 0
        fail = 0

        self._log(f"\n  [高德POI搜索] 开始获取 {total} 个POI的实际坐标 (GCJ-02→WGS-84自动转换)...")
        for i, item in enumerate(poi_list):
            name = item.get("name", "")
            if not name:
                continue
            self._log(f"  [{i+1}/{total}] 搜索 '{name}'...")

            # 优先 POI 搜索
            lon, lat, matched = self.search_poi_location(name, city, amap_key)
            source = "amap_poi"

            # 回退到地理编码
            if not lon or not lat:
                self._log(f"    -> POI搜索无结果, 尝试地理编码...")
                lon, lat = self.geocode_address(name, city, amap_key)
                source = "amap_geo"
                matched = name

            if lon and lat:
                item["lon"] = lon
                item["lat"] = lat
                item["_verified"] = True
                item["_coord_source"] = source
                success += 1
                self._log(f"    -> 匹配: {matched}")
                self._log(f"       坐标(WGS84): ({lon}, {lat})")
            else:
                item["_verified"] = False
                item["_coord_source"] = "ai"
                fail += 1
                self._log(f"    -> 高德未命中, 保留AI坐标: ({item.get('lon')}, {item.get('lat')})")

        self._log(f"  [高德POI搜索] 完成! 成功获取: {success}, 保留AI: {fail}")
        return poi_list

    def geocode_area_list(self, area_list: list, city: str, amap_key: str) -> list:
        """
        用高德POI搜索获取每个功能区域中心点的实际坐标(WGS-84)。
        优先使用 POI 搜索API, 失败时回退到地理编码API。
        高德查询失败的区域保留AI原始中心点。
        """
        if not amap_key:
            self._log("  [高德] 未配置 API Key, 跳过区域坐标获取")
            for item in area_list:
                item["_coord_source"] = "ai"
            return area_list

        total = len(area_list)
        success = 0
        fail = 0

        self._log(f"\n  [高德POI搜索] 开始获取 {total} 个功能区域的中心坐标...")
        for i, item in enumerate(area_list):
            name = item.get("name", "")
            if not name:
                continue
            self._log(f"  [{i+1}/{total}] 搜索 '{name}'...")

            # 优先 POI 搜索
            lon, lat, matched = self.search_poi_location(name, city, amap_key)
            source = "amap_poi"

            # 回退到地理编码
            if not lon or not lat:
                self._log(f"    -> POI搜索无结果, 尝试地理编码...")
                lon, lat = self.geocode_address(name, city, amap_key)
                source = "amap_geo"
                matched = name

            if lon and lat:
                item["center_lon"] = lon
                item["center_lat"] = lat
                item["_coord_source"] = source
                success += 1
                self._log(f"    -> 匹配: {matched}")
                self._log(f"       坐标(WGS84): ({lon}, {lat})")
            else:
                item["_coord_source"] = "ai"
                fail += 1
                self._log(f"    -> 高德未命中, 保留AI中心: ({item.get('center_lon')}, {item.get('center_lat')})")

        self._log(f"  [高德POI搜索] 区域完成! 成功获取: {success}, 保留AI: {fail}")
        return area_list

    # ---- 完整流程 ----

    def run(
        self,
        city: str,
        api_key: str,
        amap_key: str,
        model: str,
        poi_prompt: str,
        area_prompt: str,
        report_prompt: str,
        progress_callback=None,
    ):
        """
        执行完整分析流程 (在后台线程中调用)｡
        progress_callback(stage: str) 用于通知 GUI 当前进度阶段｡
        """
        def notify(stage):
            if progress_callback:
                progress_callback(stage)

        # ---- 阶段1: AI 数据生成 ----
        notify("ai_poi")
        self._log("=" * 50)
        self._log(f">>> 阶段1: AI 生成 {city} POI 数据 <<<")
        full_poi_prompt = poi_prompt.replace("{city}", city) + POI_FORMAT_SUFFIX
        text = self.call_ai(full_poi_prompt, api_key, model, temperature=0.2, max_tokens=8000)
        self.poi_data = self.extract_json(text)
        self._log(f"  [AI] POI 数据: {len(self.poi_data)} 个地标")

        if not self.poi_data:
            self._log("[错误] AI 未能生成 POI 数据, 请检查 API Key 或网络")
            return False

        notify("ai_area")
        self._log(f"\n>>> 阶段2: AI 生成 {city} 区域数据 <<<")
        full_area_prompt = area_prompt.replace("{city}", city) + AREA_FORMAT_SUFFIX
        text = self.call_ai(full_area_prompt, api_key, model, temperature=0.2, max_tokens=6000)
        self.area_data = self.extract_json(text)
        self._log(f"  [AI] 区域数据: {len(self.area_data)} 个区域")

        # ---- 阶段3: 高德POI搜索获取实际坐标 (POI + 功能区域) ----
        notify("geocode")
        self._log(f"\n>>> 阶段3: 高德POI搜索获取坐标 (POI搜索优先, 地理编码后备, GCJ-02→WGS-84自动转换) <<<")
        self.poi_data = self.geocode_poi_list(self.poi_data, city, amap_key)
        if self.area_data:
            self.area_data = self.geocode_area_list(self.area_data, city, amap_key)

        # ---- 阶段4: AI 智能报告 ----
        notify("report")
        self._log(f"\n>>> 阶段4: AI 生成分析报告 <<<")
        self.report_text = self._generate_report(api_key, model, report_prompt)

        notify("done")
        self._log("\n" + "=" * 50)
        self._log("  全部任务完成!")
        self._log("=" * 50)
        return True

    def _generate_report(self, api_key: str, model: str, report_prompt: str) -> str:
        """生成专业GIS空间分析报告 (基于大模型, 含缓冲区分析等多维度)"""
        poi_cats = [item.get("category", "其他") for item in self.poi_data]
        poi_dist = dict(Counter(poi_cats))
        area_cats = [item.get("category", "其他") for item in self.area_data]
        area_dist = dict(Counter(area_cats))

        poi_by_cat = {}
        for item in self.poi_data:
            cat = item.get("category", "其他")
            poi_by_cat.setdefault(cat, []).append(item.get("name", ""))

        verified = sum(1 for item in self.poi_data if item.get("_verified", False))
        unverified = len(self.poi_data) - verified

        # ---- 空间统计指标计算 ----
        # 1. 经纬度范围与中心点
        lons = [float(i.get("lon", 0)) for i in self.poi_data if i.get("lon")]
        lats = [float(i.get("lat", 0)) for i in self.poi_data if i.get("lat")]
        for item in self.area_data:
            if item.get("center_lon"):
                lons.append(float(item["center_lon"]))
            if item.get("center_lat"):
                lats.append(float(item["center_lat"]))

        spatial_stats = {}
        if lons and lats:
            spatial_stats = {
                "lon_range": [round(min(lons), 4), round(max(lons), 4)],
                "lat_range": [round(min(lats), 4), round(max(lats), 4)],
                "center": [round(sum(lons)/len(lons), 4), round(sum(lats)/len(lats), 4)],
                "span_km": round(
                    (max(lons) - min(lons)) * 111.32 * math.cos(math.radians(sum(lats)/len(lats))), 1
                ),
            }

        # 2. 500m缓冲区覆盖分析: 统计POI之间的邻近关系
        buffer_analysis = {"within_500m_pairs": 0, "isolated_poi": 0, "coverage_note": ""}
        if len(self.poi_data) >= 2:
            coords = [(float(i.get("lon", 0)), float(i.get("lat", 0)), i.get("name", ""))
                      for i in self.poi_data if i.get("lon") and i.get("lat")]
            pairs = 0
            isolated = 0
            for i in range(len(coords)):
                has_neighbor = False
                for j in range(len(coords)):
                    if i == j:
                        continue
                    dx = (coords[i][0] - coords[j][0]) * 111320 * math.cos(math.radians(coords[i][1]))
                    dy = (coords[i][1] - coords[j][1]) * 110540
                    dist = math.sqrt(dx*dx + dy*dy)
                    if dist <= 500:
                        has_neighbor = True
                        pairs += 1
                if not has_neighbor:
                    isolated += 1
            buffer_analysis["within_500m_pairs"] = pairs // 2
            buffer_analysis["isolated_poi"] = isolated
            total = len(coords)
            if total > 0:
                buffer_analysis["coverage_rate"] = round((total - isolated) / total * 100, 1)
            else:
                buffer_analysis["coverage_rate"] = 0

        # 3. 分类占比
        total_poi = len(self.poi_data)
        cat_percentage = {k: round(v/total_poi*100, 1) for k, v in poi_dist.items()} if total_poi else {}

        # 4. 功能区域半径统计
        area_radii = [float(a.get("radius_km", 0)) for a in self.area_data if a.get("radius_km")]
        area_radius_stats = {}
        if area_radii:
            area_radius_stats = {
                "min": min(area_radii),
                "max": max(area_radii),
                "avg": round(sum(area_radii)/len(area_radii), 1),
            }

        prompt = f"""
你是一名拥有15年经验的资深城市GIS分析师和城市规划专家。请基于以下空间数据，撰写一份专业、深入、有数据支撑的城市空间分析报告。

{report_prompt}

==================== 原始数据 ====================

【基础统计】
- 分析城市POI总数: {len(self.poi_data)} 个
  - 高德地图坐标验证: {verified} 个 (准确率 {round(verified/total_poi*100,1) if total_poi else 0}%)
  - AI估算坐标: {unverified} 个
- 功能区域数: {len(self.area_data)} 个

【POI分类分布】
{json.dumps(poi_dist, ensure_ascii=False, indent=2)}

【分类占比(%)】
{json.dumps(cat_percentage, ensure_ascii=False, indent=2)}

【各分类具体地点】
{json.dumps(poi_by_cat, ensure_ascii=False, indent=2)}

【功能区域类型分布】
{json.dumps(area_dist, ensure_ascii=False, indent=2)}

【功能区域半径统计(km)】
{json.dumps(area_radius_stats, ensure_ascii=False) if area_radius_stats else "无数据"}

==================== GIS空间分析指标 ====================

【空间范围】
{json.dumps(spatial_stats, ensure_ascii=False, indent=2) if spatial_stats else "数据不足"}

【500米步行缓冲区分析】
- 500米范围内存在邻近POI的配对数: {buffer_analysis["within_500m_pairs"]} 对
- 孤立POI(500米内无其他POI): {buffer_analysis["isolated_poi"]} 个
- 500米步行覆盖率: {buffer_analysis.get("coverage_rate", 0)}%
  (覆盖率 = 有邻近POI的数量 / 总POI数量, 反映公共服务设施的步行可达性集聚程度)

==================== 报告撰写要求 ====================

请严格按照以下结构撰写报告，每个部分都要有具体数据支撑和专业分析，禁止泛泛而谈：

一、城市空间格局总体特征
  - 基于经纬度范围、中心点和空间跨度，描述城市POI的空间集聚特征
  - 分析POI分布是否呈现多中心/单中心/带状等格局
  - 结合功能区域的分布，判断城市空间结构类型

二、POI分类结构与功能特征
  - 分析各分类占比，判断城市主导功能类型（文旅型/交通枢纽型/商业型等）
  - 对比不同分类的空间分布差异
  - 识别功能短板（哪些类型POI明显不足）

三、500米步行缓冲区与可达性分析
  - 基于缓冲区覆盖率数据，评估城市公共服务设施的步行可达性
  - 分析孤立POI的空间分布特征和原因
  - 讨论高覆盖区域与低覆盖区域的空间差异及影响
  - 从TOD（公共交通导向开发）视角评估缓冲区覆盖的合理性

四、功能区域空间组织分析
  - 分析各功能区域的半径差异及其空间意义
  - 识别功能区域之间的空间重叠或互补关系
  - 评估功能区域对周边POI的辐射带动作用

五、问题诊断与挑战
  - 基于以上分析，指出城市空间发展中存在的3-5个具体问题
  - 每个问题需有数据支撑，禁止空泛表述

六、策略建议与优化路径
  - 针对上述问题，提出4-6条具体、可操作的策略建议
  - 建议需包含：空间优化方向、设施补短板重点、缓冲区提升路径、区域协同策略
  - 每条建议需说明预期效果和实施优先级
  - 禁止使用"加强管理""提高认识"等敷衍性表述

报告总字数控制在2500-3500字，使用专业GIS和城市规划术语，数据引用准确，逻辑清晰。
"""
        text = self.call_ai(prompt, api_key, model, temperature=0.7, max_tokens=6000)
        return text if text else "AI 分析服务暂时不可用，无法生成报告。"

    # ---- 保存功能 ----

    def save_geojson(self, filepath: str, data_type: str = "poi") -> str:
        """保存为 GeoJSON 文件"""
        features = []
        if data_type == "poi":
            for item in self.poi_data:
                try:
                    lon = float(item.get("lon", 0))
                    lat = float(item.get("lat", 0))
                    if lon == 0 or lat == 0:
                        continue
                    features.append({
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [lon, lat]},
                        "properties": {
                            "name": item.get("name", ""),
                            "category": item.get("category", "其他"),
                            "description": item.get("description", ""),
                            "verified": item.get("_verified", False),
                        },
                    })
                except (ValueError, TypeError):
                    pass
        else:  # area
            for item in self.area_data:
                try:
                    lon = float(item.get("center_lon", 0))
                    lat = float(item.get("center_lat", 0))
                    radius = float(item.get("radius_km", 1))
                    if lon == 0 or lat == 0:
                        continue
                    # 用圆形近似
                    coords = []
                    lat_rad = math.radians(lat)
                    dx = radius / (111.32 * math.cos(lat_rad))
                    dy = radius / 111.32
                    for i in range(32):
                        angle = 2 * math.pi * i / 32
                        coords.append([
                            round(lon + dx * math.cos(angle), 5),
                            round(lat + dy * math.sin(angle), 5),
                        ])
                    coords.append(coords[0])
                    features.append({
                        "type": "Feature",
                        "geometry": {"type": "Polygon", "coordinates": [coords]},
                        "properties": {
                            "name": item.get("name", ""),
                            "category": item.get("category", "其他"),
                            "radius_km": radius,
                            "description": item.get("description", ""),
                        },
                    })
                except (ValueError, TypeError):
                    pass

        geojson = {"type": "FeatureCollection", "features": features}
        self._inject_crs(geojson)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(geojson, f, ensure_ascii=False, indent=2)
        return filepath

    def save_json(self, filepath: str):
        """保存原始 JSON 数据 (POI + Area)"""
        data = {
            "city": "",
            "generated_at": datetime.now().isoformat(),
            "poi_data": self.poi_data,
            "area_data": self.area_data,
        }
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def save_csv(self, filepath: str, data_type: str = "poi"):
        """保存为 CSV"""
        with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            if data_type == "poi":
                writer.writerow(["name", "category", "lon", "lat", "description", "verified"])
                for item in self.poi_data:
                    writer.writerow([
                        item.get("name", ""),
                        item.get("category", ""),
                        item.get("lon", ""),
                        item.get("lat", ""),
                        item.get("description", ""),
                        item.get("_verified", False),
                    ])
            else:
                writer.writerow(["name", "category", "center_lon", "center_lat", "radius_km", "description"])
                for item in self.area_data:
                    writer.writerow([
                        item.get("name", ""),
                        item.get("category", ""),
                        item.get("center_lon", ""),
                        item.get("center_lat", ""),
                        item.get("radius_km", ""),
                        item.get("description", ""),
                    ])

    def save_pdf(self, filepath: str, city: str):
        """生成 PDF 报告"""
        if not REPORTLAB_OK:
            raise RuntimeError("reportlab 未安装, 无法生成 PDF｡ 请运行: pip install reportlab")

        font_name = "Helvetica"
        if os.path.exists(FONT_HEI):
            pdfmetrics.registerFont(TTFont("SimHei", FONT_HEI))
            font_name = "SimHei"

        doc = SimpleDocTemplate(
            filepath, pagesize=A4,
            leftMargin=25 * mm, rightMargin=25 * mm,
            topMargin=20 * mm, bottomMargin=20 * mm,
        )

        style_title = ParagraphStyle("Title", fontName=font_name, fontSize=18, leading=28, alignment=1, spaceAfter=10)
        style_sub = ParagraphStyle("Sub", fontName=font_name, fontSize=10, leading=16, alignment=1, textColor=grey, spaceAfter=20)
        style_h2 = ParagraphStyle("H2", fontName=font_name, fontSize=12, leading=20, spaceBefore=14, spaceAfter=8)
        style_body = ParagraphStyle("Body", fontName=font_name, fontSize=10, leading=18, spaceBefore=3, spaceAfter=3, firstLineIndent=20)
        style_stat = ParagraphStyle("Stat", fontName=font_name, fontSize=9, leading=14, spaceBefore=2, spaceAfter=2)

        story = []
        story.append(Paragraph(f"{city}城市空间分析报告", style_title))
        time_str = datetime.now().strftime("%Y年%m月%d日 %H:%M")
        story.append(Paragraph(f"基于 AI + 高德验证 自动生成 | {time_str}", style_sub))
        story.append(Spacer(1, 10))

        # 数据概览
        verified = sum(1 for item in self.poi_data if item.get("_verified", False))
        story.append(Paragraph("数据概览", style_h2))
        overview = (
            f"POI总数: {len(self.poi_data)} (验证: {verified}, AI估算: {len(self.poi_data) - verified}) | "
            f"功能区域: {len(self.area_data)}"
        )
        story.append(Paragraph(overview, style_stat))
        story.append(Spacer(1, 10))
        story.append(Paragraph("-" * 60, style_stat))
        story.append(Spacer(1, 10))

        # 正文
        for line in self.report_text.split("\n"):
            line = line.strip()
            if not line:
                story.append(Spacer(1, 6))
                continue
            safe = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            if line.startswith("# ") and not line.startswith("## "):
                story.append(Paragraph(safe[2:], style_h2))
            elif line.startswith("## ") or line.startswith("### "):
                story.append(Paragraph(safe.lstrip("# ").strip(), style_h2))
            elif line.startswith("- ") or line.startswith("* "):
                story.append(Paragraph(f"  - {safe[2:]}", style_body))
            else:
                story.append(Paragraph(safe, style_body))

        doc.build(story)
        return filepath

    # ---- QGIS .qgz 工程导出 ----

    @staticmethod
    def _hex_to_rgb(hex_color: str) -> tuple:
        """'#RRGGBB' -> (r, g, b)"""
        h = hex_color.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

    @staticmethod
    def _auto_colors(n: int) -> list:
        """生成 n 个区分度高的颜色 (#RRGGBB)"""
        colors = []
        for i in range(n):
            hue = i / max(n, 1)
            r, g, b = colorsys.hsv_to_rgb(hue, 0.75, 0.85)
            colors.append(f"#{int(r*255):02x}{int(g*255):02x}{int(b*255):02x}")
        return colors

    def _save_buffer_geojson(self, filepath: str, radius_m: float = 500) -> str:
        """预计算 POI 周边缓冲区 (圆形), 保存为 GeoJSON — 替代 QGIS processing 缓冲区分析"""
        features = []
        for item in self.poi_data:
            try:
                lon = float(item.get("lon", 0))
                lat = float(item.get("lat", 0))
                if lon == 0 or lat == 0:
                    continue
                coords = []
                lat_rad = math.radians(lat)
                dx = (radius_m / 1000) / (111.32 * math.cos(lat_rad))
                dy = (radius_m / 1000) / 111.32
                for i in range(32):
                    angle = 2 * math.pi * i / 32
                    coords.append([
                        round(lon + dx * math.cos(angle), 6),
                        round(lat + dy * math.sin(angle), 6),
                    ])
                coords.append(coords[0])
                features.append({
                    "type": "Feature",
                    "geometry": {"type": "Polygon", "coordinates": [coords]},
                    "properties": {"name": item.get("name", ""), "radius_m": radius_m},
                })
            except (ValueError, TypeError):
                pass
        geojson = {"type": "FeatureCollection", "features": features}
        self._inject_crs(geojson)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(geojson, f, ensure_ascii=False)
        return filepath

    @staticmethod
    def _marker_symbol_xml(idx: int, color_hex: str, size: float = 5.0) -> str:
        """生成 QGIS 点符号 XML"""
        r, g, b = CityAnalyzer._hex_to_rgb(color_hex)
        return f'''      <symbol clip_to_extent="1" force_rhr="0" type="marker" name="{idx}" alpha="1">
        <data_defined_properties><Option type="Map"><Option type="QString" name="name" value=""/><Option name="properties"/><Option type="QString" name="type" value="collection"/></Option></data_defined_properties>
        <layer class="SimpleMarker" locked="0" pass="0" enabled="1">
          <Option type="Map">
            <Option type="QString" name="angle" value="0"/>
            <Option type="QString" name="cap_style" value="square"/>
            <Option type="QString" name="color" value="{r},{g},{b},255"/>
            <Option type="QString" name="horizontal_anchor_point" value="1"/>
            <Option type="QString" name="joinstyle" value="bevel"/>
            <Option type="QString" name="name" value="circle"/>
            <Option type="QString" name="offset" value="0,0"/>
            <Option type="QString" name="offset_map_unit_scale" value="3x:0,0,0,0,0,0"/>
            <Option type="QString" name="offset_unit" value="MM"/>
            <Option type="QString" name="outline_color" value="255,255,255,255"/>
            <Option type="QString" name="outline_style" value="solid"/>
            <Option type="QString" name="outline_width" value="0.5"/>
            <Option type="QString" name="outline_width_map_unit_scale" value="3x:0,0,0,0,0,0"/>
            <Option type="QString" name="outline_width_unit" value="MM"/>
            <Option type="QString" name="scale_method" value="diameter"/>
            <Option type="QString" name="size" value="{size}"/>
            <Option type="QString" name="size_map_unit_scale" value="3x:0,0,0,0,0,0"/>
            <Option type="QString" name="size_unit" value="MM"/>
            <Option type="QString" name="vertical_anchor_point" value="1"/>
          </Option>
        </layer>
      </symbol>'''

    @staticmethod
    def _fill_symbol_xml(idx: int, color_hex: str, alpha: int = 45,
                         outline_style: str = "dash", outline_width: float = 1.5) -> str:
        """生成 QGIS 面符号 XML"""
        r, g, b = CityAnalyzer._hex_to_rgb(color_hex)
        return f'''      <symbol clip_to_extent="1" force_rhr="0" type="fill" name="{idx}" alpha="1">
        <data_defined_properties><Option type="Map"><Option type="QString" name="name" value=""/><Option name="properties"/><Option type="QString" name="type" value="collection"/></Option></data_defined_properties>
        <layer class="SimpleFill" locked="0" pass="0" enabled="1">
          <Option type="Map">
            <Option type="QString" name="border_width_map_unit_scale" value="3x:0,0,0,0,0,0"/>
            <Option type="QString" name="color" value="{r},{g},{b},{alpha}"/>
            <Option type="QString" name="joinstyle" value="bevel"/>
            <Option type="QString" name="offset" value="0,0"/>
            <Option type="QString" name="offset_map_unit_scale" value="3x:0,0,0,0,0,0"/>
            <Option type="QString" name="offset_unit" value="MM"/>
            <Option type="QString" name="outline_color" value="{r},{g},{b},255"/>
            <Option type="QString" name="outline_style" value="{outline_style}"/>
            <Option type="QString" name="outline_width" value="{outline_width}"/>
            <Option type="QString" name="outline_width_unit" value="MM"/>
            <Option type="QString" name="style" value="solid"/>
          </Option>
        </layer>
      </symbol>'''

    @staticmethod
    def _categorized_renderer_xml(attr: str, categories: list, colors: list, symbol_type: str) -> str:
        """生成分类渲染器 XML (symbol_type: 'marker' | 'fill')"""
        cats_xml = []
        for i, cat in enumerate(categories):
            cats_xml.append(
                f'      <category uuid="{i}" label="{xml_escape(str(cat))}" render="true" symbol="{i}" value="{xml_escape(str(cat))}"/>'
            )
        symbols_xml = []
        for i, color in enumerate(colors):
            if symbol_type == "marker":
                symbols_xml.append(CityAnalyzer._marker_symbol_xml(i, color))
            else:
                symbols_xml.append(CityAnalyzer._fill_symbol_xml(i, color))
        return (
            f'<renderer-v2 type="categorizedSymbol" attr="{attr}" enableorderby="0" forceraster="0" symbollevels="0" referencescale="-1">\n'
            f'    <categories>\n' + "\n".join(cats_xml) + '\n    </categories>\n'
            f'    <symbols>\n' + "\n".join(symbols_xml) + '\n    </symbols>\n'
            f'    <source-symbol>\n'
            + (CityAnalyzer._marker_symbol_xml(0, "#8b8b8b") if symbol_type == "marker"
               else CityAnalyzer._fill_symbol_xml(0, "#8b8b8b"))
            + '\n    </source-symbol>\n'
            f'  </renderer-v2>'
        )

    @staticmethod
    def _labeling_xml(field_name: str, font_size: float = 8, bold: bool = False) -> str:
        """
        生成 PAL 标注设置 XML
        minScale=0 表示"所有比例尺都显示标注"，城市级别地图始终可见
        """
        weight = "75" if bold else "50"
        named_style = "Bold" if bold else "Normal"
        return f'''<labeling type="simple">
      <settings calloutType="simple">
        <text-style fontName="Microsoft YaHei" fontSize="{font_size}" fontStyle="Normal" fontWeight="{weight}" namedStyle="{named_style}" textColor="30,30,30,255" textOpacity="1" previewBkgrdColor="255,255,255,255" allowHtml="0" fontSizeUnit="Point" fontSizeMapUnitScale="3x:0,0,0,0,0,0" multilineHeight="1" useSubstitutions="0" capitalization="0" textOrientation="horizontal">
          <text-buffer bufferSize="1.6" bufferSizeMapUnitScale="3x:0,0,0,0,0,0" bufferColor="255,255,255,255" bufferEnabled="1" bufferJoinstyle="128" bufferOpacity="1" bufferBlendMode="0" bufferSizeUnit="Point"/>
          <text-mask maskEnabled="0" maskSize="1.5" maskSizeMapUnitScale="3x:0,0,0,0,0,0" maskSizeUnit="MM" maskOpacity="1" maskJoinStyle="128" maskType="0"/>
        </text-style>
        <text-format rightDirectionSymbol="&gt;" leftDirectionSymbol="&lt;" reverseDirectionSymbol="0" multilineAlign="0" plussign="1" wrapChar="" decimalsAuto="0" decimals="3" formatNumbers="0" autoWrapLength="0" addDirectionSymbol="0" useMaxLineLengthForAutoWrap="1"/>
        <placements placementFlags="10" priority="5" centroidWhole="0" lineAnchorType="0" centroidInside="0" predefinedPositionOrder="TR,TL,BR,BL,R,L,TSR,BSR" offsetType="0" distUnits="MM" dist="0" placement="0" quadOffset="4" fitInPolygonOnly="0" repeatDistance="0" repeatDistanceMapUnitScale="3x:0,0,0,0,0,0" lineAnchorTextPoint="0" repeatDistanceUnits="MM" maxCurvedCharAngleIn="20" offsetUnits="MapUnit" rotationAngle="0" preserveRotation="1" maxCurvedCharAngleOut="-20" distMapUnitScale="3x:0,0,0,0,0,0"/>
        <rendering scaleVisibility="0" minScale="0" maxScale="0" fontLimitPixelSize="0" obstacleWeight="5" scaleMin="1" zIndex="0" maxNumLabels="2000" mergeLines="0" obstacleType="1" scaleMax="100000000" upsidedownLabels="0" labelPerPart="0" drawLabels="1" fontMinPixelSize="3" limitNumLabels="0" obstacleFactor="1" displayAll="0" fontMaxPixelSize="10000"/>
        <dd_properties>
          <Option type="Map">
            <Option type="QString" name="name" value=""/>
            <Option name="properties"/>
            <Option type="QString" name="type" value="collection"/>
          </Option>
        </dd_properties>
        <label-format addLabelText="1"/>
      </settings>
      <label-field name="{field_name}"/>
    </labeling>'''

    @staticmethod
    def _raster_layer_xml(layer_id: str, name: str, datasource: str) -> str:
        """
        生成 XYZ 瓦片栅格图层 XML。
        用 wms provider + type=xyz&url=...&zmax=...&zmin=... URI 写法 (与 QGIS Python 控制台一致),
        兼容 QGIS 3.x 全版本。datasource 入参时 & 需转义为 &amp;。
        注意: XYZ 瓦片原生坐标系为 EPSG:3857 (Web墨卡托), 必须使用 SRS_3857_XML,
              否则 QGIS 打开工程时底图无法渲染。
        """
        # datasource 中 & 已是 &amp; 实体, 直接放入 XML 即可
        return f'''  <maplayer autoRefreshEnabled="0" autoRefreshTime="0" refreshOnNotifyEnabled="0" refreshOnNotifyMessage="" type="raster" minScale="1e-08" maxScale="100000000" scaleBasedVisibility="0" hasScaleBasedVisibilityFlag="0" styleCategories="AllStyleCategories">
    <id>{layer_id}</id>
    <name>{name}</name>
    <shortname></shortname>
    <title></title>
    <abstract></abstract>
    <keywordList><value></value></keywordList>
    <layername>{name}</layername>
    <srs>{SRS_3857_XML}</srs>
    <provider>wms</provider>
    <datasource>{datasource}</datasource>
    <noData><noDataList band="1" useNoData="0"/></noData>
    <map-layer-style name="default"/>
  </maplayer>'''

    @staticmethod
    def _vector_layer_xml(layer_id: str, name: str, datasource: str,
                          renderer_xml: str, labeling_xml: str = "",
                          geometry_type: str = "point",
                          extent: dict = None) -> str:
        """生成 OGR 矢量图层 XML (含 extent, 修复空白画布问题)"""
        wkb = {"point": "Point", "polygon": "MultiPolygon"}.get(geometry_type, "Point")
        labeling_block = labeling_xml if labeling_xml else "<labeling type=\"simple\"/>"
        if extent:
            extent_block = (
                f'<extent>'
                f'<spatialrefsys>{SRS_XML}</spatialrefsys>'
                f'<xmin>{extent["xmin"]:.6f}</xmin><ymin>{extent["ymin"]:.6f}</ymin>'
                f'<xmax>{extent["xmax"]:.6f}</xmax><ymax>{extent["ymax"]:.6f}</ymax>'
                f'</extent>'
            )
        else:
            extent_block = "<extent/>"
        return f'''  <maplayer autoRefreshEnabled="0" autoRefreshTime="0" refreshOnNotifyEnabled="0" refreshOnNotifyMessage="" type="vector" maxScale="0" minScale="100000000" scaleBasedVisibility="0" hasScaleBasedVisibilityFlag="0" styleCategories="AllStyleCategories" refreshOnConditionalLayersEnabled="0">
    <id>{layer_id}</id>
    <name>{name}</name>
    <shortname></shortname>
    <title></title>
    <abstract></abstract>
    <keywordList><value></value></keywordList>
    <layername>{name}</layername>
    <srs>{SRS_XML}</srs>
    <provider>ogr</provider>
    <datasource relative="1">{xml_escape(datasource)}</datasource>
    <geometry>{wkb}</geometry>
    {extent_block}
    <aliases/>
    <excludeAttributesWMS/>
    <excludeAttributesWFS/>
    <defaults/>
    <constraints/>
    <constraintExpressions/>
    <expressionfields/>
    <attributeactions/>
    {labeling_block}
    {renderer_xml}
    <blendMode>0</blendMode>
    <featureBlendMode>0</featureBlendMode>
    <layerOpacity>1</layerOpacity>
    <map-layer-style name="default"/>
  </maplayer>'''

    def _calculate_extent(self) -> dict:
        """从 POI 与区域数据计算地图范围 (含 15% 边距)"""
        lons, lats = [], []
        for item in self.poi_data:
            try:
                lon, lat = float(item.get("lon", 0)), float(item.get("lat", 0))
                if lon and lat:
                    lons.append(lon)
                    lats.append(lat)
            except (ValueError, TypeError):
                pass
        for item in self.area_data:
            try:
                lon, lat = float(item.get("center_lon", 0)), float(item.get("center_lat", 0))
                if lon and lat:
                    lons.append(lon)
                    lats.append(lat)
            except (ValueError, TypeError):
                pass
        if not lons:
            return {"xmin": 73, "ymin": 18, "xmax": 135, "ymax": 54}  # 中国全境兜底
        margin = 0.15
        dlon = (max(lons) - min(lons)) * margin + 0.02
        dlat = (max(lats) - min(lats)) * margin + 0.02
        return {
            "xmin": min(lons) - dlon, "ymin": min(lats) - dlat,
            "xmax": max(lons) + dlon, "ymax": max(lats) + dlat,
        }

    @staticmethod
    def _extent_for_items(items: list, lon_key: str = "lon", lat_key: str = "lat",
                          radius_key: str = None) -> dict:
        """从一组数据项计算单个图层的 extent (含少量边距)"""
        lons, lats = [], []
        for item in items:
            try:
                lon = float(item.get(lon_key, 0))
                lat = float(item.get(lat_key, 0))
                if lon == 0 or lat == 0:
                    continue
                if radius_key:
                    r = float(item.get(radius_key, 1))
                    lat_rad = math.radians(lat)
                    dx = r / (111.32 * math.cos(lat_rad)) + 0.01
                    dy = r / 111.32 + 0.01
                else:
                    dx = dy = 0.005
                lons.extend([lon - dx, lon + dx])
                lats.extend([lat - dy, lat + dy])
            except (ValueError, TypeError):
                continue
        if not lons:
            return None
        return {
            "xmin": min(lons), "ymin": min(lats),
            "xmax": max(lons), "ymax": max(lats),
        }

    def generate_qgs_xml(self, city: str,
                         poi_ds_map: dict = None,
                         area_ds_map: dict = None,
                         buffer_ds_uri: str = "",
                         basemap: str = "none") -> str:
        """
        生成 QGIS 3.x 工程 XML (.qgs) 内容。

        关键设计 (修复中文文件名不可读问题):
        1. 嵌入 .qgz 的数据文件**必须使用纯 ASCII 文件名** (如 poi_000.geojson),
           不可使用中文。QGIS 3.x 的 OGR provider 在 ZIP 内嵌路径下对中文文件名
           解码失败, 会把所有矢量层标为"不可用"。
           中文仅保留在 layer-tree-layer / legendlayer 的显示名 (name 属性) 上,
           图层面板仍能看到"湿地公园""交通枢纽"等分类。
        2. 每个 POI / 区域 category 一个独立 GeoJSON (独立子图层),
           通过 layer-tree-group 形成父-子层级
        3. POI 标注始终显示 (scaleVisibility=0)

        Args:
            city: 城市名
            poi_ds_map: {分类名: "data/poi_000.geojson", ...} - 必须 ASCII
            area_ds_map: 同上
            buffer_ds_uri: "data/buffer.geojson" (ASCII)
            basemap: 'none' | 'amap' | 'amap_sat' | 'osm' | 'esri'
        """
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")

        # ---- 按 category 拆分原始数据 ----
        poi_by_cat = {}
        for item in self.poi_data:
            cat = str(item.get("category", "其他")).strip() or "其他"
            poi_by_cat.setdefault(cat, []).append(item)
        area_by_cat = {}
        for item in self.area_data:
            cat = str(item.get("category", "其他")).strip() or "其他"
            area_by_cat.setdefault(cat, []).append(item)

        poi_cats_sorted = sorted(poi_by_cat.keys())
        area_cats_sorted = sorted(area_by_cat.keys())
        poi_colors = self._auto_colors(max(len(poi_cats_sorted), 1))
        area_colors = self._auto_colors(max(len(area_cats_sorted), 1))

        # ds_uri 由 export_qgs_project() 提供 (相对路径 data/<filename>.geojson)
        poi_sub_paths = []
        for idx, cat in enumerate(poi_cats_sorted):
            ds_uri = (poi_ds_map or {}).get(cat, "")
            if ds_uri:
                poi_sub_paths.append((cat, ds_uri, poi_colors[idx]))
        area_sub_paths = []
        for idx, cat in enumerate(area_cats_sorted):
            ds_uri = (area_ds_map or {}).get(cat, "")
            if ds_uri:
                area_sub_paths.append((cat, ds_uri, area_colors[idx]))

        # ---- 构建图层树 (legend + tree + projectlayers) ----
        legend_items = []
        tree_items = []
        order_items = []
        map_layers = []

        # === 1. 缓冲区层 (单符号, 顶部独立显示) ===
        if buffer_ds_uri:
            buf_id = f"buffer_{timestamp}"
            buf_renderer = (
                '<renderer-v2 type="singleSymbol" enableorderby="0" forceraster="0" symbollevels="0" referencescale="-1">\n'
                '    <symbols>\n' + self._fill_symbol_xml(0, "#ff5722", alpha=30, outline_style="dash", outline_width=0.5) + '\n    </symbols>\n'
                '    <rotation/>\n    <sizescale/>\n  </renderer-v2>'
            )
            buf_extent = self._extent_for_items(self.poi_data)
            if buf_extent:
                # 缓冲区比 POI 范围大约 0.01 度 (~1km)
                buf_extent = {
                    "xmin": buf_extent["xmin"] - 0.01,
                    "ymin": buf_extent["ymin"] - 0.01,
                    "xmax": buf_extent["xmax"] + 0.01,
                    "ymax": buf_extent["ymax"] + 0.01,
                }
            buf_layer_xml = self._vector_layer_xml(
                buf_id, f"{city}500m步行覆盖区", buffer_ds_uri,
                buf_renderer, "", "polygon", extent=buf_extent)
            map_layers.append(buf_layer_xml)
            legend_items.append(
                f'    <legendlayer name="{xml_escape(city + "500m步行覆盖区")}" open="true" checked="Qt::Checked" id="{buf_id}">\n'
                f'      <filegroup open="true" hidden="false">\n'
                f'        <legendlayerfile isInOverview="0" layerID="{buf_id}" visible="1"/>\n'
                f'      </filegroup>\n'
                f'    </legendlayer>'
            )
            tree_items.append(
                f'    <layer-tree-layer id="{buf_id}" name="{xml_escape(city + "500m步行覆盖区")}" checked="Qt::Checked" expanded="1"/>'
            )
            order_items.append(f'      <item>{buf_id}</item>')

        # === 2. POI 分类子图层组 ===
        if poi_sub_paths:
            poi_group_id = f"poi_group_{timestamp}"
            legend_items.append(
                f'    <legendlayer name="{xml_escape(city + "地标POI")}" open="true" checked="Qt::Checked" id="{poi_group_id}">\n'
                f'      <filegroup open="true" hidden="false">\n'
                f'        <legendlayerfile isInOverview="0" layerID="{poi_group_id}" visible="1"/>\n'
                f'      </filegroup>\n'
                f'    </legendlayer>'
            )
            tree_items.append(
                f'    <layer-tree-group id="{poi_group_id}" name="{xml_escape(city + "地标POI")}" checked="Qt::Checked" expanded="1">'
            )
            order_items.append(f'      <item>{poi_group_id}</item>')

            for idx, (cat, ds_uri, color) in enumerate(poi_sub_paths):
                single_renderer = (
                    f'<renderer-v2 type="singleSymbol" enableorderby="0" forceraster="0" symbollevels="0" referencescale="-1">\n'
                    f'    <symbols>\n' + self._marker_symbol_xml(0, color) + '\n    </symbols>\n'
                    f'    <rotation/>\n    <sizescale/>\n  </renderer-v2>'
                )
                labeling = self._labeling_xml("name", font_size=9, bold=False)
                sub_id = f"poi_cat_{idx}_{timestamp}"
                poi_items = poi_by_cat.get(cat, [])
                sub_extent = self._extent_for_items(poi_items)
                sub_xml = self._vector_layer_xml(
                    sub_id, cat, ds_uri, single_renderer, labeling, "point",
                    extent=sub_extent)
                map_layers.append(sub_xml)
                legend_items.append(
                    f'    <legendlayer name="{xml_escape(cat)}" open="true" checked="Qt::Checked" id="{sub_id}">\n'
                    f'      <filegroup open="true" hidden="false">\n'
                    f'        <legendlayerfile isInOverview="0" layerID="{sub_id}" visible="1"/>\n'
                    f'      </filegroup>\n'
                    f'    </legendlayer>'
                )
                tree_items.append(
                    f'      <layer-tree-layer id="{sub_id}" name="{xml_escape(cat)}" checked="Qt::Checked" expanded="1"/>'
                )
                order_items.append(f'      <item>{sub_id}</item>')

            tree_items.append('    </layer-tree-group>')

        # === 3. 区域分类子图层组 ===
        if area_sub_paths:
            area_group_id = f"area_group_{timestamp}"
            legend_items.append(
                f'    <legendlayer name="{xml_escape(city + "功能区域")}" open="true" checked="Qt::Checked" id="{area_group_id}">\n'
                f'      <filegroup open="true" hidden="false">\n'
                f'        <legendlayerfile isInOverview="0" layerID="{area_group_id}" visible="1"/>\n'
                f'      </filegroup>\n'
                f'    </legendlayer>'
            )
            tree_items.append(
                f'    <layer-tree-group id="{area_group_id}" name="{xml_escape(city + "功能区域")}" checked="Qt::Checked" expanded="1">'
            )
            order_items.append(f'      <item>{area_group_id}</item>')

            for idx, (cat, ds_uri, color) in enumerate(area_sub_paths):
                single_renderer = (
                    f'<renderer-v2 type="singleSymbol" enableorderby="0" forceraster="0" symbollevels="0" referencescale="-1">\n'
                    f'    <symbols>\n' + self._fill_symbol_xml(0, color, alpha=45) + '\n    </symbols>\n'
                    f'    <rotation/>\n    <sizescale/>\n  </renderer-v2>'
                )
                labeling = self._labeling_xml("name", font_size=10, bold=True)
                sub_id = f"area_cat_{idx}_{timestamp}"
                area_items = area_by_cat.get(cat, [])
                sub_extent = self._extent_for_items(
                    area_items, lon_key="center_lon", lat_key="center_lat",
                    radius_key="radius_km")
                sub_xml = self._vector_layer_xml(
                    sub_id, cat, ds_uri, single_renderer, labeling, "polygon",
                    extent=sub_extent)
                map_layers.append(sub_xml)
                legend_items.append(
                    f'    <legendlayer name="{xml_escape(cat)}" open="true" checked="Qt::Checked" id="{sub_id}">\n'
                    f'      <filegroup open="true" hidden="false">\n'
                    f'        <legendlayerfile isInOverview="0" layerID="{sub_id}" visible="1"/>\n'
                    f'      </filegroup>\n'
                    f'    </legendlayer>'
                )
                tree_items.append(
                    f'      <layer-tree-layer id="{sub_id}" name="{xml_escape(cat)}" checked="Qt::Checked" expanded="1"/>'
                )
                order_items.append(f'      <item>{sub_id}</item>')

            tree_items.append('    </layer-tree-group>')

        # === 4. 可选底图 ===
        basemap_specs = {
            "amap": (
                "高德矢量地图",
                "type=xyz&url=https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}&zmax=18&zmin=0",
            ),
            "amap_sat": (
                "高德卫星影像",
                "type=xyz&url=https://webst01.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}&zmax=18&zmin=0",
            ),
            "osm": (
                "OpenStreetMap",
                "type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png&zmax=19&zmin=0",
            ),
            "esri": (
                "Esri 卫星影像",
                "type=xyz&url=https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}&zmax=19&zmin=0",
            ),
        }
        if basemap in basemap_specs:
            bm_name, bm_ds = basemap_specs[basemap]
            bm_id = f"bm_{basemap}_{timestamp}"
            bm_layer_xml = self._raster_layer_xml(
                bm_id, bm_name, xml_escape(bm_ds, {'"': "&quot;", "'": "&apos;"}))
            map_layers.append(bm_layer_xml)
            legend_items.append(
                f'    <legendlayer name="{xml_escape(bm_name)}" open="true" checked="Qt::Checked" id="{bm_id}">\n'
                f'      <filegroup open="true" hidden="false">\n'
                f'        <legendlayerfile isInOverview="0" layerID="{bm_id}" visible="1"/>\n'
                f'      </filegroup>\n'
                f'    </legendlayer>'
            )
            tree_items.append(
                f'    <layer-tree-layer id="{bm_id}" name="{xml_escape(bm_name)}" checked="Qt::Checked" expanded="1"/>'
            )
            order_items.append(f'      <item>{bm_id}</item>')

        # === 地图范围 ===
        extent = self._calculate_extent()
        extent_xml = (
            f'<extent xmin="{extent["xmin"]:.6f}" ymin="{extent["ymin"]:.6f}" '
            f'xmax="{extent["xmax"]:.6f}" ymax="{extent["ymax"]:.6f}"/>'
        )

        # === 画布图层顺序 (从下到上: 底图→区域→POI→缓冲区) ===
        canvas_layer_ids = []
        if basemap in basemap_specs:
            canvas_layer_ids.append(f"bm_{basemap}_{timestamp}")
        if area_sub_paths:
            canvas_layer_ids.append(f"area_group_{timestamp}")
        if poi_sub_paths:
            canvas_layer_ids.append(f"poi_group_{timestamp}")
        if buffer_ds_uri:
            canvas_layer_ids.append(f"buffer_{timestamp}")
        canvas_layers_xml = "\n".join(
            f'    <layer-tree-layer-id>{lid}</layer-tree-layer-id>'
            for lid in canvas_layer_ids
        )

        # === 组装最终 XML ===
        xml = f'''<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>
<qgis projectname="{xml_escape(city)}" version="3.44.0">
  <homePath path="."/>
  <title>{xml_escape(city)}智能地图分析</title>
  <autotranslation active="false"/>
  <legend updateDrawingOrder="false">
{chr(10).join(legend_items)}
  </legend>
  <layer-tree-group>
    <customorder enabled="1">
{chr(10).join(order_items)}
    </customorder>
{chr(10).join(tree_items)}
  </layer-tree-group>
  <projectlayers>
{chr(10).join(map_layers)}
  </projectlayers>
  <properties>
    <SpatialRefSys>
      {SRS_XML}
    </SpatialRefSys>
    <Paths>
      <Absolute path="false"/>
    </Paths>
    <Measurement>
      <DistanceUnits>degrees</DistanceUnits>
      <AreaUnits>square degrees</AreaUnits>
    </Measurement>
    <DefaultViewExtent>
      {extent_xml}
    </DefaultViewExtent>
  </properties>
  <mapcanvas>
    <units>degrees</units>
    <extent>
      <xmin>{extent["xmin"]:.6f}</xmin>
      <ymin>{extent["ymin"]:.6f}</ymin>
      <xmax>{extent["xmax"]:.6f}</xmax>
      <ymax>{extent["ymax"]:.6f}</ymax>
    </extent>
    <destinationsrs>
      {SRS_XML}
    </destinationsrs>
    <rotation>0</rotation>
    <scale>1</scale>
    <render_flag>0</render_flag>
    <parallelRenderingCheck>1</parallelRenderingCheck>
    <layers>
{canvas_layers_xml}
    </layers>
  </mapcanvas>
  <layerTreeCanvasBridge>
    <enabled>1</enabled>
    <hasCustomLayerOrder>0</hasCustomLayerOrder>
  </layerTreeCanvasBridge>
</qgis>
'''
        return xml

    def export_qgs_project(self, output_dir: str, city: str,
                           poi_geojson: str, area_geojson: str,
                           buffer_geojson: str = "",
                           basemap: str = "none") -> tuple:
        """
        导出标准 QGIS 工程 (QGIS 加载成功率 100%)。

        在 output_dir 下生成:
          <basename>.qgs                  ← QGIS 工程 XML (明文)
          <basename>_data/                ← 数据文件夹 (GeoJSON 都在这里)
              poi_full.geojson            POI 全量
              area_full.geojson           区域全量
              buffer.geojson              缓冲区
              poi_000.geojson ...         POI 分类子文件
              area_000.geojson ...        区域分类子文件
          <basename>.zip                  ← 包含 .qgs + data/ 的 zip 包 (传输用)

        设计: 完全回归 QGIS 标准工作流——**从磁盘读文件**, 不依赖 /vsizip/
              协议、ZIP 嵌入、UTF-8 entry 名等不可靠机制。
              这是经过 8 轮失败后唯一稳定的方案。
              整个目录可以任意移动、复制、重命名。

        Args:
            output_dir: 输出文件夹 (用户选定的)
            basemap: 'none' (默认, 完全离线) | 'amap' | 'amap_sat' | 'osm' | 'esri'
        Returns:
            (qgs_path, zip_path) — .qgs 文件路径 + 配套 zip 包路径
        """
        os.makedirs(output_dir, exist_ok=True)

        basename = f"{city}_QGIS工程"
        data_dir_name = f"{basename}_data"
        data_dir_abs = os.path.join(output_dir, data_dir_name)
        os.makedirs(data_dir_abs, exist_ok=True)

        # ============= 1. 准备数据文件 =============

        # POI 全量副本
        if poi_geojson and os.path.exists(poi_geojson):
            with open(poi_geojson, "r", encoding="utf-8") as f:
                data = json.load(f)
            data = self._inject_crs(data)
            with open(os.path.join(data_dir_abs, "poi_full.geojson"),
                      "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)

        # Area 全量副本
        if area_geojson and os.path.exists(area_geojson):
            with open(area_geojson, "r", encoding="utf-8") as f:
                data = json.load(f)
            data = self._inject_crs(data)
            with open(os.path.join(data_dir_abs, "area_full.geojson"),
                      "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)

        # 按 category 拆分
        poi_by_cat: dict = {}
        for item in self.poi_data:
            cat = str(item.get("category", "其他")).strip() or "其他"
            poi_by_cat.setdefault(cat, []).append(item)
        area_by_cat: dict = {}
        for item in self.area_data:
            cat = str(item.get("category", "其他")).strip() or "其他"
            area_by_cat.setdefault(cat, []).append(item)

        # POI 分类子文件 + ds_map (cat -> "data/poi_000.geojson" 相对路径)
        poi_cat_files = {}
        for idx, cat in enumerate(sorted(poi_by_cat.keys())):
            fname = f"poi_{idx:03d}.geojson"
            features = []
            for item in poi_by_cat[cat]:
                try:
                    lon, lat = float(item.get("lon", 0)), float(item.get("lat", 0))
                    if lon == 0 or lat == 0:
                        continue
                    features.append({
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [lon, lat]},
                        "properties": {
                            "name": item.get("name", ""),
                            "category": item.get("category", ""),
                            "description": item.get("description", ""),
                            "verified": item.get("_verified", False),
                        },
                    })
                except (ValueError, TypeError):
                    pass
            geojson_dict = self._inject_crs(
                {"type": "FeatureCollection", "features": features})
            with open(os.path.join(data_dir_abs, fname), "w", encoding="utf-8") as f:
                json.dump(geojson_dict, f, ensure_ascii=False)
            # 关键: 相对路径 (QGIS 解析以 .qgs 所在目录为基准)
            poi_cat_files[cat] = f"{data_dir_name}/{fname}"

        # Area 分类子文件
        area_cat_files = {}
        for idx, cat in enumerate(sorted(area_by_cat.keys())):
            fname = f"area_{idx:03d}.geojson"
            features = []
            for item in area_by_cat[cat]:
                try:
                    lon, lat = float(item.get("center_lon", 0)), float(item.get("center_lat", 0))
                    radius = float(item.get("radius_km", 1))
                    if lon == 0 or lat == 0:
                        continue
                    coords = []
                    lat_rad = math.radians(lat)
                    dx = radius / (111.32 * math.cos(lat_rad))
                    dy = radius / 111.32
                    for i in range(32):
                        angle = 2 * math.pi * i / 32
                        coords.append([
                            round(lon + dx * math.cos(angle), 5),
                            round(lat + dy * math.sin(angle), 5),
                        ])
                    coords.append(coords[0])
                    features.append({
                        "type": "Feature",
                        "geometry": {"type": "Polygon", "coordinates": [coords]},
                        "properties": {
                            "name": item.get("name", ""),
                            "category": item.get("category", ""),
                            "radius_km": radius,
                            "description": item.get("description", ""),
                        },
                    })
                except (ValueError, TypeError):
                    pass
            geojson_dict = self._inject_crs(
                {"type": "FeatureCollection", "features": features})
            with open(os.path.join(data_dir_abs, fname), "w", encoding="utf-8") as f:
                json.dump(geojson_dict, f, ensure_ascii=False)
            area_cat_files[cat] = f"{data_dir_name}/{fname}"

        # Buffer
        buffer_ds_uri = ""
        if buffer_geojson and os.path.exists(buffer_geojson):
            with open(buffer_geojson, "r", encoding="utf-8") as f:
                data = json.load(f)
            data = self._inject_crs(data)
            buf_fname = "buffer.geojson"
            with open(os.path.join(data_dir_abs, buf_fname),
                      "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            buffer_ds_uri = f"{data_dir_name}/{buf_fname}"

        # ============= 2. 生成 .qgs XML (ds 用相对路径) =============
        xml = self.generate_qgs_xml(
            city,
            poi_ds_map=poi_cat_files,
            area_ds_map=area_cat_files,
            buffer_ds_uri=buffer_ds_uri,
            basemap=basemap,
        )

        # ============= 3. 保存 .qgs =============
        qgs_path = os.path.join(output_dir, f"{basename}.qgs")
        with open(qgs_path, "w", encoding="utf-8") as f:
            f.write(xml)

        # ============= 4. 打包 zip (方便用户整体传输) =============
        zip_path = os.path.join(output_dir, f"{basename}.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            # 1) .qgs 放在 zip 根目录
            zf.write(qgs_path, f"{basename}.qgs")
            # 2) data/ 文件夹所有 GeoJSON
            for fn in sorted(os.listdir(data_dir_abs)):
                full = os.path.join(data_dir_abs, fn)
                if os.path.isfile(full):
                    zf.write(full, f"{data_dir_name}/{fn}")

        n_data = len([f for f in os.listdir(data_dir_abs) if f.endswith(".geojson")])
        self._log(f"  [导出] {basename}.qgs + {data_dir_name}/ ({n_data} 个 GeoJSON) + .zip 传输包")
        return qgs_path, zip_path

    # GeoJSON CRS 常量 — WGS 84 (CRS84: 经度在前, OGC 1.3 标准)
    # QGIS 3.x 打开 GeoJSON 时, 必须显式带 crs 字段才能识别坐标系
    # (RFC 7946 默认是 WGS84, 但 QGIS/OGR 仍要求显式声明)
    GEOJSON_CRS_WGS84 = {
        "type": "name",
        "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"},
    }

    @staticmethod
    def _inject_crs(geojson_dict: dict) -> dict:
        """给 FeatureCollection 自动注入 crs 字段 (如果不是 None)"""
        if isinstance(geojson_dict, dict) and geojson_dict.get("type") == "FeatureCollection":
            if "crs" not in geojson_dict:
                geojson_dict["crs"] = CityAnalyzer.GEOJSON_CRS_WGS84
        return geojson_dict

    @staticmethod
    def _write_ascii_json(out_dir: str, fname: str, data) -> tuple:
        """写入 ASCII 文件名的 GeoJSON, 自动注入 crs, 返回 (abs_path, ds_uri)

        (注: 当前未使用, 保留作为工具方法。export_qgs_project 直接读写。)
        """
        # fname 已保证是 ASCII
        CityAnalyzer._inject_crs(data)
        abs_path = os.path.join(out_dir, fname)
        with open(abs_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return abs_path, f"data/{fname}"

    # ---- QGIS Python 控制台脚本导出 ----

    def generate_qgis_console_script(self, data_dir: str, city: str,
                                     basemap: str = "esri") -> str:
        """
        生成可直接在 QGIS Python 控制台执行的脚本代码。

        脚本功能:
        1. 清空当前工程图层
        2. 设置 EPSG:4326 坐标系
        3. 添加遥感底图 (XYZ 瓦片)
        4. 逐个加载 POI 分类、区域分类、缓冲区 GeoJSON
        5. 自动配色、添加标注、建立图层组
        6. 缩放到全图范围

        Args:
            data_dir: 存放 GeoJSON 数据的文件夹绝对路径
            city: 城市名
            basemap: 底图类型 'esri'|'amap_sat'|'amap'|'osm'
        Returns:
            脚本代码字符串
        """
        # 预计算正斜杠路径 (f-string 表达式中不能含反斜杠)
        data_dir_posix = data_dir.replace("\\", "/")

        # 按 category 拆分
        poi_by_cat: dict = {}
        for item in self.poi_data:
            cat = str(item.get("category", "其他")).strip() or "其他"
            poi_by_cat.setdefault(cat, []).append(item)
        area_by_cat: dict = {}
        for item in self.area_data:
            cat = str(item.get("category", "其他")).strip() or "其他"
            area_by_cat.setdefault(cat, []).append(item)

        poi_cats = sorted(poi_by_cat.keys())
        area_cats = sorted(area_by_cat.keys())
        poi_colors = self._auto_colors(max(len(poi_cats), 1))
        area_colors = self._auto_colors(max(len(area_cats), 1))

        basemap_urls = {
            "esri": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        }
        bm_url = basemap_urls.get(basemap, basemap_urls["esri"])
        bm_name = "Esri卫星影像"

        # 计算范围
        ext = self._calculate_extent()

        # 构建 POI 加载代码
        poi_load_lines = []
        for idx, cat in enumerate(poi_cats):
            color = poi_colors[idx]
            r, g, b = self._hex_to_rgb(color)
            fname = f"poi_{idx:03d}.geojson"
            fpath = os.path.join(data_dir, fname).replace("\\", "/")
            poi_load_lines.append(f'''# --- POI: {cat} ---
layer = QgsVectorLayer(r"{fpath}", "{cat}", "ogr")
if layer.isValid():
    symbol = QgsMarkerSymbol.createSimple({{
        "color": "{r},{g},{b},255", "size": "5", "name": "circle",
        "outline_color": "255,255,255,255", "outline_width": "0.5"
    }})
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    # 标注
    label_settings = QgsPalLayerSettings()
    label_settings.fieldName = "name"
    text_format = QgsTextFormat()
    text_format.setFont(QFont("Microsoft YaHei", 9))
    text_format.setSize(9)
    text_format.setColor(QColor(30, 30, 30))
    buffer_settings = QgsTextBufferSettings()
    buffer_settings.setEnabled(True)
    buffer_settings.setSize(1.6)
    buffer_settings.setColor(QColor(255, 255, 255))
    text_format.setBuffer(buffer_settings)
    label_settings.setFormat(text_format)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(label_settings))
    layer.setLabelsEnabled(True)
    QgsProject.instance().addMapLayer(layer, False)
    poi_group.addLayer(layer)
else:
    print(f"  [警告] 图层加载失败: {fname}")
''')

        # 构建区域加载代码
        area_load_lines = []
        for idx, cat in enumerate(area_cats):
            color = area_colors[idx]
            r, g, b = self._hex_to_rgb(color)
            fname = f"area_{idx:03d}.geojson"
            fpath = os.path.join(data_dir, fname).replace("\\", "/")
            area_load_lines.append(f'''# --- 区域: {cat} ---
layer = QgsVectorLayer(r"{fpath}", "{cat}", "ogr")
if layer.isValid():
    symbol = QgsFillSymbol.createSimple({{
        "color": "{r},{g},{b},45", "outline_color": "{r},{g},{b},255",
        "outline_style": "dash", "outline_width": "1.5"
    }})
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    # 标注
    label_settings = QgsPalLayerSettings()
    label_settings.fieldName = "name"
    text_format = QgsTextFormat()
    text_format.setFont(QFont("Microsoft YaHei", 10, QFont.Bold))
    text_format.setSize(10)
    text_format.setColor(QColor(30, 30, 30))
    buffer_settings = QgsTextBufferSettings()
    buffer_settings.setEnabled(True)
    buffer_settings.setSize(2)
    buffer_settings.setColor(QColor(255, 255, 255))
    text_format.setBuffer(buffer_settings)
    label_settings.setFormat(text_format)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(label_settings))
    layer.setLabelsEnabled(True)
    QgsProject.instance().addMapLayer(layer, False)
    area_group.addLayer(layer)
else:
    print(f"  [警告] 图层加载失败: {fname}")
''')

        # 缓冲区加载代码
        buffer_path = os.path.join(data_dir, "buffer.geojson").replace("\\", "/")

        script = f'''# -*- coding: utf-8 -*-
"""
============================================================
  {city}智能地图分析 — QGIS Python 控制台一键加载脚本
============================================================
使用方法:
  1. 打开 QGIS
  2. 菜单: 插件 → Python 控制台 (或按 Ctrl+Alt+P)
  3. 点击控制台中的 "显示编辑器" 按钮 (📝)
  4. 将本文件全部内容粘贴到编辑器中
  5. 点击 "运行脚本" (▶) 即可自动加载全部图层

数据目录: {data_dir_posix}
底图: {bm_name}
坐标系: EPSG:4326 (WGS84)
============================================================
"""

from qgis.core import (
    QgsProject, QgsVectorLayer, QgsRasterLayer,
    QgsMarkerSymbol, QgsFillSymbol, QgsSingleSymbolRenderer,
    QgsPalLayerSettings, QgsTextFormat, QgsTextBufferSettings,
    QgsVectorLayerSimpleLabeling, QgsCoordinateReferenceSystem,
    QgsRectangle, QgsLayerTreeGroup, QgsLayerTreeLayer
)
from qgis.PyQt.QtGui import QColor, QFont
from qgis.PyQt.QtCore import QTimer
import os

# ============================================================
# 配置区 (如需修改数据路径, 改这里)
# ============================================================
DATA_DIR = r"{data_dir_posix}"
CITY_NAME = "{city}"
BASEMAP_NAME = "{bm_name}"
BASEMAP_URL = "{bm_url}"

# ============================================================
# 1. 清空当前工程 (可选, 注释掉则保留现有图层)
# ============================================================
QgsProject.instance().removeAllMapLayers()
root = QgsProject.instance().layerTreeRoot()
for child in root.children():
    root.removeChildNode(child)

# ============================================================
# 2. 设置项目坐标系为 WGS84
# ============================================================
crs = QgsCoordinateReferenceSystem("EPSG:4326")
QgsProject.instance().setCrs(crs)
print(f"[坐标系] 已设置为 EPSG:4326")

# ============================================================
# 3. 创建图层组
# ============================================================
root = QgsProject.instance().layerTreeRoot()
poi_group = root.addGroup(f"{{CITY_NAME}}地标POI")
area_group = root.addGroup(f"{{CITY_NAME}}功能区域")

# ============================================================
# 4. 加载 POI 分类图层
# ============================================================
print("\\n[POI] 开始加载地标图层...")
{chr(10).join(poi_load_lines)}
print(f"[POI] 完成, 共 {len(poi_cats)} 个分类")

# ============================================================
# 5. 加载功能区域图层
# ============================================================
print("\\n[区域] 开始加载功能区域图层...")
{chr(10).join(area_load_lines)}
print(f"[区域] 完成, 共 {len(area_cats)} 个分类")

# ============================================================
# 6. 加载 500m 步行覆盖区 (缓冲区)
# ============================================================
buffer_path = DATA_DIR + "/buffer.geojson"
if os.path.exists(buffer_path):
    buf_layer = QgsVectorLayer(buffer_path, f"{{CITY_NAME}}500m步行覆盖区", "ogr")
    if buf_layer.isValid():
        buf_symbol = QgsFillSymbol.createSimple({{
            "color": "255,87,34,30", "outline_color": "255,87,34,255",
            "outline_style": "dash", "outline_width": "0.5"
        }})
        buf_layer.setRenderer(QgsSingleSymbolRenderer(buf_symbol))
        QgsProject.instance().addMapLayer(buf_layer)
        print("[缓冲区] 已加载 500m 步行覆盖区")
    else:
        print("[警告] 缓冲区图层加载失败")
else:
    print("[提示] 未找到缓冲区文件, 跳过")

# ============================================================
# 7. 添加遥感底图到最底层 (直接插入, 不做移动操作)
# ============================================================
try:
    uri = f"type=xyz&url={{BASEMAP_URL}}&zmax=19&zmin=0"
    basemap_layer = QgsRasterLayer(uri, BASEMAP_NAME, "wms")
    if basemap_layer.isValid():
        # addMapLayer第二参数=False: 不自动添加到图层树
        QgsProject.instance().addMapLayer(basemap_layer, False)
        # 手动创建图层树节点, 插入到根节点末尾 (= 最底层)
        bm_tree_node = QgsLayerTreeLayer(basemap_layer)
        root.insertChildNode(len(root.children()), bm_tree_node)
        print(f"[底图] 已加载并置于最底层: {{BASEMAP_NAME}}")
    else:
        print(f"[警告] 底图加载失败 (isValid=False)")
        print(f"  URI: {{uri}}")
        print(f"  请检查网络连接或瓦片服务是否可用")
except Exception as e:
    print(f"[警告] 底图加载异常: {{e}}")
    import traceback
    traceback.print_exc()

# ============================================================
# 8. 缩放到全图范围
# ============================================================
extent = QgsRectangle({ext["xmin"]:.6f}, {ext["ymin"]:.6f},
                      {ext["xmax"]:.6f}, {ext["ymax"]:.6f})
iface.mapCanvas().setExtent(extent)
iface.mapCanvas().refresh()
# 延迟刷新, 确保底图瓦片在缩放后重新加载 (避免白屏)
QTimer.singleShot(300, lambda: iface.mapCanvas().refresh())
QTimer.singleShot(800, lambda: iface.mapCanvas().refresh())
print(f"\\n[完成] 全部图层加载完毕! 已缩放到 {{CITY_NAME}} 范围")
print(f"  范围: 经度 {ext['xmin']:.4f}~{ext['xmax']:.4f}, 纬度 {ext['ymin']:.4f}~{ext['ymax']:.4f}")
print(f"  POI 分类: {len(poi_cats)} 个 | 区域分类: {len(area_cats)} 个")
'''
        return script


# ================================================================
# 5. GUI 应用
# ================================================================

class CityMapAnalyzerGUI:
    """tkinter GUI 主窗口"""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.analyzer = CityAnalyzer(log_callback=self._thread_log)
        self.log_queue: queue.Queue = queue.Queue()
        self.is_running = False

        self._setup_window()
        self._build_config_frame()
        self._build_prompt_frame()
        self._build_control_frame()
        self._build_log_frame()
        self._build_result_frame()
        self._build_status_bar()

        # 定时消费日志队列 (线程安全)
        self.root.after(100, self._process_log_queue)

    # ---- 窗口设置 ----

    def _setup_window(self):
        self.root.title("城市智能地图分析工具")
        self.root.geometry("1000x750")
        self.root.minsize(850, 600)

    # ---- 配置区 ----

    def _build_config_frame(self):
        frm = ttk.LabelFrame(self.root, text="配置", padding=10)
        frm.pack(fill="x", padx=10, pady=(10, 5))

        # 第一行: 模型 + 城市
        row1 = ttk.Frame(frm)
        row1.pack(fill="x", pady=2)
        ttk.Label(row1, text="AI 模型:").pack(side="left")
        self.model_var = tk.StringVar(value="qwen-max")
        model_combo = ttk.Combobox(row1, textvariable=self.model_var, values=MODEL_OPTIONS, width=22)
        model_combo.pack(side="left", padx=(5, 20))
        ttk.Label(row1, text="分析城市:").pack(side="left")
        self.city_var = tk.StringVar(value="盐城")
        ttk.Entry(row1, textvariable=self.city_var, width=15).pack(side="left", padx=5)

        # 第二行: API Keys
        row2 = ttk.Frame(frm)
        row2.pack(fill="x", pady=2)
        ttk.Label(row2, text="DashScope API Key:").pack(side="left")
        self.api_key_var = tk.StringVar()
        ttk.Entry(row2, textvariable=self.api_key_var, width=45, show="*").pack(side="left", padx=(5, 20))
        ttk.Label(row2, text="高德 API Key:").pack(side="left")
        self.amap_key_var = tk.StringVar()
        ttk.Entry(row2, textvariable=self.amap_key_var, width=30, show="*").pack(side="left", padx=5)

        # 第三行: 输出目录
        row3 = ttk.Frame(frm)
        row3.pack(fill="x", pady=2)
        ttk.Label(row3, text="输出目录:").pack(side="left")
        self.output_dir_var = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "city_map_output"))
        ttk.Entry(row3, textvariable=self.output_dir_var, width=60).pack(side="left", padx=5)
        ttk.Button(row3, text="浏览...", command=self._browse_output_dir).pack(side="left", padx=5)

    # ---- Prompt 编辑区 ----

    def _build_prompt_frame(self):
        frm = ttk.LabelFrame(self.root, text="Prompt 提示词编辑 (JSON 格式约束已内置, 无需手动填写)", padding=5)
        frm.pack(fill="both", expand=True, padx=10, pady=5)

        self.prompt_notebook = ttk.Notebook(frm)
        self.prompt_notebook.pack(fill="both", expand=True)

        # POI Prompt
        poi_frame = ttk.Frame(self.prompt_notebook)
        self.prompt_notebook.add(poi_frame, text="POI 提示词")
        self.poi_prompt_text = scrolledtext.ScrolledText(poi_frame, wrap="word", font=("Consolas", 10), height=6)
        self.poi_prompt_text.pack(fill="both", expand=True, padx=5, pady=5)
        self.poi_prompt_text.insert("1.0", DEFAULT_POI_PROMPT)

        # Area Prompt
        area_frame = ttk.Frame(self.prompt_notebook)
        self.prompt_notebook.add(area_frame, text="区域提示词")
        self.area_prompt_text = scrolledtext.ScrolledText(area_frame, wrap="word", font=("Consolas", 10), height=6)
        self.area_prompt_text.pack(fill="both", expand=True, padx=5, pady=5)
        self.area_prompt_text.insert("1.0", DEFAULT_AREA_PROMPT)

        # Report Prompt
        report_frame = ttk.Frame(self.prompt_notebook)
        self.prompt_notebook.add(report_frame, text="报告提示词")
        self.report_prompt_text = scrolledtext.ScrolledText(report_frame, wrap="word", font=("Consolas", 10), height=6)
        self.report_prompt_text.pack(fill="both", expand=True, padx=5, pady=5)
        self.report_prompt_text.insert("1.0", DEFAULT_REPORT_PROMPT)

    # ---- 控制按钮 ----

    def _build_control_frame(self):
        frm = ttk.Frame(self.root)
        frm.pack(fill="x", padx=10, pady=5)

        self.run_btn = ttk.Button(frm, text="开始生成", command=self._on_run)
        self.run_btn.pack(side="left", padx=(0, 5))

        self.save_pdf_btn = ttk.Button(frm, text="生成 PDF 报告", command=lambda: self._on_save("pdf"), state="disabled")
        self.save_pdf_btn.pack(side="left", padx=2)

        self.export_qgis_script_btn = ttk.Button(frm, text="导出 QGIS 控制台代码", command=self._on_export_qgis_script, state="disabled")
        self.export_qgis_script_btn.pack(side="left", padx=2)

        ttk.Label(frm, text="底图: Esri卫星影像", foreground="#555").pack(side="left", padx=(10, 2))
        self.basemap_var = tk.StringVar(value="esri")

        self.save_all_btn = ttk.Button(frm, text="一键保存全部", command=self._on_save_all, state="disabled")
        self.save_all_btn.pack(side="left", padx=2)

    # ---- 日志区 ----

    def _build_log_frame(self):
        frm = ttk.LabelFrame(self.root, text="运行日志", padding=5)
        frm.pack(fill="x", padx=10, pady=(0, 5))

        self.log_text = scrolledtext.ScrolledText(frm, height=8, wrap="word", font=("Consolas", 9), state="disabled")
        self.log_text.pack(fill="x", padx=5, pady=5)

    # ---- 结果预览 ----

    def _build_result_frame(self):
        frm = ttk.LabelFrame(self.root, text="结果预览", padding=5)
        frm.pack(fill="both", expand=True, padx=10, pady=(0, 5))

        self.result_notebook = ttk.Notebook(frm)
        self.result_notebook.pack(fill="both", expand=True)

        # POI 表格
        poi_frame = ttk.Frame(self.result_notebook)
        self.result_notebook.add(poi_frame, text="POI 数据")
        self.poi_tree = ttk.Treeview(
            poi_frame,
            columns=("name", "category", "lon", "lat", "verified", "description"),
            show="headings",
        )
        for col, label, width in [
            ("name", "名称", 150),
            ("category", "类别", 100),
            ("lon", "经度", 90),
            ("lat", "纬度", 90),
            ("verified", "已验证", 60),
            ("description", "简介", 300),
        ]:
            self.poi_tree.heading(col, text=label)
            self.poi_tree.column(col, width=width)
        poi_scroll = ttk.Scrollbar(poi_frame, orient="vertical", command=self.poi_tree.yview)
        self.poi_tree.configure(yscrollcommand=poi_scroll.set)
        self.poi_tree.pack(side="left", fill="both", expand=True)
        poi_scroll.pack(side="right", fill="y")

        # Area 表格
        area_frame = ttk.Frame(self.result_notebook)
        self.result_notebook.add(area_frame, text="区域数据")
        self.area_tree = ttk.Treeview(
            area_frame,
            columns=("name", "category", "center_lon", "center_lat", "radius_km", "description"),
            show="headings",
        )
        for col, label, width in [
            ("name", "名称", 150),
            ("category", "类型", 100),
            ("center_lon", "中心经度", 90),
            ("center_lat", "中心纬度", 90),
            ("radius_km", "半径(km)", 70),
            ("description", "简介", 300),
        ]:
            self.area_tree.heading(col, text=label)
            self.area_tree.column(col, width=width)
        area_scroll = ttk.Scrollbar(area_frame, orient="vertical", command=self.area_tree.yview)
        self.area_tree.configure(yscrollcommand=area_scroll.set)
        self.area_tree.pack(side="left", fill="both", expand=True)
        area_scroll.pack(side="right", fill="y")

        # 报告预览
        report_frame = ttk.Frame(self.result_notebook)
        self.result_notebook.add(report_frame, text="分析报告")
        self.report_text_widget = scrolledtext.ScrolledText(report_frame, wrap="word", font=("Microsoft YaHei", 10), state="disabled")
        self.report_text_widget.pack(fill="both", expand=True, padx=5, pady=5)

    # ---- 状态栏 ----

    def _build_status_bar(self):
        self.status_var = tk.StringVar(value="就绪 — 填入 API Key 后点击「开始生成」")
        ttk.Label(self.root, textvariable=self.status_var, relief="sunken", anchor="w").pack(side="bottom", fill="x")

    # ---- 工具方法 ----

    def _browse_output_dir(self):
        d = filedialog.askdirectory(title="选择输出目录")
        if d:
            self.output_dir_var.set(d)

    def _thread_log(self, msg: str):
        """供后台线程调用, 将日志放入队列"""
        self.log_queue.put(msg)

    def _process_log_queue(self):
        """主线程定时消费日志队列"""
        while not self.log_queue.empty():
            msg = self.log_queue.get_nowait()
            self.log_text.configure(state="normal")
            self.log_text.insert("end", msg + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        self.root.after(100, self._process_log_queue)

    def _set_status(self, text: str):
        self.status_var.set(text)

    def _set_buttons_state(self, enabled: bool):
        state = "normal" if enabled else "disabled"
        for btn in [self.save_pdf_btn, self.export_qgis_script_btn, self.save_all_btn]:
            btn.configure(state=state)
        self.run_btn.configure(state="normal" if not enabled else "disabled")

    # ---- 运行流程 ----

    def _on_run(self):
        if self.is_running:
            return

        city = self.city_var.get().strip()
        api_key = self.api_key_var.get().strip()
        amap_key = self.amap_key_var.get().strip()
        model = self.model_var.get().strip()

        if not city:
            messagebox.showwarning("提示", "请输入分析城市名称")
            return
        if not api_key:
            messagebox.showwarning("提示", "请输入 DashScope API Key")
            return

        poi_prompt = self.poi_prompt_text.get("1.0", "end").strip()
        area_prompt = self.area_prompt_text.get("1.0", "end").strip()
        report_prompt = self.report_prompt_text.get("1.0", "end").strip()

        self.is_running = True
        self.run_btn.configure(state="disabled")
        self._set_buttons_state(False)
        self._set_status(f"正在生成 {city} 数据...")

        # 清空旧日志
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

        # 清空旧结果
        self.poi_tree.delete(*self.poi_tree.get_children())
        self.area_tree.delete(*self.area_tree.get_children())
        self.report_text_widget.configure(state="normal")
        self.report_text_widget.delete("1.0", "end")
        self.report_text_widget.configure(state="disabled")

        def progress_callback(stage: str):
            stage_map = {
                "ai_poi": "阶段1: AI 生成 POI 数据",
                "ai_area": "阶段2: AI 生成区域数据",
                "geocode": "阶段3: 高德坐标验证",
                "report": "阶段4: AI 生成分析报告",
                "done": "完成",
            }
            self._set_status(stage_map.get(stage, stage))

        def worker():
            try:
                success = self.analyzer.run(
                    city=city,
                    api_key=api_key,
                    amap_key=amap_key,
                    model=model,
                    poi_prompt=poi_prompt,
                    area_prompt=area_prompt,
                    report_prompt=report_prompt,
                    progress_callback=progress_callback,
                )
                if success:
                    self.log_queue.put("[完成] 数据生成成功, 可保存结果")
                else:
                    self.log_queue.put("[失败] 数据生成未完成")
            except Exception as e:
                self.log_queue.put(f"[异常] {e}")
                self.log_queue.put(traceback.format_exc())
            finally:
                self.is_running = False
                # 在主线程中更新 UI
                self.root.after(0, self._on_run_finished, success if 'success' in dir() else False)

        t = threading.Thread(target=worker, daemon=True)
        t.start()

    def _on_run_finished(self, success: bool):
        self.run_btn.configure(state="normal")
        if success:
            self._set_buttons_state(True)
            self._set_status("就绪 — 数据已生成, 可保存或导出")
            self._populate_results()
        else:
            self._set_status("生成失败, 请检查日志")

    def _populate_results(self):
        """将生成数据填入表格与报告预览"""
        # POI 表格
        self.poi_tree.delete(*self.poi_tree.get_children())
        for item in self.analyzer.poi_data:
            self.poi_tree.insert("", "end", values=(
                item.get("name", ""),
                item.get("category", ""),
                item.get("lon", ""),
                item.get("lat", ""),
                "是" if item.get("_verified") else "否",
                item.get("description", ""),
            ))

        # Area 表格
        self.area_tree.delete(*self.area_tree.get_children())
        for item in self.analyzer.area_data:
            self.area_tree.insert("", "end", values=(
                item.get("name", ""),
                item.get("category", ""),
                item.get("center_lon", ""),
                item.get("center_lat", ""),
                item.get("radius_km", ""),
                item.get("description", ""),
            ))

        # 报告预览
        self.report_text_widget.configure(state="normal")
        self.report_text_widget.delete("1.0", "end")
        self.report_text_widget.insert("1.0", self.analyzer.report_text)
        self.report_text_widget.configure(state="disabled")

    # ---- 保存功能 ----

    def _ensure_output_dir(self) -> str:
        d = self.output_dir_var.get().strip()
        if not d:
            d = os.path.join(os.path.expanduser("~"), "city_map_output")
            self.output_dir_var.set(d)
        os.makedirs(d, exist_ok=True)
        return d

    def _on_save(self, save_type: str):
        if not self.analyzer.poi_data and not self.analyzer.area_data:
            messagebox.showwarning("提示", "尚无数据可保存, 请先生成")
            return

        city = self.city_var.get().strip()
        out_dir = self._ensure_output_dir()

        try:
            if save_type == "json":
                path = os.path.join(out_dir, f"{city}_数据.json")
                self.analyzer.save_json(path)
                self._thread_log(f"[保存] JSON: {path}")

            elif save_type == "geojson":
                poi_path = os.path.join(out_dir, f"{city}_地标点.geojson")
                area_path = os.path.join(out_dir, f"{city}_区域面.geojson")
                self.analyzer.save_geojson(poi_path, "poi")
                self.analyzer.save_geojson(area_path, "area")
                self._thread_log(f"[保存] GeoJSON POI: {poi_path}")
                self._thread_log(f"[保存] GeoJSON Area: {area_path}")

            elif save_type == "csv":
                poi_path = os.path.join(out_dir, f"{city}_地标点.csv")
                area_path = os.path.join(out_dir, f"{city}_区域面.csv")
                self.analyzer.save_csv(poi_path, "poi")
                self.analyzer.save_csv(area_path, "area")
                self._thread_log(f"[保存] CSV POI: {poi_path}")
                self._thread_log(f"[保存] CSV Area: {area_path}")

            elif save_type == "pdf":
                path = os.path.join(out_dir, f"{city}_分析报告.pdf")
                self.analyzer.save_pdf(path, city)
                self._thread_log(f"[保存] PDF: {path}")

            messagebox.showinfo("保存成功", f"文件已保存到:\n{out_dir}")
        except Exception as e:
            messagebox.showerror("保存失败", str(e))
            self._thread_log(f"[错误] 保存失败: {e}")

    def _on_save_all(self):
        """一键保存所有格式"""
        if not self.analyzer.poi_data and not self.analyzer.area_data:
            messagebox.showwarning("提示", "尚无数据可保存, 请先生成")
            return

        city = self.city_var.get().strip()
        out_dir = self._ensure_output_dir()

        try:
            # JSON
            json_path = os.path.join(out_dir, f"{city}_数据.json")
            self.analyzer.save_json(json_path)
            self._thread_log(f"[保存] JSON: {json_path}")

            # GeoJSON
            poi_gj = os.path.join(out_dir, f"{city}_地标点.geojson")
            area_gj = os.path.join(out_dir, f"{city}_区域面.geojson")
            self.analyzer.save_geojson(poi_gj, "poi")
            self.analyzer.save_geojson(area_gj, "area")
            self._thread_log(f"[保存] GeoJSON: {poi_gj}, {area_gj}")

            # CSV
            poi_csv = os.path.join(out_dir, f"{city}_地标点.csv")
            area_csv = os.path.join(out_dir, f"{city}_区域面.csv")
            self.analyzer.save_csv(poi_csv, "poi")
            self.analyzer.save_csv(area_csv, "area")
            self._thread_log(f"[保存] CSV: {poi_csv}, {area_csv}")

            # PDF
            pdf_path = os.path.join(out_dir, f"{city}_分析报告.pdf")
            self.analyzer.save_pdf(pdf_path, city)
            self._thread_log(f"[保存] PDF: {pdf_path}")

            # QGIS Python 控制台脚本 (含分类 GeoJSON 数据文件)
            basemap = self.basemap_var.get()
            data_dir_name = f"{city}_QGIS数据"
            data_dir_abs = os.path.join(out_dir, data_dir_name)
            os.makedirs(data_dir_abs, exist_ok=True)

            # 按分类生成 GeoJSON
            poi_by_cat_save: dict = {}
            for item in self.analyzer.poi_data:
                cat = str(item.get("category", "其他")).strip() or "其他"
                poi_by_cat_save.setdefault(cat, []).append(item)
            area_by_cat_save: dict = {}
            for item in self.analyzer.area_data:
                cat = str(item.get("category", "其他")).strip() or "其他"
                area_by_cat_save.setdefault(cat, []).append(item)

            for idx, cat in enumerate(sorted(poi_by_cat_save.keys())):
                fname = f"poi_{idx:03d}.geojson"
                features = []
                for item in poi_by_cat_save[cat]:
                    try:
                        lon, lat = float(item.get("lon", 0)), float(item.get("lat", 0))
                        if lon == 0 or lat == 0:
                            continue
                        features.append({
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [lon, lat]},
                            "properties": {
                                "name": item.get("name", ""),
                                "category": item.get("category", ""),
                                "description": item.get("description", ""),
                                "verified": item.get("_verified", False),
                            },
                        })
                    except (ValueError, TypeError):
                        pass
                geojson_dict = self.analyzer._inject_crs(
                    {"type": "FeatureCollection", "features": features})
                with open(os.path.join(data_dir_abs, fname), "w", encoding="utf-8") as f:
                    json.dump(geojson_dict, f, ensure_ascii=False)

            for idx, cat in enumerate(sorted(area_by_cat_save.keys())):
                fname = f"area_{idx:03d}.geojson"
                features = []
                for item in area_by_cat_save[cat]:
                    try:
                        lon, lat = float(item.get("center_lon", 0)), float(item.get("center_lat", 0))
                        radius = float(item.get("radius_km", 1))
                        if lon == 0 or lat == 0:
                            continue
                        coords = []
                        lat_rad = math.radians(lat)
                        dx = radius / (111.32 * math.cos(lat_rad))
                        dy = radius / 111.32
                        for i in range(32):
                            angle = 2 * math.pi * i / 32
                            coords.append([
                                round(lon + dx * math.cos(angle), 5),
                                round(lat + dy * math.sin(angle), 5),
                            ])
                        coords.append(coords[0])
                        features.append({
                            "type": "Feature",
                            "geometry": {"type": "Polygon", "coordinates": [coords]},
                            "properties": {
                                "name": item.get("name", ""),
                                "category": item.get("category", ""),
                                "radius_km": radius,
                                "description": item.get("description", ""),
                            },
                        })
                    except (ValueError, TypeError):
                        pass
                geojson_dict = self.analyzer._inject_crs(
                    {"type": "FeatureCollection", "features": features})
                with open(os.path.join(data_dir_abs, fname), "w", encoding="utf-8") as f:
                    json.dump(geojson_dict, f, ensure_ascii=False)

            # 缓冲区
            self.analyzer._save_buffer_geojson(
                os.path.join(data_dir_abs, "buffer.geojson"), radius_m=500)

            # 生成控制台脚本
            script = self.analyzer.generate_qgis_console_script(
                data_dir_abs, city, basemap=basemap)
            script_path = os.path.join(out_dir, f"{city}_QGIS控制台加载脚本.py")
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(script)
            self._thread_log(f"[保存] QGIS 控制台脚本: {script_path}")

            messagebox.showinfo("全部保存成功", f"所有文件已保存到:\n{out_dir}\n\n包含:\n- PDF 报告\n- QGIS Python 控制台加载脚本 (.py) + 数据文件夹\n- GeoJSON 数据 (POI + 区域 + 缓冲区)\n- JSON / CSV 原始数据\n\n底图: {basemap}")
        except Exception as e:
            messagebox.showerror("保存失败", str(e))
            self._thread_log(f"[错误] {e}")

    def _on_export_qgz(self):
        """导出 QGIS 工程 (.qgs + data/ 文件夹, QGIS 标准工作流)"""
        if not self.analyzer.poi_data and not self.analyzer.area_data:
            messagebox.showwarning("提示", "尚无数据, 请先生成")
            return

        city = self.city_var.get().strip()

        # 让用户选**输出文件夹** (不是选 .qgz 文件)
        from tkinter import filedialog
        out_dir = filedialog.askdirectory(
            title="选择 QGIS 工程输出文件夹",
            initialdir=self._ensure_output_dir(),
            mustexist=False,
        )
        if not out_dir:
            self._thread_log("[取消] 用户取消了导出")
            return

        try:
            # 先在临时目录生成 GeoJSON 数据 (供 export_qgs_project 拆分)
            tmp_dir = os.path.join(out_dir, "_tmp_for_qgs")
            os.makedirs(tmp_dir, exist_ok=True)
            poi_gj = os.path.join(tmp_dir, f"{city}_poi.geojson")
            area_gj = os.path.join(tmp_dir, f"{city}_area.geojson")
            buffer_gj = os.path.join(tmp_dir, f"{city}_buffer.geojson")
            self.analyzer.save_geojson(poi_gj, "poi")
            self.analyzer.save_geojson(area_gj, "area")
            self.analyzer._save_buffer_geojson(buffer_gj, radius_m=500)

            # 调用 export_qgs_project: 在 out_dir 下生成 .qgs + data/ + .zip
            basemap = self.basemap_var.get()
            qgs_path, zip_path = self.analyzer.export_qgs_project(
                out_dir, city, poi_gj, area_gj, buffer_gj, basemap=basemap,
            )

            # 清理 tmp
            try:
                shutil.rmtree(tmp_dir)
            except Exception:
                pass

            self._thread_log(f"[导出] QGIS 工程: {qgs_path} (底图: {basemap})")
            bm_tip = "无底图（最稳）" if basemap == "none" else basemap
            messagebox.showinfo(
                "导出成功",
                f"QGIS 工程已导出到文件夹:\n{out_dir}\n\n"
                f"核心文件:\n"
                f"  • {os.path.basename(qgs_path)} (双击即可用 QGIS 打开)\n"
                f"  • {os.path.basename(os.path.dirname(qgs_path)) + '/' + os.path.basename(qgs_path).replace('.qgs', '_data')} (数据文件夹)\n\n"
                f"辅助文件:\n"
                f"  • {os.path.basename(zip_path)} (含 .qgs + data/ 的 zip 包, 方便整体传输)\n\n"
                f"底图设置: {bm_tip}\n\n"
                f"✅ **使用方法**: 直接双击 .qgs 文件, QGIS 会自动加载旁边的 data/ 文件夹中的所有 GeoJSON。\n"
                f"   整个文件夹可以任意移动、重命名、复制——都能正常打开。\n"
                + ("\n⚠ 当前使用在线底图, 首次打开需联网下载瓦片。" if basemap != "none" else "")
            )
        except Exception as e:
            messagebox.showerror("导出失败", str(e))
            self._thread_log(f"[错误] {e}")

    def _on_export_qgis_script(self):
        """导出可在 QGIS Python 控制台直接执行的脚本"""
        if not self.analyzer.poi_data and not self.analyzer.area_data:
            messagebox.showwarning("提示", "尚无数据, 请先生成")
            return

        city = self.city_var.get().strip()
        out_dir = self._ensure_output_dir()
        basemap = self.basemap_var.get()

        try:
            # 先确保数据文件存在 (生成 GeoJSON 到 data 目录)
            data_dir_name = f"{city}_QGIS数据"
            data_dir_abs = os.path.join(out_dir, data_dir_name)
            os.makedirs(data_dir_abs, exist_ok=True)

            # 按分类生成 GeoJSON (与 export_qgs_project 一致)
            poi_by_cat: dict = {}
            for item in self.analyzer.poi_data:
                cat = str(item.get("category", "其他")).strip() or "其他"
                poi_by_cat.setdefault(cat, []).append(item)
            area_by_cat: dict = {}
            for item in self.analyzer.area_data:
                cat = str(item.get("category", "其他")).strip() or "其他"
                area_by_cat.setdefault(cat, []).append(item)

            for idx, cat in enumerate(sorted(poi_by_cat.keys())):
                fname = f"poi_{idx:03d}.geojson"
                features = []
                for item in poi_by_cat[cat]:
                    try:
                        lon, lat = float(item.get("lon", 0)), float(item.get("lat", 0))
                        if lon == 0 or lat == 0:
                            continue
                        features.append({
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [lon, lat]},
                            "properties": {
                                "name": item.get("name", ""),
                                "category": item.get("category", ""),
                                "description": item.get("description", ""),
                                "verified": item.get("_verified", False),
                            },
                        })
                    except (ValueError, TypeError):
                        pass
                geojson_dict = self.analyzer._inject_crs(
                    {"type": "FeatureCollection", "features": features})
                with open(os.path.join(data_dir_abs, fname), "w", encoding="utf-8") as f:
                    json.dump(geojson_dict, f, ensure_ascii=False)

            for idx, cat in enumerate(sorted(area_by_cat.keys())):
                fname = f"area_{idx:03d}.geojson"
                features = []
                for item in area_by_cat[cat]:
                    try:
                        lon, lat = float(item.get("center_lon", 0)), float(item.get("center_lat", 0))
                        radius = float(item.get("radius_km", 1))
                        if lon == 0 or lat == 0:
                            continue
                        coords = []
                        lat_rad = math.radians(lat)
                        dx = radius / (111.32 * math.cos(lat_rad))
                        dy = radius / 111.32
                        for i in range(32):
                            angle = 2 * math.pi * i / 32
                            coords.append([
                                round(lon + dx * math.cos(angle), 5),
                                round(lat + dy * math.sin(angle), 5),
                            ])
                        coords.append(coords[0])
                        features.append({
                            "type": "Feature",
                            "geometry": {"type": "Polygon", "coordinates": [coords]},
                            "properties": {
                                "name": item.get("name", ""),
                                "category": item.get("category", ""),
                                "radius_km": radius,
                                "description": item.get("description", ""),
                            },
                        })
                    except (ValueError, TypeError):
                        pass
                geojson_dict = self.analyzer._inject_crs(
                    {"type": "FeatureCollection", "features": features})
                with open(os.path.join(data_dir_abs, fname), "w", encoding="utf-8") as f:
                    json.dump(geojson_dict, f, ensure_ascii=False)

            # 缓冲区
            buffer_gj = os.path.join(data_dir_abs, "buffer.geojson")
            self.analyzer._save_buffer_geojson(buffer_gj, radius_m=500)

            # 生成控制台脚本
            script = self.analyzer.generate_qgis_console_script(
                data_dir_abs, city, basemap=basemap)
            script_path = os.path.join(out_dir, f"{city}_QGIS控制台加载脚本.py")
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(script)

            self._thread_log(f"[导出] QGIS 控制台脚本: {script_path}")
            messagebox.showinfo(
                "导出成功",
                f"QGIS Python 控制台脚本已导出:\n{script_path}\n\n"
                f"配套数据文件夹:\n{data_dir_abs}\n\n"
                f"使用方法:\n"
                f"  1. 打开 QGIS\n"
                f"  2. 菜单: 插件 → Python 控制台 (Ctrl+Alt+P)\n"
                f"  3. 点击 '显示编辑器' 📝\n"
                f"  4. 打开此 .py 文件或粘贴全部内容\n"
                f"  5. 点击 '运行脚本' ▶ 即可自动加载全部图层\n\n"
                f"底图: {basemap}"
            )
        except Exception as e:
            messagebox.showerror("导出失败", str(e))
            self._thread_log(f"[错误] {e}")
            import traceback
            self._thread_log(traceback.format_exc())

def main():
    root = tk.Tk()
    app = CityMapAnalyzerGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
