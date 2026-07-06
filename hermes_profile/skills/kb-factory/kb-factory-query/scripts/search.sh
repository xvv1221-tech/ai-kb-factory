#!/bin/bash
# 索密克知识库搜索工具
# 用法: bash search.sh "关键词"
QUERY="$1"
if [ -z "$QUERY" ]; then
    echo "用法: bash search.sh \"搜索关键词\""
    exit 1
fi
cd /Users/asus/Documents/ai-kb-factory-harness
/Users/asus/.hermes/hermes-agent/venv/bin/python3 -c "
import sys; sys.path.insert(0,'.')
from kb_harness.retrieval_utils import build_fts_match_query
import sqlite3
mq = build_fts_match_query('''$QUERY''')
conn = sqlite3.connect('kb_workspace/suomike_002/indexes/fts/fts.sqlite')
c = conn.cursor()
c.execute('SELECT DISTINCT source_file FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 10', (mq,))
rows = c.fetchall()
if not rows:
    print('未找到')
else:
    for i,(f,) in enumerate(rows): print(f'{i+1}. {f.split(chr(47))[-1][:80]}')
conn.close()
"
