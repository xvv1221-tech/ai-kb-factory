# PDF Extraction Strategies

Detailed recipes for each rung of the PDF escalation ladder.

## Rung 1: read_file

```python
# Simplest attempt — works for text-based PDFs when filesystem is accessible
# Use read_file directly
```

Pitfall: `read_file` can return 0 bytes even when the file exists and is valid. This typically means the tool's filesystem view differs from where the file actually lives (VM vs macOS). If `read_file` returns 0 bytes but `write_file` to the same parent directory succeeds, you have a filesystem mismatch — skip to Rung 4 or 5 immediately.

## Rung 2: Browser → Online Converter

Steps:
1. `browser_navigate` to a PDF-to-text service (pdftotext.com, smallpdf.com, ilovepdf.com)
2. Find the file input: `browser_console` → `document.querySelector('input[type="file"]')`
3. Click the upload area: `browser_click` on the label/button
4. macOS file chooser opens — use `browser_press` `Meta+Shift+g` for "Go to Folder", then `browser_type` the directory path
5. Press Enter, select the file, confirm

Pitfalls:
- macOS file chooser is a native dialog — browser automation may not fully control it
- Some sites have file size limits
- Confidential documents should NOT be uploaded to third-party services

## Rung 3: execute_code with PyMuPDF

```python
from hermes_tools import terminal

# Only works if terminal() can access the file path
# First verify with os.path.exists()

code = '''
import fitz, os
path = "/path/to/file.pdf"
if not os.path.exists(path):
    print("FILE_NOT_FOUND:", path)
else:
    doc = fitz.open(path)
    for page in doc[:5]:  # first 5 pages
        print(page.get_text()[:2000])
'''
result = terminal(f"python3 -c '{code}'", timeout=60)
```

Pitfall: If `terminal` stdout is broken (empty output despite exit code 0), this won't work. The terminal VM may not share the local macOS filesystem.

## Rung 4: Multimodal Vision (preferred for image-heavy PDFs)

When the user has configured a vision-capable model (Qwen-VL, GPT-4V, Claude Vision):

1. `browser_navigate` to `file:///path/to/document.pdf`
2. The model's vision capability reads the rendered PDF pages directly
3. Zoom in for readability: `browser_console` → click zoom buttons
4. Navigate pages: click page thumbnails or use page number input

This is the FASTEST path for:
- Scanned/image-based PDFs
- PDFs with complex layouts
- PDFs where text extraction fails

Indicator that multimodal is available: user mentions "多模态", "vision model", "千问VL", "看图", or the model name includes "vision"/"vl".

## Rung 5: User Escalation (timebox reached)

Message template:
```
PDF text extraction failed after [N] attempts ([list approaches tried]).
Fastest path forward: paste the key pages/sections as text, or
[specific instruction for multimodal if available].
```

Do NOT:
- Try 10+ variations of the same approach
- Keep the user waiting while you debug tool infrastructure
- Promise to "try one more thing" more than twice
