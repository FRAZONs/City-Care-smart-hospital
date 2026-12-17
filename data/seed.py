"""Synthetic data only (fixed content, no real people). Used to seed services and the RAG knowledge base."""
PASSWORD = "Passw0rd!"  # synthetic dev password for every seeded user; real deployments use Key Vault / Entra ID
DEPARTMENTS = ["general_medicine", "dermatology", "cardiology", "pediatrics"]
DOCTORS = [
    {"id": "D-1", "name": "Dr. Asha Rao", "department": "dermatology"},
    {"id": "D-2", "name": "Dr. Vikram Shah", "department": "general_medicine"},
    {"id": "D-3", "name": "Dr. Meera Iyer", "department": "cardiology"},
    {"id": "D-4", "name": "Dr. Kabir Nair", "department": "dermatology"},
]
USERS = [  # username, role, patient_id, staff_id
    ("patient1", "patient", "P-SEED01", None), ("patient2", "patient", "P-SEED02", None),
    ("reception1", "receptionist", None, None), ("doctor1", "doctor", None, "D-1"), ("doctor2", "doctor", None, "D-2"),
    ("nurse1", "nurse", None, None), ("lab1", "lab_technician", None, None), ("pharmacist1", "pharmacist", None, None),
    ("billing1", "billing_officer", None, None), ("admin1", "administrator", None, None), ("sre1", "sre", None, None),
]
PATIENTS = [
    {"id": "P-SEED01", "name": "Test Patient One", "dob": "1990-01-01", "phone": "+910000000001", "consent": True},
    {"id": "P-SEED02", "name": "Test Patient Two", "dob": "1985-05-05", "phone": "+910000000002", "consent": True},
]
DRUGS = [  # id, name, category, stock, reorder level, unit price
    ("DR-AMOX", "Amoxicillin 500mg", "antibiotic", 100, 20, 5.0), ("DR-PCM", "Paracetamol 500mg", "analgesic", 500, 100, 1.0),
    ("DR-IBU", "Ibuprofen 400mg", "analgesic", 300, 50, 2.0), ("DR-WARF", "Warfarin 5mg", "anticoagulant", 60, 20, 3.0),
    ("DR-ASP", "Aspirin 75mg", "antiplatelet", 200, 40, 1.5),
]
LAB_RANGES = {  # test -> low, high, critical_low, critical_high, unit
    "hemoglobin": (12.0, 17.0, 7.0, 20.0, "g/dL"), "glucose": (70.0, 140.0, 40.0, 500.0, "mg/dL"),
    "potassium": (3.5, 5.1, 2.5, 6.5, "mmol/L"), "wbc": (4.0, 11.0, 1.0, 30.0, "10^3/uL"),
}
TARIFF = {"consultation": 500.0, "lab_test": 300.0, "bed_day": 2000.0}
WARDS = {"general": 6, "icu": 2}
# Knowledge base for RAG (synthetic / public-style guidance). Each passage carries its source for citations.
KB = [
    {"id": "faq-1", "source": "Hospital FAQ", "text": "Outpatient visiting hours are 9 am to 8 pm. Emergency department is open 24 hours."},
    {"id": "faq-2", "source": "Hospital FAQ", "text": "Departments: general medicine, dermatology, cardiology, pediatrics. Appointments can be booked, rescheduled or cancelled up to 2 hours before the visit."},
    {"id": "faq-3", "source": "Insurance Policy", "text": "Insurance claims need an ID proof, an insurance card and a discharge summary. Cashless claims are pre-checked before submission."},
    {"id": "tri-1", "source": "Triage Protocol (synthetic)", "text": "Severe chest pain, difficulty breathing, signs of stroke such as face drooping or slurred speech, heavy bleeding or loss of consciousness are emergency red flags: escalate to a nurse immediately."},
    {"id": "tri-2", "source": "Triage Protocol (synthetic)", "text": "Skin rash without fever or breathing problems is usually routine urgency and is directed to dermatology."},
    {"id": "drug-1", "source": "Drug Interaction Reference (synthetic)", "text": "Warfarin combined with aspirin or ibuprofen increases bleeding risk. Pharmacist review required."},
    {"id": "drug-2", "source": "Drug Interaction Reference (synthetic)", "text": "Amoxicillin is a penicillin-class antibiotic and must not be given to patients with a penicillin allergy."},
    {"id": "drug-3", "source": "Dosage Reference (synthetic)", "text": "Paracetamol adult dose: up to 1000 mg per dose, maximum 4000 mg in 24 hours."},
    {"id": "lab-1", "source": "Lab Reference Guide (synthetic)", "text": "Hemoglobin normal range 12 to 17 g/dL; below 7 g/dL is critical. Potassium normal 3.5 to 5.1 mmol/L; above 6.5 is critical."},
    {"id": "tar-1", "source": "Tariff Rules", "text": "Consultation 500, each lab test 300, bed day 2000. Every charge needs a billing code before claim submission."},
]
INTERACTIONS = [({"DR-WARF", "DR-ASP"}, "drug-1"), ({"DR-WARF", "DR-IBU"}, "drug-1")]
DRUG_ALLERGY_CLASS = {"DR-AMOX": "penicillin"}
MAX_DAILY_DOSE_MG = {"DR-PCM": 4000}
