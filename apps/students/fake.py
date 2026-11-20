"""FAKE student and guardian data for development and testing. Never real people."""

import random

FIRST_NAMES = [
    "Aarav", "Aditi", "Akash", "Ananya", "Arjun", "Diya", "Farhan", "Gauri", "Harsh", "Ishita",
    "Jaya", "Kabir", "Kavya", "Lakshmi", "Manav", "Meera", "Nikhil", "Pooja", "Rahul", "Riya",
    "Sahil", "Sana", "Tanvi", "Uday", "Varun", "Zoya", "Imran", "Neha", "Rohan", "Sneha",
]
SURNAMES = [
    "Sharma", "Verma", "Iyer", "Nair", "Reddy", "Patel", "Das", "Khan", "Singh", "Gupta",
    "Joshi", "Menon", "Pillai", "Rao", "Shaikh", "Banerjee", "Mehta", "Kulkarni", "Yadav", "Bose",
]
FATHER_NAMES = ["Rajesh", "Suresh", "Mahesh", "Anil", "Vijay", "Sanjay", "Ashok", "Ravi", "Salim", "Prakash"]
MOTHER_NAMES = ["Sunita", "Anita", "Kavita", "Rekha", "Geeta", "Shabana", "Lata", "Usha", "Meena", "Priya"]
CLASSES = ["BA Year 1", "BA Year 2", "BA Year 3", "BSc Year 1", "BSc Year 2", "BCom Year 1"]
SECTIONS = ["A", "B", "C"]


def fake_phone(rng):
    # 9-series numbers starting 90000: clearly fake for development.
    return "90000" + "".join(str(rng.randint(0, 9)) for _ in range(5))


def fake_family(rng):
    surname = rng.choice(SURNAMES)
    return {
        "surname": surname,
        "father": f"{rng.choice(FATHER_NAMES)} {surname}",
        "mother": f"{rng.choice(MOTHER_NAMES)} {surname}",
        "father_phone": fake_phone(rng),
        "mother_phone": fake_phone(rng),
    }


def fake_students(count, prefix, seed=1):
    """Yield dicts of fake students. About 1 in 8 shares a family with the previous one (siblings)."""
    rng = random.Random(seed)
    family = fake_family(rng)
    for i in range(1, count + 1):
        if rng.random() > 0.125:
            family = fake_family(rng)
        year = rng.randint(2004, 2008)
        has_mother = rng.random() < 0.6
        yield {
            "admission_number": f"{prefix}-{i:05d}",
            "full_name": f"{rng.choice(FIRST_NAMES)} {family['surname']}",
            "date_of_birth": f"{rng.randint(1, 28):02d}-{rng.randint(1, 12):02d}-{year}",
            "gender": rng.choice(["male", "female"]),
            "class": rng.choice(CLASSES),
            "section": rng.choice(SECTIONS),
            "admission_date": f"01-07-{rng.randint(2023, 2025)}",
            "phone": fake_phone(rng) if rng.random() < 0.5 else "",
            "address": f"{rng.randint(1, 200)} Fake Street, Demo Town",
            "status": "active",
            "guardian1_name": family["father"],
            "guardian1_relation": "father",
            "guardian1_phone": family["father_phone"],
            "guardian2_name": family["mother"] if has_mother else "",
            "guardian2_relation": "mother" if has_mother else "",
            "guardian2_phone": family["mother_phone"] if has_mother else "",
        }
