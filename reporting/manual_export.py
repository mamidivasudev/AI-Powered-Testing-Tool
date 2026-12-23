"""Export reviewed sections only. Do not store browser state or raw HTML."""
from datetime import datetime
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from uuid import uuid4


from services.user_manual import HEADINGS


def figures(section):
    if not section.image:
        return
    from PIL import Image
    image = Image.open(BytesIO(section.image))
    height = max(1, int(image.width*0.89))
    for y in range(0,image.height,height):
        tile = image.crop((0,y,image.width,min(y+height,image.height)))
        buf = BytesIO()
        tile.save(buf,'PNG')
        buf.seek(0)
        yield buf, tile.height/tile.width


def export(folder, title, sections, fmt='Both'):
    if not sections or fmt not in ('Both','Word','PDF'):
        raise ValueError('Select content and format.')
    now = datetime.now()
    dest = Path(folder) / ('Manual_' + now.strftime('%Y%m%d_%H%M%S_') + uuid4().hex[:6])
    dest.mkdir()
    titles = [f'{i:02}   {s.title}' for i,s in enumerate(sections,1)]
    stamp = now.strftime('%d %B %Y') + '   /   User manual'
    if fmt in ('Both','Word'):
        from docx import Document
        from docx.shared import Inches
        doc = Document()
        doc.sections[0].footer.paragraphs[0].text = stamp
        doc.add_paragraph(stamp)
        doc.add_heading(title,0)
        doc.add_heading('Contents',1)
        for name in titles:
            doc.add_paragraph(name)
        for name, section in zip(titles,sections):
            doc.add_heading(name,1).paragraph_format.page_break_before=True
            for buf,_ in figures(section):
                doc.add_picture(buf,width=Inches(5.95))
            for line in section.text.splitlines():
                if line in HEADINGS:
                    doc.add_heading(line, 2)
                elif line.startswith('- '):
                    doc.add_paragraph(line[2:], style='List Bullet')
                else:
                    doc.add_paragraph(line)
        doc.save(str(dest/'User_Manual.docx'))
    if fmt in ('Both','PDF'):
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Image, PageBreak, Spacer
        from reporting.exporters.exporter import _pdf_font
        font = _pdf_font()
        def p(text,size=11,color='#20304B'):
            style = ParagraphStyle('text',fontName=font,fontSize=size,leading=size*1.4,textColor=color,spaceAfter=7)
            return Paragraph(escape(text),style)
        def footer(c,doc):
            c.setFont(font,9)
            c.setFillColorRGB(.25,.34,.5)
            c.drawString(48,30,stamp)
            c.drawRightString(546,30,str(doc.page))
        pdf = SimpleDocTemplate(str(dest/'User_Manual.pdf'),pagesize=A4,
             leftMargin=48,rightMargin=48,topMargin=48,bottomMargin=52)
        story = [p(stamp),Spacer(1,34),p(title,26,'#1546A7'),Spacer(1,18),p('Contents',16)]
        story.extend(p(name) for name in titles)
        for name, section in zip(titles,sections):
            story.extend([PageBreak(),p(name,18,'#1546A7')])
            for buf,ratio in figures(section):
                story.extend([Image(buf,width=480,height=480*ratio),Spacer(1,14)])
            for line in section.text.splitlines():
                if line in HEADINGS:
                    story.append(p(line, 13, '#1546A7'))
                else:
                    story.append(p('\u2022 ' + line[2:] if line.startswith('- ') else line))
        pdf.build(story,onFirstPage=footer,onLaterPages=footer)
    return dest
