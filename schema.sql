-- Phase 2: Enterprise Hospital Database Schema (PostgreSQL)

CREATE TABLE doctors (
    doctor_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    first_name VARCHAR(50) NOT NULL,
    last_name VARCHAR(50) NOT NULL,
    email VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL, -- Managed by Spring Security BCrypt
    role VARCHAR(20) DEFAULT 'RADIOLOGIST'
);

CREATE TABLE patients (
    patient_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mrn VARCHAR(50) UNIQUE NOT NULL, -- Medical Record Number
    first_name VARCHAR(50) NOT NULL,
    last_name VARCHAR(50) NOT NULL,
    date_of_birth DATE NOT NULL,
    gender VARCHAR(10)
);

CREATE TABLE scans (
    scan_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id UUID REFERENCES patients(patient_id),
    upload_timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    file_path VARCHAR(255) NOT NULL, -- Path to NIfTI/DICOM zip on S3/MinIO
    slice_count INT NOT NULL
);

CREATE TABLE ai_predictions (
    prediction_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    scan_id UUID REFERENCES scans(scan_id),
    doctor_id UUID REFERENCES doctors(doctor_id),
    analysis_timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    classification VARCHAR(50) NOT NULL, -- 'Healthy Tissue' or 'Malignant Lesion'
    confidence_score DECIMAL(5,2) NOT NULL,
    liver_slices_detected INT NOT NULL,
    lesion_slices_detected INT NOT NULL,
    suspicious_slice_array JSONB, -- Stores the JSON array of slice indices
    pdf_report_path VARCHAR(255) -- Path to the generated PDF
);