# City Map Analyzer — AI驱动的城市空间分析工具

> 基于通义千问大模型 + 高德地图API，一键生成城市POI数据、专业GIS空间分析报告初稿和QGIS可加载工程。

[![Python](https://img.shields.io/badge/Python-3.8+-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![QGIS](https://img.shields.io/badge/QGIS-3.x-orange.svg)](https://qgis.org/)

![QGIS效果图](docs/screenshots/qgis-overview.png)

*上图：以盐城为例，QGIS中加载的全域POI、功能区域、500米步行缓冲区与Esri卫星底图*

---

## 功能特性

### 核心功能
- **AI生成城市POI**：输入城市名，大模型自动生成地标兴趣点（含分类、描述）
- **高德坐标获取（三级回退）**：优先POI搜索API获取实际坐标，未命中时回退到地理编码API，仍未命中则保留AI估算坐标并标注来源；GCJ-02自动转WGS-84，QGIS中无偏移
- **智能POI匹配**：多维度评分算法（名称相似度+行政层级+地名前缀），避免"盐城市行政中心"匹配到建湖县这类误匹配
- **功能区域生成**：AI生成城市功能区域（湿地保护区、CBD、文旅区等），含中心点和辐射半径
- **500米步行缓冲区分析**：自动计算POI间邻近关系、步行覆盖率、孤立点识别
- **专业GIS分析报告初稿**：大模型基于空间指标生成2500-3500字报告，含空间格局、可达性、问题诊断、策略建议
- **QGIS一键加载**：导出Python控制台脚本，在QGIS中执行即可加载全部图层（符号化+标注+卫星底图）
- **QGIS工程导出（引擎层）**：`CityAnalyzer.export_qgs_project()` 生成 `.qgs` 工程文件 + 数据目录 + zip传输包，支持完全离线（无底图）模式

### 技术亮点
| 技术点 | 说明 |
|--------|------|
| GCJ-02 → WGS-84坐标转换 | 消除高德火星坐标与QGIS之间的50~500米偏移 |
| 三级坐标获取回退 | POI搜索API → 地理编码API → AI估算坐标，层层兜底，来源可追溯 |
| HSV均匀配色 | 自动生成区分度高的分类颜色 |
| 多线程GUI | AI调用不阻塞界面，实时进度反馈 |
| 自包含QGIS脚本 | 生成的.py脚本无需额外依赖，QGIS控制台直接运行 |

---

## 安装

### 环境要求
- Python 3.8 及以上
- Windows / macOS / Linux（tkinter GUI）
- QGIS 3.x（仅用于加载导出的地图，非运行必需）

### 安装步骤

```bash
# 1. 克隆仓库
git clone https://github.com/Jpopopo/city-map.git
cd city-map

# 2. 安装依赖
pip install -r requirements.txt

# 3. （可选）如需生成PDF报告，需额外安装reportlab
pip install reportlab

# 4. 运行
python city_map_analyzer.py
```

> **关于PDF中文字体**：程序在Windows上自动使用系统自带的 `C:/Windows/Fonts/simhei.ttf`（黑体）渲染PDF中文。在macOS/Linux上若系统没有该字体，PDF中的中文可能显示异常，请自行安装中文字体或将可用字体放置到对应路径。

---

## API Key 配置

本工具需要两个API Key，均需自行申请：

### 1. 通义千问 API Key（必选）
用于生成POI数据、功能区域和分析报告。

- 申请地址：[阿里云百炼平台](https://bailian.console.aliyun.com/)
- 开通DashScope服务，获取API Key
- 支持模型：`qwen-max`（默认）、`qwen-plus`、`qwen-turbo`、`qwen-max-longcontext`、`qwen2.5-72b-instruct`、`qwen2.5-7b-instruct`
- 计费：按token计费，新用户有免费额度

### 2. 高德地图 API Key（推荐）
用于获取POI实际地理坐标。不配置则使用AI估算坐标（可能有偏差）。

- 申请地址：[高德开放平台](https://lbs.amap.com/)
- 创建应用，添加Key，服务平台选择"Web服务"
- 免费额度：每日5000次调用
- 本工具使用：POI搜索API + 地理编码API

---

## 使用说明

### 快速开始

![GUI主界面](docs/screenshots/gui-main.png)

1. **运行程序**：`python city_map_analyzer.py`
2. **填写配置**：
   - 城市名称：如"盐城"
   - 通义千问API Key：粘贴你的Key
   - 高德API Key：粘贴你的Key（可选但强烈推荐）
   - 模型选择：默认`qwen-max`
   - 输出目录：默认`~/city_map_output`，可自行修改
3. **编辑Prompt**（可选）：三个标签页分别编辑POI生成、区域生成、报告生成的提示词
4. **点击"开始生成"**：等待AI生成数据 + 高德坐标获取 + 报告生成
5. **导出成果**：
   - **生成PDF报告**：输出空间分析报告（需安装reportlab）
   - **导出QGIS控制台代码**：生成.py脚本，在QGIS中运行加载地图
   - **一键保存全部**：同时导出JSON/CSV/GeoJSON数据 + QGIS脚本 + PDF报告

### QGIS中加载地图

![QGIS市中心放大视图](docs/screenshots/qgis-zoom.png)

1. 打开QGIS
2. 菜单：**插件 → Python控制台**（或按`Ctrl+Alt+P`）
3. 在控制台中点击"显示编辑器"按钮
4. 打开生成的`{城市名}_QGIS控制台加载脚本.py`
5. 点击"运行"，全部图层（POI点、功能区域、缓冲区、卫星底图）自动加载

### 进阶：QGIS工程文件导出（引擎层）

除控制台脚本外，核心引擎还提供 `CityAnalyzer.export_qgs_project()`，输出标准QGIS工程：

```python
analyzer.export_qgs_project(
    output_dir, city,
    poi_geojson, area_geojson, buffer_geojson,
    basemap="esri",  # 'none'(完全离线) | 'amap' | 'amap_sat' | 'osm' | 'esri'
)
```

生成内容：
- `{城市名}_QGIS工程.qgs`：QGIS工程XML（双击即可打开）
- `{城市名}_QGIS工程_data/`：全部GeoJSON数据文件（工程引用相对路径，目录可整体移动）
- `{城市名}_QGIS工程.zip`：含.qgs与数据目录的传输包

> 该能力当前位于引擎层，供二次开发直接调用；图形界面默认导出的是Python控制台脚本（底图固定为Esri卫星影像）。

---

## 输出文件说明

![PDF分析报告](docs/screenshots/pdf-report.png)

*上图：自动生成的城市空间分析报告（含数据概览、空间格局、可达性分析、策略建议等）*

点击"一键保存全部"后，输出目录生成以下文件：

```
city_map_output/
├── {城市名}_数据.json               # POI + 功能区域全量数据
├── {城市名}_地标点.geojson          # POI全量（GeoJSON）
├── {城市名}_区域面.geojson          # 功能区域全量（GeoJSON）
├── {城市名}_地标点.csv              # POI表格
├── {城市名}_区域面.csv              # 功能区域表格
├── {城市名}_分析报告.pdf            # 空间分析报告初稿
├── {城市名}_QGIS控制台加载脚本.py   # QGIS Python控制台一键加载脚本
└── {城市名}_QGIS数据/               # GeoJSON矢量数据（按分类拆分）
    ├── poi_000.geojson               # POI按分类拆分(ASCII文件名)
    ├── poi_001.geojson
    ├── ...
    ├── area_000.geojson              # 功能区域按分类拆分
    ├── area_001.geojson
    ├── ...
    └── buffer.geojson                # 500米步行缓冲区
```

### QGIS脚本加载效果
- **底图**：Esri卫星影像（固定，置于最底层）
- **POI图层**：按分类分组，圆点符号+白边，名称标注（白色描边）
- **功能区域**：按分类分组，半透明填充+虚线边框
- **缓冲区**：橙色半透明500米步行覆盖区
- **初始视图**：自动缩放到城市全图范围

---

## 坐标精度说明

本工具通过三层机制保障坐标准确性：

1. **高德POI搜索API**：直接搜索地点名称获取坐标，准确率远高于地理编码API
2. **GCJ-02 → WGS-84自动转换**：高德返回的火星坐标自动转为QGIS使用的WGS-84
3. **智能匹配评分**：从名称相似度、行政层级、地名前缀三个维度选择最佳匹配结果

坐标来源标记（日志与数据中可见）：
- `amap_poi`：高德POI搜索获取（最准确）
- `amap_geo`：高德地理编码获取（次准确）
- `ai`：AI估算坐标（高德未命中或未配置高德Key时的兜底，可能有偏差）

---

## 数据与报告使用说明（重要）

- POI与功能区域骨架数据由大模型生成，坐标为"高德验证 + AI兜底"混合来源，**仅供前期调研、概念示意与报告起草参考**；
- 生成的PDF报告为AI撰写的分析**初稿**，结论与建议需人工校核数据后再引用；
- 本工具产出不替代法定规划数据、测绘成果与正式规划文本，正式使用前请以权威数据源复核。

---

## 常见问题

**Q: 为什么有些POI位置有偏移？**
A: 可能是该POI在高德数据库中未命中，使用了AI估算坐标。查看日志或数据中该POI的`_coord_source`标记，如果是`ai`说明坐标为估算值。

**Q: QGIS中底图不显示怎么办？**
A: 检查网络连接，Esri卫星影像需要联网加载瓦片。缩放或平移后等待瓦片加载即可。

**Q: 生成PDF报告报错或中文显示异常？**
A: 先确认已安装reportlab（`pip install reportlab`）。中文异常通常是因为系统缺少 `C:/Windows/Fonts/simhei.ttf`（Windows自带，macOS/Linux需自行准备中文字体）。

**Q: 生成的报告内容太简单/不符合需求？**
A: 在GUI的"报告Prompt"标签页中修改提示词，可以指定报告结构、分析重点、字数等。

**Q: 高德API调用超限怎么办？**
A: 高德免费额度为每日5000次。每个POI通常调用1次POI搜索，未命中时再调用1次地理编码。如需更多可在高德平台升级配额，或不配置高德Key使用AI估算坐标。

**Q: 可以在没有QGIS的电脑上运行吗？**
A: 可以。主程序运行不需要QGIS，只有加载导出的.py脚本或打开.qgs工程时才需要QGIS。

---

## 项目结构

```
city-map/
├── city_map_analyzer.py    # 主程序（GUI + 核心引擎）
├── requirements.txt        # Python依赖（requests；PDF需另装reportlab）
├── .gitignore              # Git忽略规则
├── LICENSE                 # MIT开源协议
├── README.md               # 本文件
└── docs/
    └── screenshots/        # 项目截图
        ├── qgis-overview.png   # QGIS全域效果图
        ├── qgis-zoom.png       # QGIS放大细节图
        ├── gui-main.png        # GUI主界面
        └── pdf-report.png      # PDF报告效果
```

### 核心模块

| 类/方法 | 功能 |
|---------|------|
| `CityAnalyzer` | 核心业务引擎（AI调用、高德坐标获取、空间分析、数据导出） |
| `CityMapAnalyzerGUI` | tkinter图形界面 |
| `call_ai()` | 通义千问API调用（OpenAI兼容接口） |
| `extract_json()` | 从AI返回文本中提取JSON数组 |
| `search_poi_location()` | 高德POI搜索（坐标获取首选） |
| `geocode_address()` | 高德地理编码（后备方案） |
| `geocode_poi_list()` / `geocode_area_list()` | POI/功能区域批量坐标获取（三级回退） |
| `_gcj02_to_wgs84()` | 火星坐标转WGS-84 |
| `_select_best_poi()` | POI智能匹配评分算法 |
| `_generate_report()` | GIS空间分析报告生成 |
| `save_pdf()` | PDF报告导出 |
| `save_json()` / `save_geojson()` / `save_csv()` | 数据导出 |
| `_save_buffer_geojson()` | 500米步行缓冲区GeoJSON生成 |
| `generate_qgis_console_script()` | QGIS控制台脚本生成 |
| `export_qgs_project()` | QGIS工程（.qgs + 数据目录 + zip）导出 |

---

## 技术栈

- **GUI**：tkinter / ttk
- **AI**：阿里云DashScope兼容API（通义千问系列模型）
- **地图**：高德开放平台（POI搜索 + 地理编码）
- **GIS**：QGIS（生成的加载脚本 / 工程文件）
- **PDF**：reportlab
- **HTTP**：requests
- **坐标转换**：GCJ-02 ↔ WGS-84 标准算法

---

## 许可证

[MIT License](LICENSE) - 可自由使用、修改、分发。

---

## 致谢

- [通义千问](https://tongyi.aliyun.com/) - 大语言模型
- [高德开放平台](https://lbs.amap.com/) - 地图地理编码服务
- [QGIS](https://qgis.org/) - 开源地理信息系统
- [Esri](https://www.esri.com/) - 卫星影像底图服务
