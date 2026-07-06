# document-governance-skill

## 作用
清洗、去重、版本识别、低质量识别。

## 阶段
v0.5a P0

## 输入
- file_inventory.json（含 hash）
- parsed/pages/ 解析文本

## 处理逻辑
1. 基于 SHA256 hash 做精确去重
2. 基于文件名编辑距离检测疑似版本（如"报告_v1.pdf" vs "报告_v2.pdf"）
3. 标记低质量文件（空文件、解析失败、乱码、扫描件）
4. 生成清洗建议清单

## 输出去重规则
- 完全重复：保留一份，其余标记为 duplicate
- 疑似版本：标记为 possible_version，需人工确认
- 低质量：标记为 low_quality，暂不入库

## 工具
- detect_duplicates.py

## 提示词要点
- 去重不删除文件，只标记
- 版本关系不确定时，不自动判断，进入人工确认
