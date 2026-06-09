import os
import uuid
import sqlite3
import io
from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash, send_file
from utils.db import get_conn, init_db, first_run_check
from components.auth import hash_password, verify_password, login_required, role_required
from components.conflict_engine import check_slot_conflicts, scan_all_conflicts
from utils.validators import validate_email, validate_phone, validate_initials, validate_time
from utils.export import export_section_csv, export_section_pdf

app = Flask(__name__)
app.secret_key = os.urandom(24)

# Create system colors pool
AVATAR_COLORS = ["#4F8EF7", "#7B5CF0", "#00D4AA", "#F5A623", "#FF4757", "#10B981", "#EC4899", "#8B5CF6"]

def log_audit_trail(uid, action, target_table, details):
    """Write action trail to database audit log."""
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO AUDIT_LOG (UID, ACTION, TARGET_TABLE, DETAILS)
        VALUES (?, ?, ?, ?)
    """, (uid, action, target_table, details))
    conn.commit()
    conn.close()

def compute_section_completeness_and_health(sec_id):
    """Compute section completeness and health score dynamically."""
    conn = get_conn()
    cursor = conn.cursor()
    
    # 1. Total hours required: sum of subject hours per week mapped to section
    cursor.execute("""
        SELECT SUM(SUB.HOURS_PER_WEEK) 
        FROM SECTION_SUBJECTS SS
        JOIN SUBJECTS SUB ON SS.SUB_ID = SUB.SUB_ID
        WHERE SS.SEC_ID = ?
    """, (sec_id,))
    total_req = cursor.fetchone()[0] or 0
    
    # 2. Total scheduled hours
    cursor.execute("SELECT COUNT(*) FROM SCHEDULE WHERE SEC_ID = ?", (sec_id,))
    scheduled = cursor.fetchone()[0] or 0
    
    conn.close()
    
    # Completeness %
    completeness_pct = (scheduled / total_req * 100) if total_req > 0 else 0
    if completeness_pct > 100:
        completeness_pct = 100
        
    # Calculate health score: start at 100
    health = 100
    
    # Deduct points if completeness is off balance
    if total_req > 0:
        diff = abs(total_req - scheduled)
        health -= (diff * 5)
        
    # Deduct for conflicts involving this section
    all_conflicts = scan_all_conflicts()
    sec_conflicts = [c for c in all_conflicts if c.entities.get('sec_id') == sec_id]
    for c in sec_conflicts:
        if c.severity == 'critical':
            health -= 20
        elif c.severity == 'warning':
            health -= 8
            
    if health < 0:
        health = 0
        
    return completeness_pct, health, scheduled, total_req

# Context processor for session initials
@app.context_processor
def inject_user_initials():
    if 'user_id' in session:
        name = session.get('user_name', '')
        parts = name.split()
        initials = parts[0][0].upper() if len(parts) > 0 and parts[0] else 'U'
        if len(parts) > 1 and parts[1]:
            initials += parts[1][0].upper()
        session['initials'] = initials[:2]
    return {}

# ----------------- VIEWS & AUTH ROUTES -----------------

@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard_redirect'))
    if first_run_check():
        return redirect(url_for('setup_admin_view'))
    return redirect(url_for('login_view'))

@app.route('/setup', methods=['GET'])
def setup_admin_view():
    if not first_run_check():
        return redirect(url_for('login_view'))
    return render_template('login.html', first_run=True)

@app.route('/setup', methods=['POST'])
def setup_admin():
    if not first_run_check():
        return redirect(url_for('login_view'))
    
    uid = request.form.get('uid')
    name = request.form.get('name')
    email = request.form.get('email')
    password = request.form.get('password')
    
    if not uid or not name or not email or not password:
        flash("All fields are required.", "error")
        return redirect(url_for('setup_admin_view'))
        
    hashed_pwd = hash_password(password)
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO USERS (UID, NAME, EMAIL, PASSWORD, ROLE, AVATAR_COLOR)
            VALUES (?, ?, ?, ?, 'admin', '#7B5CF0')
        """, (uid, name, email, hashed_pwd))
        conn.commit()
    except sqlite3.IntegrityError:
        flash("Admin account creation failed: Username or Email already exists.", "error")
        conn.close()
        return redirect(url_for('setup_admin_view'))
        
    conn.close()
    log_audit_trail(uid, "INITIAL_SETUP", "USERS", f"Created system administrator: {uid}")
    flash("Administrator account successfully created! Please login.", "success")
    return redirect(url_for('login_view'))

@app.route('/login', methods=['GET'])
def login_view():
    if first_run_check():
        return redirect(url_for('setup_admin_view'))
    if 'user_id' in session:
        return redirect(url_for('dashboard_redirect'))
    return render_template('login.html', first_run=False)

@app.route('/login', methods=['POST'])
def login():
    uid = request.form.get('uid')
    password = request.form.get('password')
    role = request.form.get('role')
    
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM USERS WHERE UID = ? AND ROLE = ? AND IS_ACTIVE = 1", (uid, role))
    user = cursor.fetchone()
    conn.close()
    
    if user and verify_password(password, user['PASSWORD']):
        session['user_id'] = user['UID']
        session['user_name'] = user['NAME']
        session['role'] = user['ROLE']
        session['avatar_color'] = user['AVATAR_COLOR']
        
        # Cache initials
        parts = user['NAME'].split()
        initials = parts[0][0].upper() if len(parts) > 0 and parts[0] else 'U'
        if len(parts) > 1 and parts[1]:
            initials += parts[1][0].upper()
        session['initials'] = initials[:2]
        
        log_audit_trail(user['UID'], "LOGIN", "USERS", f"User logged in: {user['UID']} ({role})")
        return redirect(url_for('dashboard_redirect'))
    
    return render_template('login.html', first_run=False, error="Invalid credentials. Verify your User ID, Password, and Role selection.")

@app.route('/logout')
def logout():
    uid = session.get('user_id')
    if uid:
        log_audit_trail(uid, "LOGOUT", "USERS", f"User logged out: {uid}")
    session.clear()
    return redirect(url_for('login_view'))

@app.route('/dashboard')
@login_required
def dashboard_redirect():
    role = session.get('role')
    if role == 'admin':
        return redirect(url_for('admin_dashboard'))
    elif role == 'faculty':
        return redirect(url_for('faculty_dashboard'))
    elif role == 'student':
        return redirect(url_for('student_dashboard'))
    session.clear()
    return redirect(url_for('login_view'))

# ----------------- ADMIN ROUTES -----------------

@app.route('/admin/dashboard')
@role_required('admin')
def admin_dashboard():
    conn = get_conn()
    cursor = conn.cursor()
    
    stats = {}
    stats['faculty_count'] = cursor.execute("SELECT COUNT(*) FROM FACULTY").fetchone()[0]
    stats['student_count'] = cursor.execute("SELECT COUNT(*) FROM STUDENTS").fetchone()[0]
    stats['subject_count'] = cursor.execute("SELECT COUNT(*) FROM SUBJECTS").fetchone()[0]
    stats['scheduled_count'] = cursor.execute("SELECT COUNT(*) FROM SCHEDULE").fetchone()[0]
    stats['room_count'] = cursor.execute("SELECT COUNT(*) FROM ROOMS").fetchone()[0]
    
    # Calculate conflicts count
    stats['conflict_count'] = len(scan_all_conflicts())
    
    # Get recent audit logs
    cursor.execute("SELECT * FROM AUDIT_LOG ORDER BY TIMESTAMP DESC LIMIT 8")
    recent_logs = cursor.fetchall()
    
    conn.close()
    return render_template('admin_dashboard.html', active_page='dashboard', stats=stats, recent_logs=recent_logs)

# 1. Faculty Management CRUD
@app.route('/admin/faculty')
@role_required('admin')
def manage_faculty():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT F.*, U.NAME, U.EMAIL, U.PHONE, U.AVATAR_COLOR, U.UID,
        (SELECT COUNT(*) FROM SCHEDULE WHERE FID = F.FID) AS active_slots
        FROM FACULTY F
        JOIN USERS U ON F.FID = U.UID
    """)
    faculty_list = cursor.fetchall()
    conn.close()
    return render_template('manage_faculty.html', active_page='faculty', faculty_list=faculty_list)

@app.route('/admin/faculty/add', methods=['POST'])
@role_required('admin')
def add_faculty():
    uid = request.form.get('uid')
    name = request.form.get('name')
    email = request.form.get('email')
    phone = request.form.get('phone')
    initials = request.form.get('initials').upper()
    department = request.form.get('department')
    designation = request.form.get('designation')
    max_hours = int(request.form.get('max_hours', 18))
    password = request.form.get('password')
    
    if not validate_email(email):
        flash("Invalid email format.", "error")
        return redirect(url_for('manage_faculty'))
        
    if not validate_initials(initials):
        flash("Initials must be 2-6 letters.", "error")
        return redirect(url_for('manage_faculty'))

    # Assign random avatar color
    import random
    color = random.choice(AVATAR_COLORS)
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        conn.execute("BEGIN TRANSACTION")
        cursor.execute("""
            INSERT INTO USERS (UID, NAME, EMAIL, PHONE, PASSWORD, ROLE, AVATAR_COLOR)
            VALUES (?, ?, ?, ?, ?, 'faculty', ?)
        """, (uid, name, email, phone, hash_password(password), color))
        
        cursor.execute("""
            INSERT INTO FACULTY (FID, DEPARTMENT, DESIGNATION, INITIALS, MAX_HOURS_PER_WEEK)
            VALUES (?, ?, ?, ?, ?)
        """, (uid, department, designation, initials, max_hours))
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        flash(f"Failed to add faculty: User ID or email already registered.", "error")
    else:
        log_audit_trail(session['user_id'], "CREATE", "FACULTY", f"Registered faculty: {name} ({initials})")
        flash("Faculty profile created successfully.", "success")
    finally:
        conn.close()
        
    return redirect(url_for('manage_faculty'))

@app.route('/admin/faculty/edit', methods=['POST'])
@role_required('admin')
def edit_faculty_submit():
    fid = request.form.get('fid')
    name = request.form.get('name')
    email = request.form.get('email')
    phone = request.form.get('phone')
    initials = request.form.get('initials').upper()
    department = request.form.get('department')
    designation = request.form.get('designation')
    max_hours = int(request.form.get('max_hours'))
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        conn.execute("BEGIN TRANSACTION")
        cursor.execute("""
            UPDATE USERS SET NAME=?, EMAIL=?, PHONE=? WHERE UID=?
        """, (name, email, phone, fid))
        cursor.execute("""
            UPDATE FACULTY SET DEPARTMENT=?, DESIGNATION=?, INITIALS=?, MAX_HOURS_PER_WEEK=? WHERE FID=?
        """, (department, designation, initials, max_hours, fid))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        flash("Failed to update faculty: Integrity constraint violated.", "error")
    else:
        log_audit_trail(session['user_id'], "UPDATE", "FACULTY", f"Updated details for faculty: {fid}")
        flash("Faculty profile updated successfully.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_faculty'))

@app.route('/admin/faculty/delete/<fid>', methods=['POST'])
@role_required('admin')
def delete_faculty(fid):
    conn = get_conn()
    cursor = conn.cursor()
    
    # Check if faculty has scheduled classes
    cursor.execute("SELECT COUNT(*) FROM SCHEDULE WHERE FID = ?", (fid,))
    count = cursor.fetchone()[0]
    if count > 0:
        flash("Cannot delete faculty. They have active scheduled classes. Clear their schedule first.", "warning")
        conn.close()
        return redirect(url_for('manage_faculty'))
        
    cursor.execute("DELETE FROM USERS WHERE UID = ?", (fid,))
    conn.commit()
    conn.close()
    
    log_audit_trail(session['user_id'], "DELETE", "FACULTY", f"Deleted faculty account: {fid}")
    flash("Faculty profile deleted successfully.", "success")
    return redirect(url_for('manage_faculty'))

# 2. Subjects Management
@app.route('/admin/subjects')
@role_required('admin')
def manage_subjects():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM SUBJECTS")
    subjects_list = cursor.fetchall()
    
    cursor.execute("""
        SELECT F.FID, F.INITIALS, U.NAME 
        FROM FACULTY F 
        JOIN USERS U ON F.FID = U.UID
    """)
    faculty_list = cursor.fetchall()
    
    cursor.execute("SELECT * FROM SECTIONS")
    sections_list = cursor.fetchall()
    conn.close()
    return render_template('manage_subjects.html', active_page='subjects', subjects_list=subjects_list, faculty_list=faculty_list, sections_list=sections_list)

@app.route('/admin/subjects/add', methods=['POST'])
@role_required('admin')
def add_subject():
    name = request.form.get('name')
    code = request.form.get('code').upper()
    credits = int(request.form.get('credits', 3))
    type_ = request.form.get('type')
    department = request.form.get('department')
    hours = int(request.form.get('hours_per_week', 3))
    
    sub_id = str(uuid.uuid4())[:8].upper()
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO SUBJECTS (SUB_ID, NAME, CODE, CREDITS, TYPE, DEPARTMENT, HOURS_PER_WEEK)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (sub_id, name, code, credits, type_, department, hours))
        conn.commit()
    except sqlite3.IntegrityError:
        flash("Failed to add subject: Code already exists.", "error")
    else:
        log_audit_trail(session['user_id'], "CREATE", "SUBJECTS", f"Created subject: {code} - {name}")
        flash("Subject added successfully.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_subjects'))

@app.route('/admin/subjects/edit', methods=['POST'])
@role_required('admin')
def edit_subject_submit():
    sub_id = request.form.get('sub_id')
    name = request.form.get('name')
    code = request.form.get('code').upper()
    credits = int(request.form.get('credits'))
    type_ = request.form.get('type')
    department = request.form.get('department')
    hours = int(request.form.get('hours_per_week'))
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            UPDATE SUBJECTS SET NAME=?, CODE=?, CREDITS=?, TYPE=?, DEPARTMENT=?, HOURS_PER_WEEK=? WHERE SUB_ID=?
        """, (name, code, credits, type_, department, hours, sub_id))
        conn.commit()
    except sqlite3.IntegrityError:
        flash("Failed to edit subject: Code already exists.", "error")
    else:
        log_audit_trail(session['user_id'], "UPDATE", "SUBJECTS", f"Edited subject properties: {code}")
        flash("Subject parameters updated successfully.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_subjects'))

@app.route('/admin/subjects/delete/<sub_id>', methods=['POST'])
@role_required('admin')
def delete_subject(sub_id):
    conn = get_conn()
    cursor = conn.cursor()
    
    cursor.execute("SELECT COUNT(*) FROM SCHEDULE WHERE SUB_ID = ?", (sub_id,))
    count = cursor.fetchone()[0]
    if count > 0:
        flash("Cannot delete subject. It has active classes on schedule builder canvas.", "warning")
        conn.close()
        return redirect(url_for('manage_subjects'))
        
    cursor.execute("DELETE FROM SUBJECTS WHERE SUB_ID = ?", (sub_id,))
    conn.commit()
    conn.close()
    log_audit_trail(session['user_id'], "DELETE", "SUBJECTS", f"Deleted subject ID: {sub_id}")
    flash("Subject deleted successfully.", "success")
    return redirect(url_for('manage_subjects'))

@app.route('/admin/section-subjects/add', methods=['POST'])
@role_required('admin')
def assign_section_subject():
    sec_id = request.form.get('sec_id')
    sub_id = request.form.get('sub_id')
    fid = request.form.get('fid') or None
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO SECTION_SUBJECTS (SEC_ID, SUB_ID, FID)
            VALUES (?, ?, ?)
        """, (sec_id, sub_id, fid))
        conn.commit()
    except sqlite3.IntegrityError:
        flash("Subject is already mapped to this section.", "warning")
    else:
        log_audit_trail(session['user_id'], "CREATE", "SECTION_SUBJECTS", f"Mapped subject {sub_id} to section {sec_id}")
        flash("Subject successfully mapped to section.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_subjects'))

@app.route('/admin/section-subjects/delete/<id>', methods=['POST'])
@role_required('admin')
def unmap_section_subject(id):
    conn = get_conn()
    cursor = conn.cursor()
    
    # Check if section subject has active schedules
    cursor.execute("SELECT SEC_ID, SUB_ID FROM SECTION_SUBJECTS WHERE ID = ?", (id,))
    row = cursor.fetchone()
    if row:
        cursor.execute("SELECT COUNT(*) FROM SCHEDULE WHERE SEC_ID = ? AND SUB_ID = ?", (row['SEC_ID'], row['SUB_ID']))
        count = cursor.fetchone()[0]
        if count > 0:
            flash("Cannot unmap subject. There are active timetable canvas slots assigned.", "warning")
            conn.close()
            return redirect(url_for('manage_subjects'))
            
    cursor.execute("DELETE FROM SECTION_SUBJECTS WHERE ID = ?", (id,))
    conn.commit()
    conn.close()
    flash("Subject unmapped successfully.", "success")
    return redirect(url_for('manage_subjects'))

# 3. Sections Management
@app.route('/admin/sections')
@role_required('admin')
def manage_sections():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM SECTIONS")
    sections_list = [dict(row) for row in cursor.fetchall()]
    
    # Calculate health scores dynamically
    for sec in sections_list:
        comp_pct, health, scheduled, total_req = compute_section_completeness_and_health(sec['SEC_ID'])
        sec['completeness_pct'] = comp_pct
        sec['health_score'] = health
        sec['scheduled_hours'] = scheduled
        sec['total_hours_required'] = total_req
        
    conn.close()
    return render_template('manage_sections.html', active_page='sections', sections_list=sections_list)

@app.route('/admin/sections/add', methods=['POST'])
@role_required('admin')
def add_section():
    name = request.form.get('name')
    sec_id = request.form.get('sec_id').upper()
    department = request.form.get('department')
    semester = int(request.form.get('semester', 1))
    strength = int(request.form.get('strength', 60))
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO SECTIONS (SEC_ID, NAME, DEPARTMENT, SEMESTER, STRENGTH)
            VALUES (?, ?, ?, ?, ?)
        """, (sec_id, name, department, semester, strength))
        conn.commit()
    except sqlite3.IntegrityError:
        flash("Section ID already exists.", "error")
    else:
        log_audit_trail(session['user_id'], "CREATE", "SECTIONS", f"Created section: {name} (ID: {sec_id})")
        flash("Section created successfully.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_sections'))

@app.route('/admin/sections/edit', methods=['POST'])
@role_required('admin')
def edit_section_submit():
    sec_id = request.form.get('sec_id')
    name = request.form.get('name')
    department = request.form.get('department')
    semester = int(request.form.get('semester'))
    strength = int(request.form.get('strength'))
    
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE SECTIONS SET NAME=?, DEPARTMENT=?, SEMESTER=?, STRENGTH=? WHERE SEC_ID=?
    """, (name, department, semester, strength, sec_id))
    conn.commit()
    conn.close()
    log_audit_trail(session['user_id'], "UPDATE", "SECTIONS", f"Updated section parameters: {sec_id}")
    flash("Section parameters updated successfully.", "success")
    return redirect(url_for('manage_sections'))

@app.route('/admin/sections/delete/<sec_id>', methods=['POST'])
@role_required('admin')
def delete_section(sec_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM SCHEDULE WHERE SEC_ID = ?", (sec_id,))
    count = cursor.fetchone()[0]
    if count > 0:
        flash("Cannot delete section. Timetable schedules exist.", "warning")
        conn.close()
        return redirect(url_for('manage_sections'))
        
    cursor.execute("DELETE FROM SECTIONS WHERE SEC_ID = ?", (sec_id,))
    conn.commit()
    conn.close()
    log_audit_trail(session['user_id'], "DELETE", "SECTIONS", f"Deleted section: {sec_id}")
    flash("Section deleted successfully.", "success")
    return redirect(url_for('manage_sections'))

# 4. Student Management
@app.route('/admin/students')
@role_required('admin')
def manage_students():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT S.*, U.NAME, U.EMAIL, U.PHONE, U.AVATAR_COLOR, SEC.NAME AS SEC_NAME
        FROM STUDENTS S
        JOIN USERS U ON S.SID = U.UID
        LEFT JOIN SECTIONS SEC ON S.SEC_ID = SEC.SEC_ID
    """)
    students_list = cursor.fetchall()
    
    cursor.execute("SELECT * FROM SECTIONS")
    sections_list = cursor.fetchall()
    conn.close()
    return render_template('manage_students.html', active_page='students', students_list=students_list, sections_list=sections_list)

@app.route('/admin/students/add', methods=['POST'])
@role_required('admin')
def add_student():
    uid = request.form.get('uid')
    name = request.form.get('name')
    email = request.form.get('email')
    phone = request.form.get('phone')
    roll = request.form.get('roll').upper()
    sec_id = request.form.get('sec_id')
    batch_year = int(request.form.get('batch_year', 2024))
    password = request.form.get('password')
    
    import random
    color = random.choice(AVATAR_COLORS)
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        conn.execute("BEGIN TRANSACTION")
        cursor.execute("""
            INSERT INTO USERS (UID, NAME, EMAIL, PHONE, PASSWORD, ROLE, AVATAR_COLOR)
            VALUES (?, ?, ?, ?, ?, 'student', ?)
        """, (uid, name, email, phone, hash_password(password), color))
        
        cursor.execute("""
            INSERT INTO STUDENTS (SID, ROLL, SEC_ID, BATCH_YEAR)
            VALUES (?, ?, ?, ?)
        """, (uid, roll, sec_id, batch_year))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        flash("Failed to enroll student. User ID or Roll Number already registered.", "error")
    else:
        log_audit_trail(session['user_id'], "CREATE", "STUDENTS", f"Enrolled student: {name} (Roll: {roll})")
        flash("Student account enrolled successfully.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_students'))

@app.route('/admin/students/edit', methods=['POST'])
@role_required('admin')
def edit_student_submit():
    sid = request.form.get('sid')
    name = request.form.get('name')
    roll = request.form.get('roll').upper()
    email = request.form.get('email')
    phone = request.form.get('phone')
    sec_id = request.form.get('sec_id')
    batch_year = int(request.form.get('batch_year'))
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        conn.execute("BEGIN TRANSACTION")
        cursor.execute("UPDATE USERS SET NAME=?, EMAIL=?, PHONE=? WHERE UID=?", (name, email, phone, sid))
        cursor.execute("UPDATE STUDENTS SET ROLL=?, SEC_ID=?, BATCH_YEAR=? WHERE SID=?", (roll, sec_id, batch_year, sid))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        flash("Failed to update student profile: Roll ID conflict.", "error")
    else:
        log_audit_trail(session['user_id'], "UPDATE", "STUDENTS", f"Updated details for student: {sid}")
        flash("Student profile updated successfully.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_students'))

@app.route('/admin/students/delete/<sid>', methods=['POST'])
@role_required('admin')
def delete_student(sid):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM USERS WHERE UID = ?", (sid,))
    conn.commit()
    conn.close()
    log_audit_trail(session['user_id'], "DELETE", "STUDENTS", f"Expelled/removed student ID: {sid}")
    flash("Student record successfully deleted.", "success")
    return redirect(url_for('manage_students'))

# 5. Room Management
@app.route('/admin/rooms')
@role_required('admin')
def manage_rooms():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM ROOMS")
    rooms_list = cursor.fetchall()
    conn.close()
    return render_template('manage_rooms.html', active_page='rooms', rooms_list=rooms_list)

@app.route('/admin/rooms/add', methods=['POST'])
@role_required('admin')
def add_room():
    room_id = request.form.get('room_id').upper()
    name = request.form.get('name')
    capacity = int(request.form.get('capacity', 60))
    type_ = request.form.get('type')
    building = request.form.get('building')
    is_available = int(request.form.get('is_available', 1))
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO ROOMS (ROOM_ID, NAME, CAPACITY, TYPE, BUILDING, IS_AVAILABLE)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (room_id, name, capacity, type_, building, is_available))
        conn.commit()
    except sqlite3.IntegrityError:
        flash("Room ID already registered.", "error")
    else:
        log_audit_trail(session['user_id'], "CREATE", "ROOMS", f"Registered room: {name} (ID: {room_id})")
        flash("Room registered successfully.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_rooms'))

@app.route('/admin/rooms/edit', methods=['POST'])
@role_required('admin')
def edit_room_submit():
    room_id = request.form.get('room_id')
    name = request.form.get('name')
    capacity = int(request.form.get('capacity'))
    type_ = request.form.get('type')
    building = request.form.get('building')
    is_available = int(request.form.get('is_available'))
    
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE ROOMS SET NAME=?, CAPACITY=?, TYPE=?, BUILDING=?, IS_AVAILABLE=? WHERE ROOM_ID=?
    """, (name, capacity, type_, building, is_available, room_id))
    conn.commit()
    conn.close()
    log_audit_trail(session['user_id'], "UPDATE", "ROOMS", f"Updated parameters for room: {room_id}")
    flash("Room parameters updated successfully.", "success")
    return redirect(url_for('manage_rooms'))

@app.route('/admin/rooms/delete/<room_id>', methods=['POST'])
@role_required('admin')
def delete_room(room_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM SCHEDULE WHERE ROOM_ID = ?", (room_id,))
    count = cursor.fetchone()[0]
    if count > 0:
        flash("Cannot delete room. Class schedules assigned.", "warning")
        conn.close()
        return redirect(url_for('manage_rooms'))
        
    cursor.execute("DELETE FROM ROOMS WHERE ROOM_ID = ?", (room_id,))
    conn.commit()
    conn.close()
    log_audit_trail(session['user_id'], "DELETE", "ROOMS", f"Deleted room venue: {room_id}")
    flash("Room deleted successfully.", "success")
    return redirect(url_for('manage_rooms'))

# 6. Time Slot Settings
@app.route('/admin/timeslots')
@role_required('admin')
def manage_timeslots():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM TIME_SLOTS ORDER BY DAY, SLOT_NUMBER")
    all_slots = cursor.fetchall()
    
    # Group slots by day
    slots_by_day = {}
    for r in all_slots:
        day = r['DAY']
        if day not in slots_by_day:
            slots_by_day[day] = []
        slots_by_day[day].append(r)
        
    conn.close()
    return render_template('manage_timeslots.html', active_page='timeslots', slots_by_day=slots_by_day)

@app.route('/admin/timeslots/add', methods=['POST'])
@role_required('admin')
def add_timeslot():
    day = request.form.get('day')
    start_time = request.form.get('start_time')
    end_time = request.form.get('end_time')
    slot_number = int(request.form.get('slot_number', 1))
    is_break = int(request.form.get('is_break', 0))
    
    if not validate_time(start_time) or not validate_time(end_time):
        flash("Invalid time format. Please use HH:MM (e.g. 09:00).", "error")
        return redirect(url_for('manage_timeslots'))
        
    slot_id = f"{day[:3].upper()}_{slot_number}"
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO TIME_SLOTS (SLOT_ID, DAY, START_TIME, END_TIME, SLOT_NUMBER, IS_BREAK)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (slot_id, day, start_time, end_time, slot_number, is_break))
        conn.commit()
    except sqlite3.IntegrityError:
        flash(f"Slot ID {slot_id} already exists for this day and slot number combination.", "error")
    else:
        log_audit_trail(session['user_id'], "CREATE", "TIME_SLOTS", f"Added timeslot {slot_id}: {start_time}-{end_time}")
        flash("Time Slot added successfully.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_timeslots'))

@app.route('/admin/timeslots/delete/<slot_id>', methods=['POST'])
@role_required('admin')
def delete_timeslot(slot_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM SCHEDULE WHERE SLOT_ID = ?", (slot_id,))
    count = cursor.fetchone()[0]
    if count > 0:
        flash("Cannot delete time slot. Scheduled classes exist in this slot.", "warning")
        conn.close()
        return redirect(url_for('manage_timeslots'))
        
    cursor.execute("DELETE FROM TIME_SLOTS WHERE SLOT_ID = ?", (slot_id,))
    conn.commit()
    conn.close()
    log_audit_trail(session['user_id'], "DELETE", "TIME_SLOTS", f"Removed slot ID: {slot_id}")
    flash("Time slot deleted successfully.", "success")
    return redirect(url_for('manage_timeslots'))

@app.route('/admin/timeslots/clone', methods=['POST'])
@role_required('admin')
def clone_day_slots():
    from_day = request.form.get('from_day')
    to_day = request.form.get('to_day')
    
    if from_day == to_day:
        flash("Source and target days cannot be the same.", "warning")
        return redirect(url_for('manage_timeslots'))
        
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM TIME_SLOTS WHERE DAY = ?", (from_day,))
    source_slots = cursor.fetchall()
    
    if not source_slots:
        flash(f"No source slots found to clone from {from_day}.", "warning")
        conn.close()
        return redirect(url_for('manage_timeslots'))
        
    cloned_count = 0
    try:
        conn.execute("BEGIN TRANSACTION")
        for s in source_slots:
            target_id = f"{to_day[:3].upper()}_{s['SLOT_NUMBER']}"
            cursor.execute("""
                INSERT OR REPLACE INTO TIME_SLOTS (SLOT_ID, DAY, START_TIME, END_TIME, SLOT_NUMBER, IS_BREAK)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (target_id, to_day, s['START_TIME'], s['END_TIME'], s['SLOT_NUMBER'], s['IS_BREAK']))
            cloned_count += 1
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        flash("An error occurred cloning slots.", "error")
    else:
        log_audit_trail(session['user_id'], "CLONE", "TIME_SLOTS", f"Cloned slots from {from_day} to {to_day}")
        flash(f"Successfully cloned {cloned_count} slots to {to_day}.", "success")
    finally:
        conn.close()
    return redirect(url_for('manage_timeslots'))

# 7. Schedule Builder
@app.route('/admin/scheduler')
@role_required('admin')
def schedule_builder():
    sec_id = request.args.get('sec_id', '')
    conn = get_conn()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM SECTIONS")
    sections_list = cursor.fetchall()
    
    # Days ordered list
    cursor.execute("SELECT DISTINCT DAY FROM TIME_SLOTS ORDER BY CASE DAY WHEN 'Monday' THEN 1 WHEN 'Tuesday' THEN 2 WHEN 'Wednesday' THEN 3 WHEN 'Thursday' THEN 4 WHEN 'Friday' THEN 5 WHEN 'Saturday' THEN 6 ELSE 7 END")
    days = [r['DAY'] for r in cursor.fetchall()]
    
    cursor.execute("SELECT DISTINCT START_TIME, END_TIME, SLOT_NUMBER, IS_BREAK FROM TIME_SLOTS ORDER BY SLOT_NUMBER")
    time_headers = cursor.fetchall()
    
    pool = []
    if sec_id:
        cursor.execute("""
            SELECT SS.*, SUB.CODE AS SUB_CODE, SUB.NAME AS SUB_NAME, SUB.HOURS_PER_WEEK, F.INITIALS AS FAC_INITIALS
            FROM SECTION_SUBJECTS SS
            JOIN SUBJECTS SUB ON SS.SUB_ID = SUB.SUB_ID
            LEFT JOIN FACULTY F ON SS.FID = F.FID
            WHERE SS.SEC_ID = ?
        """, (sec_id,))
        pool = cursor.fetchall()
        
    conn.close()
    return render_template('schedule_builder.html', active_page='scheduler', sections_list=sections_list, selected_sec_id=sec_id, days=days, time_headers=time_headers, pool=pool)

# 8. Conflict Monitor
@app.route('/admin/conflicts')
@role_required('admin')
def conflict_monitor():
    conflicts_list = scan_all_conflicts()
    return render_template('conflict_monitor.html', active_page='conflicts', conflicts_list=conflicts_list)

# 9. Audit Logs
@app.route('/admin/audit-logs')
@role_required('admin')
def audit_log():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM AUDIT_LOG ORDER BY TIMESTAMP DESC")
    logs_list = cursor.fetchall()
    conn.close()
    return render_template('audit_log.html', active_page='audit', logs_list=logs_list)

@app.route('/admin/audit-logs/clear', methods=['POST'])
@role_required('admin')
def clear_audit_logs():
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM AUDIT_LOG")
    conn.commit()
    conn.close()
    flash("Audit log archives purged successfully.", "success")
    return redirect(url_for('audit_log'))


# ----------------- JSON DATA APIs -----------------

@app.route('/api/timetable/section/<sec_id>')
@login_required
def get_section_timetable(sec_id):
    conn = get_conn()
    cursor = conn.cursor()
    
    # Days ordered list
    cursor.execute("SELECT DISTINCT DAY FROM TIME_SLOTS")
    days = [r['DAY'] for r in cursor.fetchall()]
    
    # Time slot headers
    cursor.execute("SELECT DISTINCT START_TIME, END_TIME, SLOT_NUMBER, IS_BREAK FROM TIME_SLOTS ORDER BY SLOT_NUMBER")
    time_headers = [dict(r) for r in cursor.fetchall()]
    
    # Current section schedule
    cursor.execute("""
        SELECT S.SCHED_ID, S.SLOT_ID, S.IS_SUBSTITUTE, SUB.CODE AS SUB_CODE, SUB.TYPE, F.INITIALS, R.NAME AS ROOM_NAME
        FROM SCHEDULE S
        JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID
        JOIN FACULTY F ON S.FID = F.FID
        JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID
        WHERE S.SEC_ID = ?
    """, (sec_id,))
    schedule = [dict(r) for r in cursor.fetchall()]
    conn.close()
    
    comp_pct, health, scheduled, total_req = compute_section_completeness_and_health(sec_id)
    
    return jsonify({
        "slots": time_headers,
        "schedule": schedule,
        "health_score": health
    })

@app.route('/api/pools')
@role_required('admin')
def get_assignment_pools():
    sec_id = request.args.get('sec_id')
    slot_id = request.args.get('slot_id')
    
    conn = get_conn()
    cursor = conn.cursor()
    
    # Mapped subjects and their assigned teachers for this section
    cursor.execute("""
        SELECT SS.SUB_ID, SS.FID, SUB.CODE AS SUB_CODE, SUB.NAME AS SUB_NAME, F.INITIALS AS FAC_INITIALS
        FROM SECTION_SUBJECTS SS
        JOIN SUBJECTS SUB ON SS.SUB_ID = SUB.SUB_ID
        LEFT JOIN FACULTY F ON SS.FID = F.FID
        WHERE SS.SEC_ID = ?
    """, (sec_id,))
    subjects_faculty = [dict(r) for r in cursor.fetchall()]
    
    # Available Rooms (not booked in this slot)
    cursor.execute("""
        SELECT ROOM_ID, NAME, TYPE, CAPACITY FROM ROOMS
        WHERE IS_AVAILABLE = 1
        AND ROOM_ID NOT IN (SELECT ROOM_ID FROM SCHEDULE WHERE SLOT_ID = ?)
    """, (slot_id,))
    rooms = [dict(r) for r in cursor.fetchall()]
    
    conn.close()
    return jsonify({
        "subjects_faculty": subjects_faculty,
        "rooms": rooms
    })

@app.route('/api/conflict-check', methods=['POST'])
@role_required('admin')
def api_conflict_check():
    data = request.json
    sec_id = data.get('sec_id')
    sub_id = data.get('sub_id')
    fid = data.get('fid')
    room_id = data.get('room_id')
    slot_id = data.get('slot_id')
    
    conflicts = check_slot_conflicts(sec_id, sub_id, fid, room_id, slot_id)
    # Serialize conflicts object
    serialized = []
    for c in conflicts:
        serialized.append({
            "conflict_type": c.conflict_type,
            "severity": c.severity,
            "description": c.description
        })
    return jsonify({"conflicts": serialized})

@app.route('/api/schedule/save', methods=['POST'])
@role_required('admin')
def api_save_schedule():
    data = request.json
    sec_id = data.get('sec_id')
    sub_id = data.get('sub_id')
    fid = data.get('fid')
    room_id = data.get('room_id')
    slot_id = data.get('slot_id')
    is_substitute = data.get('is_substitute', 0)
    note = data.get('note', '')
    override = data.get('override', False)
    
    # Safety checks
    if not override:
        conflicts = check_slot_conflicts(sec_id, sub_id, fid, room_id, slot_id)
        critical = [c for c in conflicts if c.severity == 'critical']
        if critical:
            return jsonify({"success": False, "message": "Cannot assign slot due to CRITICAL conflicts."})
            
    sched_id = f"{sec_id[:4]}_{slot_id}"
    
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT OR REPLACE INTO SCHEDULE (SCHED_ID, SEC_ID, SUB_ID, FID, ROOM_ID, SLOT_ID, CREATED_BY, IS_SUBSTITUTE, NOTE)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (sched_id, sec_id, sub_id, fid, room_id, slot_id, session['user_id'], is_substitute, note))
        conn.commit()
    except sqlite3.Error as e:
        conn.close()
        return jsonify({"success": False, "message": "Database write error occurred."})
        
    conn.close()
    log_audit_trail(session['user_id'], "CREATE", "SCHEDULE", f"Scheduled subject {sub_id} to section {sec_id} at slot {slot_id}")
    return jsonify({"success": True})

@app.route('/api/schedule/delete/<sched_id>', methods=['DELETE'])
@role_required('admin')
def api_delete_schedule(sched_id):
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM SCHEDULE WHERE SCHED_ID = ?", (sched_id,))
    conn.commit()
    conn.close()
    log_audit_trail(session['user_id'], "DELETE", "SCHEDULE", f"Removed scheduled cell slot ID: {sched_id}")
    return jsonify({"success": True})

@app.route('/api/schedule/auto-fill/<sec_id>', methods=['POST'])
@role_required('admin')
def api_auto_fill_schedule(sec_id):
    conn = get_conn()
    cursor = conn.cursor()
    
    # 1. Fetch curriculum pool
    cursor.execute("""
        SELECT SS.SUB_ID, SS.FID, SUB.HOURS_PER_WEEK 
        FROM SECTION_SUBJECTS SS
        JOIN SUBJECTS SUB ON SS.SUB_ID = SUB.SUB_ID
        WHERE SS.SEC_ID = ? AND SS.FID IS NOT NULL
    """, (sec_id,))
    pool = cursor.fetchall()
    
    # 2. Fetch all empty normal time slots (exclude breaks)
    cursor.execute("""
        SELECT SLOT_ID FROM TIME_SLOTS 
        WHERE IS_BREAK = 0 
        AND SLOT_ID NOT IN (SELECT SLOT_ID FROM SCHEDULE WHERE SEC_ID = ?)
    """, (sec_id,))
    empty_slots = [row['SLOT_ID'] for row in cursor.fetchall()]
    
    # 3. Get all available rooms
    cursor.execute("SELECT ROOM_ID FROM ROOMS WHERE IS_AVAILABLE = 1")
    rooms = [row['ROOM_ID'] for row in cursor.fetchall()]
    
    conn.close()
    
    if not pool or not empty_slots or not rooms:
        return jsonify({"success": False, "message": "Insufficient data (subjects mapping, rooms or slots) configured to auto-fill."})
        
    slots_filled = 0
    
    # Simple greedy assignment logic
    for slot_id in empty_slots:
        assigned = False
        for item in pool:
            sub_id = item['SUB_ID']
            fid = item['FID']
            
            # Check subject scheduled hours count vs target hours limit
            conn = get_conn()
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM SCHEDULE WHERE SEC_ID = ? AND SUB_ID = ?", (sec_id, sub_id))
            cur_count = cursor.fetchone()[0]
            conn.close()
            
            if cur_count >= item['HOURS_PER_WEEK']:
                continue # Target hours completed
                
            # Iterate and look for a valid conflict free room
            for room_id in rooms:
                # Validate conflicts using the conflict engine checks
                conflicts = check_slot_conflicts(sec_id, sub_id, fid, room_id, slot_id)
                # Ensure zero critical conflicts
                critical = [c for c in conflicts if c.severity == 'critical']
                if not critical:
                    # Save assignment
                    sched_id = f"{sec_id[:4]}_{slot_id}"
                    conn = get_conn()
                    cursor = conn.cursor()
                    cursor.execute("""
                        INSERT OR REPLACE INTO SCHEDULE (SCHED_ID, SEC_ID, SUB_ID, FID, ROOM_ID, SLOT_ID, CREATED_BY, IS_SUBSTITUTE)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                    """, (sched_id, sec_id, sub_id, fid, room_id, slot_id, session['user_id']))
                    conn.commit()
                    conn.close()
                    
                    slots_filled += 1
                    assigned = True
                    break
            if assigned:
                break
                
    if slots_filled > 0:
        log_audit_trail(session['user_id'], "AUTO_FILL", "SCHEDULE", f"Greedy scheduled {slots_filled} slots automatically for section {sec_id}")
        return jsonify({"success": True, "slots_filled": slots_filled})
    else:
        return jsonify({"success": False, "message": "No slots could be safely allocated without causing scheduling conflicts."})

@app.route('/api/timetable/faculty/<fid>')
@login_required
def api_faculty_timetable(fid):
    conn = get_conn()
    cursor = conn.cursor()
    
    # Days ordered list
    cursor.execute("SELECT DISTINCT DAY FROM TIME_SLOTS")
    days = [r['DAY'] for r in cursor.fetchall()]
    
    # Time headers
    cursor.execute("SELECT DISTINCT START_TIME, END_TIME, SLOT_NUMBER, IS_BREAK FROM TIME_SLOTS ORDER BY SLOT_NUMBER")
    time_headers = [dict(r) for r in cursor.fetchall()]
    
    # Faculty schedules
    cursor.execute("""
        SELECT S.SLOT_ID, S.IS_SUBSTITUTE, SUB.CODE AS SUB_CODE, SEC.NAME AS SEC_NAME, R.NAME AS ROOM_NAME, TS.DAY, TS.SLOT_NUMBER
        FROM SCHEDULE S
        JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID
        JOIN SECTIONS SEC ON S.SEC_ID = SEC.SEC_ID
        JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID
        JOIN TIME_SLOTS TS ON S.SLOT_ID = TS.SLOT_ID
        WHERE S.FID = ?
    """, (fid,))
    schedules = cursor.fetchall()
    conn.close()
    
    # Map schedules to Day and Slot number
    matrix = {}
    for day in days:
        matrix[day] = {}
    for s in schedules:
        matrix[s['DAY']][s['SLOT_NUMBER']] = dict(s)
        
    return jsonify({
        "days": days,
        "time_headers": time_headers,
        "matrix": matrix
    })

@app.route('/api/timetable/room/<room_id>')
@role_required('admin')
def api_room_timetable(room_id):
    conn = get_conn()
    cursor = conn.cursor()
    
    # Days
    cursor.execute("SELECT DISTINCT DAY FROM TIME_SLOTS")
    days = [r['DAY'] for r in cursor.fetchall()]
    
    # Time slots
    cursor.execute("SELECT DISTINCT START_TIME, END_TIME, SLOT_NUMBER, IS_BREAK FROM TIME_SLOTS ORDER BY SLOT_NUMBER")
    time_headers = [dict(r) for r in cursor.fetchall()]
    
    # Room occupancies
    cursor.execute("""
        SELECT S.SLOT_ID, S.IS_SUBSTITUTE, SUB.CODE AS SUB_CODE, SEC.NAME AS SEC_NAME, F.INITIALS AS FAC_INITIALS, TS.DAY, TS.SLOT_NUMBER
        FROM SCHEDULE S
        JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID
        JOIN SECTIONS SEC ON S.SEC_ID = SEC.SEC_ID
        JOIN FACULTY F ON S.FID = F.FID
        JOIN TIME_SLOTS TS ON S.SLOT_ID = TS.SLOT_ID
        WHERE S.ROOM_ID = ?
    """, (room_id,))
    schedules = cursor.fetchall()
    conn.close()
    
    matrix = {}
    for day in days:
        matrix[day] = {}
    for s in schedules:
        matrix[s['DAY']][s['SLOT_NUMBER']] = dict(s)
        
    return jsonify({
        "days": days,
        "time_headers": time_headers,
        "matrix": matrix
    })


# ----------------- FACULTY WORKSPACE -----------------

@app.route('/faculty/dashboard')
@role_required('faculty')
def faculty_dashboard():
    fid = session['user_id']
    conn = get_conn()
    cursor = conn.cursor()
    
    # Workload summary
    cursor.execute("SELECT COUNT(*) FROM SCHEDULE WHERE FID = ?", (fid,))
    hours_scheduled = cursor.fetchone()[0] or 0
    cursor.execute("SELECT MAX_HOURS_PER_WEEK FROM FACULTY WHERE FID = ?", (fid,))
    max_hours = cursor.fetchone()[0] or 18
    
    fac_stats = {
        "hours_scheduled": hours_scheduled,
        "max_hours": max_hours
    }
    
    # Timetable Days
    cursor.execute("SELECT DISTINCT DAY FROM TIME_SLOTS")
    days = [r['DAY'] for r in cursor.fetchall()]
    
    # Time slot headers
    cursor.execute("SELECT DISTINCT START_TIME, END_TIME, SLOT_NUMBER, IS_BREAK FROM TIME_SLOTS ORDER BY SLOT_NUMBER")
    time_headers = cursor.fetchall()
    
    # Personal schedules matrix
    cursor.execute("""
        SELECT S.SLOT_ID, S.IS_SUBSTITUTE, SUB.CODE AS SUB_CODE, SUB.NAME AS SUB_NAME, SEC.NAME AS SEC_NAME, R.NAME AS ROOM_NAME, TS.DAY, TS.SLOT_NUMBER
        FROM SCHEDULE S
        JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID
        JOIN SECTIONS SEC ON S.SEC_ID = SEC.SEC_ID
        JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID
        JOIN TIME_SLOTS TS ON S.SLOT_ID = TS.SLOT_ID
        WHERE S.FID = ?
    """, (fid,))
    schedules = cursor.fetchall()
    conn.close()
    
    # Build schedule matrix
    matrix = {}
    for day in days:
        matrix[day] = {}
    for s in schedules:
        matrix[s['DAY']][s['SLOT_NUMBER']] = dict(s)
        
    return render_template('faculty_dashboard.html', active_page='dashboard', fac_stats=fac_stats, days=days, time_headers=time_headers, matrix=matrix)


# ----------------- STUDENT WORKSPACE -----------------

@app.route('/student/dashboard')
@role_required('student')
def student_dashboard():
    sid = session['user_id']
    conn = get_conn()
    cursor = conn.cursor()
    
    # Get student profile
    cursor.execute("""
        SELECT S.*, SEC.NAME AS SEC_NAME, U.AVATAR_COLOR
        FROM STUDENTS S
        JOIN USERS U ON S.SID = U.UID
        LEFT JOIN SECTIONS SEC ON S.SEC_ID = SEC.SEC_ID
        WHERE S.SID = ?
    """, (sid,))
    stud_profile = cursor.fetchone()
    
    if not stud_profile or not stud_profile['SEC_ID']:
        conn.close()
        return "You are currently not assigned to any class section. Please contact the administrator."
        
    sec_id = stud_profile['SEC_ID']
    
    # Timetable Days
    cursor.execute("SELECT DISTINCT DAY FROM TIME_SLOTS")
    days = [r['DAY'] for r in cursor.fetchall()]
    
    # Time slot headers
    cursor.execute("SELECT DISTINCT START_TIME, END_TIME, SLOT_NUMBER, IS_BREAK FROM TIME_SLOTS ORDER BY SLOT_NUMBER")
    time_headers = cursor.fetchall()
    
    # Section schedule matrix
    cursor.execute("""
        SELECT S.SLOT_ID, S.IS_SUBSTITUTE, SUB.CODE AS SUB_CODE, SUB.NAME AS SUB_NAME, R.NAME AS ROOM_NAME, F.INITIALS AS FAC_INITIALS, U.NAME AS FAC_NAME, TS.DAY, TS.SLOT_NUMBER
        FROM SCHEDULE S
        JOIN SUBJECTS SUB ON S.SUB_ID = SUB.SUB_ID
        JOIN ROOMS R ON S.ROOM_ID = R.ROOM_ID
        JOIN FACULTY F ON S.FID = F.FID
        JOIN USERS U ON F.FID = U.UID
        JOIN TIME_SLOTS TS ON S.SLOT_ID = TS.SLOT_ID
        WHERE S.SEC_ID = ?
    """, (sec_id,))
    schedules = cursor.fetchall()
    conn.close()
    
    # Build schedule matrix
    matrix = {}
    for day in days:
        matrix[day] = {}
    for s in schedules:
        matrix[s['DAY']][s['SLOT_NUMBER']] = dict(s)
        
    return render_template('student_dashboard.html', active_page='dashboard', stud_profile=stud_profile, days=days, time_headers=time_headers, matrix=matrix)


# ----------------- EXPORT ACTIONS -----------------

@app.route('/export/csv/<sec_id>')
@login_required
def export_csv(sec_id):
    csv_data = export_section_csv(sec_id)
    # Return file response
    output = io.BytesIO()
    output.write(csv_data.encode('utf-8'))
    output.seek(0)
    return send_file(
        output,
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"timetable_section_{sec_id}.csv"
    )

@app.route('/export/pdf/<sec_id>')
@login_required
def export_pdf(sec_id):
    filepath = os.path.join(os.path.dirname(__file__), 'static', 'assets', f'timetable_print_{sec_id}.pdf')
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    
    try:
        export_section_pdf(sec_id, filepath)
    except Exception as e:
        flash(f"PDF Export error: {str(e)}", "error")
        return redirect(url_for('dashboard_redirect'))
        
    return send_file(filepath, as_attachment=True, download_name=f"timetable_print_{sec_id}.pdf")


# ----------------- INITIALIZATION -----------------

if __name__ == '__main__':
    init_db()
    # In order to make it publicly accessible on the web, let's run it on host='0.0.0.0'
    app.run(host='0.0.0.0', port=5000, debug=True)
