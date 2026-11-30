# MITM Mysore – Faculty Place-Assignment Portal (offline)

## Run
1. Install Python 3.8+. Then once (needs internet only for this step): `pip install -r requirements.txt`
   (openpyxl = Excel, reportlab = PDF letters, pillow = photos).
2. Windows: double-click `start_portal.bat`   |   Linux/Mac: `./start_portal.sh`
3. The console prints the addresses, e.g.
   - This PC:        http://localhost:8000
   - Other devices:  http://192.168.x.x:8000  (any PC/phone on the same Wi-Fi/LAN)
4. If other devices cannot connect, allow Python through the Windows Firewall (Private network).

## Logins
- Admin: `admin` / `admin123`  (change in the Password tab)
- Faculty: Employee ID / `faculty123` (admin can set a different password when adding)

## Admin portal
Dashboard · Districts & Taluks (add/remove) · Places (manual add/remove, district→taluk dropdowns) ·
Colleges (manual add/remove) · Faculty (add/remove, reset password) · Assign Faculty (one faculty → many places, optional college) ·
Faculty Entries (everything faculty submit, live) · Excel / Backup (import & export).

## Visit reports, photos, student discussions & PDF letters
Faculty: **My Visit Reports** -> create a report (place, college, date, students met, details, outcome) -> upload photos
(resized automatically, GPS/location data removed) -> record each student's input/feedback and your response.
**Generate Reports** -> single-visit letter or personal summary as PDF on the MIT Mysore letterhead (logo in `static/logo.jpg`).
Admin: **Visit Reports** (filter by faculty/district/date, view, PDF, remove), **Reports & Summary** (faculty-wise totals,
district-wise totals, per-faculty PDF, overall summary PDF, Excel export, Excel import of reports).
Note: PDFs use standard fonts, so Kannada-script text is shown as `?` in PDFs (it is stored correctly and shows in the portal and Excel).
Student names/inputs are personal data: keep access limited and the portal protected with strong passwords.

## Faculty portal
My Assignments · My Entries (add visit/data entries) · Add places/colleges manually · Change password.

## Hosting on other networks / internet
See **HOSTING.md** (LAN, Tailscale, public tunnel, Docker/server) and the launchers `start_public_tunnel.*`, `open_firewall.bat`.

## Data
- Seeded on first run from `data/Karnataka_District_Taluk_List.xlsx` (31 districts, 238 taluks).
- Stored in `data/portal.db` and photos in `data/uploads/` (copy BOTH to back up). Delete it to reset to the Excel seed.
- Excel import accepts sheets with headers: `District, Taluk` | `Place, District, Taluk` | `College, Code, District, Taluk` |
  `Emp ID, Name, Department, Designation, Email, Phone`.
- Change port: `PORT=9000 python3 app.py`.
