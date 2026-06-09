import csv
import io
from utils.db import get_conn

def export_section_csv(sec_id: str) -> str:
    """Generate CSV string of the timetable for a specific section."""
    conn = get_conn()
    cursor = conn.cursor()
    
    # Get all slots and day structure
    cursor.execute("SELECT * FROM TIME_SLOTS ORDER BY DAY, SLOT_NUMBER")
    slots = cursor.fetchall()
    
    # Get all schedule entries
    cursor.execute("""
        SELECT S.SLOT_ID, SUB.CODE AS SUB_CODE, FAC.INITIALS, R.NAME AS ROOM_NAME, S.IS_SUBSTITUTE
        FROM SCHEDULE S
        JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID
        JOIN FACULTY FAC ON S.FID = FAC.FID
        JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID
        WHERE S.SEC_ID = ?
    """, (sec_id,))
    schedules = {row['SLOT_ID']: row for row in cursor.fetchall()}
    
    cursor.execute("SELECT NAME FROM SECTIONS WHERE SEC_ID = ?", (sec_id,))
    sec_name = cursor.fetchone()['NAME']
    conn.close()
    
    output = io.StringIO()
    writer = csv.writer(output)
    
    writer.writerow([f"Timetable for Section: {sec_name}"])
    writer.writerow([])
    writer.writerow(["Day", "Slot No", "Time", "Subject Code", "Faculty", "Room", "Type"])
    
    for slot in slots:
        slot_id = slot['SLOT_ID']
        time_str = f"{slot['START_TIME']} - {slot['END_TIME']}"
        day = slot['DAY']
        slot_num = slot['SLOT_NUMBER']
        
        if slot['IS_BREAK']:
            writer.writerow([day, slot_num, time_str, "LUNCH / BREAK", "", "", "Break"])
        elif slot_id in schedules:
            sched = schedules[slot_id]
            is_sub = "Yes" if sched['IS_SUBSTITUTE'] else "No"
            writer.writerow([day, slot_num, time_str, sched['SUB_CODE'], sched['INITIALS'], sched['ROOM_NAME'], f"Class (Substitute: {is_sub})"])
        else:
            writer.writerow([day, slot_num, time_str, "FREE", "", "", "Free"])
            
    return output.getvalue()

def export_section_pdf(sec_id: str, filepath: str):
    """Generate a high-quality PDF printout of a section's timetable grid."""
    try:
        from reportlab.lib.pagesizes import letter, landscape
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib import colors
    except ImportError:
        # Fallback if reportlab is not installed
        raise ImportError("The 'reportlab' package is required for PDF generation. Install it via pip.")

    conn = get_conn()
    cursor = conn.cursor()
    
    cursor.execute("SELECT NAME FROM SECTIONS WHERE SEC_ID = ?", (sec_id,))
    section = cursor.fetchone()
    sec_name = section['NAME'] if section else "Unknown Section"
    
    # Days and Time Slots lists
    cursor.execute("SELECT DISTINCT DAY FROM TIME_SLOTS ORDER BY CASE DAY WHEN 'Monday' THEN 1 WHEN 'Tuesday' THEN 2 WHEN 'Wednesday' THEN 3 WHEN 'Thursday' THEN 4 WHEN 'Friday' THEN 5 WHEN 'Saturday' THEN 6 ELSE 7 END")
    days = [r['DAY'] for r in cursor.fetchall()]
    
    cursor.execute("SELECT DISTINCT START_TIME, END_TIME, SLOT_NUMBER, IS_BREAK FROM TIME_SLOTS ORDER BY SLOT_NUMBER")
    time_headers = cursor.fetchall()
    
    cursor.execute("""
        SELECT S.SLOT_ID, SUB.CODE AS SUB_CODE, FAC.INITIALS, R.NAME AS ROOM_NAME, S.IS_SUBSTITUTE, TS.DAY, TS.SLOT_NUMBER
        FROM SCHEDULE S
        JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID
        JOIN FACULTY FAC ON S.FID = FAC.FID
        JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID
        JOIN TIME_SLOTS TS ON S.SLOT_ID = TS.SLOT_ID
        WHERE S.SEC_ID = ?
    """, (sec_id,))
    schedules = cursor.fetchall()
    conn.close()
    
    # Create grid map: grid[day][slot_number]
    sched_map = {}
    for s in schedules:
        sched_map[(s['DAY'], s['SLOT_NUMBER'])] = s
        
    doc = SimpleDocTemplate(filepath, pagesize=landscape(letter), rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=30)
    story = []
    
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'TitleStyle',
        parent=styles['Heading1'],
        fontName='Helvetica-Bold',
        fontSize=20,
        textColor=colors.HexColor('#0D0F18'),
        spaceAfter=15,
        alignment=1 # Center
    )
    
    story.append(Paragraph(f"Smart Timetable Management System — Section {sec_name}", title_style))
    story.append(Spacer(1, 15))
    
    # Constructing HTML table contents
    cell_style = ParagraphStyle(
        'CellText',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=10,
        alignment=1 # Center
    )
    
    cell_header_style = ParagraphStyle(
        'CellHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=11,
        textColor=colors.white,
        alignment=1 # Center
    )
    
    # Table Header Row: [ "Day", slot1_time, slot2_time, ... ]
    header_row = [Paragraph("<b>Day / Slot</b>", cell_header_style)]
    for slot in time_headers:
        is_brk = " (Break)" if slot['IS_BREAK'] else ""
        header_row.append(Paragraph(f"<b>Slot {slot['SLOT_NUMBER']}</b><br/>{slot['START_TIME']}-{slot['END_TIME']}{is_brk}", cell_header_style))
        
    data = [header_row]
    
    for day in days:
        row = [Paragraph(f"<b>{day}</b>", ParagraphStyle('DayCol', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=10, alignment=1))]
        for slot in time_headers:
            slot_num = slot['SLOT_NUMBER']
            if slot['IS_BREAK']:
                row.append(Paragraph("<font color='#8892B0'><b>LUNCH BREAK</b></font>", cell_style))
            elif (day, slot_num) in sched_map:
                sched = sched_map[(day, slot_num)]
                sub_txt = f"<b>{sched['SUB_CODE']}</b>"
                fac_rm_txt = f"{sched['INITIALS']} • {sched['ROOM_NAME']}"
                if sched['IS_SUBSTITUTE']:
                    fac_rm_txt += " (Sub)"
                row.append(Paragraph(f"{sub_txt}<br/>{fac_rm_txt}", cell_style))
            else:
                row.append(Paragraph("<font color='#8892B0'>-</font>", cell_style))
        data.append(row)
        
    t = Table(data)
    
    # Apply a modern clean table design
    t_style = TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#151929')),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#2A3050')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8F9FA')]),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
    ])
    
    # Highlight Breaks
    for r_idx, day in enumerate(days, start=1):
        for c_idx, slot in enumerate(time_headers, start=1):
            if slot['IS_BREAK']:
                t_style.add('BACKGROUND', (c_idx, r_idx), (c_idx, r_idx), colors.HexColor('#E8EAFF'))
                
    t.setStyle(t_style)
    story.append(t)
    
    doc.build(story)
