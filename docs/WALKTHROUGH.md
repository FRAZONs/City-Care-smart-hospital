# Role walkthrough videos

Four narrated screen recordings (patient, receptionist, doctor, administrator) in `docs/evidence/videos/`. They follow one story: a patient books, and the same booking flows to reception, the doctor and the administrator.
All people are synthetic. Passwords for every demo account: `Passw0rd!`.

| Video | Role (login) | What it shows |
|---|---|---|
| `01_patient_books_appointment.mp4` | Patient (`karthik.iyer`) | Home page, sign in, AI concierge books a cardiology visit, confirmation, appointments, insurance, feedback, agent memory |
| `02_receptionist_front_desk.mp4` | Receptionist (`reception1`) | The booking is already on the front desk, check-in issues a queue token, staff assistant with memory, service request |
| `03_doctor_consultation.mp4` | Doctor (`dr.meera.iyer`) | The patient is on her schedule and in her queue, calls the next patient, clinical assistant (drug interaction), assigns a ward task |
| `04_administrator_overview.mp4` | Administrator (`admin1`) | Day view of every doctor's appointments, add staff, approve a large claim, feedback, Grafana, monitoring |

Re-record with `python frontend/record_videos.py [01 02 ...]` against a running server (needs `pip install playwright imageio-ffmpeg`).
