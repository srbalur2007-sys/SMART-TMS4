from utils.db import get_conn
from dataclasses import dataclass
from typing import List, Dict, Any

@dataclass
class Conflict:
    conflict_type: str
    severity: str          # 'critical', 'warning', 'info'
    description: str
    entities: Dict[str, Any]
    sched_ids: List[str]

def check_slot_conflicts(sec_id: str, sub_id: str, fid: str, room_id: str, slot_id: str, exclude_sched_id: str = None) -> List[Conflict]:
    """Run before saving a new assignment. Returns a list of conflicts for a single assignment attempt."""
    conflicts = []
    conn = get_conn()
    cursor = conn.cursor()
    
    # Fetch details of slot
    cursor.execute("SELECT * FROM TIME_SLOTS WHERE SLOT_ID = ?", (slot_id,))
    slot = cursor.fetchone()
    if not slot:
        conn.close()
        return conflicts
    
    day = slot['DAY']
    slot_num = slot['SLOT_NUMBER']
    
    # 1. Faculty Double Booked
    q = "SELECT S.*, SEC.NAME AS SEC_NAME, SUB.CODE AS SUB_CODE, TS.DAY, TS.START_TIME FROM SCHEDULE S JOIN SECTIONS SEC ON S.SEC_ID = SEC.SEC_ID JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID JOIN TIME_SLOTS TS ON S.SLOT_ID = TS.SLOT_ID WHERE S.FID = ? AND S.SLOT_ID = ?"
    params = [fid, slot_id]
    if exclude_sched_id:
        q += " AND S.SCHED_ID != ?"
        params.append(exclude_sched_id)
    rows = cursor.execute(q, params).fetchall()
    if rows:
        conflicts.append(Conflict(
            conflict_type="FACULTY_DOUBLE_BOOKED",
            severity="critical",
            description=f"Faculty is already scheduled with Section {rows[0]['SEC_NAME']} for {rows[0]['SUB_CODE']} in this slot.",
            entities={"faculty_id": fid, "slot_id": slot_id, "sec_id": rows[0]['SEC_ID']},
            sched_ids=[r['SCHED_ID'] for r in rows]
        ))
        
    # 2. Room Double Booked
    q = "SELECT S.*, SEC.NAME AS SEC_NAME, SUB.CODE AS SUB_CODE, R.NAME AS ROOM_NAME FROM SCHEDULE S JOIN SECTIONS SEC ON S.SEC_ID = SEC.SEC_ID JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID WHERE S.ROOM_ID = ? AND S.SLOT_ID = ?"
    params = [room_id, slot_id]
    if exclude_sched_id:
        q += " AND S.SCHED_ID != ?"
        params.append(exclude_sched_id)
    rows = cursor.execute(q, params).fetchall()
    if rows:
        conflicts.append(Conflict(
            conflict_type="ROOM_DOUBLE_BOOKED",
            severity="critical",
            description=f"Room {rows[0]['ROOM_NAME']} is already booked for Section {rows[0]['SEC_NAME']} ({rows[0]['SUB_CODE']}) in this slot.",
            entities={"room_id": room_id, "slot_id": slot_id, "sec_id": rows[0]['SEC_ID']},
            sched_ids=[r['SCHED_ID'] for r in rows]
        ))

    # 3. Section Overloaded (Double booked class)
    q = "SELECT S.*, SUB.CODE AS SUB_CODE, R.NAME AS ROOM_NAME FROM SCHEDULE S JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID WHERE S.SEC_ID = ? AND S.SLOT_ID = ?"
    params = [sec_id, slot_id]
    if exclude_sched_id:
        q += " AND S.SCHED_ID != ?"
        params.append(exclude_sched_id)
    rows = cursor.execute(q, params).fetchall()
    if rows:
        conflicts.append(Conflict(
            conflict_type="SECTION_OVERLOADED",
            severity="critical",
            description=f"Section already has another class scheduled in this slot: {rows[0]['SUB_CODE']} in {rows[0]['ROOM_NAME']}.",
            entities={"sec_id": sec_id, "slot_id": slot_id},
            sched_ids=[r['SCHED_ID'] for r in rows]
        ))

    # 4. Subject Hours Exceeded
    cursor.execute("SELECT HOURS_PER_WEEK, CODE FROM SUBJECTS WHERE SUB_ID = ?", (sub_id,))
    subject = cursor.fetchone()
    if subject:
        allowed_hours = subject['HOURS_PER_WEEK']
        q = "SELECT COUNT(*) FROM SCHEDULE WHERE SEC_ID = ? AND SUB_ID = ?"
        params = [sec_id, sub_id]
        if exclude_sched_id:
            q += " AND SCHED_ID != ?"
            params.append(exclude_sched_id)
        current_scheduled = cursor.execute(q, params).fetchone()[0]
        if current_scheduled >= allowed_hours:
            conflicts.append(Conflict(
                conflict_type="SUBJECT_HOURS_EXCEEDED",
                severity="warning",
                description=f"Subject {subject['CODE']} is already scheduled for {current_scheduled} hours. Max allowed: {allowed_hours} hours/week.",
                entities={"sec_id": sec_id, "sub_id": sub_id},
                sched_ids=[]
            ))

    # 5. Faculty Overloaded
    cursor.execute("SELECT MAX_HOURS_PER_WEEK, INITIALS FROM FACULTY WHERE FID = ?", (fid,))
    fac_profile = cursor.fetchone()
    if fac_profile:
        max_fac_hours = fac_profile['MAX_HOURS_PER_WEEK']
        q = "SELECT COUNT(*) FROM SCHEDULE WHERE FID = ?"
        params = [fid]
        if exclude_sched_id:
            q += " AND SCHED_ID != ?"
            params.append(exclude_sched_id)
        fac_scheduled = cursor.execute(q, params).fetchone()[0]
        if fac_scheduled >= max_fac_hours:
            conflicts.append(Conflict(
                conflict_type="FACULTY_OVERLOADED",
                severity="warning",
                description=f"Faculty {fac_profile['INITIALS']} is already scheduled for {fac_scheduled} hours. Max weekly hours allowed: {max_fac_hours}.",
                entities={"faculty_id": fid},
                sched_ids=[]
            ))

    # 6. Room Capacity Breach
    cursor.execute("SELECT STRENGTH, NAME FROM SECTIONS WHERE SEC_ID = ?", (sec_id,))
    section = cursor.fetchone()
    cursor.execute("SELECT CAPACITY, NAME FROM ROOMS WHERE ROOM_ID = ?", (room_id,))
    room = cursor.fetchone()
    if section and room and section['STRENGTH'] > room['CAPACITY']:
        conflicts.append(Conflict(
            conflict_type="ROOM_CAPACITY_BREACH",
            severity="warning",
            description=f"Section strength ({section['STRENGTH']}) exceeds Room {room['NAME']} capacity ({room['CAPACITY']}).",
            entities={"sec_id": sec_id, "room_id": room_id},
            sched_ids=[]
        ))

    # 7. Consecutive Overload (Faculty consecutive warning)
    # Check consecutive classes on the same day for this faculty.
    q = """
    SELECT S.SCHED_ID, TS.SLOT_NUMBER 
    FROM SCHEDULE S 
    JOIN TIME_SLOTS TS ON S.SLOT_ID = TS.SLOT_ID 
    WHERE S.FID = ? AND TS.DAY = ?
    """
    params = [fid, day]
    if exclude_sched_id:
        q += " AND S.SCHED_ID != ?"
        params.append(exclude_sched_id)
    day_slots = cursor.execute(q, params).fetchall()
    
    # Include the current attempt slot number
    assigned_slot_numbers = {r['SLOT_NUMBER'] for r in day_slots}
    assigned_slot_numbers.add(slot_num)
    
    # Check if there are 4 or more consecutive slot numbers
    consec_count = 0
    max_consec = 0
    sorted_slots = sorted(list(assigned_slot_numbers))
    
    prev = None
    for s_num in sorted_slots:
        if prev is None or s_num == prev + 1:
            consec_count += 1
        else:
            max_consec = max(max_consec, consec_count)
            consec_count = 1
        prev = s_num
    max_consec = max(max_consec, consec_count)
    
    if max_consec >= 4:
        conflicts.append(Conflict(
            conflict_type="CONSECUTIVE_OVERLOAD",
            severity="warning",
            description=f"Fatigue warning: Faculty will have {max_consec} consecutive teaching slots on {day}.",
            entities={"faculty_id": fid, "day": day},
            sched_ids=[]
        ))

    conn.close()
    return conflicts

def scan_all_conflicts() -> List[Conflict]:
    """Perform a full database scan for all conflict types. Returns a list of all conflicts."""
    conflicts = []
    conn = get_conn()
    cursor = conn.cursor()
    
    # 1. Fetch all schedule entries
    cursor.execute("""
        SELECT S.SCHED_ID, S.SEC_ID, S.SUB_ID, S.FID, S.ROOM_ID, S.SLOT_ID,
               SEC.NAME AS SEC_NAME, SUB.CODE AS SUB_CODE, R.NAME AS ROOM_NAME,
               TS.DAY, TS.SLOT_NUMBER, TS.START_TIME
        FROM SCHEDULE S
        JOIN SECTIONS SEC ON S.SEC_ID = SEC.SEC_ID
        JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID
        JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID
        JOIN TIME_SLOTS TS ON S.SLOT_ID = TS.SLOT_ID
    """)
    schedules = cursor.fetchall()
    
    # 2. Check each scheduled entry
    for i, s1 in enumerate(schedules):
        # We check overlapping assignments
        for j, s2 in enumerate(schedules):
            if i >= j:
                continue
            
            # Faculty Double Booked
            if s1['FID'] == s2['FID'] and s1['SLOT_ID'] == s2['SLOT_ID']:
                conflicts.append(Conflict(
                    conflict_type="FACULTY_DOUBLE_BOOKED",
                    severity="critical",
                    description=f"Faculty is scheduled double: Section {s1['SEC_NAME']} ({s1['SUB_CODE']}) and Section {s2['SEC_NAME']} ({s2['SUB_CODE']}) on {s1['DAY']} at {s1['START_TIME']}.",
                    entities={"faculty_id": s1['FID'], "slot_id": s1['SLOT_ID']},
                    sched_ids=[s1['SCHED_ID'], s2['SCHED_ID']]
                ))
            
            # Room Double Booked
            if s1['ROOM_ID'] == s2['ROOM_ID'] and s1['SLOT_ID'] == s2['SLOT_ID']:
                conflicts.append(Conflict(
                    conflict_type="ROOM_DOUBLE_BOOKED",
                    severity="critical",
                    description=f"Room {s1['ROOM_NAME']} is booked double: Section {s1['SEC_NAME']} ({s1['SUB_CODE']}) and Section {s2['SEC_NAME']} ({s2['SUB_CODE']}) on {s1['DAY']} at {s1['START_TIME']}.",
                    entities={"room_id": s1['ROOM_ID'], "slot_id": s1['SLOT_ID']},
                    sched_ids=[s1['SCHED_ID'], s2['SCHED_ID']]
                ))
                
            # Section Overloaded
            if s1['SEC_ID'] == s2['SEC_ID'] and s1['SLOT_ID'] == s2['SLOT_ID']:
                conflicts.append(Conflict(
                    conflict_type="SECTION_OVERLOADED",
                    severity="critical",
                    description=f"Section {s1['SEC_NAME']} has overlapping classes: {s1['SUB_CODE']} in {s1['ROOM_NAME']} and {s2['SUB_CODE']} in {s2['ROOM_NAME']} on {s1['DAY']} at {s1['START_TIME']}.",
                    entities={"sec_id": s1['SEC_ID'], "slot_id": s1['SLOT_ID']},
                    sched_ids=[s1['SCHED_ID'], s2['SCHED_ID']]
                ))
                
    # 3. Check load limits
    # Subject hours limit checks
    cursor.execute("""
        SELECT SEC_ID, SUB_ID, COUNT(*) AS SCHED_COUNT 
        FROM SCHEDULE GROUP BY SEC_ID, SUB_ID
    """)
    counts = cursor.fetchall()
    for row in counts:
        cursor.execute("SELECT HOURS_PER_WEEK, CODE, NAME FROM SUBJECTS WHERE SUB_ID = ?", (row['SUB_ID'],))
        subject = cursor.fetchone()
        if subject and row['SCHED_COUNT'] > subject['HOURS_PER_WEEK']:
            cursor.execute("SELECT NAME FROM SECTIONS WHERE SEC_ID = ?", (row['SEC_ID'],))
            sec_name = cursor.fetchone()['NAME']
            conflicts.append(Conflict(
                conflict_type="SUBJECT_HOURS_EXCEEDED",
                severity="warning",
                description=f"Subject {subject['CODE']} in Section {sec_name} is scheduled for {row['SCHED_COUNT']} hours. Maximum allowed: {subject['HOURS_PER_WEEK']} hours.",
                entities={"sec_id": row['SEC_ID'], "sub_id": row['SUB_ID']},
                sched_ids=[]
            ))
            
    # Faculty workload limit checks
    cursor.execute("""
        SELECT FID, COUNT(*) AS SCHED_COUNT 
        FROM SCHEDULE GROUP BY FID
    """)
    fac_counts = cursor.fetchall()
    for row in fac_counts:
        cursor.execute("SELECT MAX_HOURS_PER_WEEK, INITIALS FROM FACULTY WHERE FID = ?", (row['FID'],))
        fac = cursor.fetchone()
        if fac and row['SCHED_COUNT'] > fac['MAX_HOURS_PER_WEEK']:
            conflicts.append(Conflict(
                conflict_type="FACULTY_OVERLOADED",
                severity="warning",
                description=f"Faculty {fac['INITIALS']} workload ({row['SCHED_COUNT']} hours) exceeds their limit of {fac['MAX_HOURS_PER_WEEK']} hours.",
                entities={"faculty_id": row['FID']},
                sched_ids=[]
            ))

    # Room capacity checks
    cursor.execute("""
        SELECT S.SCHED_ID, SEC.NAME AS SEC_NAME, SEC.STRENGTH, R.NAME AS ROOM_NAME, R.CAPACITY, S.SEC_ID, S.ROOM_ID
        FROM SCHEDULE S
        JOIN SECTIONS SEC ON S.SEC_ID = SEC.SEC_ID
        JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID
        WHERE SEC.STRENGTH > R.CAPACITY
    """)
    capacity_breaches = cursor.fetchall()
    for row in capacity_breaches:
        conflicts.append(Conflict(
            conflict_type="ROOM_CAPACITY_BREACH",
            severity="warning",
            description=f"Room capacity breach: Section {row['SEC_NAME']} (strength: {row['STRENGTH']}) exceeds Room {row['ROOM_NAME']} capacity (capacity: {row['CAPACITY']}).",
            entities={"sec_id": row['SEC_ID'], "room_id": row['ROOM_ID']},
            sched_ids=[row['SCHED_ID']]
        ))

    # Section Subjects without faculty assigned
    cursor.execute("""
        SELECT SS.SEC_ID, SS.SUB_ID, SEC.NAME AS SEC_NAME, SUB.CODE AS SUB_CODE 
        FROM SECTION_SUBJECTS SS 
        JOIN SECTIONS SEC ON SS.SEC_ID = SEC.SEC_ID
        JOIN SUBJECTS SUB ON SS.SUB_ID = SUB.SUB_ID
        WHERE SS.FID IS NULL
    """)
    unassigned = cursor.fetchall()
    for row in unassigned:
        conflicts.append(Conflict(
            conflict_type="SUBJECT_NOT_ASSIGNED",
            severity="info",
            description=f"Section {row['SEC_NAME']} has subject {row['SUB_CODE']} assigned without a teaching faculty.",
            entities={"sec_id": row['SEC_ID'], "sub_id": row['SUB_ID']},
            sched_ids=[]
        ))

    # Consecutive workload fatigue check
    # Check faculty consecutive classes per day
    cursor.execute("""
        SELECT S.FID, TS.DAY, TS.SLOT_NUMBER
        FROM SCHEDULE S
        JOIN TIME_SLOTS TS ON S.SLOT_ID = TS.SLOT_ID
    """)
    fac_slots = cursor.fetchall()
    
    # Group by (FID, DAY)
    grouped: Dict[tuple, List[int]] = {}
    for row in fac_slots:
        key = (row['FID'], row['DAY'])
        if key not in grouped:
            grouped[key] = []
        grouped[key].append(row['SLOT_NUMBER'])
        
    for (fid, day), slot_nums in grouped.items():
        sorted_nums = sorted(list(set(slot_nums)))
        consec_count = 0
        max_consec = 0
        prev = None
        for s_num in sorted_nums:
            if prev is None or s_num == prev + 1:
                consec_count += 1
            else:
                max_consec = max(max_consec, consec_count)
                consec_count = 1
            prev = s_num
        max_consec = max(max_consec, consec_count)
        
        if max_consec >= 4:
            cursor.execute("SELECT INITIALS FROM FACULTY WHERE FID = ?", (fid,))
            fac_init = cursor.fetchone()['INITIALS']
            conflicts.append(Conflict(
                conflict_type="CONSECUTIVE_OVERLOAD",
                severity="warning",
                description=f"Faculty {fac_init} has {max_consec} consecutive lectures scheduled on {day}.",
                entities={"faculty_id": fid, "day": day},
                sched_ids=[]
            ))
            
    conn.close()
    return conflicts
