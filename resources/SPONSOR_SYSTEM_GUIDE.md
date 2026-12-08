# Academic Artifact Research Database — Sponsor Management & System Guide

**Prepared for:** Dr. Hallie Meredith (Project Sponsor & Lead Curator)  
**Purpose:** A plain-English guide to every part of the system, where each piece lives, how to run day-to-day curatorial and staff tasks on the website, and what accounts/settings you need to own for long-term stability.

---

## 1. The Big Picture: Where Everything Sits

Think of the Academic Artifact Research Database like a museum with a public showroom, a private back office, a filing vault, and a set of master blueprints. None of the pieces run on a personal laptop in production—they all live in cloud services so the site stays online 24/7.

```mermaid
flowchart TD
    Visitors["Public Visitors and Researchers (Web Browser)"]
    Staff["Dr. Meredith and Curators (Web Browser)"]

    subgraph GitHubBox["GitHub (Master Code Blueprints)"]
        Repo["Cpts-421-Project/Cpts421Project (main branch)"]
    end

    subgraph RailwayBox["Railway Cloud Hosting (Live Production System)"]
        Frontend["Frontend Service (Website Pages and Security Gatekeeper)"]
        Backend["Backend Service (Application Brain and Image Delivery)"]
        Database["PostgreSQL Database (Catalog Text, Tags, Map Pins, Staff Accounts)"]
        Bucket["Storage Bucket (Private Vault for Artifact Photographs)"]
    end

    Email["Resend (Password Reset Email Service)"]
    Museums["12 External Museum and Epigraphic Collections (Met, British Museum, Louvre, Vatican, etc.)"]

    Visitors -->|"Visits website"| Frontend
    Staff -->|"Logs in and curates"| Frontend
    Frontend -->|"Private internal connection"| Backend
    Backend -->|"Reads and saves records"| Database
    Backend -->|"Stores and fetches photos"| Bucket
    Backend -->|"Sends reset links"| Email
    Backend -->|"Searches approved collections"| Museums
    Repo -->|"Automatic updates when main changes"| RailwayBox
```

### At a Glance: What Lives Where

| System Piece | Where It Sits | What It Does in Plain English | Who Needs Access |
| :--- | :--- | :--- | :--- |
| **Live Website ("Frontend")** | **Railway** | What visitors and staff see in their browser (Home, Data Gallery, Map View, and Admin screens). Also acts as the front-door security bouncer that blocks automated bots and spam traffic. | Visitors (public); Railway Owner (infrastructure) |
| **Application Brain ("Backend")** | **Railway** | Runs behind the scenes inside a private network. Handles searches, logins, spreadsheet uploads, museum discovery searches, and securely fetches images from the photo vault. | Automatic (no direct login); Railway Owner (infrastructure) |
| **Catalog Ledger ("PostgreSQL Database")** | **Railway** | Stores all structured artifact information (titles, dates, materials, dimensions, inscriptions, map coordinates, citations, tags), review statuses, rejection history, and staff user accounts. | Managed through the website's Admin screens; Railway Owner (backups/billing) |
| **Photo Vault ("Storage Bucket")** | **Railway Storage Bucket (S3-compatible)** | Stores the actual image files (`.jpg`, `.png`, `.webp`, `.gif`) in a private vault. Visitors never access this vault directly—the website delivers images safely through `/api/images/...`. | Managed automatically when uploading or approving artifacts; Railway Owner (billing) |
| **Master Blueprints ("Code Repository")** | **GitHub** (`Cpts-421-Project/Cpts421Project`) | Stores the website code, automated safety checks, and the baseline starter catalog (61 pre-verified artifacts and images). Whenever approved updates land on the `main` branch, Railway rebuilds the live site automatically. | Sponsor / Department IT as GitHub Organization or Repo Owner |
| **Password Reset Mailer** | **Resend** (`resend.com`) | Sends one-time "reset your password" emails when an admin clicks *Forgot password?* on the login screen. | Sponsor / Department IT (Resend account & API key) |
| **12 External Museum Sources** | **Third-Party Public APIs** | Live open-access museum and scholarly databases that the **Discover Artifacts** screen searches on demand (no paid keys required). | Built into the site; controlled by Admin users |

> **Important Note on Local Copies:** Developers may run a temporary copy on their own computers using Docker (which swaps the cloud vault for a local storage tool called MinIO). Those local copies are completely separate and never affect your live database or photos.

---

## 2. Day-to-Day Management (Inside the Website)

You do not need any coding tools or cloud dashboards to manage artifacts, images, or research assistants. Everything happens directly in the live website after signing in.

### Who Can Do What (User Roles)

| Role | Who Gets It | What They Can Do |
| :--- | :--- | :--- |
| **Public Visitor** | Anyone on the internet (no login needed) | Browse **Home**, search and filter **Data Gallery**, explore **Map View**, open individual artifact pages and zoomable photos, and click **Contact** to email `hallie.meredith@wsu.edu`. Cannot see unapproved items or admin tools. |
| **Admin** | Curators, graduate students, and research assistants | Everything a Public Visitor can do, plus access to the **Admin** bar: **+ Add Artifact**, **+ Bulk Add Artifacts**, **Discover Artifacts**, **Review Queue**, and **Edit** / **Delete** buttons on artifact pages. Cannot add or remove other staff accounts. |
| **Super Admin** | Dr. Hallie Meredith (`halliemeredith`) and lead maintainer (`asafKedar`) | Full **Admin** permissions, **plus** access to **Manage Admins** to create new Admin/Super Admin accounts and remove accounts when students graduate or leave the project. |

### Signing In, Session Timeouts, and Password Resets

1. Click **Admin Login** in the top-right corner of the navigation bar.
2. Sign in with either your **username** or your **email address** (not case-sensitive) and your password.
3. **Automatic Timeout:** For security, admin login sessions automatically expire after **30 minutes**. If you step away and see a message asking you to sign in again, simply log back in.
4. **Account Lockout Protection:** Entering the wrong password **5 times in a row** temporarily locks login attempts from that connection for **15 minutes** to block automated guessing.
5. **Self-Service Password Reset:** On the login page, you can request a password reset email. The system sends a single-use reset link valid for **15 minutes**. Completing a reset automatically signs you out of all older browser sessions.

### The 4 Core Curatorial Workflows

Once logged in as an Admin or Super Admin, a second **Admin** toolbar appears directly under the main navigation bar:

#### 1. Adding or Editing a Single Artifact (`+ Add Artifact` & `Edit` / `Delete`)
- **To add one object manually:** Click **+ Add Artifact**, fill in the scholarly fields (object type, material, dates, findspot, present location, dimensions, inscriptions, publications, map coordinates, and photo uploads), and save.
- **To update an existing object:** Open any artifact's page and click **Edit**.
- **To remove an object:** Open the artifact's page and click **Delete** (a confirmation pop-up prevents accidental deletion).
- **Photo safety:** Uploaded photos are checked automatically for file size (up to **10 MB** per image) and genuine image file format before being saved into the private photo vault.

#### 2. Uploading a Spreadsheet of Artifacts (`+ Bulk Add Artifacts`)
- Click **+ Bulk Add Artifacts** in the Admin bar.
- Click **Download the template** to get the pre-formatted Excel workbook (`bulk_upload_template.xlsx`), which expects one row per object, whole-year dates (negative numbers for BC, such as `-200`), and semicolon-separated image links if an object has multiple images.
- Select your filled `.xlsx` file and click **Validate & Preview**. This runs a **dry run**—it checks every row for missing required fields or formatting mistakes and shows a preview table *without* changing the live catalog yet.
- Once there are zero errors, click **Import [N] objects** to save them all at once.

#### 3. Discovering & Curating Artifacts from Museums (`Discover Artifacts` → `Review Queue`)
This is a two-step safety workflow so unvetted museum records never appear publicly by accident:

1. **Search Museums (`Discover Artifacts`):**
   - Choose one or more of the **12 connected open-access collections**:
     - *The Metropolitan Museum of Art*
     - *Cleveland Museum of Art*
     - *Art Institute of Chicago*
     - *Victoria and Albert Museum*
     - *The British Museum*
     - *Museo Archeologico Nazionale di Napoli (MANN)*
     - *Vatican Museums*
     - *Musée du Louvre*
     - *Ashmolean Museum*
     - *Capitoline Museums*
     - *Epigraphic Database Heidelberg (EDH)*
     - *iDAI.objects Arachne*
   - Pick built-in worker/craft presets or keywords, adjust the ancient-worker depiction confidence filter (`Strict`, `Balanced`, `Relaxed`, or `Permissive`), and optionally filter by date range or location.
   - Items already in your catalog or previously rejected are automatically filtered out so you do not review the same item twice.
   - Import selected candidates—they go straight into the private **Review Queue** (`pending` status), never straight to the public gallery.

2. **Vet & Publish (`Review Queue`):**
   - Open **Review Queue** to step through pending artifacts one by one, edit any fields or tags inline, click images to inspect them in a zoomable viewer, and choose an action:
     - **Accept** (keyboard shortcut `A`) — publishes the artifact to the public **Data Gallery** and **Map View**, and caches its images into your private photo vault.
     - **Deny** (keyboard shortcut `D`) — removes the item from the queue and records it in the permanent rejection history so future museum searches skip it automatically.
     - **Skip** (keyboard shortcut `S`) — leaves the item in the queue for later.
     - **Previous** (keyboard shortcut `←`) — steps backward in the queue.
     - **Retry Image Fetch** — appears if a museum image failed to load, re-fetching fresh links directly from the source museum's record.
   - Press `?` on the Review Queue page at any time to see the full keyboard shortcut list.

#### 4. Adding or Removing Staff Accounts (`Manage Admins` — Super Admin Only)
- Click **Manage Admins** in the Admin bar.
- **To onboard a student or collaborator:** Enter a unique username, their university/work email (needed for password resets), choose **Admin** (standard curator) or **Super Admin**, and use the built-in strong password generator (requires 12–72 characters with upper/lowercase, numbers, and symbols). Share the credentials securely (never over unencrypted public channels).
- **To offboard a student or collaborator:** Click remove next to their account in the staff directory. As a safety safeguard, the system blocks deleting your own currently signed-in account or removing the last remaining Super Admin.

---

## 3. Cloud & Platform Ownership (Outside the Website)

When a capstone or engineering team hands off a web application, the most important step is making sure **you or your university department own the underlying accounts and billing**—not just a login inside the website.

### Sponsorship Handoff Checklist

Verify that you (or WSU IT acting on your behalf) have **Owner / Admin** access to all four external accounts below:

1. **GitHub (`Cpts-421-Project/Cpts421Project`):** Holds all source code and the baseline 61-artifact starter dataset. Confirm you are listed as an Owner/Maintainer on the repository or organization.
2. **Railway Project:** Holds all four running cloud components (**Frontend**, **Backend**, **PostgreSQL Database**, and **Storage Bucket**) and handles monthly hosting billing. Confirm your account is added as a Project/Workspace Admin and billing is tied to a university or sponsor payment method.
3. **Resend Account (`resend.com`):** Handles sending password-reset emails. Confirm you (or WSU IT) have owner access to the Resend account, the verified sending domain/address, and the API key.
4. **Custom Domain Registrar (Optional, if using a `.edu` or custom URL):** If the site uses a custom web address (like `artifacts.wsu.edu`) instead of the default `.up.railway.app` address, ensure the domain's DNS record points to the Railway **Frontend** service and is renewed under department control.

### How Software Updates Work

You never edit live server files directly. Instead, updates follow a safe, tested pipeline:

1. A developer makes changes on a test branch (`staging`) and opens a **Pull Request** on GitHub.
2. GitHub automatically runs automated backend and frontend safety tests (checking search, security rules, bulk upload, discovery, and memory integrity).
3. Once approved and merged into the `main` branch, **Railway automatically rebuilds and updates the live website** within a few minutes.
4. On every startup, the Backend automatically applies any database structure updates (`alembic upgrade head`) and safely ensures baseline records and images exist without overwriting your curated data.

### Key Settings Stored in Railway ("Environment Variables")

Inside Railway's **Variables** tab for the Backend service, configuration secrets are stored safely outside the code. **Never copy or share the actual values publicly**—this table simply tells you what each setting controls if you ever need to update one with IT support:

| Setting Name in Railway | What It Controls | When You Would Ever Touch It |
| :--- | :--- | :--- |
| `DATABASE_URL` | Connects the Backend to the PostgreSQL catalog database. | Automatically managed by Railway; only changes if migrating databases. |
| `MINIO_*` / `AWS_*` / `ENDPOINT` / `BUCKET` | Connects the Backend to the Storage Bucket photo vault. | Automatically linked in Railway; only changes if moving to a new photo bucket. |
| `JWT_SECRET_KEY` | Secret cryptographic key used to sign admin login cookies. | Rotate only if compromised (doing so logs all admins out immediately). |
| `PUBLIC_APP_URL` | The exact `https://...` web address of your live site, used to build password-reset links safely. | **Must be updated** if you move the site to a new custom domain (e.g., `https://artifacts.yourdept.edu`). |
| `RESEND_API_KEY` & `SMTP_FROM_EMAIL` | Connects the Backend to **Resend** (`RESEND_API_KEY`) and sets the verified "From" sender address (`SMTP_FROM_EMAIL`) for password-reset emails. | Update in Railway if you rotate your Resend API key or change the verified sender address in Resend. |
| `ALLOWED_ORIGINS` | List of approved web addresses allowed to talk to the Backend. | Update if adding a new custom domain alongside the Railway URL. |
| `ADMIN_HALLIE_PASSWORD` / `ADMIN_ASAF_PASSWORD` / `ADMIN_KEAGEN_PASSWORD` | Optional initial passwords used only when seeding a brand-new empty database. | Only needed when setting up a fresh database from scratch (once accounts exist, manage passwords inside the website). |

### Backups & Disaster Recovery

- **Catalog Data (PostgreSQL):** Enable automatic scheduled backups in Railway for the PostgreSQL service. You can also ask any developer/IT contact to run a periodic `pg_dump` export for an offline archive copy.
- **Artifact Photos (Storage Bucket):** Photos are stored persistently in Railway's S3-compatible bucket. The original 61 baseline catalog images are also backed up inside GitHub (`code/backend/data/images/`), and museum-discovered items retain their source museum links so images can be re-fetched if needed.
- **Starter Catalog:** Even if a brand-new database is spun up from scratch, the startup script (`seed_db.py`) automatically loads the 61 baseline artifacts and syncs their images into the photo vault without creating duplicates.

---

## 4. Built-In Security & Protection (Running Automatically)

Several protective systems work silently in the background so you do not have to police the site manually:

- **Anti-Bot & AI-Scraper Shield:** The site instructs automated AI crawlers (`GPTBot`, `CCBot`, `ClaudeBot`, etc.) not to scrape your catalog, hides invisible "honeypot" traps that automatically ban aggressive bots for 1 hour, and blocks common hacking probes before they reach the application.
- **Rate Limiting:** Limits rapid-fire login and password-reset attempts (5 per minute at the front door, plus a 15-minute lockout after 5 wrong passwords) to stop password guessing.
- **Approved-Museum-Only Connections:** When **Discover Artifacts** or bulk upload fetches images from external sites, it strictly allows `https://` links from a curated list of verified museum and archival web domains so the server cannot be tricked into reaching unauthorized sites.
- **Safe Image & Spreadsheet Checks:** Every uploaded photo is verified by its true internal file signature (not just its `.jpg` filename), and spreadsheets are checked for size and row limits before processing.

---

## 5. Quick Troubleshooting & Common Requests

| Situation | What to Check First | What to Do |
| :--- | :--- | :--- |
| **"I forgot my admin password."** | On the **Admin Login** page, click the password reset option and enter your username or email. | Check your inbox (and spam folder) for a reset link; it expires in **15 minutes**. |
| **"No password reset email arrived."** | Check spam/junk first. If nothing arrives within 2 minutes, check that `RESEND_API_KEY`, `SMTP_FROM_EMAIL`, and `PUBLIC_APP_URL` are set properly in Railway (and that the sender domain/address is verified in Resend). | Have another **Super Admin** log in and verify or recreate access, or check the Resend dashboard and Railway Backend **Variables** tab. |
| **"The website won't load at all."** | Check Railway's project dashboard for both the **Frontend** and **Backend** services, plus billing status. | If a service crashed or paused due to billing/limits, check the **Deployments / Logs** tab in Railway or restart the Backend/Frontend service. |
| **"An artifact shows a placeholder image instead of a photo."** | Newly imported or pending items may still be pulling images, or an external museum changed its link. | If the item is in the **Review Queue**, click **Retry Image Fetch**. Otherwise, open the artifact, click **Edit**, and upload a saved photo directly. |
| **"One of the 12 museums returned an error during Discovery."** | External museum websites occasionally go down for maintenance or slow down under heavy traffic. | Wait a few minutes and search that museum individually, or uncheck that museum and search the other 11 sources in the meantime. |
| **"I want to change the `Contact` button email (`hallie.meredith@wsu.edu`) or add a new museum source."** | The `Contact` button email is set in the website code (`Layout.jsx`), and museum connections are modular adapters in the Backend. | Ask a developer (or WSU IT) to open a small update on GitHub; once merged to `main`, Railway will update the live site automatically. |
| **"A research assistant graduated and shouldn't have access anymore."** | Sign in as a **Super Admin**. | Go to **Manage Admins** in the Admin bar and delete their account. Their access stops immediately (or at most within the 30-minute session window). |

---

## 6. Handing Over to the Next Engineering / Capstone Team

When a new student team, contractor, or research developer joins to build new features, you do **not** have to hand over your keys to the kingdom. Follow these five steps so the new team can work productively from Day 1 while your live catalog stays protected.

### Step 1 — Prepare Before Day 1
- **Confirm you own the core accounts:** Make sure you (or WSU IT) hold **Owner** access on GitHub, Railway, and **Resend** (Section 3) before inviting anyone new.
- **Take a fresh backup:** Confirm Railway has a recent automatic backup or snapshot of the **PostgreSQL Database** before a new team starts making changes.

### Step 2 — Grant Only the Access Each Role Needs

| System | What to Give the New Team | What to Keep Restricted |
| :--- | :--- | :--- |
| **GitHub (`Cpts-421-Project/Cpts421Project`)** | Invite the new developers as **Collaborators (Write access)** so they can work on branches and open Pull Requests. | Keep **Owner / Admin** settings (deleting the repo, bypassing Pull Request rules on `main`) with you / WSU IT. |
| **Live Website (`Manage Admins`)** | Only create **Admin** accounts for new developers if they genuinely need to test curatorial screens—most coding work does not require live site admin access. | Keep **Super Admin** restricted to you and your trusted lead maintainer. |
| **Railway Cloud Project** | Keep access off by default during early development. Only grant non-owner access to a team lead if they need to inspect live logs or set up a separate staging preview. | Keep **Owner & Billing** strictly with you or WSU IT. |
| **Production Passwords & Keys** | **Do not email or Slack production secrets** (`JWT_SECRET_KEY`, `RESEND_API_KEY`, database passwords). | Developers run a completely separate local sandbox on their own computers using Docker (`deployment/docker-compose.yml`). |

### Step 3 — Point the New Team to the Built-In "Day-1 Starter Pack"

The repository already contains comprehensive documentation written for incoming engineers. On your kickoff call, tell them to read these files inside GitHub in order:

1. **`README.md`** — How to boot a complete local copy on their own computer with one Docker command (`docker compose up --build`), using a separate local database and MinIO photo vault.
2. **`MEMORY.md` & `.agents/memory/`** — The master map of every backend file, frontend screen, security rule, database migration, and past lessons learned (`INV-*`) so they do not accidentally re-introduce old bugs.
3. **`resources/DATABASE_DESIGN.md`** — How the artifact tables, tags, and image records are structured.
4. **`resources/FORMATTING_BIBLE.md`** — The visual design standards for pages, buttons, filters, and dialogs so new features match the rest of the site.
5. **`resources/ADD_MUSEUMS_PLAN.md`** — The roadmap and technical design if their goal includes adding more museum collections.

### Step 4 — Agree on 4 Simple Guardrails at Kickoff

Ask the incoming team to follow these four working rules throughout their semester:

1. **Test locally or on `staging`, never on production:** All new work happens on their own computers (Docker) or on a `staging` branch—never by editing live records or live server settings.
2. **Only merge to `main` after green checks and your review:** New features are proposed as GitHub **Pull Requests**, must pass the automated backend/frontend test suites, and should only merge into `main` (which updates the live site) once you have seen a demo and approved it.
3. **Zero passwords or API keys in code:** All credentials stay in Railway **Variables** (never written into GitHub files).
4. **Update this guide before leaving:** At the end of their term, ask the team to update `resources/SPONSOR_SYSTEM_GUIDE.md` if they added new features, new museums, or new external services.

### Step 5 — Offboarding the Outgoing Team (End of Semester)

Once a team finishes their term (or if any contributor leaves):

1. **GitHub:** Remove outgoing developers as collaborators (or change them to read-only if the repo is public/archived).
2. **Website (`Manage Admins`):** Delete any temporary **Admin** accounts created for the outgoing students.
3. **Railway:** Remove outgoing members from the Railway project if they were granted access.
4. **Rotate shared secrets (if applicable):** If outgoing members ever viewed Railway production **Variables**, ask your incoming lead or WSU IT to generate a new `JWT_SECRET_KEY` (which cleanly signs out old sessions) and rotate the Resend API key (`RESEND_API_KEY`).

