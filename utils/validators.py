import re

def validate_email(email: str) -> bool:
    """Validate email format."""
    pattern = r'^[\w\.-]+@[\w\.-]+\.\w+$'
    return bool(re.match(pattern, email))

def validate_phone(phone: str) -> bool:
    """Validate optional phone number."""
    if not phone:
        return True
    pattern = r'^\+?1?\d{9,15}$'
    return bool(re.match(pattern, phone))

def validate_initials(initials: str) -> bool:
    """Validate faculty initials (2-4 uppercase characters/letters or dots)."""
    pattern = r'^[a-zA-Z\.]{2,6}$'
    return bool(re.match(pattern, initials))

def validate_time(time_str: str) -> bool:
    """Validate 24-hour time format (HH:MM)."""
    pattern = r'^([01]\d|2[0-3]):([0-5]\d)$'
    return bool(re.match(pattern, time_str))
