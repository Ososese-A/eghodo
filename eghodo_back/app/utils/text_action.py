import re


def clean(value, most=200):
    """One tidy line of text, or an empty string when something else was sent."""
    return re.sub(r"\s+", " ", value).strip()[:most] if isinstance(value, str) else ""


def clean_lines(value, most=2000):
    if not isinstance(value, str):
        return ""
    lines = (re.sub(r"[^\S\n]+", " ", line).strip() for line in value.replace("\r", "").split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:most]


def clean_email(value):
    email = clean(value, 200).lower()
    return email if re.fullmatch(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+", email) else ""


def clean_phone(value):
    phone = re.sub(r"[^\d+]", "", clean(value, 40))
    return phone if re.fullmatch(r"\+?\d{7,15}", phone) else ""


def numbers_in(text):
    """Every number as plain digits, so that 1,250.0 and 1250 count as the same one."""
    found = re.findall(r"\d[\d,]*(?:\.\d+)?", text or "")
    return {format(float(number.replace(",", "")), "g") for number in found}


def money(amount):
    return f"₦{amount:,.0f}"
