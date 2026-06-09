# ⏰ Smart Timetable Management System (Smart TMS)

A visually stunning, fully-featured, conflict-aware **Full-Stack Timetable Management System** built with **Python (Flask) + SQLite3** on the backend and a modern **Glassmorphic Dark UI** (using HTML5, Vanilla CSS, and JS) on the frontend. 

It is designed to automate academic class allocations, manage rosters dynamically, and actively prevent scheduling conflicts in real-time.

---

## 🎨 UI/UX Design: "Deep Space Academic"
- **Glassmorphism:** Elegant card layouts utilizing `backdrop-filter: blur()`, semi-transparent panels, and subtle glowing borders.
- **Micro-Animations:** Fluid slide-in sidebar menus, hovering card lift effects, and pulsing error markers.
- **Dynamic Icons & Avatars:** Clean initials-based avatars styled instantly using predefined matching color palettes.
- **Section Health & Completion Scores:** Real-time visual progress circular conic-gradients displaying sections' scheduling health (0–100%).

---

## ⚡ Real-Time Conflict Prevention Engine
The backend detects and warns against multiple layers of schedule conflicts dynamically:
- `FACULTY_DOUBLE_BOOKED`: Prevents an instructor from teaching two classes simultaneously.
- `ROOM_DOUBLE_BOOKED`: Blocks booking a room for multiple classes in the same period.
- `SECTION_OVERLOADED`: Restricts a class section from having overlapping classes.
- `SUBJECT_HOURS_EXCEEDED`: Restricts scheduling a subject beyond its weekly curriculum hours.
- `FACULTY_OVERLOADED`: Alerts if an instructor's teaching hours exceed their weekly maximum capacity.
- `ROOM_CAPACITY_BREACH`: Warns if the section student strength exceeds the room's seating capacity.
- `CONSECUTIVE_OVERLOAD`: Fatigue alert when a teacher is scheduled for 4+ consecutive lectures on a single day.
- `SUBJECT_NOT_ASSIGNED`: Highlights scheduled section subjects lacking a mapped tutor.

---

## 🤖 Smart Auto-Scheduler Algorithm
Admin can trigger the **"Auto-Fill Timetable"** engine for any class section. The scheduler:
1. Resolves mapped subjects and target hours.
2. Identifies empty, unallocated normal slots.
3. Performs greedy search loops matching available conflict-free rooms and teachers.
4. Auto-commits matches instantly, saving hours of manual scheduling.

---

## 📁 Key Features
- **Roster CRUD Managers:** Manage Faculty workloads, Subjects curriculum, Rooms capacity, Student enrollments, and Section Semesters dynamically.
- **Time Slot Timeline Cloner:** Configure the institutional day structure and clone settings to other weekdays with one click.
- **Export Filters:** Pretty-printed PDF timetables (using `reportlab` layout grids) and one-click CSV file downloads.
- **Audit Trails Log:** Records administrative actions (UID, target table, timestamp) for transparency.

---

## ⚙️ Local Installation & Setup

1. **Clone the repository:**
   ```bash
   git clone https://github.com/INFINITYv69/SMART-TMS.git
   cd SMART-TMS
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Run the server:**
   ```bash
   python app.py
   ```
4. Access the portal at `http://127.0.0.1:5000` in your web browser. 
5. On the first launch, it will guide you to configure your first **Administrator** credentials.

---

## ☁️ Deploying on PythonAnywhere (Free Forever)
Because PythonAnywhere provides a persistent filesystem, it is perfect for hosting SQLite3 web apps.

1. Create a free account on [PythonAnywhere](https://www.pythonanywhere.com/).
2. Upload your project code as a `.zip` archive and unzip it inside your Home directory (e.g. `/home/INFINITYv69/SMART-TMS`).
3. Open a **Bash Console** and run:
   ```bash
   pip3.13 install --user Flask reportlab Pillow
   ```
4. Go to the **Web** tab -> **Add a new web app** -> **Manual Configuration** (select the corresponding Python version).
5. Open your WSGI file and set the paths matching your uppercase username directory:
   ```python
   import sys
   import os

   path = '/home/INFINITYv69/SMART-TMS'
   if path not in sys.path:
       sys.path.append(path)

   from app import app as application
   ```
6. Save the file and click **Reload**. Your site is now live worldwide!
