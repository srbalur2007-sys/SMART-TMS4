// Schedule Builder Interactive Grid Manager

let currentSecId = '';
let selectedSlotId = '';
let selectedDay = '';
let selectedSlotNum = '';

document.addEventListener('DOMContentLoaded', () => {
    const secSelect = document.getElementById('scheduler-section-select');
    if (secSelect) {
        secSelect.addEventListener('change', (e) => {
            currentSecId = e.target.value;
            loadSectionTimetable(currentSecId);
        });
        // Init load if preselected
        if (secSelect.value) {
            currentSecId = secSelect.value;
            loadSectionTimetable(currentSecId);
        }
    }

    // Modal forms submission for slot assignment
    const assignForm = document.getElementById('assign-slot-form');
    if (assignForm) {
        assignForm.addEventListener('submit', (e) => {
            e.preventDefault();
            verifyAndSubmitAssignment();
        });
    }
});

function loadSectionTimetable(secId) {
    if (!secId) {
        clearGrid();
        return;
    }

    fetch(`/api/timetable/section/${secId}`)
        .then(res => res.json())
        .then(data => {
            renderTimetableGrid(data.slots, data.schedule, data.health_score);
        })
        .catch(err => {
            console.error(err);
            Toast.error("Failed to load section timetable data.");
        });
}

function clearGrid() {
    document.querySelectorAll('.grid-cell-content').forEach(cell => {
        cell.innerHTML = '<span class="text-secondary" style="font-size: 10px;">Free</span>';
        cell.parentElement.className = 'grid-cell selectable';
    });
    const healthEl = document.getElementById('health-score-value');
    if (healthEl) healthEl.innerText = '0%';
    const progressEl = document.getElementById('health-progress');
    if (progressEl) progressEl.style.background = 'conic-gradient(var(--bg-tertiary) 0deg, var(--bg-tertiary) 0deg)';
}

function renderTimetableGrid(slots, schedule, healthScore) {
    clearGrid();
    
    // Update Health Score UI
    const healthEl = document.getElementById('health-score-value');
    if (healthEl) healthEl.innerText = healthScore + '%';
    const progressEl = document.getElementById('health-progress');
    if (progressEl) {
        const degrees = (healthScore / 100) * 360;
        let color = 'var(--accent-red)';
        if (healthScore >= 75) color = 'var(--accent-teal)';
        else if (healthScore >= 45) color = 'var(--accent-amber)';
        progressEl.style.background = `conic-gradient(${color} ${degrees}deg, var(--bg-tertiary) ${degrees}deg)`;
    }

    // Populate scheduled slots
    schedule.forEach(item => {
        const cell = document.getElementById(`cell-${item.SLOT_ID}`);
        if (cell) {
            const typeClass = (item.TYPE || '').toLowerCase();
            const badgeText = item.TYPE || 'Theory';
            
            let cardHtml = `
                <div class="schedule-card ${typeClass}" onclick="handleCellClick('${item.SCHED_ID}', '${item.SLOT_ID}', true, event)">
                    <div class="schedule-card-subject">${item.SUB_CODE}</div>
                    <div class="schedule-card-info">
                        <span>${item.INITIALS} • RM-${item.ROOM_NAME}</span>
                        <span class="schedule-card-tag">${badgeText}</span>
                    </div>
                    ${item.IS_SUBSTITUTE ? '<span style="position:absolute; top:4px; right:4px; font-size:10px;">✏️</span>' : ''}
                </div>
            `;
            const contentContainer = cell.querySelector('.grid-cell-content');
            if (contentContainer) {
                contentContainer.innerHTML = cardHtml;
            }
            cell.className = 'grid-cell'; // Remove selectable class to block double click assignment direct popup
        }
    });
}

function handleCellClick(id, slotId, isFilled, event) {
    if (event) event.stopPropagation();
    selectedSlotId = slotId;

    if (isFilled) {
        // Option to Delete / Edit slot
        if (confirm("Do you want to delete this schedule assignment?")) {
            deleteSchedule(id);
        }
    } else {
        // Open Assignment Modal
        document.getElementById('modal_slot_id').value = slotId;
        
        // Fetch valid dropdown pools for the section
        fetch(`/api/pools?sec_id=${currentSecId}&slot_id=${slotId}`)
            .then(res => res.json())
            .then(data => {
                populateSelect('assign_subject_faculty', data.subjects_faculty, (item) => `${item.SUB_CODE} - ${item.SUB_NAME} (${item.FAC_INITIALS || 'No Teacher Assigned'})`, 'SUB_ID|FID');
                populateSelect('assign_room', data.rooms, (item) => `${item.NAME} (${item.TYPE} - Cap: ${item.CAPACITY})`, 'ROOM_ID');
                
                openModal('assign-slot-modal');
            })
            .catch(err => {
                console.error(err);
                Toast.error("Failed to load assignment options.");
            });
    }
}

function populateSelect(selectId, items, labelFunc, valKeyAttr) {
    const select = document.getElementById(selectId);
    select.innerHTML = '<option value="">-- Select --</option>';
    items.forEach(item => {
        let value = '';
        if (valKeyAttr.includes('|')) {
            const keys = valKeyAttr.split('|');
            value = keys.map(k => item[k]).join('|');
        } else {
            value = item[valKeyAttr];
        }
        
        const option = document.createElement('option');
        option.value = value;
        option.textContent = labelFunc(item);
        select.appendChild(option);
    });
}

function verifyAndSubmitAssignment() {
    const subFacVal = document.getElementById('assign_subject_faculty').value;
    const roomId = document.getElementById('assign_room').value;
    const isSub = document.getElementById('assign_substitute').checked ? 1 : 0;
    const note = document.getElementById('assign_note').value;

    if (!subFacVal || !roomId) {
        Toast.warning("Please fill all required fields.");
        return;
    }

    const [subId, fid] = subFacVal.split('|');

    // Make Conflict Check Request first
    fetch('/api/conflict-check', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            sec_id: currentSecId,
            sub_id: subId,
            fid: fid,
            room_id: roomId,
            slot_id: selectedSlotId
        })
    })
    .then(res => res.json())
    .then(data => {
        if (data.conflicts && data.conflicts.length > 0) {
            let critical = data.conflicts.some(c => c.severity === 'critical');
            let descList = data.conflicts.map(c => `• [${c.severity.toUpperCase()}] ${c.description}`).join('\n');
            
            if (critical) {
                alert(`Cannot assign slot due to CRITICAL conflicts:\n\n${descList}`);
            } else {
                if (confirm(`Warnings detected:\n\n${descList}\n\nDo you want to override and assign anyway?`)) {
                    submitAssignment(subId, fid, roomId, isSub, note, true);
                }
            }
        } else {
            submitAssignment(subId, fid, roomId, isSub, note, false);
        }
    });
}

function submitAssignment(subId, fid, roomId, isSubstitute, note, override) {
    fetch('/api/schedule/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            sec_id: currentSecId,
            sub_id: subId,
            fid: fid,
            room_id: roomId,
            slot_id: selectedSlotId,
            is_substitute: isSubstitute,
            note: note,
            override: override
        })
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            Toast.success("Schedule slot assigned successfully.");
            closeModal('assign-slot-modal');
            loadSectionTimetable(currentSecId);
            // Reset Form fields
            document.getElementById('assign-slot-form').reset();
        } else {
            Toast.error(data.message || "Failed to assign schedule slot.");
        }
    });
}

function deleteSchedule(schedId) {
    fetch(`/api/schedule/delete/${schedId}`, { method: 'DELETE' })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                Toast.success("Slot deleted successfully.");
                loadSectionTimetable(currentSecId);
            } else {
                Toast.error("Failed to delete slot.");
            }
        });
}

function autoFillSchedule() {
    if (!currentSecId) {
        Toast.warning("Please select a section first.");
        return;
    }
    
    if (confirm("This will automatically greedily schedule open slots based on subject weekly limits and teacher availability. Continue?")) {
        fetch(`/api/schedule/auto-fill/${currentSecId}`, { method: 'POST' })
            .then(res => res.json())
            .then(data => {
                if (data.success) {
                    Toast.success(`Auto-fill completed successfully! Assigned ${data.slots_filled} slots.`);
                    loadSectionTimetable(currentSecId);
                } else {
                    Toast.error(data.message || "Auto-fill execution failed.");
                }
            });
    }
}
