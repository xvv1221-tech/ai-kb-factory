# 索密克 v2 重建（进行中）

## 状态

- Workspace: `/Users/asus/Documents/ai-kb-factory-harness/kb_workspace/suomike_002`
- 源目录: `/Users/asus/Desktop/智助咨询/项目管理/2.在研项/越兴/索密克`

## 已完成阶段

| Stage | 工具 | 结果 |
|---|---|---|
| 0 | workspace_init.py | ✅ |
| 1 | sensitive_content_scan.py (prescan) | ✅ |
| 2 | scan_files.py | ✅ 2394 files |
| 3 | parse_documents.py | ✅ 2099 parsed |
| 3.5 | sensitive_content_scan.py (parsed_text) | ✅ |
| 4 | detect_duplicates.py | ✅ 81472 records (L1/L2/L3) |
| 5 | govern_documents.py | 🔄 后台运行中 (proc_731fa7987186) |

## 关键修复已应用

- Pipeline 顺序：Stage 4 去重 → Stage 5 治理 ✅
- L1/L2 去重文件自动跳过，不送 LLM ✅
- query_type_router 默认回退 fts ✅
- search_routed.py lazy load 向量 ✅
- embedding_gateway.py 自动分批 ✅

## 等待完成后

继续 Stage 6-10：chunk → FTS → vector → wiki → report
