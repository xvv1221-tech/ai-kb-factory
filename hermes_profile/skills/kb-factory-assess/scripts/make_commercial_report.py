#!/usr/bin/env python3
"""制造业商业化诊断报告生成器 — 按 kb-factory-assess skill 格式规范

用途：生成「AI知识库工厂_制造业商业化差距诊断报告」.docx
用法：~/.hermes/hermes-agent/venv/bin/python scripts/make_commercial_report.py

格式规范：
  - 表头蓝底 D9E2F3
  - P0 阻断行红底 FFC7CE
  - 严重行黄底 FFEB9C
  - 正文 微软雅黑 11pt
  - 标题 微软雅黑 逐级加粗
"""

import os, subprocess
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT


def set_cell_bg(cell, color):
    """设置单元格背景色"""
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shading = OxmlElement('w:shd')
    shading.set(qn('w:fill'), color)
    shading.set(qn('w:val'), 'clear')
    tcPr.append(shading)


def add_styled_table(doc, headers, rows):
    """标准表格：表头蓝底，P0 阻断行红底，严重行黄底"""
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = 'Table Grid'
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = h
        set_cell_bg(cell, 'D9E2F3')
        for p in cell.paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(10)
                r.font.name = '微软雅黑'

    for ri, row in enumerate(rows):
        for ci, val in enumerate(row):
            cell = table.rows[ri + 1].cells[ci]
            cell.text = str(val)
            for p in cell.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(10)
                    r.font.name = '微软雅黑'

        col2 = str(row[1]) if len(row) > 1 else ''
        col3 = str(row[2]) if len(row) > 2 else ''

        if '🔴' in col2 or '🔴' in col3:
            for ci in range(len(headers)):
                set_cell_bg(table.rows[ri + 1].cells[ci], 'FFC7CE')
        elif '🟡' in col2 or '🟡' in col3:
            for ci in range(len(headers)):
                set_cell_bg(table.rows[ri + 1].cells[ci], 'FFEB9C')

    return table


def build_report(output_path=None):
    doc = Document()
    style = doc.styles['Normal']
    style.font.name = '微软雅黑'
    style.font.size = Pt(11)
    style.paragraph_format.space_after = Pt(6)

    # ═══ COVER ═══
    for _ in range(6):
        doc.add_paragraph()

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run('AI 知识库工厂')
    run.font.size = Pt(28)
    run.bold = True
    run.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)
    run.font.name = '微软雅黑'

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = sub.add_run('制造业商业化差距诊断报告')
    run.font.size = Pt(20)
    run.font.color.rgb = RGBColor(0x2E, 0x75, 0xB6)
    run.font.name = '微软雅黑'

    doc.add_paragraph()
    ver = doc.add_paragraph()
    ver.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = ver.add_run('v0.5b → v0.6 商业化路线图')
    r.font.size = Pt(12)
    r.font.name = '微软雅黑'
    r.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    date = doc.add_paragraph()
    date.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = date.add_run('2026 年 7 月')
    r.font.size = Pt(12)
    r.font.name = '微软雅黑'
    r.font.color.rgb = RGBColor(0x99, 0x99, 0x99)

    doc.add_page_break()

    # ═══ 1 ═══
    doc.add_heading('1  结论摘要', level=1)
    doc.add_paragraph(
        'AI 知识库工厂 v0.5b 已完成技术核心验证。在索密克汽车零部件 2,394 文件真实项目中，'
        'Hermes Agent + 27 工具链 + Stage Contract 体系、Agentic RAG、双索引检索、Safety Gate、'
        '自动化评测体系六项核心技术全部跑通，无可退回的技术债务。'
    )
    doc.add_paragraph(
        '但从制造业商业化产品角度看，当前仍是一个「工程师可用的工具链」，离「质量经理能操作的商业产品」'
        '差了四层：数据吞吐层（P0，生死线）、产品形态层（P1）、行业深度层（P1）、商业闭环层（P2）。'
    )
    doc.add_paragraph('核心结论：技术架构冻住不动，四层加皮。')

    add_styled_table(doc,
        ['组件', '状态', '动作'],
        [
            ['Hermes Agent + 27 工具链', '✅ 冻结', '不动'],
            ['Stage Contract + Checklist', '✅ 冻结', '不动'],
            ['FTS + Vector 双索引', '✅ 冻结', '不动'],
            ['Agentic RAG', '✅ 冻结', '不动'],
            ['Safety Gate', '✅ 冻结', '不动'],
            ['自动化评测体系', '✅ 冻结', '不动'],
            ['OCR 管线', '🔴 缺失', 'P0 新增'],
            ['CAD/DWG 解析', '🔴 缺失', 'P0 新增'],
            ['Web 界面', '🔴 缺失', 'P1 新增'],
            ['本地模型部署', '🔴 缺失', 'P1 新增'],
            ['制造业分类模板', '🟡 无', 'P1 扩充'],
            ['权限 + 审计', '🔴 缺失', 'P2 新增'],
        ]
    )

    doc.add_page_break()

    # ═══ 2 ═══
    doc.add_heading('2  技术架构结论：冻结，只加不动', level=1)
    doc.add_heading('2.1  核心组件状态', level=2)
    doc.add_paragraph(
        'v0.5b 的技术核心在索密克 2,394 文件真实项目中完成全链路验证。'
        '以下是冻结清单——这些组件不需要任何架构改动，只需要在现有扩展点上加行业内容。'
    )

    add_styled_table(doc,
        ['组件', 'v0.5b 验证状态', '架构结论', '可扩展方向'],
        [
            ['Hermes Agent\n(kb_engineer)', '建库 + Agentic RAG\n全流程跑通', '冻住', '—'],
            ['27 工具链', 'scan→parse→govern\n→chunk→index→eval\n全链路', '冻住',
             '加 ocr_extract.py\ncad_extract.py\nextract_structured.py\n挂现有管线'],
            ['Stage Contract', '8 个 Stage 契约\n+ verify_stage_outputs', '冻住',
             '新增 Stage 3.6 (OCR)\n和 Stage 3.7 (CAD)'],
            ['FTS5 + Vector\n双索引', '中文 FTS5 绕过\nngram 直接 query', '冻住', '—'],
            ['Agentic RAG', '查询分解→多轮检索\n→generate_answers\n→verify_answer_evidence', '冻住', '—'],
            ['Safety Gate', '9,451 敏感命中\n18 文件阻断', '冻住', '—'],
            ['评测体系', '14 维度 × 100 题\nrecall/citation/evidence', '冻住',
             '加制造业专项评测集'],
            ['Ontology\n(taxonomy.yaml)', '8 类别通用体系', '冻住',
             '加制造业条目\nAPQP/FMEA/PPAP/工艺卡/BOM'],
            ['LLM Wiki', 'wiki_seed 生成\n导航 + 原始文件溯源', '冻住',
             '加 extract_structured\n产零件号/版本/材质三元组'],
        ]
    )

    doc.add_heading('2.2  架构产品化原则', level=2)
    doc.add_paragraph(
        '绝对不要犯之前的错误——把 Agent 替换为 CLI 或 Pipeline Runner。'
        'Hermes Agent 是产品的入口和大脑，底层工具链是执行层。'
        '去掉 Agent 就是退化为传统 RAG，丢掉核心壁垒。'
    )
    doc.add_paragraph(
        '正确的扩展方式：新能力通过新的 CLI 工具接入，在 Stage 中注册新的 Stage Contract，'
        'Agent 继续按 Checklist 推进。全部是加插件、加模板、加条目。'
        '没有 destructive change。'
    )

    doc.add_page_break()

    # ═══ 3 ═══
    doc.add_heading('3  商业化四层差距', level=1)

    doc.add_heading('3.1  第一层：数据吞吐（P0 — 生死线）', level=2)
    doc.add_paragraph(
        '索密克实测：2,394 文件，仅 453 可治理 = 19% 治理率。'
        '68% 的文件因为 OCR 管线缺失被跳过。'
        '制造业客户的文档库 60-80% 是图纸、扫描件、老格式文件。'
        '19% 治理率意味着客户 100 份文档进去，81 份是黑的。没人会为此付费。'
    )

    add_styled_table(doc,
        ['缺失能力', '影响文件数', '严重度', '具体说明'],
        [
            ['OCR 管线\n(PaddleOCR)', '1,628 文件 (68%)', '🔴 阻断',
             '扫描件 PDF / 图片 PDF\nPaddleOCR 已验证 2.4s/页\nSiliconFlow 免费额度可用'],
            ['CAD/DWG 解析', '所有 .dwg\n(当前不支持)', '🔴 阻断',
             '制造业图纸核心格式\n需提取图框标题栏、技术要求文本'],
            ['.doc 老格式', '96 文件', '🟡 严重',
             'LibreOffice headless 转换方案\n需加入解析器集成'],
            ['加密 PDF', '部分文件', '🟡 中等',
             '需增加判断逻辑\n记录到 review 队列'],
        ]
    )

    doc.add_paragraph('预估效果：OCR + CAD + .doc 补齐后，治理率可从 19% 提升到 60-80%。')

    doc.add_heading('3.2  第二层：产品形态（P1 — 可交付性）', level=2)
    doc.add_paragraph(
        '当前交付方式：开发者装 Hermes → 加载 profile → 配 API key → 对话建库。'
        '质量经理、工艺工程师不可能用命令行。这是 PoC 级交付，不是产品。'
    )

    add_styled_table(doc,
        ['缺失项', '严重度', '为什么致命'],
        [
            ['Web 界面', '🔴 阻断',
             '非技术人员唯一的交互入口\n需要：文件上传→建库进度→问答→历史记录'],
            ['本地模型部署方案', '🔴 阻断',
             '制造业数据不出内网是刚需\n需支持 Ollama/Qwen 本地模型'],
            ['独立安装包', '🟡 严重',
             'Docker Compose 一键部署\n或 OVA 虚拟机镜像'],
            ['多租户/工作区隔离', '🟡 中等',
             '不同部门独立知识库\n需产品化管理界面'],
            ['增量更新', '🟡 中等',
             '新文件来→只处理新增\n制造业每天产生新文件'],
        ]
    )

    doc.add_heading('3.3  第三层：行业深度（P1 — 竞争壁垒）', level=2)
    doc.add_paragraph(
        '当前是通用知识库，8 个类别，没有任何制造业定制。'
        '这层做深了才是护城河——通用 RAG 产品做不了 APQP 文档的结构化提取。'
    )

    add_styled_table(doc,
        ['能力', '目标', '复杂度'],
        [
            ['APQP/FMEA/PPAP 文档专用检索模板', '按阶段/工序/失效模式结构化检索', '中'],
            ['零件号/版本号/BOM 结构化提取', '「这个零件属于哪个总成」', '高'],
            ['IATF 16949 条款自动对照', '「8.3.3 要求的输入有哪些」', '中'],
            ['多版本图纸对比', '「第三版和第四版改了什么」', '高'],
            ['知识过期管理', '旧版标准被替代后自动标记', '低'],
            ['质量报告异常模式识别', '「同一零件最近3次检测某项指标持续恶化」', '高'],
        ]
    )

    doc.add_heading('3.4  第四层：商业闭环（P2 — 可销售性）', level=2)
    doc.add_paragraph('当前完全未定义的状态：怎么报价？怎么售后？怎么证明价值？')

    add_styled_table(doc,
        ['维度', '缺失状态', '需要补什么'],
        [
            ['定价模型', '零定义', '基础版+增值模块\n制造业对标：SaaS 5-10 万/年'],
            ['售后流程', '零定义', '标准话术 + OCR 增值服务包'],
            ['价值度量', '说技术指标', '客户关心「省多少工时/减多少质量事故」'],
            ['数据安全合规', '仅有敏感扫描', 'IATF 16949 合规声明\n数据不出内网证明'],
            ['交付验收标准', '只有技术指标', '客户可理解的验收清单'],
        ]
    )

    doc.add_page_break()

    # ═══ 4 ═══
    doc.add_heading('4  优先级路线图', level=1)
    doc.add_paragraph('按制造业客户购买逻辑排列。每层解锁后才有资格进入下一层。')

    add_styled_table(doc,
        ['优先级', '层', '关键任务', '目标指标', '预估工期'],
        [
            ['P0\n立即', '数据吞吐',
             '① 集成 PaddleOCR 管线\n② .dwg 文字提取\n③ .doc → .docx 转换\n④ 新增 Stage 3.6 (OCR)\n   和 Stage 3.7 (CAD)',
             '治理率 19% → 60%+\n被跳过文件 1,628 → < 500', '3-4 周'],
            ['P1\n本季度', '产品形态\n+ 行业深度',
             '① Web 前端\n② Docker 部署 + 本地模型\n③ taxonomy 扩充 15 类别\n④ APQP/FMEA/PPAP 模板\n⑤ IATF 16949 条款映射',
             '非技术人员可独立建库\n数据不出内网\nP0 问题全部消除', '6-8 周'],
            ['P2\n下季度', '商业闭环\n+ 深度壁垒',
             '① 权限体系 (RBAC)\n② 审计日志\n③ 增量更新\n④ BOM 结构化提取\n⑤ 知识过期管理\n⑥ 定价方案 + ROI 计算器',
             '可售卖给第一家客户\n完成一次完整交付闭环', '8-10 周'],
        ]
    )

    doc.add_page_break()

    # ═══ 5 ═══
    doc.add_heading('5  附录：索密克实测数据', level=1)

    doc.add_heading('5.1  2394 文件治理链', level=2)
    add_styled_table(doc,
        ['阶段', '输入', '输出', '关键数据'],
        [
            ['扫描', '2,394 文件', '2,106 支持 + 288 不支持', '不支持：.png/.jpg/.zip/.db/.dwg'],
            ['解析', '2,106 文件', '2,099 成功 + 685 失败', '.doc 格式、加密 PDF、纯扫描件'],
            ['敏感扫描', '2,099 文件', '9,451 命中 / 18 阻断', '5,595 个身份证号 (59%)'],
            ['AI 治理', '2,081 可用', '453 已治理', '1,628 需 OCR\n治理率 18.9%'],
            ['分类结果', '453 文件', '8 个类别', '项目资料 240 / 产品资料 120 / 标准规范 81'],
        ]
    )

    doc.add_heading('5.2  成本实测', level=2)
    add_styled_table(doc,
        ['项目', '预估值', '实际值'],
        [
            ['LLM 调用次数', '2,106', '490'],
            ['治理成本', '~$0.42', '~$0.10'],
            ['向量嵌入', '—', '~$0 (免费额度)'],
            ['总计', '—', '~$0.15'],
            ['治理速率', '预期 38/min', '实际 9/min'],
        ]
    )

    doc.add_heading('5.3  Embedding 提供商验证', level=2)
    add_styled_table(doc,
        ['提供商', '模型', '结果', '说明'],
        [
            ['DeepSeek', 'deepseek-embedding', '❌ HTTP 400', '无可用 API'],
            ['OpenAI', 'text-embedding-3-small', '❌ HTTP 401', '需付费 key'],
            ['SiliconFlow', 'Qwen3-VL-Embedding-8B', '✅ 成功', '4,096 维 / 免费额度'],
        ]
    )

    doc.add_heading('5.4  评测体系', level=2)
    doc.add_paragraph('已建成 14 维度评测体系。v0.5b demo package：46 题，33 approved / 13 refused，通过率 71.7%。')

    if output_path is None:
        output_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            '..', '..', '..', 'docs', 'reports',
            'AI知识库工厂_制造业商业化差距诊断报告.docx'
        )
    output_path = os.path.abspath(output_path)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    doc.save(output_path)

    if os.path.exists(output_path):
        size = os.path.getsize(output_path)
        print(f'✅ Saved: {output_path}')
        print(f'   Size: {size:,} bytes')
        subprocess.run(['open', output_path])
        print('   Opened in Word')
        return output_path
    else:
        print('❌ FILE NOT CREATED')
        return None


if __name__ == '__main__':
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else None
    build_report(out)
