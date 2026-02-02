import sqlite3
import random
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles 

app = FastAPI()
DB_PATH = "study.db"

# Mount a "static" folder so we can serve the manifest and icons later
# app.mount("/static", StaticFiles(directory="static"), name="static")

# --- EMBEDDED HTML (Updated for Local Storage) ---
html_content = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <title>Clovis Plant Quiz</title>
    <link rel="manifest" href="/manifest.json">
    <meta name="theme-color" content="#4CAF50">
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; margin: 0; padding: 0; background-color: #f4f4f9; touch-action: manipulation; }
        
        /* Mobile-First Navigation */
        .nav { background: #2E7D32; display: flex; justify-content: space-around; padding: 0; box-shadow: 0 2px 5px rgba(0,0,0,0.2); position: sticky; top: 0; z-index: 100; }
        .nav button { background: none; border: none; padding: 15px; color: #a5d6a7; font-size: 16px; font-weight: bold; width: 100%; }
        .nav button.active { color: white; border-bottom: 4px solid white; background-color: #1b5e20; }

        .container { max-width: 600px; margin: 20px auto; padding: 10px; }
        
        /* Quiz Elements */
        .card { background: white; border-radius: 12px; padding: 20px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); text-align: center; }
        img { width: 100%; height: 300px; object-fit: cover; border-radius: 8px; background-color: #eee; }
        
        input[type=text] { width: 90%; padding: 12px; font-size: 18px; border: 2px solid #ddd; border-radius: 8px; margin: 15px 0; text-align: center; }
        input[type=text]:focus { border-color: #2E7D32; outline: none; }
        
        .controls { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 10px; }
        .btn { padding: 12px; font-size: 16px; border: none; border-radius: 8px; cursor: pointer; color: white; font-weight: bold; }
        .btn-hint { background-color: #0288D1; }
        .btn-skip { background-color: #F57C00; }
        .btn-bad { background-color: #cfd8dc; color: #546e7a; font-size: 12px; margin-top: 20px; width: 100%; }
        
        .feedback { margin: 15px 0; font-size: 20px; font-weight: bold; min-height: 24px; }
        .correct { color: #2E7D32; }
        .incorrect { color: #c62828; }

        /* Progress List */
        .list-item { display: flex; justify-content: space-between; align-items: center; padding: 15px; border-bottom: 1px solid #eee; background: white; }
        .list-item:first-child { border-top-left-radius: 12px; border-top-right-radius: 12px; }
        .list-item:last-child { border-bottom-left-radius: 12px; border-bottom-right-radius: 12px; }
        .badge { padding: 4px 10px; border-radius: 12px; font-size: 12px; color: white; font-weight: bold; }
        .badge-new { background: #9e9e9e; }
        .badge-learning { background: #ff9800; }
        .badge-mastered { background: #2e7d32; }

    </style>
</head>
<body>

    <div class="nav">
        <button class="tab-link active" onclick="switchTab('quiz')">QUIZ</button>
        <button class="tab-link" onclick="switchTab('list')">PROGRESS</button>
    </div>

    <div class="container">
        <div id="quiz-tab" class="tab-content">
            <div class="card">
                <h3 id="mode-title" style="margin-top:0; color:#555;">Identify Species</h3>
                <img id="species-image" src="" alt="Loading...">
                <div id="citation" style="font-size: 11px; color: #999; margin-top: 5px;"></div>
                
                <div id="feedback" class="feedback"></div>

                <input type="text" id="answer" placeholder="Type name..." autocomplete="off">
                
                <div class="controls">
                    <button class="btn btn-hint" onclick="getHint()">Hint / New Photo</button>
                    <button class="btn btn-skip" onclick="fetchImage()">Skip</button>
                </div>
                
                <button class="btn btn-bad" onclick="reportBadImage()">Report Bad Image</button>
            </div>
            
            <div style="margin-top: 20px; text-align: center; color: #777;">
                Mastered: <b id="count-mastered">0</b> &nbsp;|&nbsp; 
                Learning: <b id="count-learning">0</b>
            </div>
        </div>

        <div id="list-tab" class="tab-content" style="display:none;">
            <div id="progress-list"></div>
        </div>
    </div>

<script>
// --- LOCAL STORAGE MANAGER ---
// We store stats in the browser: { "Quercus agrifolia": {streak: 2}, ... }
const STORAGE_KEY = "clovis_plant_stats";
function getStats() {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
}
function saveStats(stats) {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(stats));
}
function updateStreak(scientificName, correct, isRetry) {
    const stats = getStats();
    if (!stats[scientificName]) stats[scientificName] = { streak: 0 };
    
    if (correct) {
        if (!isRetry) stats[scientificName].streak += 1;
    } else {
        stats[scientificName].streak = 0;
    }
    saveStats(stats);
    updateCounters();
}

// --- APP STATE ---
let currentData = null;
let hasFailedCurrent = false;

// --- TAB LOGIC ---
function switchTab(tab) {
    document.getElementById('quiz-tab').style.display = tab === 'quiz' ? 'block' : 'none';
    document.getElementById('list-tab').style.display = tab === 'list' ? 'block' : 'none';
    document.querySelectorAll('.tab-link').forEach(b => b.classList.remove('active'));
    event.target.classList.add('active');
    
    if (tab === 'list') renderProgressList();
}

// --- QUIZ FUNCTIONS ---
async function fetchImage() {
    const res = await fetch("/random_image");
    if (res.ok) {
        loadData(await res.json());
        hasFailedCurrent = false;
    }
}

async function getHint() {
    if (!currentData) return;
    const res = await fetch(`/hint_image/${currentData.species_id}`);
    if (res.ok) loadData(await res.json());
}

function loadData(data) {
    currentData = data;
    document.getElementById("species-image").src = data.url;
    document.getElementById("citation").textContent = `Photo: ${data.photographer}`;
    document.getElementById("answer").value = "";
    document.getElementById("feedback").textContent = "";
    document.getElementById("answer").focus();
}

async function checkAnswer(answer) {
    if (!currentData) return;
    
    const res = await fetch("/check_answer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ species_id: currentData.species_id, answer: answer })
    });
    const result = await res.json();
    const fb = document.getElementById("feedback");

    // Update Local Stats
    updateStreak(result.correct_sci_name, result.correct, hasFailedCurrent);

    if (result.correct) {
        fb.textContent = hasFailedCurrent ? "✅ Correct (Retry)" : "✅ Correct!";
        fb.className = "feedback correct";
        setTimeout(fetchImage, 1500);
    } else {
        fb.textContent = `❌ ${result.correct_name}`;
        fb.className = "feedback incorrect";
        hasFailedCurrent = true;
    }
}

async function reportBadImage() {
    if (!currentData || !confirm("Hide this image forever?")) return;
    await fetch("/report_bad_image", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ image_id: currentData.image_id })
    });
    getHint(); // Try to replace it
}

// --- RENDER FUNCTIONS ---
function updateCounters() {
    const stats = getStats();
    let mastered = 0;
    let learning = 0;
    Object.values(stats).forEach(s => {
        if (s.streak >= 2) mastered++;
        else if (s.streak === 1) learning++;
    });
    document.getElementById("count-mastered").textContent = mastered;
    document.getElementById("count-learning").textContent = learning;
}

async function renderProgressList() {
    // 1. Get full list of species from Server
    const res = await fetch("/species_list");
    const allSpecies = await res.json();
    
    // 2. Merge with Local Stats
    const localStats = getStats();
    const listEl = document.getElementById("progress-list");
    listEl.innerHTML = "";
    
    allSpecies.forEach(sp => {
        const sci = sp.scientific_name;
        const stat = localStats[sci] || { streak: 0 };
        
        let badge = '<span class="badge badge-new">New</span>';
        if (stat.streak >= 2) badge = '<span class="badge badge-mastered">Mastered</span>';
        else if (stat.streak === 1) badge = '<span class="badge badge-learning">Learning</span>';
        
        listEl.innerHTML += `
        <div class="list-item">
            <div>
                <div style="font-weight:bold; font-style:italic;">${sci}</div>
                <div style="font-size:14px; color:#666;">${sp.common_name}</div>
            </div>
            ${badge}
        </div>`;
    });
}

// Init
document.getElementById("answer").addEventListener("keydown", (e) => {
    if (e.key === "Enter") checkAnswer(e.target.value.trim());
});
fetchImage();
updateCounters();
</script>
</body>
</html>
"""

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

@app.get("/", response_class=HTMLResponse)
def read_index():
    return HTMLResponse(content=html_content)

@app.get("/manifest.json")
def get_manifest():
    return JSONResponse({
        "name": "Clovis Plants",
        "short_name": "Plants",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#4CAF50",
        "icons": [
            {"src": "https://img.icons8.com/color/192/000000/leaf.png", "sizes": "192x192", "type": "image/png"},
            {"src": "https://img.icons8.com/color/512/000000/leaf.png", "sizes": "512x512", "type": "image/png"}
        ]
    })

# --- API ENDPOINTS ---

@app.get("/random_image")
def random_image():
    conn = get_db()
    # Pull random image (server doesn't care who the user is)
    row = conn.execute("SELECT id, species_id, url, photographer, license FROM images WHERE hidden=0 ORDER BY RANDOM() LIMIT 1").fetchone()
    conn.close()
    if not row: return JSONResponse({"error": "No images"}, 404)
    return dict(row)

@app.get("/hint_image/{species_id}")
def hint_image(species_id: int):
    conn = get_db()
    row = conn.execute("SELECT id, species_id, url, photographer, license FROM images WHERE species_id=? AND hidden=0 ORDER BY RANDOM() LIMIT 1", (species_id,)).fetchone()
    conn.close()
    if not row: return JSONResponse({"error": "No images"}, 404)
    return dict(row)

@app.post("/check_answer")
async def check_answer(data: dict):
    # Server only validates "Is this text correct for this ID?"
    # It does NOT save stats anymore.
    conn = get_db()
    row = conn.execute("SELECT scientific_name, common_name FROM species WHERE id=?", (data["species_id"],)).fetchone()
    conn.close()
    
    sci = row["scientific_name"]
    com = row["common_name"] or ""
    ans = data.get("answer", "").strip().lower()
    
    is_correct = (ans == sci.lower()) or (ans == com.lower())
    
    return {
        "correct": is_correct,
        "correct_name": f"{sci} ({com})" if com else sci,
        "correct_sci_name": sci # needed for local storage key
    }

@app.get("/species_list")
def species_list():
    conn = get_db()
    rows = conn.execute("SELECT scientific_name, common_name FROM species ORDER BY scientific_name").fetchall()
    conn.close()
    return [dict(row) for row in rows]

@app.post("/report_bad_image")
def report_bad_image(data: dict):
    conn = get_db()
    conn.execute("UPDATE images SET hidden=1 WHERE id=?", (data["image_id"],))
    conn.commit()
    conn.close()
    return {"status": "ok"}