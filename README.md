# Jamalpur Science and Technology University (JSTU) ERP System

[![Django Version](https://img.shields.io/badge/Django-5.x-092E20?style=for-the-badge&logo=django)](https://www.djangoproject.com/)
[![Python Version](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-Proprietary-red?style=for-the-badge)](LICENSE)
[![Build Status](https://img.shields.io/badge/Build-Passing-brightgreen?style=for-the-badge)](#)

Enterprise Resource Planning (ERP) platform developed for **Jamalpur Science and Technology University (JSTU)**. Built on a modular Django architecture, the platform automates end-to-end academic governance, multi-tier digital clearance pipelines, residential hall administration, legal-format examination applications, authentic two-page Admit Card generation with Controller digital signatures, and dual-layer security (credentials and six-digit administrative passkeys).

---

## Table of Contents

- [System Architecture](#system-architecture)
- [Security and Entry Gate Protocol](#security-and-entry-gate-protocol)
- [Role-Based Access Control and Panel Matrix](#role-based-access-control-and-panel-matrix)
- [Examination Lifecycle and Approval Pipeline](#examination-lifecycle-and-approval-pipeline)
- [Admit Card Administration and Revocation Lifecycle](#admit-card-administration-and-revocation-lifecycle)
- [Department Chairman Endorsement Subsystem](#department-chairman-endorsement-subsystem)
- [Hall Provost Clearance and Residential Governance](#hall-provost-clearance-and-residential-governance)
- [Residential Hall Infrastructure](#residential-hall-infrastructure)
- [Academic Evaluation and CGPA Computation Engine](#academic-evaluation-and-cgpa-computation-engine)
- [Anonymous Grievance and Suggestion Routing](#anonymous-grievance-and-suggestion-routing)
- [Audit Trail and Passkey-Guarded Administrative Governance](#audit-trail-and-passkey-guarded-administrative-governance)
- [Database Schema and Entity Relationships](#database-schema-and-entity-relationships)
- [Installation and Setup](#installation-and-setup)
- [Default Demo Accounts and Credentials](#default-demo-accounts-and-credentials)
- [Production Deployment Specification](#production-deployment-specification)
- [Grading Policy](#grading-policy)

---

## System Architecture

The JSTU ERP system operates on a layered architecture separating security interception, presentation, domain services, persistence, and static document generation.

```mermaid
flowchart TD
    subgraph ClientTier["Client Tier"]
        WebClients["Desktop & Mobile Web Browsers"]
    end

    subgraph GatewayTier["Security Gateway Tier"]
        Middleware["PasskeyGateMiddleware"]
        SessionCheck{"Session Authenticated & Passkey Verified?"}
        GateAuth["/gate/ (Email + 6-Digit Passkey Challenge)"]
    end

    subgraph PresentationTier["Presentation Tier (Executive Panels)"]
        direction TB
        SP["Student Portal (/student/)"]
        TP["Faculty Portal (/teacher/)"]
        CP["Chairman Hub (/chairman/)"]
        PP["Provost Hub (/provost/)"]
        AP["Registrar & Exam Controller (/registrar/)"]
    end

    subgraph ApplicationCoreTier["Domain Application Services"]
        direction TB
        ExamSvc["Examination & Clearance Engine"]
        AdmitCardSvc["Admit Card Rendering & Digital Signature Engine"]
        HallSvc["Residential Governance Engine"]
        GradingSvc["Continuous Assessment & GPA Engine"]
        AuditSvc["Audit Logging & Governance Service"]
    end

    subgraph DataStorageTier["Persistence & Asset Storage"]
        RelationalDB[("PostgreSQL / SQLite Database")]
        MediaStorage["Media Storage (Signatures, Official Seals, Bank Receipts, Photos)"]
    end

    WebClients --> Middleware
    Middleware --> SessionCheck
    SessionCheck -- "Unverified / Locked" --> GateAuth
    GateAuth -- "Passkey Verified" --> SessionCheck
    SessionCheck -- "Verified" --> PresentationTier

    SP --> ApplicationCoreTier
    TP --> ApplicationCoreTier
    CP --> ApplicationCoreTier
    PP --> ApplicationCoreTier
    AP --> ApplicationCoreTier

    ApplicationCoreTier --> RelationalDB
    ApplicationCoreTier --> MediaStorage
```

---

## Security and Entry Gate Protocol

All endpoints outside static media and the Django administration portal are secured by a mandatory two-factor gate. Users must supply their registered university email and an administrative six-digit passkey.

```mermaid
sequenceDiagram
    autonumber
    actor User as User Browser
    participant GateMW as PasskeyGateMiddleware
    participant AuthView as Gate Authentication View
    participant DB as accounts_accesspasskey
    participant Session as Django Session Store

    User->>GateMW: HTTP Request (e.g., /student/form-fillup/)
    GateMW->>Session: Check GATE_SESSION_KEY
    alt Session Validated
        GateMW-->>User: Proceed to Target View
    else Unauthenticated or Session Expired
        GateMW-->>User: Redirect 302 -> /gate/?next=/target/
        User->>AuthView: Submit Email + 6-Digit Passkey
        AuthView->>DB: Query User and Active AccessPasskey
        alt Passkey Correct and Not Locked
            AuthView->>DB: Reset Failed Attempts Counter
            AuthView->>Session: Set GATE_SESSION_KEY = True
            AuthView->>Session: Login User via django.contrib.auth
            AuthView-->>User: Redirect 302 -> Target View
        else Invalid Passkey
            AuthView->>DB: Increment Failed Attempts (+1)
            alt Failed Attempts >= 5
                AuthView->>DB: Set locked_until = Now + 15 Minutes
                AuthView-->>User: HTTP 200 (Account Locked for 15 Minutes)
            else Attempts < 5
                AuthView-->>User: HTTP 200 (Invalid Passkey Alert with Remaining Attempts)
            end
        end
    end
```

---

## Role-Based Access Control and Panel Matrix

The platform routes users to specialized interfaces matching their institutional responsibilities.

```mermaid
graph LR
    User([Authenticated User]) --> RoleEvaluator{Role Evaluation}
    RoleEvaluator -->|Role.STUDENT| StudentPanel["Student Portal<br/>(/student/)"]
    RoleEvaluator -->|Role.TEACHER| FacultyPanel["Teacher Portal<br/>(/teacher/)"]
    RoleEvaluator -->|Role.TEACHER + is_chairman| ChairmanPanel["Department Chairman Hub<br/>(/chairman/)"]
    RoleEvaluator -->|Role.PROVOST or is_provost| ProvostPanel["Hall Provost Hub<br/>(/provost/)"]
    RoleEvaluator -->|Role.ADMIN or Role.REGISTRAR| AdminPanel["Registrar & Controller Hub<br/>(/registrar/)"]
```

### Functional Capabilities per Panel

| Panel | Primary Route | User Audience | Core Functional Scopes |
| :--- | :--- | :--- | :--- |
| **Student** | `/student/` | Undergraduate Students | Course enrollment, legal-size exam form application, fee invoice tracking, 2-page print-ready Admit Card viewing, semester results with GPA/CGPA, notice board, anonymous complaints. |
| **Teacher** | `/teacher/` | Academic Faculty | Continuous assessment marks submission (attendance, class tests, final marks), automatic grade computation, class routines, research publications, leave applications, house allotment. |
| **Chairman** | `/chairman/` | Department Chairmen | Verification of Provost hall clearance, academic standing assessment, course credit load validation, Chairman digital signature and seal endorsement, department admit cards distribution hub. |
| **Provost** | `/provost/` | Hall Provosts | Examination clearance queue, residential dues verification, room and seat occupancy tracking, clearance hold with remarks, Provost digital signature and official seal endorsement. |
| **Admin / Registrar** | `/registrar/` | Registrar & Exam Controller | Verification of dual signatures, Controller digital signature configuration, single and bulk admit card generation, release to students and chairmen, instant revocation and restoration, hall floor/room infrastructure management, passkey-protected audit logs. |

---

## Examination Lifecycle and Approval Pipeline

The examination application follows a sequential multi-tier governance model ensuring financial clearance, residential validation, academic recommendation, and administrative release before admit cards are delivered.

```mermaid
sequenceDiagram
    autonumber
    actor S as Student
    actor P as Hall Provost
    actor C as Dept Chairman
    actor A as Admin / Exam Controller
    participant DB as JSTU Database

    Note over S,DB: Stage 1: Student Application & Fee Settlement
    S->>DB: Selects Courses & Signs Exam Form (Status: PENDING)
    S->>DB: Settle Fee Online or Upload Counter Bank Slip (Status: PAID)
    DB-->>P: Application Routed to Provost Queue (provost_status: PENDING)

    Note over P,DB: Stage 2: Hall Provost Residential Clearance
    P->>DB: Reviews Room Allocation, Seat Number & Hall Dues
    alt Unsettled Hall Dues / Disciplinary Hold
        P->>DB: Marks provost_status = HELD (with customizable remarks)
    else Dues Cleared / No Objection
        P->>DB: Attaches Provost Digital Signature & Official Seal
        P->>DB: Sets provost_status = APPROVED, approval_status = CHAIRMAN
        DB-->>C: Application Routed to Chairman Queue (chairman_status: PENDING)
    end

    Note over C,DB: Stage 3: Department Chairman Academic Endorsement
    C->>DB: Verifies Provost Signature & Clearance Proof
    C->>DB: Evaluates Course Load, Prerequisite Compliance & Attendance
    alt Academic Ineligibility
        C->>DB: Marks chairman_status = HELD (with remarks)
    else Eligibility Confirmed
        C->>DB: Attaches Chairman Digital Signature & Official Seal
        C->>DB: Sets chairman_status = APPROVED, approval_status = REGISTRAR
        DB-->>A: Application Ready for Admit Card Generation (has_all_signatures: True)
    end

    Note over A,DB: Stage 4: Admin / Controller Issuance & Release
    A->>DB: Verifies Dual Signatures (Provost + Chairman)
    A->>DB: Generates Admit Card (Individual or Bulk Batch)
    A->>DB: Binds Controller Digital Signature & Designation
    A->>DB: Releases Card (is_released = True, approval_status = FINAL)

    Note over S,C: Stage 5: Distribution & Print
    DB-->>S: Available at /student/admit-card/ (Print-Ready Document)
    DB-->>C: Available at /chairman/admit-cards/ (Department Archive & Print)
```

### Stage Decision Logic Flowchart

```mermaid
flowchart TD
    Start([Student Submits Exam Form]) --> PayCheck{Examination Fee Paid?}
    PayCheck -- No --> HoldPay[Await Payment Verification]
    PayCheck -- Yes --> ProvostQueue[Application Forwarded to Provost Queue]

    ProvostQueue --> DuesCheck{Hall Dues / Fees Cleared?}
    DuesCheck -- No --> ProvostHold[Provost Holds Application with Remarks]
    ProvostHold --> SettleDues[Student Clears Dues / Provost Clears Hold]
    SettleDues --> ProvostQueue
    DuesCheck -- Yes --> ProvostSign[Attach Provost Digital Signature & Seal]

    ProvostSign --> ChairmanQueue[Application Forwarded to Chairman Queue]
    ChairmanQueue --> AcademicCheck{Credit Load & Eligibility Valid?}
    AcademicCheck -- No --> ChairmanHold[Chairman Holds Application with Remarks]
    AcademicCheck -- Yes --> ChairmanSign[Attach Chairman Digital Signature & Seal]

    ChairmanSign --> AdminReady[Admin Admit Card Generation Ready Queue]
    AdminReady --> SigVerify{Both Signatures Present?}
    SigVerify -- No --> BlockGen[Block Generation Until Signatures Complete]
    SigVerify -- Yes --> GenerateCard[Generate Admit Card & Bind Controller Signature]
    GenerateCard --> ReleaseCard[Release Admit Card to Student & Chairman]
    ReleaseCard --> Published([Card Active for Examination Entry])
```

---

## Admit Card Administration and Revocation Lifecycle

Admit cards are monitored and controlled by the Controller of Examinations. An issued card may be suspended or revoked with tracked justifications, with immediate reflected status across student and chairman interfaces.

```mermaid
stateDiagram-v2
    [*] --> Draft: Form Fill-Up Approved by Chairman
    Draft --> Generated: Controller Generates Single / Bulk Card
    Generated --> Released: Controller Releases Card to Distribution
    
    state Released {
        [*] --> ActiveState
        ActiveState: Document Valid for Examination Entry
        ActiveState: Controller Digital Signature Displayed
        ActiveState: Authentic Two-Page Print Format Active
    }

    Released --> Revoked: Controller Issues Revocation (with Reason)
    
    state Revoked {
        [*] --> InactiveState
        InactiveState: is_revoked = True
        InactiveState: Red Alert Warning Banner Displayed
        InactiveState: Diagonal CANCELLED - REVOKED Watermark Rendered
        InactiveState: Barred from Examination Entry
    }

    Revoked --> Released: Controller Issues Restoration (Un-Revoke)
```

---

## Department Chairman Endorsement Subsystem

The Department Chairman portal ensures academic rigor and course validation before applications reach central administration.

```mermaid
flowchart TD
    A[Chairman Enters /chairman/exam-approvals/] --> B[Select Student Application]
    B --> C{Check Provost Clearance Box}
    C -- "Provost Endorsement Verified" --> D[Inspect Student Registered Courses & Credits]
    C -- "Provost Clearance Pending" --> E[Review Blocked: Await Hall Clearance]
    
    D --> F{Evaluate Course Load & Prerequisites}
    F -- "Credits Exceed / Disciplinary Issue" --> G[Action: Hold Application with Detailed Remarks]
    G --> H[Application Status Updated to HELD]
    
    F -- "Compliant with Regulations" --> I[Select Digital Signature Source]
    I --> J1[Use Saved Faculty Profile Signature]
    I --> J2[Upload New Digital Signature File]
    
    J1 --> K[Affix Departmental Seal & Final Recommendation]
    J2 --> K
    K --> L[Submit Endorsement]
    L --> M[FormFillup Updated to REGISTRAR Queue]
```

---

## Hall Provost Clearance and Residential Governance

The Hall Provost portal manages student residential standing and financial liability verification.

```mermaid
flowchart TD
    P1[Provost Enters /provost/exam-clearances/] --> P2[Select Student Application]
    P2 --> P3[Load Residential Record & Outstanding Dues]
    P3 --> P4{Are Hall Dues Outstanding?}
    
    P4 -- "Dues > 0 BDT" --> P5[Option to Hold Application]
    P5 --> P6[Action: Hold with Remarks 'Hall Dues Outstanding']
    P4 -- "Dues Settled or Cleared" --> P7[Check Clear Dues Box if Payment Confirmed]
    
    P7 --> P8[Select Provost Digital Signature]
    P8 --> P91[Load Profile Digital Signature]
    P8 --> P92[Upload Alternate Signature]
    
    P91 --> P10[Affix Hall Provost Official Seal & Remarks]
    P92 --> P10
    P10 --> P11[Submit Hall Clearance]
    P11 --> P12[FormFillup provost_status = APPROVED]
    P12 --> P13[Application Automatically Advanced to Department Chairman]
```

---

## Residential Hall Infrastructure

Administrators manage physical hall capacity through a structured hierarchy of buildings, floors, rooms, and assigned students.

```mermaid
flowchart TD
    subgraph HallStructure["Hall Organizational Hierarchy"]
        Hall["ResidentialHall<br/>Name, Code, Gender Type, Assigned Provost"]
        Floor["HallFloor<br/>Building Level, Floor Label"]
        Room["HallRoom<br/>Room Number, Capacity (1-8 Seats)"]
        Occupant["HallStudent<br/>Resident Student, Seat Allocation, Dues, Clearance"]
    end

    Hall -->|Contains 1..N Floors| Floor
    Floor -->|Contains 1..N Rooms| Room
    Room -->|Accommodates up to Capacity| Occupant
    Hall -->|Maintains Resident Roster| Occupant
```

---

## Academic Evaluation and CGPA Computation Engine

Marks are recorded by course teachers and processed using the standard 4.00 Grade Point Average scale.

```mermaid
flowchart LR
    subgraph EvaluationComponents["Continuous Assessment Components"]
        Att["Attendance Marks<br/>(Max 10)"]
        CT["Class Test Marks<br/>(Max 20)"]
        FinalExam["Semester Final Exam<br/>(Max 70)"]
    end

    subgraph AggregationEngine["Marks Aggregation Engine"]
        Total["Total Marks = Attendance + CT + Final Exam"]
        GradeEval{"Grade Lookup Table"}
        GradeAssign["Letter Grade: A+, A, A-, B+, B, B-, C+, C, D, F"]
        PointAssign["Grade Point: 4.00, 3.75, 3.50, 3.25, 3.00, 2.75, 2.50, 2.25, 2.00, 0.00"]
    end

    subgraph AcademicRecord["Term GPA & Cumulative CGPA Engine"]
        GPA["Term GPA = Sum(Credit * Grade Point) / Sum(Credits)"]
        CGPA["Running CGPA = Total Earned Points / Total Registered Credits"]
    end

    Att --> Total
    CT --> Total
    FinalExam --> Total
    Total --> GradeEval
    GradeEval --> GradeAssign
    GradeEval --> PointAssign
    PointAssign --> GPA
    GPA --> CGPA
```

---

## Anonymous Grievance and Suggestion Routing

Students may submit complaints or suggestions to university offices with guaranteed anonymity enforced at the schema level.

```mermaid
flowchart TD
    StudentAuthor([Student User]) --> FormSubmit[Submit Grievance Form]
    FormSubmit --> AnonChoice{Anonymous Submission Selected?}

    AnonChoice -- "Yes (Anonymous)" --> StripIdentity[Set student_id = NULL in Database]
    AnonChoice -- "No (Named)" --> KeepIdentity[Store student ForeignKey]

    StripIdentity --> GenTracking[Generate Random Tracking Code: JC-XXXXXX]
    KeepIdentity --> GenTracking

    GenTracking --> TargetRoute{Target Authority}
    TargetRoute -->|PROCTOR| Off1[Proctorial Body]
    TargetRoute -->|REGISTRAR| Off2[Registrar Office]
    TargetRoute -->|CHAIRMAN| Off3[Department Chairman]
    TargetRoute -->|PROVOST| Off4[Hall Provost Office]

    Off1 --> Resolution[Administrative Review & Resolution]
    Off2 --> Resolution
    Off3 --> Resolution
    Off4 --> Resolution

    Resolution --> StudentView[Student Tracks Progress via Tracking Code]
```

---

## Audit Trail and Passkey-Guarded Administrative Governance

Security-critical administrative actions are permanently tracked with client IP addresses, action types, and resource identifiers. High-risk actions require passkey re-authentication.

```mermaid
sequenceDiagram
    autonumber
    actor Admin as Administrator
    participant Panel as /registrar/audit/
    participant Gate as Passkey Security Verifier
    participant LogDB as accounts_auditlog

    Admin->>Panel: Request Delete Audit Logs (Single or Bulk)
    Panel-->>Admin: Prompt Passkey Verification Modal
    Admin->>Gate: Submit 6-Digit Admin Passkey
    alt Passkey Validated
        Gate->>LogDB: Execute Audit Log Deletion
        Gate->>LogDB: Create New Log Event (Action: DELETE, 'Audit log deleted by Admin')
        Gate-->>Admin: HTTP 200 (Success Confirmation)
    else Passkey Invalid
        Gate-->>Admin: HTTP 403 (Forbidden: Incorrect Passkey)
    end
```

---

## Database Schema and Entity Relationships

```mermaid
erDiagram
    User ||--o| AccessPasskey : "authenticates via"
    User ||--o| Student : "profile"
    User ||--o| Teacher : "profile"
    User ||--o{ AuditLog : "initiates"

    Department ||--|{ Program : "administers"
    Department ||--|{ Course : "curriculum"
    Department ||--|{ Teacher : "faculty"
    Program ||--|{ Student : "enrolls"

    Course ||--|{ CourseOffer : "offered in term"
    Teacher ||--|{ CourseOffer : "instructs"
    Student ||--|{ Enrollment : "registers"
    CourseOffer ||--|{ Enrollment : "receives"
    Enrollment ||--o| Marks : "evaluated by"

    EnrollmentDeadline ||--|{ FormFillup : "defines window"
    Student ||--|{ FormFillup : "submits"
    FormFillup ||--|{ FeePayment : "settles"
    FormFillup ||--o| AdmitCard : "qualifies"
    ExamControllerSetting ||--o{ AdmitCard : "configures signature"

    ResidentialHall ||--|{ HallFloor : "has levels"
    HallFloor ||--|{ HallRoom : "contains"
    HallRoom ||--o{ HallStudent : "assigns beds"
    ResidentialHall ||--|{ HallStudent : "maintains roster"
    Student ||--o| HallStudent : "resides"

    Student ||--o{ ComplaintSuggestion : "submits (nullable for anon)"
```

---

## Installation and Setup

### Prerequisites

- Python 3.11 or higher
- pip and virtualenv package managers

### Step 1: Virtual Environment Setup

```bash
cd "d:\Django projects\JSTU-ERP"

# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# Windows (CMD):
.venv\Scripts\activate.bat
# Linux/macOS:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### Step 2: Database Migrations and Seeding

```bash
# Execute schema migrations
python manage.py migrate

# Populate demonstration data and administrative passkeys
python manage.py seed_demo

# Create superuser for direct Django admin access
python manage.py createsuperuser
```

### Step 3: Run Development Server

```bash
python manage.py runserver
```

Navigate to **`http://127.0.0.1:8000/`**. The application will direct you to the authentication gate.

---

## Default Demo Accounts and Credentials

All seeded demo accounts share the default six-digit passkey **`123456`** (or `482913`). The administrative Django password for `/admin/` access is **`jstu@2026`** or `p12345678`.

| Role / Authority | Registered Email | Entry Passkey | Default Panel Route |
| :--- | :--- | :--- | :--- |
| **System Admin & Registrar** | `admin@gmail.com` | `123456` | `/registrar/` |
| **Hall Provost** | `rakib@gmail.com` | `123456` | `/provost/` |
| **Department Chairman** | `sujit@gmail.com` | `123456` | `/chairman/` |
| **Faculty Member** | `mohammad.hasan@jstu.edu.bd` | `123456` | `/teacher/` |
| **Undergraduate Student** | `mehedi@gmail.com` | `123456` | `/student/` |
| **Accounts Officer** | `accounts@jstu.edu.bd` | `123456` | `/registrar/fillup/` |

---

## Production Deployment Specification

For deployment behind Nginx with Gunicorn on Linux environments, configure the following environment variables:

```bash
# Production environment variables
export JSTU_SECRET_KEY="generate-a-strong-secret-key"
export JSTU_DEBUG=0
export JSTU_ALLOWED_HOSTS="erp.jstu.edu.bd,www.jstu.edu.bd"

# Prepare static assets and media directories
python manage.py collectstatic --no-input

# Execute deployment security audit
python manage.py check --deploy

# Execute Gunicorn WSGI master process
gunicorn erp_jstu.wsgi:application \
    --bind 127.0.0.1:8000 \
    --workers 4 \
    --worker-class gthread \
    --threads 2 \
    --access-logfile /var/log/jstu-erp/access.log \
    --error-logfile /var/log/jstu-erp/error.log
```

---

## Grading Policy

Academic performance evaluation follows the standard University Grants Commission (UGC) approved four-point scale:

| Numerical Marks Interval | Letter Grade | Grade Point | Assessment Remarks |
| :--- | :---: | :---: | :--- |
| **80% and above** | **A+** | **4.00** | Outstanding |
| **75% to 79%** | **A** | **3.75** | Excellent |
| **70% to 74%** | **A-** | **3.50** | Very Good |
| **65% to 69%** | **B+** | **3.25** | Good |
| **60% to 64%** | **B** | **3.00** | Satisfactory |
| **55% to 59%** | **B-** | **2.75** | Above Average |
| **50% to 54%** | **C+** | **2.50** | Average |
| **45% to 49%** | **C** | **2.25** | Below Average |
| **40% to 44%** | **D** | **2.00** | Pass |
| **Below 40%** | **F** | **0.00** | Fail |

---

<p align="center">
  <b>Jamalpur Science and Technology University (JSTU)</b><br>
  Melandah, Jamalpur - 2012, Bangladesh.<br>
  <i>ERP Academic Platform & Examination Management System</i>
</p>
