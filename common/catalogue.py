"""Event catalogue (spec 4.2): producer, consumers, required data fields. Single source of truth for
contract tests, the local bus, the HTTP event hub and the Service Bus subscription script."""
CATALOGUE = {
    "PatientRegistered": ("patient", ["billing", "emr", "notification"], ["patient_id"]),
    "AppointmentBooked": ("appointment", ["notification", "doctor_staff", "operations"], ["appointment_id", "patient_id", "doctor_id", "slot"]),
    "AppointmentRescheduled": ("appointment", ["notification", "doctor_staff", "operations"], ["appointment_id", "patient_id", "doctor_id", "slot"]),
    "AppointmentCancelled": ("appointment", ["notification", "doctor_staff", "operations"], ["appointment_id", "patient_id", "doctor_id", "slot"]),
    "PatientCheckedIn": ("appointment", ["emr", "operations"], ["appointment_id", "time"]),
    "LabOrdered": ("emr", ["lab"], ["order_id", "tests"]),
    "LabResultReady": ("lab", ["emr", "notification", "billing", "lab_results_agent"], ["order_id", "result_ref", "abnormal"]),
    "CriticalLabValueDetected": ("lab", ["notification", "lab_results_agent"], ["order_id", "test", "value"]),
    "PrescriptionIssued": ("emr", ["pharmacy", "pharmacy_safety_agent"], ["prescription_id", "items"]),
    "MedicationDispensed": ("pharmacy", ["billing", "emr"], ["prescription_id", "items"]),
    "StockBelowReorderLevel": ("pharmacy", ["notification", "operations"], ["drug_id", "level"]),
    "EncounterClosed": ("emr", ["billing", "clinical_docs_agent"], ["encounter_id", "services"]),
    "PatientAdmitted": ("bed_ward", ["billing", "emr", "notification", "operations"], ["admission_id", "bed_id"]),
    "PatientDischarged": ("bed_ward", ["billing", "emr", "notification", "operations"], ["admission_id", "bed_id"]),
    "InvoiceGenerated": ("billing", ["notification"], ["invoice_id", "amount"]),
    "PaymentReceived": ("billing", ["notification"], ["invoice_id", "amount"]),
}
ENVELOPE = ["event_id", "event_type", "event_version", "occurred_at", "producer", "correlation_id", "traceparent", "data"]
