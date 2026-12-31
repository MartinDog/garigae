"""파일 검사 테스트에 쓰는 문서를 만든다. 들어 있는 값은 모두 가짜다.

필요한 것: pip install openpyxl python-docx python-pptx
"""

import zipfile
from pathlib import Path

import docx
import openpyxl
import pptx
from openpyxl.comments import Comment

here = Path(__file__).parent
ROWS = [("성명", "연락처", "주소"), ("홍길동", "010-1234-5678", "서울시 강남구 테헤란로 123, 4층"), ("이영희", 1098765432, "부산 어딘가")]

book = openpyxl.Workbook()
sheet = book.active
sheet.append(["거래처 명단"])
for row in ROWS:
    sheet.append(row)
second = book.create_sheet("메모")
second["B3"] = "문의 02-123-4567"
second["B3"].comment = Comment("kim@example.com", "a")
book.save(here / "members.xlsx")

doc = docx.Document()
doc.sections[0].header.paragraphs[0].text = "담당자: 홍길동"
line = doc.add_paragraph("전화는 010-12")
line.add_run("34-5678입니다").bold = True
table = doc.add_table(0, 3)
for row in ROWS:
    for cell, value in zip(table.add_row().cells, row):
        cell.text = str(value)
doc.save(here / "letter.docx")

deck = pptx.Presentation()
slide = deck.slides.add_slide(deck.slide_layouts[1])
slide.shapes.title.text = "담당 홍길동 과장님"
slide.placeholders[1].text = "010-1234-5678"
slide.notes_slide.notes_text_frame.text = "kim@example.com"
deck.save(here / "deck.pptx")

P = '<hp:p><hp:run><hp:t>%s</hp:t></hp:run></hp:p>'
CELL = "<hp:tc><hp:subList>" + P + "</hp:subList></hp:tc>"
rows = "".join("<hp:tr>" + "".join(CELL % v for v in row) + "</hp:tr>" for row in ROWS)
section = (
    '<?xml version="1.0" encoding="UTF-8"?><hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
    'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">' + P % "번호는 010-1234-5678"
    + "<hp:p><hp:run><hp:tbl>" + rows + "</hp:tbl></hp:run></hp:p></hs:sec>"
)
with zipfile.ZipFile(here / "form.hwpx", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("mimetype", "application/hwp+zip", zipfile.ZIP_STORED)
    z.writestr("Contents/content.hpf", "<package/>")
    z.writestr("Contents/section0.xml", section)
