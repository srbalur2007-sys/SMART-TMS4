// Central JavaScript - Main Application Logic

document.addEventListener('DOMContentLoaded', () => {
    // 1. Live Clock
    const clockEl = document.getElementById('realtime-clock');
    if (clockEl) {
        setInterval(() => {
            const now = new Date();
            clockEl.textContent = now.toLocaleDateString() + ' | ' + now.toLocaleTimeString();
        }, 1000);
    }

    // 2. Initials Auto-generation
    const facultyNameInput = document.getElementById('faculty_name');
    const initialsInput = document.getElementById('faculty_initials');
    if (facultyNameInput && initialsInput) {
        facultyNameInput.addEventListener('input', (e) => {
            const name = e.target.value;
            const parts = name.trim().split(/\s+/);
            let initials = '';
            if (parts.length > 0 && parts[0]) {
                // e.g. Dr. Sunil Kumar -> DSK or Sunil Kumar -> SK
                initials = parts.map(p => p[0].toUpperCase()).join('').substring(0, 4);
            }
            initialsInput.value = initials;
        });
    }

    // 3. Confirm Deletions
    document.querySelectorAll('.btn-delete-confirm').forEach(btn => {
        btn.addEventListener('click', (e) => {
            if (!confirm('Are you sure you want to perform this destructive deletion? This cannot be undone.')) {
                e.preventDefault();
            }
        });
    });
});

// Modal Utilities
function openModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) {
        modal.classList.add('active');
    }
}

function closeModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) {
        modal.classList.remove('active');
    }
}
