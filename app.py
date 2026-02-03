import sqlite3
import asyncio
import aiohttp
import csv
import io
from fastapi import FastAPI, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse
import requests

app = FastAPI()

# --- CONFIGURATION ---
# I converted your pubhtml link to the CSV export link automatically:
SHEET_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vRa6p02-6mlbIzqb0-M5S4Q11eM6Q5mR6tzHl1rB4nFu0BHmscvDJXvadO9F9erfNfqHfk6l64c6kjD/pub?output=csv"

DB_PATH = "study.db"
ALLOWED_LICENSES = {"cc0", "cc-by", "cc-by-sa", "cc-by-nc", "cc-by-nc-sa", "cc-by-nc-nd"}
MAX_IMAGES_PER_SPECIES = 5

# --- DATABASE SETUP ---
def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DROP TABLE IF EXISTS species")
    conn.execute("DROP TABLE IF EXISTS images")
    
    conn.execute("""
        CREATE TABLE species (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scientific_name TEXT,
            common_name TEXT,
            category TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            species_id INTEGER,
            url TEXT,
            photographer TEXT,
            license TEXT,
            hidden INTEGER DEFAULT 0,
            FOREIGN KEY(species_id) REFERENCES species(id)
        )
    """)
    conn.close()

# --- ASYNC INATURALIST FETCHER ---
async def fetch_images_for_species(session, species_id, sci_name):
    try:
        # 1. Find the Taxon ID
        async with session.get("https://api.inaturalist.org/v1/taxa", params={"q": sci_name, "rank": "species"}) as resp:
            data = await resp.json()
            if not data["results"]: return []
            taxon_id = data["results"][0]["id"]
            
        # 2. Get Photos (Sorted by Votes)
        params = {
            "taxon_id": taxon_id,
            "photos": "true",
            "license": ",".join(ALLOWED_LICENSES),
            "per_page": 30,
            "quality_grade": "research",
            "order_by": "votes"
        }
        
        images = []
        async with session.get("https://api.inaturalist.org/v1/observations", params=params) as resp:
            obs_data = await resp.json()
            for obs in obs_data.get("results", []):
                if len(images) >= MAX_IMAGES_PER_SPECIES: break
                for photo in obs["photos"]:
                    if len(images) >= MAX_IMAGES_PER_SPECIES: break
                    if photo["license_code"] in ALLOWED_LICENSES:
                        images.append((
                            species_id,
                            photo["url"].replace("square", "large"),
                            photo.get("attribution", "(c) Unknown"),
                            photo.get("license_code", "unknown")
                        ))
        return images
    except:
        return []

async def rebuild_database():
    print("⏳ Downloading Sheet...")
    init_db()
    conn = sqlite3.connect(DB_PATH)
    
    try:
        r = requests.get(SHEET_URL)
        r.encoding = 'utf-8'
        csv_file = io.StringIO(r.text)
        reader = csv.DictReader(csv_file)
        
        species_to_fetch = []
        
        for row in reader:
            # --- MAPPING YOUR COLUMNS HERE ---
            sci_name = row.get("Scientific Name", "").strip()
            com_name = row.get("Common Name", "").strip()
            # We map "Group" -> category. If empty, defaults to "General"
            category = row.get("Group", "General").strip()
            
            if not sci_name: continue 

            cur = conn.execute(
                "INSERT INTO species (scientific_name, common_name, category) VALUES (?, ?, ?)",
                (sci_name, com_name, category)
            )
            species_to_fetch.append((cur.lastrowid, sci_name))
        
        conn.commit()
        print(f"✅ Found {len(species_to_fetch)} species. Fetching images...")

        # Parallel Fetching
        async with aiohttp.ClientSession() as session:
            tasks = [fetch_images_for_species(session, sid, name) for sid, name in species_to_fetch]
            results = await asyncio.gather(*tasks)
            
            for batch in results:
                for img in batch:
                    conn.execute("INSERT INTO images (species_id, url, photographer, license) VALUES (?,?,?,?)", img)
        
        conn.commit()
        print("🚀 Database Ready!")
        
    except Exception as e:
        print(f"❌ Error building database: {e}")
    finally:
        conn.close()

# --- FRONTEND (HTML) ---
html_content = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Clovis Botany Tool</title>
    <style>
        body { font-family: system-ui, sans-serif; margin: 0; background: #f0f2f5; }
        .nav { background: #2E7D32; padding: 10px; display: flex; gap: 10px; overflow-x: auto; position: sticky; top: 0; z-index: 100; box-shadow: 0 2px 5px rgba(0,0,0,0.2); }
        .nav button { background: none; border: none; color: #a5d6a7; padding: 10px 15px; font-weight: bold; cursor: pointer; white-space: nowrap; }
        .nav button.active { color: white; background: rgba(255,255,255,0.2); border-radius: 20px; }
        
        .container { max-width: 600px; margin: 20px auto; padding: 0 15px; }
        
        #category-bar { background: white; padding: 10px; margin-bottom: 20px; border-radius: 8px; display: flex; gap: 10px; overflow-x: auto; }
        .cat-chip { padding: 5px 12px; background: #eee; border-radius: 15px; font-size: 14px; cursor: pointer; white-space: nowrap; }
        .cat-chip.selected { background: #2E7D32; color: white; }

        .card { background: white; border-radius: 12px; padding: 20px; text-align: center; box-shadow: 0 2px 8px rgba(0,0,0,0.1); }
        img { width: 100%; height: 300px; object-fit: cover; border-radius: 8px; background: #ddd; }
        input { width: 80%; padding: 12px; font-size: 16px; margin: 15px 0; border: 2px solid #ddd; border-radius: 8px; text-align: center; }
        
        .stats-bar { display: flex; justify-content: space-between; margin-top: 15px; font-size: 14px; color: #666; }
        textarea { width: 100%; height: 150px; padding: 10px; margin-bottom: 10px; border: 1px solid #ccc; border-radius: 8px; }
        
        .hidden { display: none; }
        .btn { padding: 10px 20px; border-radius: 8px; border: none; cursor: pointer; color: white; font-weight: bold; }
        .btn-blue { background: #1976D2; }
        .feedback { font-size: 18px; font-weight: bold; margin: 10px 0; min-height: 24px; }
        .correct { color: #2E7D32; } .incorrect { color: #d32f2f; }
    </style>
</head>
<body>

<div class="nav">
    <button class="tab-btn active" onclick="switchTab('quiz')">Quiz</button>
    <button class="tab-btn" onclick="switchTab('list')">Progress List</button>
    <button class="tab-btn" onclick="switchTab('custom')">Custom List</button>
    <div style="flex-grow:1"></div>
    <button onclick="refreshData()">🔄 Refresh</button>
</div>

<div class="container">
    <div id="quiz" class="tab-content">
        <div id="category-bar"></div>
        <div class="card">
            <h3 id="mode-display" style="margin:0 0 10px 0; color:#555;">Identifying: All</h3>
            <img id="quiz-img" src="" alt="Loading...">
            <div id="citation" style="font-size: 10px; color: #aaa; margin-top: 4px;"></div>
            <div id="feedback" class="feedback"></div>
            <input type="text" id="answer" placeholder="Type scientific or common name..." autocomplete="off">
            <div style="display:flex; gap:10px; justify-content:center;">
                <button class="btn btn-blue" onclick="getHint()">Hint</button>
                <button class="btn" style="background:#f57c00" onclick="nextImage()">Skip</button>
            </div>
            <div class="stats-bar">
                <span>Streak: <b id="streak-disp">0</b></span>
                <span>Mastered: <b id="mastered-disp">0</b></span>
            </div>
        </div>
    </div>

    <div id="list" class="tab-content hidden">
        <div class="card" style="text-align:left">
            <h3>My Mastery</h3>
            <div id="progress-list"></div>
        </div>
    </div>

    <div id="custom" class="tab-content hidden">
        <div class="card">
            <h3>Custom Study List</h3>
            <p>Paste a list of species names (one per line):</p>
            <textarea id="custom-input" placeholder="Quercus agrifolia&#10;Pinus ponderosa"></textarea>
            <button class="btn btn-blue" onclick="startCustom()">Start Custom Quiz</button>
            <button class="btn" style="background:#666; margin-top:10px;" onclick="clearCustom()">Reset</button>
        </div>
    </div>
</div>

<script>
let allSpecies = [];
let activeCategory = "All";
let customMode = false;
let currentSpecies = null;
let customList = [];

function getStats() { return JSON.parse(localStorage.getItem('plant_stats')) || {}; }
function saveStats(s) { localStorage.setItem('plant_stats', JSON.stringify(s)); }

async function init() {
    const res = await fetch('/species_data');
    allSpecies = await res.json();
    renderCategories();
    renderProgress();
    nextImage();
}

function renderCategories() {
    const cats = ["All", ...new Set(allSpecies.map(s => s.category).filter(c => c))];
    const bar = document.getElementById('category-bar');
    bar.innerHTML = cats.map(c => 
        `<div class="cat-chip ${c === activeCategory ? 'selected' : ''}" onclick="selectCat('${c}')">${c}</div>`
    ).join('');
}

function selectCat(cat) {
    activeCategory = cat;
    customMode = false;
    document.getElementById('mode-display').textContent = `Identifying: ${cat}`;
    renderCategories();
    nextImage();
}

function startCustom() {
    const text = document.getElementById('custom-input').value;
    if (!text.trim()) return;
    customList = text.split('\\n').map(s => s.trim().toLowerCase()).filter(s => s);
    customMode = true;
    activeCategory = "Custom";
    document.getElementById('mode-display').textContent = "Identifying: Custom List";
    switchTab('quiz');
    nextImage();
}

function clearCustom() {
    customMode = false;
    selectCat("All");
}

async function nextImage() {
    let pool = [];
    if (customMode) {
        pool = allSpecies.filter(s => 
            customList.includes(s.scientific_name.toLowerCase()) || 
            customList.includes(s.common_name.toLowerCase())
        );
        if (pool.length === 0) { alert("No matches found."); return; }
    } else {
        if (activeCategory === "All") pool = allSpecies;
        else pool = allSpecies.filter(s => s.category === activeCategory);
    }

    if (pool.length === 0) return;
    const target = pool[Math.floor(Math.random() * pool.length)];
    
    const res = await fetch(`/get_image/${target.id}`);
    if (!res.ok) return nextImage();
    
    const data = await res.json();
    currentSpecies = target;
    document.getElementById('quiz-img').src = data.url;
    document.getElementById('citation').textContent = data.photographer;
    document.getElementById('answer').value = "";
    document.getElementById('feedback').textContent = "";
    document.getElementById('answer').focus();
    updateStatsDisplay(target.scientific_name);
}

async function getHint() {
    if(!currentSpecies) return;
    const res = await fetch(`/get_image/${currentSpecies.id}?hint=true`);
    if(res.ok) {
        const data = await res.json();
        document.getElementById('quiz-img').src = data.url;
    }
}

document.getElementById('answer').addEventListener('keydown', (e) => {
    if (e.key === "Enter") checkAnswer();
});

function checkAnswer() {
    if (!currentSpecies) return;
    const input = document.getElementById('answer').value.trim().toLowerCase();
    const sci = currentSpecies.scientific_name.toLowerCase();
    const com = currentSpecies.common_name.toLowerCase();
    const fb = document.getElementById('feedback');
    const stats = getStats();
    if (!stats[currentSpecies.scientific_name]) stats[currentSpecies.scientific_name] = {streak: 0};

    if (input === sci || input === com) {
        fb.textContent = "✅ Correct! " + currentSpecies.scientific_name;
        fb.className = "feedback correct";
        stats[currentSpecies.scientific_name].streak += 1;
        saveStats(stats);
        setTimeout(nextImage, 1500);
    } else {
        fb.textContent = `❌ ${currentSpecies.scientific_name} (${currentSpecies.common_name})`;
        fb.className = "feedback incorrect";
        stats[currentSpecies.scientific_name].streak = 0;
        saveStats(stats);
    }
    updateStatsDisplay(currentSpecies.scientific_name);
}

function updateStatsDisplay(sciName) {
    const stats = getStats();
    const s = stats[sciName] || {streak: 0};
    document.getElementById('streak-disp').textContent = s.streak;
    const mastered = Object.values(stats).filter(x => x.streak >= 2).length;
    document.getElementById('mastered-disp').textContent = mastered;
}

function switchTab(id) {
    document.querySelectorAll('.tab-content').forEach(el => el.classList.add('hidden'));
    document.getElementById(id).classList.remove('hidden');
    document.querySelectorAll('.tab-btn').forEach(el => el.classList.remove('active'));
    event.target.classList.add('active');
    if(id === 'list') renderProgress();
}

function renderProgress() {
    const stats = getStats();
    const list = document.getElementById('progress-list');
    list.innerHTML = allSpecies.map(s => {
        const streak = (stats[s.scientific_name] || {streak: 0}).streak;
        let color = streak >= 2 ? 'green' : (streak > 0 ? 'orange' : '#ccc');
        return `<div style="padding:10px; border-bottom:1px solid #eee; display:flex; justify-content:space-between;">
            <span>${s.scientific_name}</span>
            <span style="color:${color}; font-weight:bold">${streak >= 2 ? 'Mastered' : streak}</span>
        </div>`
    }).join('');
}

async function refreshData() {
    if(!confirm("Reload data from Google Sheets? This takes ~30s.")) return;
    await fetch('/refresh_db', {method: 'POST'});
    alert("Updating! Wait 30s then reload.");
}

init();
</script>
</body>
</html>
"""

# --- ROUTES ---
@app.on_event("startup")
async def startup_event():
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.execute("SELECT count(*) FROM species")
        conn.close()
    except:
        asyncio.create_task(rebuild_database())

@app.get("/")
def home():
    return HTMLResponse(html_content)

@app.get("/species_data")
def get_species_data():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM species").fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/get_image/{species_id}")
def get_image(species_id: int):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT url, photographer FROM images WHERE species_id=? ORDER BY RANDOM() LIMIT 1", (species_id,)).fetchone()
    conn.close()
    if not row:
        return JSONResponse({"error": "No image"}, status_code=404)
    return dict(row)

@app.post("/refresh_db")
async def force_refresh(background_tasks: BackgroundTasks):
    background_tasks.add_task(rebuild_database)
    return {"status": "started"}
