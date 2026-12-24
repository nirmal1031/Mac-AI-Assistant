<img src="medassist/ui/assets/icon.png" alt="MedAssist icon" width="128" align="right">

# MedAssist

A local-only medical decision-support assistant for doctors, nurses and allied health workers: symptom checks by text, voice or photo, an offline journal and patent library, encrypted patient records with health reports, dashboards, and home exercise plans with follow-ups. It runs as a native macOS desktop app on Apple Silicon (M1/M2/M3/M4), with local LLM inference (**Ollama**) and **Streamlit** in a native **pywebview** window. Nothing about patients leaves the Mac, and its output is decision support, never a diagnosis.

---

## Key Features

* **100% Private & Local Inference:** Powered by Ollama running open-weights models (`qwen3.5:9b`) locally on your machine.
* **Symptom Check:** Describe a presentation by text, voice or photo and get decision support: emergency warnings, ranked possible conditions with findings for and against, next questions and next steps. Never a diagnosis.
* **Medicines to Consider:** After a Symptom Check, doctors and nurses can ask for the medicines commonly used for each possible condition (generic names, first-line or alternative, what each is for and what to check), for them to consider if they confirm the condition. No doses are ever shown: any the model writes are removed, and the page points to a current formulary for dosing. A rule-based check, independent of the model, marks medicines the findings say the patient is allergic to (with their drug family, e.g. all penicillins) and warns of known cross-reactions.
* **Choose a Larger Model:** On a more powerful Mac, an administrator can switch MedAssist to a larger local model in Settings → AI model, or download one there by name. It lists the models installed in Ollama with their size, warns when one is too big for the Mac's memory, and says what a model can't do (read images, deeper reasoning). Ollama cloud models are refused, so patient text never leaves the Mac. The change applies to every user straight away and is recorded in the audit log.
* **Offline Literature Library:** Download journal articles and patents by topic from Europe PMC (PubMed, PubMed Central, European patents), then search them offline. Symptom Check cites the papers that support each condition.
* **Encrypted Patient Records:** Patients, visits, symptoms, vitals and labs (with charts), files, and saved Symptom Check results, in a SQLCipher-encrypted database whose key stays in the macOS Keychain. Every view and change is audit-logged. Development uses synthetic patients from [Synthea](https://synthetichealth.github.io/synthea/) only.
* **Accounts and Roles:** Sign-in for doctors, nurses, allied health workers and administrators, with Argon2-hashed passwords, lockout after repeated failures and sign-out after 15 minutes idle. Each role sees only what it may use, enforced by the database layer; administrators manage accounts but can't see patient records. Creating an account, resetting a password, changing a role or reactivating an account needs a second person's approval (another administrator or a doctor), and only the approver receives the temporary password, so no single administrator can sign in as a clinician. If nobody else can approve (for example one administrator and one doctor, and the doctor has lost their password), the owner can run `python scripts/recover_account.py USERNAME` on the Mac that holds the database; it's recorded in the audit log.
* **Clinical Notes:** Assessments, progress notes, treatment and exercise plans, counselling sessions and follow-ups, for every clinician including physiotherapists and counsellors. Amending a note keeps every earlier version.
* **Exercise Plans:** Home exercise plans for physiotherapists and other clinicians. From your findings and goals the local model drafts a plan (it may suggest any exercise, preferring the 41 built-in musculoskeletal exercises for the knee, hip, lower back, neck and upper back, shoulder, and ankle and foot). You edit everything and approve it; nothing is saved or printed before that. The patient's chart (PDF) shows each exercise with a picture (a start-and-finish drawing, or your own photo), what it's for in plain words, the steps, the dose, how to progress, cautions, when to stop and get help, the review dates and a weekly tick chart. The emergency screen runs on your findings first.
* **Follow-ups:** Approving a plan schedules its reviews as follow-ups. The Follow-ups page lists overdue, today's and upcoming follow-ups across patients, to mark done (with the outcome) or reschedule, and signing in shows a reminder when yours are due. Revising a plan cancels the old plan's open reviews.
* **Health Reports:** A report per patient over a chosen period: conditions, measurements with trend charts, visits, symptom timeline, clinical notes and earlier assessments with their citations. Optionally adds an AI review by the local model (summary, trends, concerns, follow-up, and exercise or rehabilitation ideas). Download as PDF or save on the record.
* **Dashboard:** Charts and a filterable table across all patients: age and sex, common conditions, visits per month, measurements across patients, and frequent symptoms and visit reasons.
* **Safety Checks:** A rule-based emergency screen runs before the model and doesn't depend on it, covering chest pain, stroke, breathing, anaphylaxis, bleeding, suicide risk, sepsis, seizures, infant fever, pregnancy, head injury, diabetic emergencies, poisoning, cauda equina and more, including clinical abbreviations (SOB, CP, LOC). Any model output that reads as a diagnosis is flagged on screen.
* **Native Desktop Experience:** Runs as a standalone macOS application via `pywebview` rather than forcing open browser tabs.
* **Configurable Model Parameters:** Adjust temperature, top-p, and context windows dynamically inside the sidebar UI.
* **Nothing Leaves Your Mac:** All text processing, chat history, and prompt handling stay on your device; the app makes no calls to outside services. Streamlit's usage statistics are off, the app only listens on this Mac (`127.0.0.1`), and Ollama is pinned to the local server. The only thing ever sent online is a topic you type on the Literature page.

---

## Tech Stack

| Component | Technology |
| :--- | :--- |
| **GUI Framework** | Streamlit + `pywebview` |
| **Local LLM Engine** | Ollama (`qwen3.5:9b`) |
| **Bundling & Packaging** | PyInstaller & `create-dmg` |
| **Language** | Python 3.11+ |

---

## Prerequisites

* A Mac with Apple Silicon (M1/M2/M3/M4)
* Python 3.11 or newer
* **Ollama:** download and install it from [ollama.com](https://ollama.com), then pull the model:
  ```bash
  ollama pull qwen3.5:9b
  ollama pull nomic-embed-text   # for searching the literature library
  ```

---

## Installation & Running from Source

### 1. Clone the repository
```bash
git clone https://github.com/nirmal1031/MedAssist.git
cd MedAssist
```

### 2. Create a virtual environment and install dependencies
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Run the app
As a native desktop window. This starts Ollama for you if it isn't already running, and stops it again when you close the window:
```bash
python desktop.py
```

Or in a browser, which is handy while developing. Start Ollama yourself first with `ollama serve`, then:
```bash
streamlit run app.py
```

---

## Running the Tests
The tests mock Ollama, so they need no running server or network access:
```bash
pip install pytest pypdf
pytest
```

`scripts/safety_eval.py` runs emergency and routine cases through the real local model (needs `ollama serve`, about a minute per case; `--quick` runs three). It fails if a rule-based emergency warning is missed or the model's output reads as a diagnosis.

---

## Building the macOS App
```bash
pip install pyinstaller
python build_app.py
```
The app bundle is written to `dist/MedAssist.app`. Ollama must still be installed on any Mac that runs it, with the model pulled.

`python build_app.py --dmg` also makes `dist/MedAssist-Installer.dmg`.

### Signing with your Apple Developer ID
Without any settings the app gets an ad-hoc signature: it runs on the Mac that built it, and other Macs warn that the developer can't be verified. Every build is already signed with Apple's hardened runtime and the entitlements in `assets/MedAssist.entitlements` (microphone, and what Python needs), so it behaves the same once properly signed. To sign and notarize it for other Macs:

1. Join the [Apple Developer Program](https://developer.apple.com/programs/), and in Xcode → Settings → Accounts → Manage Certificates create a **Developer ID Application** certificate. `security find-identity -v -p codesigning` should then list it.
2. Store notarization credentials once (use an [app-specific password](https://support.apple.com/102654)):
   ```bash
   xcrun notarytool store-credentials medassist --apple-id you@example.com --team-id TEAMID
   ```
3. Build:
   ```bash
   MEDASSIST_SIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)" \
   MEDASSIST_NOTARY_PROFILE=medassist python build_app.py --dmg
   ```
   The app and the DMG are signed, sent to Apple's notary service (a few minutes), and stapled, so they open on any Mac without a warning, even offline.
