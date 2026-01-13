import sqlite3, datetime, secrets

def init_db():
    con = sqlite3.connect("licenses.db")
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS licenses (
            key TEXT PRIMARY KEY,
            expires TEXT,
            active INTEGER,
            last_ip TEXT
        )
    """)
    con.commit()
    con.close()

def generate(days):
    key="SHARP-"+"-".join(secrets.token_hex(2).upper() for _ in range(4))
    exp=(datetime.date.today()+datetime.timedelta(days=days)).isoformat()

    con=sqlite3.connect("licenses.db")
    con.execute("INSERT INTO licenses VALUES (?,?,1,'')",(key,exp))
    con.commit()
    con.close()
    return key

def check(key,ip):
    con=sqlite3.connect("licenses.db")
    cur=con.cursor()
    cur.execute("SELECT expires,active FROM licenses WHERE key=?",(key,))
    row=cur.fetchone()
    if not row: return False
    exp,active=row
    if not active: return False
    if exp < datetime.date.today().isoformat(): return False
    con.execute("UPDATE licenses SET last_ip=? WHERE key=?",(ip,key))
    con.commit()
    con.close()
    return True
