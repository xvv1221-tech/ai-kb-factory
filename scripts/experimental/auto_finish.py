#!/usr/bin/env python3
"""Post-governance auto-pipeline: chunk → index → time tag → entity link → wiki → report → 500-test"""

import subprocess, json, os, sys, time, shutil, urllib.request, sqlite3
from pathlib import Path
from collections import defaultdict

BASE = "/Users/asus/Documents/ai-kb-factory-harness"
VENV = "/Users/asus/.hermes/hermes...[truncated]