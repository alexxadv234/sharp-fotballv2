import math
import json
import numpy as np
from flask import Flask, render_template, request, redirect, session
from scipy.stats import poisson

app = Flask(__name__)
app.secret_key = "SuperSuper2026!"  # schimbă cu ceva random pentru securitate

# =================== CONFIG ===================
BANKROLL = 100
LEAGUE_AVG = 1.35
MIN_EDGE = 0.08
MIN_PROB = 0.56
MAX_KELLY = 0.06

MARKET_POWER = {
    "home_win": 0.6, "away_win": 0.6, "draw": 0.5,
    "btts": 0.8, "over25": 0.9, "under25": 0.9,
    "over15": 1.2, "home_score": 1.1, "away_score": 1.0,
    "ht_goal": 1.0
}

LICENSE_FILE = "licenses.json"
ADMIN_USER = "svyboss"
ADMIN_PASS = "alexboss234"

# =================== LICENSE HELPERS ===================
def load_licenses():
    try:
        with open(LICENSE_FILE, "r") as f:
            return json.load(f)
    except:
        return {}

def save_licenses(licenses):
    with open(LICENSE_FILE, "w") as f:
        json.dump(licenses, f)

def check_license_session():
    """Verifică dacă sesiunea conține licență validă."""
    if not session.get("ok") or not session.get("license"):
        return False
    licenses = load_licenses()
    return session["license"] in licenses

# =================== HELPERS ===================
def value(p, o):
    return p * o - 1

def capped_kelly(p, o):
    edge = p * o - 1
    if edge <= 0:
        return 0
    k = edge / (o - 1)
    return min(k * 0.25, MAX_KELLY)

def volatility(last5):
    return np.std([x[0] for x in last5])

def opponent_adjust(goals, opp_conceded):
    return goals * (opp_conceded / LEAGUE_AVG)

def team_strength(last5):
    scored = np.mean([opponent_adjust(x[0], x[1]) for x in last5])
    conceded = np.mean([x[1] for x in last5])
    scored = 0.7 * scored + 0.3 * LEAGUE_AVG
    conceded = 0.7 * conceded + 0.3 * LEAGUE_AVG
    return scored, conceded

def compute_xg(home5, away5):
    h_att, h_def = team_strength(home5)
    a_att, a_def = team_strength(away5)
    home_xg = LEAGUE_AVG * (h_att / LEAGUE_AVG) * (a_def / LEAGUE_AVG)
    away_xg = LEAGUE_AVG * (a_att / LEAGUE_AVG) * (h_def / LEAGUE_AVG)
    return home_xg, away_xg

def dc_corr(i, j, hxg, axg):
    rho = -0.08
    if i==0 and j==0: return 1 - hxg*axg*rho
    if i==0 and j==1: return 1 + hxg*rho
    if i==1 and j==0: return 1 + axg*rho
    if i==1 and j==1: return 1 - rho
    return 1

def match_probs(hxg, axg):
    maxg = 10
    p = {k:0 for k in ["home_win","draw","away_win","btts","over25","under25","over15","home_score","away_score","ht_goal"]}
    for i in range(maxg+1):
        for j in range(maxg+1):
            prob = poisson.pmf(i,hxg) * poisson.pmf(j,axg) * dc_corr(i,j,hxg,axg)
            if i>j: p["home_win"]+=prob
            elif i==j: p["draw"]+=prob
            else: p["away_win"]+=prob
            if i>=1 and j>=1: p["btts"]+=prob
            if i+j>=3: p["over25"]+=prob
            if i+j<=2: p["under25"]+=prob
            if i+j>=2: p["over15"]+=prob
            if i>=1: p["home_score"]+=prob
            if j>=1: p["away_score"]+=prob
    ht_xg = (hxg+axg)*0.45
    p["ht_goal"] = 1 - math.exp(-ht_xg)
    return p

def calibrate(p, market):
    caps = {"home_win":0.75,"away_win":0.65,"draw":0.35,"btts":0.70,"over25":0.70,
            "under25":0.70,"over15":0.85,"home_score":0.90,"away_score":0.80,"ht_goal":0.80}
    return min(max(p,0.05), caps.get(market,0.75))

def trap_game(hxg, axg, odds):
    fav = min(odds.get("home_win",10), odds.get("away_win",10))
    return fav<1.40 and abs(hxg-axg)<0.4

# =================== ANALYZE ===================
def analyze_match(home, away, home5, away5, odds):
    hxg, axg = compute_xg(home5, away5)

    # verificări de skip
    if volatility(home5) > 1.2 or volatility(away5) > 1.2:
        return None, "Volatil – SKIP"
    if hxg + axg < 2.6:
        return None, "Meci închis – SKIP"
    if trap_game(hxg, axg, odds):
        return None, "Trap game – SKIP"

    probs = match_probs(hxg, axg)
    for k in probs:
        probs[k] = calibrate(probs[k], k)

    markets = {
        "btts": ("BTTS", odds["btts"]),
        "over25": ("Over 2.5", odds["over25"]),
        "under25": ("Under 2.5", odds["under25"]),
        "over15": ("Over 1.5", odds["over15"]),
        "home_score": (f"{home} marchează", odds["home_score"]),
        "away_score": (f"{away} marchează", odds["away_score"]),
        "ht_goal": ("Gol în prima repriză", odds["ht_goal"])
    }

    best = None
    for k, (name, o) in markets.items():
        p = probs[k]
        v = value(p, o) * MARKET_POWER[k]
        if p >= MIN_PROB and v >= MIN_EDGE:
            if not best or v > best["edge"]:
                best = {
                    "name": name,
                    "p": p,
                    "o": o,
                    "edge": v,
                    "stake": capped_kelly(p, o) * BANKROLL
                }

    # Dacă nu există pariu valid, returnează mesaj
    if not best:
        return None, "Fără edge real sau meci închis / volatil"

    # Dacă există pariu valid, returnează dict-ul complet
    return {
        "home": home,
        "away": away,
        "hxg": hxg,
        "axg": axg,
        "best": best
    }, None


# =================== ROUTES ===================
@app.route("/login", methods=["GET","POST"])
def login():
    error = None
    licenses = load_licenses()
    if request.method=="POST":
        key = request.form.get("license_key")
        if key in licenses:
            session["ok"] = True
            session["license"] = key
            return redirect("/")
        else:
            error = "Licență invalidă!"
    return render_template("login.html", error=error)

@app.route("/admin", methods=["GET","POST"])
def admin():
    message = None
    licenses = load_licenses()

    # Login admin
    if request.method=="POST" and not session.get("admin"):
        username = request.form.get("username")
        password = request.form.get("password")
        if username==ADMIN_USER and password==ADMIN_PASS:
            session["admin"] = True
            message = "✅ Admin logat!"
        else:
            message = "Admin invalid!"

    # Operațiuni doar dacă e logat admin
    if session.get("admin"):
        # Creare licență
        if "create_license" in request.form:
            import random
            new_key = ''.join(random.choices('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdefghijklmnopqrstuvwxyz', k=24))
            licenses[new_key] = True
            save_licenses(licenses)
            message = f"Licență creată: {new_key}"

        # Ștergere licență
        if "delete_key" in request.form:
            del_key = request.form.get("delete_key")
            if del_key in licenses:
                del licenses[del_key]
                save_licenses(licenses)
                message = f"Licență ștearsă: {del_key}"

    return render_template("admin.html", licenses=licenses, message=message)



@app.route("/", methods=["GET","POST"])
def index():
    if not check_license_session():
        session.clear()
        return redirect("/login")

    result = None
    if request.method=="POST":
        try:
            home = request.form["home"]
            away = request.form["away"]
            home5 = [tuple(map(int, request.form[f"h{i}"].split())) for i in range(5)]
            away5 = [tuple(map(int, request.form[f"a{i}"].split())) for i in range(5)]
            odds = {k:float(request.form[k]) for k in ["btts","over25","under25","over15","home_score","away_score","ht_goal"]}
            
            best, msg = analyze_match(home, away, home5, away5, odds)
            hxg, axg = compute_xg(home5, away5)  # calculează xG aici

            if msg:
                result = {
                    "home": home,
                    "away": away,
                    "hxg": hxg,
                    "axg": axg,
                    "best": None,
                    "message": msg
                }
            else:
                result = {
                    "home": home,
                    "away": away,
                    "hxg": hxg,
                    "axg": axg,
                    "best": best
                }

        except:
            result = {"home": home, "away": away, "best": None, "message": "Input invalid. Folosește spațiu între goluri și . pentru cote."}

    return render_template("index.html", result=result)


if __name__=="__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
