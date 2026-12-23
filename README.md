# Binly

Waste sorting, pickup and roadside-garbage reporting. Plain HTML, CSS and JavaScript, no build step.

## Run
    cd binly
    export EMAILJS_PRIVATE_KEY="your-emailjs-private-key"
    export ADMIN_KEY="choose-a-long-secret"
    python3 server.py 8001
Open http://127.0.0.1:8001. Registration and login need server.py; `python3 -m http.server` will not work for them.

## Accounts
Users and riders are stored on the server (accounts.py). The mobile number is the primary key and the email is unique; login needs both to match the same account. The server sends and checks the OTP.

One-time setup:
1. EmailJS dashboard, Account, Security: turn on "Allow EmailJS API for non-browser applications". Copy the Private Key from the Account page.
2. Create a PostgreSQL database that does not expire (for example a free one at https://neon.tech) and copy its connection string.
3. On Render, open the service, Environment, and add DATABASE_URL, EMAILJS_PRIVATE_KEY and ADMIN_KEY. Set the Build Command to `pip install -r requirements.txt` and the Start Command to `python3 server.py`. This must be a Web Service, not a Static Site.

Without DATABASE_URL the accounts go in a SQLite file in your home folder. That is fine on your own computer, but Render's free service erases its files on every restart. Never put the private key or database string in the code or on GitHub.

The admin dashboard has a "Registered accounts" card (needs ADMIN_KEY) to list and remove accounts. Pickups and reports are still saved in each browser.

## Run with photo sorting (free)
Photo sorting needs server.py and a free Google Gemini API key.
1. Go to https://aistudio.google.com/apikey, sign in with a Google account and create an API key. The free tier needs no payment.
2. In the terminal, inside the binly folder:
    export GEMINI_API_KEY="paste-your-key-here"
    python3 server.py 8001
   (The export only lasts for that terminal window. Run it again in a new one.)
3. Open http://127.0.0.1:8001/photo-sorting.html
The free tier has per-minute and per-day limits (see AI Studio). If the limit is reached, wait and try again. If Google says its model is under "high demand" (HTTP 503), Binly waits 2 seconds, retries once, and then tries the next model in the list. If every model is busy, the page asks the person to wait a minute and try again.
Optional paid alternative: set ANTHROPIC_API_KEY instead of GEMINI_API_KEY.
Binly tries these Gemini models in order and keeps using the first one that works: gemini-3.5-flash-lite, gemini-3.8-flash, gemini-3.6-flash, gemini-2.5-flash. Google retires old models for new accounts, so if you see "model not available", pick a current one from https://ai.google.dev/gemini-api/docs/models and run: export GEMINI_MODEL="model-name" (a comma separated list is tried in order).
The key stays on the server and is never sent to the browser. Do not use Live Server or python -m http.server for this page.

## Pages
- index.html, how-it-works.html, features.html, recycling.html, contacts.html (local contacts and drop-offs; js/contacts.js), who-its-for.html, privacy.html
- login.html?role=household|organisation|collector|city|admin
- register.html?role=household|organisation
- household.html (households and organisations), city.html, admin.html
- Rider portal: rider-register.html (sign up with name, mobile, vehicle), rider-login.html, rider.html (dashboard). collector.html just redirects to rider.html. js/rider-auth.js is the rider sign-up and login. After a successful sign-up or login it plays a 2-second animation (a bike riding across the screen, then a three-wheeler auto) before opening rider.html; the code is rideThenGo() in rider-auth.js and the styles are at the end of css/style.css. It is skipped for people who have reduced motion turned on.

## Files
- css/style.css: white and green theme
- js/common.js: shared header, footer, storage, English/Telugu/Hindi translations
- js/auth.js: login and sign-up pages
- js/dash.js: all dashboards
- server.py: runs the site and the /api/sort photo-sorting endpoint (calls a vision AI model)
- js/photo.js: photo sorting page
- js/places.js: address suggestions (Photon) and map picker (Leaflet + OpenStreetMap), used on household.html

## Pickups (on-demand, like a ride app)
1. A household or organisation requests a pickup: waste type, how much, an optional photo of the waste (riders and admins see it and can tap to enlarge), mobile number, pickup address, drop-off (dumping yard or recycling centre) and payment (cash or UPI to the rider). The fare is fixed by distance: ₹30 up to 5 km and ₹50 for 5 to 8 km (drop-offs beyond 8 km are not accepted). If no rider accepts, the customer can add a tip of +₹10, +₹20 or their own amount (up to ₹100 in total), which riders then see in the fare. No date is chosen.
2. Riders sign up at rider-register.html (name, 10-digit mobile, vehicle and vehicle number), log in at rider-login.html and go online. Open requests show waste type, photo, pickup and drop-off, distance and trip fare. The first rider to tap Accept gets the job and then sees the customer's name, pickup address and fare. "Navigate to pickup" opens Google Maps with driving directions from the rider's current location to the exact pickup point. When the rider taps "I've reached the pickup location", the customer's mobile number unlocks, with Call, Message (SMS) and WhatsApp buttons. The rider must first collect the trip fare (cash or UPI) from the customer and tap "I've collected the trip fare from the customer"; only then can the rider tap "I've picked up the waste". After that, the drop-off name appears with "Navigate to drop-off" (Google Maps from the rider's current location). The rider cannot skip a step, and the customer's tracker shows a "Rider arrived" step. (Admin can still create rider accounts.)
3. Finally the rider taps "Dropped off, trip complete". The customer sees each step.
Pickup OTP: every request gets an Order ID (BN12345) and a 4-digit OTP, shown to the customer on their dashboard. After collecting the fare, the rider must type that OTP before "picked up" works; only then does the drop-off location appear. Wrong or empty OTPs are rejected.
Fare settings (distance tiers, maximum add-on) are at the top of js/dash.js (FARE).
Payment is cash or UPI paid to the rider when the rider arrives, before the pickup, and recorded by the rider. The request form also shows a caution (choose the exact dumping yard or recycling centre only, otherwise extra charges or consequences) and a note encouraging customers to sort waste and choose a recycling centre so the rider can get its value as a tip. Online payment (cards, UPI collect) needs a payment gateway such as Razorpay and a backend, which this demo does not have.
Login is per browser tab (sessionStorage) and data is shared between tabs in the same browser, so you can test by logging in as a household in one tab and as a rider in another tab.

Demo administrator: admin / admin123
Data is saved in the browser (localStorage). A real launch needs a backend and database.

Address search and the map use free public services (Photon, Nominatim, OpenStreetMap tiles). They need an internet connection and are rate limited, which is fine for a demo. For a real launch use a paid provider such as Google Places, Mapbox or Geoapify.

Intro animation: a 2.4 second logo animation plays once per browser session (see the end of css/style.css and the small script in each page head). To replay it, open the site in a new tab or window.

Photo sorting: bins follow the four-way segregation in the Solid Waste Management Rules, 2026 (wet, dry, sanitary, special care) plus e-waste. Colours (green, blue, red, black) follow the common convention and can differ by city; change them in js/photo.js (BINS) and the colour classes in css/style.css. The AI can make mistakes, so results show a confidence level and an "unclear" option instead of guessing.

Recycling points: the page searches OpenStreetMap (Overpass API) near the chosen place, and also shows points that a city team or admin adds in their dashboard (stored in this browser in the demo). OpenStreetMap coverage differs by area, so adding local points is the best way to improve results.

## Garbage reports: who looks after this area
When someone reports roadside garbage (photo + location), Binly shows the sanitation contractor, the local corporator and the GHMC head official for that place, plus the GHMC helpline (040-21111111).
- The contacts change with the location. Each directory entry has "match words" (a ward number such as "ward 102", or an area name such as "rahmath nagar"). The location text, plus the ward text that OpenStreetMap (Nominatim) returns for the picked point, is checked against them, and the entry with the longest matching word wins. "ward 10" does not match "ward 102".
- City team and admin dashboards have an "Area contacts for garbage reports" card to add, edit and remove entries. Binly does not ship ward-wise contractor or corporator numbers because no reliable public list exists: collect them from GHMC zonal and circle offices and only add numbers that are officially published or that the person agreed to share.
- If no entry matches, the report form shows the GHMC Commissioner's office (040-23224564) as the head contact and the helpline. Both numbers come from the official GHMC contacts page; check them from time to time.
- GHMC's elected council ended in February 2026 and the city was split into three corporations (GHMC, Cyberabad, Malkajgiri) run by special officers, so a ward may have no corporator. The card says so when the corporator field is empty. Wards were also re-drawn (150 to 300), so OpenStreetMap ward names can be out of date; area-name match words are more reliable.
- Each report saves a copy of the contacts shown at the time, and city and admin report tables show them under the location.

## Local contacts and drop-offs
contacts.html shows the GHMC helpline and Commissioner's office numbers, an area/ward lookup that uses the same entries city teams and admins add under "Area contacts for garbage reports" (db.contacts, same match-word rules), and a drop-off finder for e-waste, scrap and compost that opens Google Maps and lists points added by city teams (db.points). Add the numbers and points from the city or admin dashboard so the page has local results.
