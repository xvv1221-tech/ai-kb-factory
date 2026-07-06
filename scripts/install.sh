#!/bin/bash
# AI 知识库工厂 — 一键安装脚本
set -e

echo "=== AI KB Factory 安装 ==="

# 1. Python 依赖
echo "[1/3] 安装 Python 依赖..."
pip install -e ".[documents]" -q 2>/dev/null || pip3 install -e ".[documents]" -q

# 2. Profile
echo "[2/3] 安装 Hermes Profile..."
PROFILE_DIR="$HOME/.hermes/profiles/kb_engineer"
if [ -d "$PROFILE_DIR" ]; then
    echo "  已存在 $PROFILE_DIR，跳过"
else
    cp -r hermes_profile "$PROFILE_DIR"
    echo "  已安装到 $PROFILE_DIR"
fi

# 3. 配置检查
echo "[3/3] 检查配置..."
if [ ! -f .env ]; then
    cp .env.example .env
    echo "  已创建 .env，请编辑填入 API Key"
fi

echo ""
echo "✅ 安装完成"
echo ""
echo "下一步："
echo "  1. 编辑 .env 填入 DeepSeek API Key"
echo "  2. hermes profile use kb_engineer"
echo "  3. 对话: '帮我把 /path/to/docs 建成知识库'"
