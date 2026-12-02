from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

# 注册 Windows 中文字体（黑体），否则中文会变豆腐块
pdfmetrics.registerFont(TTFont("SimHei", "C:/Windows/Fonts/simhei.ttf"))

with open("test_files/product_manual.md", encoding="utf-8") as f:
    content = f.read()

doc = SimpleDocTemplate("test_files/product_manual.pdf", pagesize=A4)
styles = getSampleStyleSheet()
styles["Normal"].fontName = "SimHei"
styles["Normal"].fontSize = 11
styles["Normal"].leading = 18

story = []
for line in content.split("\n"):
    line = line.strip()
    if not line:
        continue
    if line.startswith("# "):
        story.append(Paragraph(line[2:], styles["Title"]))
    elif line.startswith("## "):
        story.append(Paragraph(line[3:], styles["Heading2"]))
    else:
        story.append(Paragraph(line, styles["Normal"]))
    story.append(Spacer(1, 6))

doc.build(story)
print("PDF created OK")
