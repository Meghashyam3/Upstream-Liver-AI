from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

import streamlit as st
import numpy as np
import os
import sys
import cv2
import requests
import time
from datetime import datetime
from dotenv import load_dotenv
import plotly.graph_objects as go

load_dotenv()

API_URL = os.getenv("API_URL", "http://localhost:8000")

st.set_page_config(page_title="Upstream Clinical", layout="wide", page_icon="🌿")

# --- CUSTOM CSS ---
st.markdown("""
<style>
    /* Global Background and Typography */
    .stApp {
        background-color: #F4F7F6;
        font-family: 'Inter', 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    }
    
    /* Hide Streamlit branding */
    #MainMenu {visibility: hidden;}
    footer {visibility: hidden;}
    header {visibility: hidden;}

    /* Sidebar Styling */
    [data-testid="stSidebar"] {
        background-color: #ffffff;
        border-right: 1px solid #E5E7EB;
        box-shadow: 2px 0 10px rgba(0,0,0,0.02);
    }
    
    /* Buttons */
    div.stButton > button:first-child {
        background-color: #087F5B;
        color: white;
        border-radius: 8px;
        border: none;
        padding: 0.5rem 1rem;
        font-weight: 600;
        transition: all 0.2s ease-in-out;
    }
    div.stButton > button:first-child:hover {
        background-color: #099268;
        box-shadow: 0 4px 6px -1px rgba(8, 127, 91, 0.2);
    }
    
    /* Top Banner Styling */
    .dashboard-banner {
        background: linear-gradient(135deg, #087F5B 0%, #12B886 100%);
        padding: 30px;
        border-radius: 12px;
        color: white;
        margin-bottom: 30px;
        box-shadow: 0 4px 15px rgba(8, 127, 91, 0.15);
    }
    .dashboard-banner h1 {
        color: white !important;
        margin-top: 0;
        padding-top: 0;
    }
    .dashboard-banner p {
        color: rgba(255, 255, 255, 0.9);
        font-size: 1.1rem;
    }

    /* Cards */
    .floating-card {
        background: white;
        padding: 20px;
        border-radius: 12px;
        box-shadow: 0 2px 8px rgba(0,0,0,0.04);
        border: 1px solid #E5E7EB;
        margin-bottom: 20px;
    }
    
    /* Status Badges */
    .badge-active {
        background-color: #E6FCF5;
        color: #087F5B;
        padding: 4px 10px;
        border-radius: 20px;
        font-size: 0.85rem;
        font-weight: 600;
        display: inline-block;
    }
    .badge-pending {
        background-color: #FFF3BF;
        color: #F08C00;
        padding: 4px 10px;
        border-radius: 20px;
        font-size: 0.85rem;
        font-weight: 600;
        display: inline-block;
    }
</style>
""", unsafe_allow_html=True)

# --- STATE ---
if 'authenticated' not in st.session_state: st.session_state.authenticated = False
if 'token' not in st.session_state: st.session_state.token = None
if 'doctor_name' not in st.session_state: st.session_state.doctor_name = None
if 'analysis_result' not in st.session_state: st.session_state.analysis_result = None

def get_auth_headers():
    return {"Authorization": f"Bearer {st.session_state.token}"}

# --- CT VIEWER CORE ---
def build_overlay_image(slice_image, liver_mask, lesion_mask, overlay_mode, window_center=40, window_width=400):
    base_slice = np.squeeze(slice_image)
    
    # The backend cached it as [0.0, 1.0] representing [-100, 200] HU. 
    # We must convert it back to HU to use our W/L sliders mathematically.
    if np.max(base_slice) <= 1.01:
        base_slice_hu = (base_slice * 300.0) - 100.0
    else:
        base_slice_hu = base_slice
        
    img_min = window_center - (window_width / 2.0)
    img_max = window_center + (window_width / 2.0)
    
    windowed_img = np.clip(base_slice_hu, img_min, img_max)
    
    if img_max > img_min:
        norm_image = (windowed_img - img_min) / (img_max - img_min)
    else:
        norm_image = np.zeros_like(windowed_img)
        
    base_rgb = np.stack([np.clip(norm_image, 0, 1)] * 3, axis=-1) * 255
    base_rgb = base_rgb.astype(np.float32)

    target_size = (base_rgb.shape[1], base_rgb.shape[0])
    if overlay_mode in ['Liver Mask', 'Both'] and liver_mask is not None:
        l_mask = cv2.resize(np.squeeze(liver_mask).astype(np.float32), target_size, interpolation=cv2.INTER_NEAREST) > 0.5
        base_rgb[l_mask, 0] = base_rgb[l_mask, 0] * 0.6
        base_rgb[l_mask, 1] = base_rgb[l_mask, 1] * 0.6
        base_rgb[l_mask, 2] = 255
    if overlay_mode in ['Lesion Mask', 'Both'] and lesion_mask is not None:
        les_mask = cv2.resize(np.squeeze(lesion_mask).astype(np.float32), target_size, interpolation=cv2.INTER_NEAREST) > 0.5
        base_rgb[les_mask, 0] = 255
        base_rgb[les_mask, 1] = 255
        base_rgb[les_mask, 2] = 0
    
    return np.clip(base_rgb, 0, 255).astype(np.uint8)

def render_3d_viewer(vol: np.ndarray, l_vol: np.ndarray, les_vol: np.ndarray) -> None:
    """Render an interactive 3D isosurface of the liver and lesion using Plotly.

    Downsamples the masks to a lightweight resolution suitable for
    browser rendering, then draws:
        - Liver surface: translucent green isosurface
        - Lesion surface: solid red isosurface (only if lesion detected)

    Args:
        vol:     3D CT volume array (N, H, W) — used only for dimension reference.
        l_vol:   3D binary liver mask array (N, H, W).
        les_vol: 3D binary lesion mask array (N, H, W).
    """
    from scipy.ndimage import zoom

    TARGET = (64, 128, 128)  # Lightweight downsample target for browser rendering

    if l_vol is None:
        st.warning("3D liver mask not available for this scan.")
        return

    # Downsample masks to target size
    orig_shape = l_vol.shape
    zoom_factors = (TARGET[0] / orig_shape[0], TARGET[1] / orig_shape[1], TARGET[2] / orig_shape[2])
    liver_ds  = zoom(l_vol,   zoom_factors, order=0)  # order=0 = nearest neighbour (preserves binary)

    traces = []

    # ── Liver surface (translucent green) ─────────────────────────────────────
    Z, Y, X = np.mgrid[0:liver_ds.shape[0], 0:liver_ds.shape[1], 0:liver_ds.shape[2]]
    traces.append(
        go.Isosurface(
            x=X.flatten(), y=Y.flatten(), z=Z.flatten(),
            value=liver_ds.flatten().astype(float),
            isomin=0.5, isomax=1.0,
            surface_count=1,
            colorscale=[[0, "rgba(16,185,129,0.15)"], [1, "rgba(16,185,129,0.25)"]],
            showscale=False,
            caps=dict(x_show=False, y_show=False, z_show=False),
            name="Liver",
        )
    )

    # ── Lesion surface (solid red) ────────────────────────────────────────────
    if les_vol is not None and les_vol.max() > 0.5:
        lesion_ds = zoom(les_vol, zoom_factors, order=0)
        if lesion_ds.max() > 0.5:
            traces.append(
                go.Isosurface(
                    x=X.flatten(), y=Y.flatten(), z=Z.flatten(),
                    value=lesion_ds.flatten().astype(float),
                    isomin=0.5, isomax=1.0,
                    surface_count=1,
                    colorscale=[[0, "rgba(239,68,68,0.85)"], [1, "rgba(239,68,68,1.0)"]],
                    showscale=False,
                    caps=dict(x_show=False, y_show=False, z_show=False),
                    name="Lesion",
                )
            )

    fig = go.Figure(data=traces)
    fig.update_layout(
        scene=dict(
            xaxis=dict(showticklabels=False, title=""),
            yaxis=dict(showticklabels=False, title=""),
            zaxis=dict(showticklabels=False, title=""),
            bgcolor="#0f1117",
            camera=dict(eye=dict(x=1.5, y=1.5, z=1.0)),
        ),
        paper_bgcolor="#0f1117",
        margin=dict(l=0, r=0, t=30, b=0),
        height=520,
        title=dict(
            text="3D Segmentation — Liver (green) · Lesion (red)",
            font=dict(color="#e2e8f0", size=14),
            x=0.5,
        ),
        legend=dict(font=dict(color="#e2e8f0")),
    )
    st.plotly_chart(fig, use_container_width=True)
    st.caption("💡 Drag to rotate · Scroll to zoom · Double-click to reset view")


def render_slice_viewer(response, hide_actions=False):
    if response.get("status") == "failed":
        st.error(f"Backend AI Pipeline Error: {response.get('error')}")
        return
    try:
        with requests.get(
            f"{API_URL}/scans/{response['scan_id']}/visuals",
            headers=get_auth_headers(), stream=True, timeout=(5, 120),
        ) as download, TemporaryFile() as archive:
            download.raise_for_status()
            for chunk in download.iter_content(chunk_size=1024 * 1024):
                archive.write(chunk)
            archive.seek(0)
            with np.load(archive) as cache:
                vol, l_vol, les_vol = cache["volume_hu"], cache.get("liver_mask"), cache.get("lesion_mask")
    except (requests.RequestException, OSError, ValueError, KeyError):
        st.error("Could not load the scan visuals.")
        return

    lesion_slices = []
    if les_vol is not None:
        for i in range(les_vol.shape[0]):
            if np.any(np.squeeze(les_vol[i]) > 0.5):
                lesion_slices.append(i)

    st.markdown('<div class="floating-card">', unsafe_allow_html=True)

    # ── Viewer Mode Tabs ──────────────────────────────────────────────────────
    view_tab1, view_tab2 = st.tabs(["🔬 2D Slice View", "🫀 3D Volume View"])

    with view_tab1:
        idx = 0
        if vol.shape[0] > 1:
            initial_slice = (
                lesion_slices[len(lesion_slices) // 2] if lesion_slices
                else vol.shape[0] // 2
            )
            idx = st.slider('Slice Navigator', 0, vol.shape[0] - 1, initial_slice,
                            key=f"scan_slice_{response['scan_id']}")

        if lesion_slices:
            if idx in lesion_slices:
                st.error(f"🔴 **LESION DETECTED** in slice {idx}")
            else:
                st.info(f"✅ Clean slice. Suspicious slices: {lesion_slices}")

        if response.get("model"):
            st.caption(response["model"])
        mode = st.radio('Overlay Mode', ['Original', 'Liver Mask', 'Lesion Mask', 'Both'],
                        index=3, horizontal=True)

        st.markdown("---")
        st.markdown("#### 🎛️ Windowing & Leveling")
        preset = st.selectbox("Presets", ["Abdomen / Liver (W:400, L:40)", "Lung (W:1500, L:-600)", "Bone (W:2000, L:300)", "Custom"])

        default_w = 400
        default_l = 40
        if "Lung" in preset:
            default_w, default_l = 1500, -600
        elif "Bone" in preset:
            default_w, default_l = 2000, 300

        w_col, l_col = st.columns(2)
        w_val = w_col.slider("Window Width (Contrast)", 1, 3000, default_w, disabled=(preset != "Custom"))
        l_val = l_col.slider("Window Level (Brightness)", -1000, 1000, default_l, disabled=(preset != "Custom"))

        st.image(build_overlay_image(vol[idx], l_vol[idx] if l_vol is not None else None, les_vol[idx] if les_vol is not None else None, mode, l_val, w_val), use_container_width=True)

    with view_tab2:
        st.info("This 3D render uses a downsampled version of the masks for smooth browser performance. Rotate, zoom, and inspect the anatomy interactively.")
        render_3d_viewer(vol, l_vol, les_vol)

    # ── Report Actions ────────────────────────────────────────────────────────
    scan_id = response.get("scan_id")
    if scan_id and not hide_actions:
        scan_res = requests.get(f"{API_URL}/scans/{scan_id}", headers=get_auth_headers())
        if scan_res.status_code == 200:
            scan_data = scan_res.json()
            scan = scan_data["scan"]
            patient = scan_data["patient"]

            c1, c2 = st.columns([1, 1])
            if scan["status"] == "Draft":
                if c1.button("📝 Review & Finalize Report", key=f"rev_btn_viewer_{scan_id}", use_container_width=True, type="primary"):
                    review_scan_dialog(scan, patient)
            else:
                report_url = f"{API_URL}/scans/{scan_id}/report"
                report_res = requests.get(report_url, headers=get_auth_headers())
                if report_res.status_code == 200:
                    c1.download_button(
                        label="📥 Download Full PDF",
                        data=report_res.content,
                        file_name=f"Clinical_Report_{scan_id}.pdf",
                        mime="application/pdf",
                        use_container_width=True,
                        type="primary"
                    )
                if c2.button("✏️ Edit Report", key=f"edit_btn_viewer_{scan_id}", use_container_width=True):
                    review_scan_dialog(scan, patient)

    st.markdown('</div>', unsafe_allow_html=True)

# --- UPLOAD PAGE ---
def render_upload_page():
    if not st.checkbox("Research only. I am authorized to upload these de-identified images and checked for identifying text."):
        return
    st.markdown("""
        <div class="dashboard-banner">
            <p style="margin-bottom: 0;">Clinical Operations</p>
            <h1>Upload Patient Scans</h1>
        </div>
    """, unsafe_allow_html=True)
    
    try:
        resp = requests.get(f"{API_URL}/patients", headers=get_auth_headers())
        patients_list = resp.json() if resp.status_code == 200 else []
    except:
        patients_list = []
        
    st.markdown('<div class="floating-card">', unsafe_allow_html=True)
    tab1, tab2 = st.tabs(["📂 DICOM Auto-Ingestion", "📋 Manual NIfTI Upload"])
    
    with tab1:
        st.write("Upload a complete DICOM series. We will automatically parse the headers for patient creation.")
        
        def clear_dicom_cache():
            st.session_state.pop("parsed_dicom", None)
            directory = st.session_state.pop("parsed_dicom_directory", None)
            if directory is not None:
                directory.cleanup()
            
        uploaded_dicom_files = st.file_uploader('Select DICOM files', accept_multiple_files=True, on_change=clear_dicom_cache)
        
        if uploaded_dicom_files:
            if 'parsed_dicom' not in st.session_state:
                if st.button('🔍 Parse DICOM Headers'):
                    with st.spinner('Parsing DICOM headers...'):
                        try:
                            sys.path.insert(0, os.path.abspath('src'))
                            from medical_io import load_dicom_files_batch
                            from imaging import dicom_series
                            from types import SimpleNamespace
                            volume_hu, metadata = load_dicom_files_batch(uploaded_dicom_files)
                            for item in uploaded_dicom_files:
                                item.seek(0)
                            directory = TemporaryDirectory()
                            try:
                                dicom_series([SimpleNamespace(file=item) for item in uploaded_dicom_files], Path(directory.name) / "dicom_volume.nii")
                            except Exception:
                                directory.cleanup()
                                raise
                            st.session_state.parsed_dicom = metadata
                            st.session_state.parsed_dicom_directory = directory
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error parsing DICOM: {str(e)}")
            
            if 'parsed_dicom' in st.session_state:
                md = st.session_state.parsed_dicom
                missing_fields = []
                if not md.get('patient_id'): missing_fields.append("Patient ID (MRN)")
                if not md.get('patient_name'): missing_fields.append("Patient Name")
                if md.get('patient_age') is None: missing_fields.append("Age")
                
                if missing_fields:
                    st.warning(f"Missing DICOM Info: {', '.join(missing_fields)}. Please provide them below:")
                    with st.form("dicom_missing_form"):
                        new_id = st.text_input("Patient ID (MRN)", value=md.get('patient_id', '')) if 'Patient ID (MRN)' in missing_fields else md.get('patient_id', '')
                        new_name = st.text_input("Patient Name", value=md.get('patient_name', '')) if 'Patient Name' in missing_fields else md.get('patient_name', '')
                        new_age = st.number_input("Age", min_value=0, max_value=120) if 'Age' in missing_fields else md.get('patient_age', 0)
                        
                        if st.form_submit_button("Save & Proceed"):
                            if not new_id or not new_name:
                                st.error("Please fill in all required fields.")
                            else:
                                st.session_state.parsed_dicom['patient_id'] = new_id
                                st.session_state.parsed_dicom['patient_name'] = new_name
                                st.session_state.parsed_dicom['patient_age'] = new_age
                                st.rerun()
                else:
                    st.success(f"✅ Ready to process scan for {md['patient_name']} ({md['patient_id']}).")
                    if st.button("🚀 Confirm & Run Clinical Analysis", type="primary"):
                        with st.spinner("Registering patient and sending to AI Pipeline..."):
                            payload = {
                                "patient_name": md['patient_name'],
                                "patient_code": md['patient_id'],
                                "age": md['patient_age'] or 0,
                                "modality": md['modality']
                            }
                            create_resp = requests.post(f"{API_URL}/patients", json=payload, headers=get_auth_headers())
                            if create_resp.status_code in [200, 400]:
                                patients_resp = requests.get(f"{API_URL}/patients", headers=get_auth_headers())
                                patients_list = patients_resp.json()
                                patient_db_id = next(p['id'] for p in patients_list if p['patient_code'] == md['patient_id'])
                                
                                volume_path = Path(st.session_state.parsed_dicom_directory.name) / "dicom_volume.nii"
                                with volume_path.open("rb") as volume_file:
                                    response = requests.post(
                                        f"{API_URL}/analyze",
                                        data={"confirmed":"true", "patient_id": patient_db_id},
                                        files={"file": (volume_path.name, volume_file)},
                                        headers=get_auth_headers(),
                                    )

                                if response.status_code == 200:
                                    task_id = response.json()["task_id"]
                                    bar = st.progress(0)
                                    while True:
                                        status = requests.get(f"{API_URL}/task_status/{task_id}", headers=get_auth_headers(), timeout=10).json()
                                        if status.get("task_status") == "SUCCESS":
                                            st.session_state.analysis_result = status["task_result"]
                                            st.success("✅ Analysis Complete")
                                            clear_dicom_cache()
                                            st.rerun()
                                        elif status.get("task_status") in (None, "FAILURE"):
                                            st.error("Task Failed."); break
                                        time.sleep(1.5)
                                        bar.caption(status.get("message", "Processing"))
                            else:
                                st.error("Failed to register patient.")

    with tab2:
        if not patients_list:
            st.warning("Please register a patient first.")
        else:
            patients_dict = {f"{p['patient_code']} | {p['patient_name']}": p['id'] for p in patients_list}
            sel_p = st.selectbox('Assign to Patient', list(patients_dict.keys()))
            file = st.file_uploader('Upload a LiTS CT volume (.nii or .nii.gz)', type=['nii', 'nii.gz'])

            if file and st.button('▶ Run Clinical Analysis'):
                with st.spinner('Executing PyTorch Inference via Celery...'):
                    try:
                        response = requests.post(
                            f"{API_URL}/analyze", 
                            data={"confirmed":"true", "patient_id": patients_dict[sel_p]}, 
                            files={"file": (file.name, file.read())},
                            headers=get_auth_headers()
                        )
                        if response.status_code == 200:
                            task_id = response.json()["task_id"]
                            bar = st.progress(0)
                            status_text = st.empty()
                            while True:
                                status = requests.get(f"{API_URL}/task_status/{task_id}", headers=get_auth_headers(), timeout=10).json()
                                if "message" in status:
                                    status_text.info(status["message"])
                                
                                if status.get("task_status") == "SUCCESS":
                                    result = status["task_result"]
                                    if result.get("status") == "failed":
                                        st.error(result.get("error", "Scan processing failed."))
                                        break
                                    st.session_state.analysis_result = result
                                    st.success("✅ Analysis Complete")
                                    st.rerun()
                                elif status.get("task_status") in (None, "FAILURE"):
                                    st.error("Task Failed."); break
                                time.sleep(1.5)
                                bar.caption(status.get("message", "Processing"))
                        else:
                            st.error(f"Server Error {response.status_code}: {response.text}")
                    except Exception as e: st.error(str(e))
    st.markdown('</div>', unsafe_allow_html=True)

    if st.session_state.analysis_result:
        render_slice_viewer(st.session_state.analysis_result)

# --- DASHBOARD PAGE ---
@st.dialog("Edit Patient Info")
def edit_patient_dialog(p):
    st.write(f"Editing metadata for **{p['patient_name']}**")
    with st.form(f"edit_form_{p['id']}"):
        new_name = st.text_input("Full Name", value=p['patient_name'])
        new_code = st.text_input("Patient ID (MRN)", value=p['patient_code'])
        new_age = st.number_input("Age", min_value=0, max_value=120, value=p.get('age', 0) or 0)
        
        if st.form_submit_button("Save Changes"):
            resp = requests.put(
                f"{API_URL}/patients/{p['id']}", 
                json={"patient_name": new_name, "patient_code": new_code, "age": new_age},
                headers=get_auth_headers()
            )
            if resp.status_code == 200:
                st.success("Changes saved successfully!")
                time.sleep(0.5)
                st.rerun()
            else:
                st.error(f"Error saving: {resp.json().get('detail', 'Unknown error')}")

@st.dialog("Review & Finalize Report")
def review_scan_dialog(scan, patient):
    st.write(f"Reviewing AI Findings for **{patient['patient_name']}**")
    
    st.markdown(f"**AI Classification:** {scan['classification']}")
    if scan.get("lesion_slices") and scan.get("confidence_score") is not None:
        st.markdown(f"**Highest lesion classifier score (uncalibrated):** {scan.get('confidence_score', 0)}%")
    st.markdown(f"**Lesion Slices Found:** {scan.get('lesion_slices', 0)}")
    
    # Authentic LI-RADS Structured Reporting Templates
    LI_RADS_TEMPLATES = {
        "Select an Option...": "",
        "LR-5: Definite HCC": "LI-RADS Category: LR-5. The observation exhibits definite features of Hepatocellular Carcinoma (HCC), including non-rim arterial phase hyperenhancement and venous phase washout. Recommend immediate hepatology consult for biopsy or treatment planning.",
        "LR-4: Probable HCC": "LI-RADS Category: LR-4. The observation exhibits features highly suspicious for Hepatocellular Carcinoma, but does not meet all definitive criteria. Recommend multidisciplinary tumor board review and close interval follow-up imaging in 3 months.",
        "LR-3: Intermediate": "LI-RADS Category: LR-3. Intermediate probability of malignancy. The observation does not meet criteria for definite benignity or HCC. Recommend follow-up MRI with hepatobiliary contrast agent in 3-6 months.",
        "LR-2: Probably Benign": "LI-RADS Category: LR-2. The observation is probably benign, likely representing a hemangioma or focal nodular hyperplasia. Routine annual screening is sufficient.",
        "LR-M: Probable Malignancy": "LI-RADS Category: LR-M. The lesion is malignant but imaging features are not specific for HCC (e.g., targetoid appearance). Target biopsy is recommended to rule out cholangiocarcinoma or metastasis.",
        "Custom Observation (Type below)": ""
    }
    
    quick_select = st.selectbox("Structured Quick-Select", list(LI_RADS_TEMPLATES.keys()), index=0)
    
    current_notes = scan.get('clinical_notes', '')
    default_text = current_notes if current_notes else ""
    if quick_select != "Select an Option..." and quick_select != "Custom Observation (Type below)":
        default_text = LI_RADS_TEMPLATES[quick_select]
    
    with st.form(f"finalize_form_{scan['id']}"):
        notes = st.text_area("Additional Radiologist Notes", value=default_text, placeholder="Type any specific nuances or corrections here...", height=100)
        
        btn_text = "Update Report & PDF" if scan.get('status') == 'Finalized' else "Sign & Finalize"
        if st.form_submit_button(btn_text, type="primary"):
            final_notes = notes
            if quick_select != "Custom Observation (Type below)" and quick_select not in notes:
                # If they didn't touch the text area, just use what's there
                final_notes = notes
                
            resp = requests.post(
                f"{API_URL}/scans/{scan['id']}/finalize", 
                json={"clinical_notes": final_notes},
                headers=get_auth_headers()
            )
            if resp.status_code == 200:
                st.success("Report Finalized and PDF Updated!")
                time.sleep(1)
                st.rerun()
            else:
                st.error(f"Error finalizing: {resp.json().get('detail', 'Unknown error')}")

@st.dialog("Interactive 3D Viewer", width="large")
def historical_viewer_dialog(scan):
    render_slice_viewer({"scan_id": scan["id"]}, hide_actions=True)


def render_dashboard():
    st.markdown(f"""
        <div class="dashboard-banner">
            <p style="margin-bottom: 0;">Welcome back,</p>
            <h1>Dr. {st.session_state.doctor_name}</h1>
        </div>
    """, unsafe_allow_html=True)
    
    try:
        patients_resp = requests.get(f"{API_URL}/patients", headers=get_auth_headers())
        patients = patients_resp.json() if patients_resp.status_code == 200 else []
    except:
        patients = []

    # Metrics
    m1, m2, m3 = st.columns(3)
    with m1:
        st.markdown(f'<div class="floating-card"><h3>👥 Total Patients</h3><h2>{len(patients)}</h2></div>', unsafe_allow_html=True)
    with m2:
        st.markdown(f'<div class="floating-card"><h3>🏥 Active Studies</h3><h2>{len(patients)}</h2></div>', unsafe_allow_html=True)
    with m3:
        st.markdown(f'<div class="floating-card"><h3>⚙️ System Status</h3><h2 style="color:#087F5B;">Online</h2></div>', unsafe_allow_html=True)
        
    st.markdown("### Patient Roster")
    st.markdown('<div class="floating-card">', unsafe_allow_html=True)
    
    if patients:
        for p in patients:
            scans_resp = requests.get(f"{API_URL}/patients/{p['id']}/scans", headers=get_auth_headers())
            scans_count = len(scans_resp.json()) if scans_resp.status_code == 200 else 0
            
            with st.container(border=True):
                # Patient Header
                h1, h2, h3, h4 = st.columns([4, 2, 2, 2])
                h1.markdown(f"#### 🧑‍⚕️ {p['patient_name']}")
                h2.markdown(f"**MRN:** {p['patient_code']}")
                h3.markdown(f"**Age:** {p.get('age', 'N/A')}")
                
                with h4:
                    e_col, d_col = st.columns(2)
                    if e_col.button("✏️", key=f"edit_p_{p['id']}", help="Edit Patient", use_container_width=True):
                        edit_patient_dialog(p)
                    if d_col.button("🗑️", key=f"del_p_{p['id']}", help="Delete Patient", type="secondary", use_container_width=True):
                        requests.delete(f"{API_URL}/patients/{p['id']}", headers=get_auth_headers())
                        st.rerun()
                
                # If they have scans, show the tabs
                if scans_count > 0:
                    with st.expander("📂 View Clinical Reports & Progression"):
                        tab1, tab2 = st.tabs(["📄 Clinical Reports", "📈 Tumor Progression Tracking"])
                        
                        with tab1:
                            for scan in scans_resp.json():
                                sc1, sc2, sc3 = st.columns([5, 4, 1])
                                sc1.markdown(f"**Scan ID:** {scan['id']} | **File:** {scan.get('uploaded_file_name', 'Unknown')}<br>**Result:** {scan.get('classification', 'N/A')}", unsafe_allow_html=True)
                                
                                status = scan.get('status', 'Draft')
                                if status == "Draft":
                                    with sc2:
                                        v_col, r_col = st.columns(2)
                                        if v_col.button("👁️ View Image", key=f"view_d_{scan['id']}", use_container_width=True):
                                            historical_viewer_dialog(scan)
                                        if r_col.button("📝 Review", key=f"rev_btn_{scan['id']}", use_container_width=True):
                                            review_scan_dialog(scan, p)
                                else:
                                    report_url = f"{API_URL}/scans/{scan['id']}/report"
                                    report_res = requests.get(report_url, headers=get_auth_headers())
                                    if report_res.status_code == 200:
                                        dl_col, edit_col, view_col = sc2.columns(3)
                                        dl_col.download_button(
                                            label="📥 PDF",
                                            data=report_res.content,
                                            file_name=f"Clinical_Report_{p['patient_code']}_{scan['id']}.pdf",
                                            mime="application/pdf",
                                            key=f"dl_btn_{scan['id']}",
                                            use_container_width=True
                                        )
                                        if edit_col.button("✏️ Edit", key=f"edit_btn_{scan['id']}", use_container_width=True):
                                            review_scan_dialog(scan, p)
                                        if view_col.button("👁️ View", key=f"view_f_{scan['id']}", use_container_width=True):
                                            historical_viewer_dialog(scan)
                                    else:
                                        sc2.caption("PDF Report not found.")
                                    
                                if sc3.button("🗑️", key=f"del_s_{scan['id']}", help="Delete Scan", use_container_width=True):
                                    requests.delete(f"{API_URL}/scans/{scan['id']}", headers=get_auth_headers())
                                    st.rerun()
                                st.markdown("---")
                            
                    with tab2:
                        if scans_count > 1:
                            prog_resp = requests.get(f"{API_URL}/patients/{p['id']}/progression", headers=get_auth_headers())
                            if prog_resp.status_code == 200:
                                prog_data = prog_resp.json()
                                if len(prog_data) > 1:
                                    import pandas as pd
                                    df = pd.DataFrame(prog_data)
                                    df['date'] = pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d  |  %I:%M:%S %p')
                                    df = df.set_index('date')
                                    df.index.name = 'Scan Date & Time'
                                    df.rename(columns={'total_lesion_volume': 'Tumor Volume (Pixels)'}, inplace=True)
                                    
                                    view_mode = st.radio("Display Mode", ["📉 Graph", "📋 Data Table"], horizontal=True, key=f"toggle_{p['id']}")
                                    if view_mode == "📉 Graph":
                                        st.line_chart(df[['Tumor Volume (Pixels)']], use_container_width=True)
                                    else:
                                        st.dataframe(df[['Tumor Volume (Pixels)']], use_container_width=True)
                                    
                                    first_vol = df['Tumor Volume (Pixels)'].iloc[0]
                                    last_vol = df['Tumor Volume (Pixels)'].iloc[-1]
                                    
                                    if first_vol > 0:
                                        delta = ((last_vol - first_vol) / first_vol) * 100
                                        if delta < 0:
                                            st.success(f"⬇️ Tumor Volume Decreased by {abs(delta):.1f}% since first scan")
                                        elif delta > 0:
                                            st.error(f"⬆️ Tumor Volume Increased by {delta:.1f}% since first scan")
                                        else:
                                            st.info("Tumor Volume is completely stable.")
                                    else:
                                        st.info("Base scan had no lesions, no meaningful growth percentage.")
                        else:
                            st.info("Need at least 2 scans to track tumor progression.")
    else:
        st.info("No patients found. Create one from the Upload page.")
        
    st.markdown('</div>', unsafe_allow_html=True)

    with st.expander("Register New Patient (Quick Add)"):
        with st.form("new_patient_form"):
            patient_name = st.text_input("Full Name")
            patient_code = st.text_input("Medical Record Number (MRN)")
            patient_age = st.number_input("Age", min_value=0, max_value=120)
            if st.form_submit_button("Register"):
                requests.post(f"{API_URL}/patients", json={"patient_name": patient_name, "patient_code": patient_code, "age": patient_age, "modality": "CT"}, headers=get_auth_headers())
                st.rerun()

# --- AUTH PAGE ---
def render_auth():
    # Centered floating card for auth
    col1, col2, col3 = st.columns([1, 1.5, 1])
    with col2:
        st.markdown("<br><br><br>", unsafe_allow_html=True)
        st.markdown('<div class="floating-card" style="padding: 40px;">', unsafe_allow_html=True)
        
        st.markdown("<h2 style='text-align: center; color: #087F5B;'>🌿 Upstream Clinical</h2>", unsafe_allow_html=True)
        st.markdown("<p style='text-align: center; color: #666;'>Secure Medical Portal</p><br>", unsafe_allow_html=True)
        
        tab1, tab2 = st.tabs(["Sign In", "Create Account"])
        
        with tab1:
            email = st.text_input("Email Address", key="login_email")
            password = st.text_input("Password", type="password", key="login_password")
            if st.button("Log In", use_container_width=True):
                resp = requests.post(f"{API_URL}/auth/login", json={"email": email, "password": password})
                if resp.status_code == 200:
                    data = resp.json()
                    st.session_state.authenticated = True
                    st.session_state.token = data["access_token"]
                    st.session_state.doctor_name = data["doctor_name"]
                    st.rerun()
                else:
                    st.error("Invalid credentials.")
                    
        with tab2:
            name = st.text_input("Full Name")
            reg_email = st.text_input("Email Address")
            reg_password = st.text_input("Password", type="password")
            if st.button("Register Account", use_container_width=True):
                resp = requests.post(f"{API_URL}/auth/register", json={"full_name": name, "email": reg_email, "password": reg_password})
                if resp.status_code == 201:
                    st.success("Account created! Please switch to Sign In.")
                else:
                    st.error("Error creating account.")
                    
        st.markdown('</div>', unsafe_allow_html=True)

# --- MAIN ROUTER ---
if not st.session_state.authenticated:
    render_auth()
else:
    # --- Top Navigation Header ---
    st.markdown("""
        <style>
        /* Override Streamlit padding to make header flush */
        .block-container {
            padding-top: 2rem !important;
        }
        /* Style the radio buttons to look like a nav bar */
        div[role="radiogroup"] {
            flex-direction: row;
            gap: 20px;
        }
        </style>
    """, unsafe_allow_html=True)
    
    hc1, hc2 = st.columns([1, 4])
    with hc1:
        st.markdown("<h3 style='color:#087F5B; margin-top:5px;'>🌿 Upstream</h3>", unsafe_allow_html=True)
    with hc2:
        page = st.radio("Navigation", ['Dashboard', 'Upload & Analyze', 'Logout'], horizontal=True, label_visibility="collapsed")
    st.markdown("<hr style='margin-top:5px; margin-bottom:20px;'>", unsafe_allow_html=True)
    
    if page == 'Dashboard':
        render_dashboard()
    elif page == 'Upload & Analyze':
        render_upload_page()
    elif page == 'Logout':
        st.session_state.authenticated = False
        st.session_state.token = None
        st.session_state.doctor_name = None
        st.rerun()
