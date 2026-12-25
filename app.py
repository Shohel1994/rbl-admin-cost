import io, json, uuid
from datetime import date, timedelta
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from supabase import create_client
from streamlit_js_eval import streamlit_js_eval
import openpyxl
from openpyxl.styles import Font, PatternFill

st.set_page_config(page_title="RBL Admin Cost", page_icon="🧾", layout="wide")
TYPES = ["Buyer", "QC", "Auditor", "Visitor", "GO Staff", "Office Staff", "Guest House Staff", "Driver", "Cook", "HOD"]

# one client per user so logins never mix
if "sb" not in st.session_state:
    st.session_state.sb = create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])
sb = st.session_state.sb

st.markdown("""<style>
.block-container{padding-top:4rem;max-width:1100px}
.brand{background:#0F3D4C;color:#fff;padding:16px 20px;border-radius:10px;border-bottom:4px solid #D9A441;margin-bottom:12px}
.brand b{font-size:1.35rem;display:block}.brand span{font-size:.85rem;opacity:.85}
[data-testid="stMetric"]{border:1px solid rgba(128,128,128,.3);border-left:4px solid #D9A441;border-radius:8px;padding:10px 14px}
[data-testid="stForm"]{border-radius:10px}
</style><div class="brand"><b>Renaissance Barind Ltd.</b><span>Ishwardi EPZ, Pakshi, Pabna | Admin Cost Management</span></div>""",
            unsafe_allow_html=True)

TOKEN = "rbl_refresh_token"  # saved in this browser only

def open_session(user):
    r = sb.table("adm_profiles").select("role").eq("id", user.id).execute().data
    if r:
        st.session_state.role = r[0]["role"]
        st.session_state.pop("logged_out", None)
        st.rerun()
    st.error("You do not have access to this app.")

if "role" not in st.session_state:
    if st.session_state.get("logged_out"):
        streamlit_js_eval(js_expressions=f"localStorage.removeItem('{TOKEN}')", key="rm")
    else:
        saved = streamlit_js_eval(js_expressions=f"localStorage.getItem('{TOKEN}') || ''", key="get")
        if saved is None:  # waiting for the browser
            st.caption("Loading...")
            st.stop()
        if saved:
            try:
                user = sb.auth.refresh_session(saved).user
            except Exception:
                user = None
            if user:
                open_session(user)
    with st.form("login"):
        email = st.text_input("Email")
        pw = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in", use_container_width=True)
    if submitted:
        try:
            user = sb.auth.sign_in_with_password({"email": email, "password": pw}).user
        except Exception as e:
            st.error(f"Login failed: {e}")
        else:
            open_session(user)
    st.stop()
role = st.session_state.role

session = sb.auth.get_session()
if not session:
    st.session_state.clear()
    st.rerun()
streamlit_js_eval(js_expressions=f"localStorage.setItem('{TOKEN}', {json.dumps(session.refresh_token)})",
                  key=f"save_{session.refresh_token}")

def fetch(table, cols="*"):
    rows, start = [], 0
    while True:  # Supabase returns limited rows per request
        part = sb.table(table).select(cols).order("id").range(start, start + 999).execute().data
        rows += part
        if len(part) < 1000:
            return rows
        start += 1000

@st.cache_data(ttl=300, show_spinner=False)
def cached(table, _sb):
    rows, start = [], 0
    while True:
        part = _sb.table(table).select("*").order("id").range(start, start + 999).execute().data
        rows += part
        if len(part) < 1000:
            return rows
        start += 1000

@st.cache_data(ttl=300, show_spinner=False)
def db_items(_sb):
    data = _sb.table("adm_expenses").select("item").not_.is_("item", "null").order("id", desc=True).limit(1000).execute().data
    return sorted({r["item"] for r in data})

master, cats = cached("adm_master", sb), cached("adm_categories", sb)
def names(kind):
    return sorted(m["name"] for m in master if m["kind"] == kind)
ptype = {m["name"]: m["type"] for m in master if m["kind"] == "person"}
cat_map = {f'{c["khat"]} › {c["sub"]}': c["id"] for c in cats if role == "admin" or not c["is_salary"]}
find_cat = {(c["khat"], c["sub"]): c["id"] for c in cats}

def split(base, amount, people):
    """Split amount equally; km and litres stay on the first row only"""
    people = people or [None]
    paisa, extra = divmod(round(amount * 100), len(people))
    rows = []
    for i, p in enumerate(people):
        row = {**base, "person": p, "person_type": ptype.get(p), "amount": (paisa + (i < extra)) / 100}
        if i:
            row.update(start_km=None, end_km=None, litres=None)
        rows.append(row)
    return rows

CATEGORIES = ["Buyer", "QC/Audit", "HO Staff", "Staff/Support", "Guest", "Buyer/Tech", "Buyer/Audit"]
PURPOSES = ["Inspection", "Audit", "Visit", "Meeting", "Training", "Commercial", "Maintenance", "Official Work"]

def common():
    d = st.date_input("Date", date.today())
    buyer = st.selectbox("Buyer", names("buyer"), index=None)
    visit = st.selectbox("Visit / Shipment", names("visit"), index=None)
    purpose = st.selectbox("Purpose * (choose or type)", PURPOSES, index=None, accept_new_options=True)
    return {"date": d.isoformat(), "buyer": buyer, "visit": visit, "purpose": (purpose or "").strip()}

def expense_page(khats):
    st.subheader(" / ".join(khats) + " cost entry")
    options = [k for k in cat_map if k.split(" › ")[0] in khats]
    with st.form(f"exp{khats[0]}", clear_on_submit=True):
        cat = st.selectbox("Category *", options, index=None)
        base = common()
        if "Transport" in khats:
            base["vehicle"] = st.selectbox("Vehicle", names("vehicle"), index=None)
        people = st.multiselect("For whom (amount is split equally)", names("person"))
        amount = st.number_input("Total amount (BDT) *", min_value=0.0, step=50.0)
        voucher = st.text_input("Voucher no.")
        paid_by = st.text_input("Paid by")
        note = st.text_area("Note")
        photo = st.file_uploader("Voucher photo", type=["jpg", "jpeg", "png", "pdf"])
        if st.form_submit_button("Save", use_container_width=True):
            if not (cat and base["purpose"] and amount > 0):
                st.error("Category, purpose and amount are required. Please fill the form again.")
                return
            path = None
            if photo:
                path = f"{uuid.uuid4()}.{photo.name.rsplit('.', 1)[-1]}"
                sb.storage.from_("adm-vouchers").upload(path, photo.getvalue(), {"content-type": photo.type})
            base.update(category_id=cat_map[cat], voucher=voucher, paid_by=paid_by, note=note, receipt_path=path)
            sb.table("adm_expenses").insert(split(base, amount, people)).execute()
            st.success("Saved")

VTYPES = ["HiAce", "Shipment", "Rent"]
vtype = {m["name"]: m["type"] for m in master if m["kind"] == "vehicle"}

def trip_page(kind):
    st.subheader(f"{kind} vehicle trip")
    with st.expander(f"Add a new {kind} vehicle"):
        with st.form(f"veh{kind}", clear_on_submit=True):
            new_name = st.text_input("Vehicle name / number")
            if st.form_submit_button("Add vehicle") and new_name.strip():
                sb.table("adm_master").insert({"kind": "vehicle", "name": new_name.strip(), "type": kind}).execute(); st.cache_data.clear()
                st.rerun()
    with st.form(f"trip{kind}", clear_on_submit=True):
        base = common()
        vehicle = st.selectbox("Vehicle *", [n for n in names("vehicle") if vtype[n] in (kind, None)], index=None)
        driver = st.selectbox("Driver", [n for n in names("person") if ptype[n] == "Driver"], index=None)
        route = st.text_input("Route (from - to)")
        people = st.multiselect("Passengers (cost is split equally)", names("person"))
        start = st.number_input("Start km", min_value=0.0)
        end = st.number_input("End km", min_value=0.0)
        litres = st.number_input("Fuel (litres)", min_value=0.0)
        costs = {s: st.number_input(f"{s} (BDT)", min_value=0.0, step=50.0)
                 for s in ["Fuel", "Driver OT", "Vehicle Rent", "Toll/Parking"]}
        if st.form_submit_button("Save trip", use_container_width=True):
            if not (vehicle and base["purpose"]) or end < start:
                st.error("Enter vehicle, purpose and correct km.")
                return
            base.update(vehicle=vehicle, driver=driver, route=route)
            rows = []
            for sub, amt in costs.items():
                if amt > 0 or sub == "Fuel":
                    first = sub == "Fuel"
                    b = {**base, "category_id": find_cat[("Transport", sub)],
                         "start_km": start if first else None, "end_km": end if first else None,
                         "litres": litres if first else None}
                    rows += split(b, amt, people)
            sb.table("adm_expenses").insert(rows).execute()
            st.success(f"Saved. Distance {end - start:,.0f} km")

GROCERY = ['Atta', 'Ayer Fish', 'Bacha Fish', 'Banana', 'Bashmoti Rice', 'Bean', 'Beef', 'Bitter Gourd', 'Boal Fish', 'Borboti (বরবটি)', 'Boro Elach', 'Bottol Gourd', 'Brinjal', 'Carrot', 'cashew nuts', 'Chicken', 'Chilli powder', 'China Nut', 'Chola Dal', 'Cinnamon(দারুচিনি)', 'Clove(লবঙ্গ)', 'Coriander Leaves(ধনে পাতা)', 'Coriander Powder', 'Cucumber', 'Cumin', 'Dried grape(কিশমিশ),Kismis', 'Egg', 'Elach', 'Fish Spicy', 'Food Rapped Paper', 'Garlic', 'Gas/Fuel (সিলিন্ডার)', 'Ginger', 'Green Chilli', 'Green Shak/Red Shak', 'Hilsha Fish', 'Kalbaus Fish', 'Katla Fish', 'Lemon', 'Mash Kalai Dal', 'Milk', 'Mola Fish', 'Mosur Dal', 'Mug Dal', 'Mustard Oil', 'Mutton', 'Noodles', 'Oil (তেল)', 'Onion (পেঁয়াজ)', 'Pabda Fish', 'Papaya', 'Piyali Fish', 'Pointed gourd(Potol)', 'polau Rice', 'Polly Bag', 'Potato (আলু)', 'pumpkin', 'Raddish', 'Reba Carp fish (Tatkini/Raik)', 'Red Chilli', 'River Pangse', 'Rui Fish', 'Sagudana', 'Salt', 'Shrimp Fish', 'Snakehead Fish', 'Sonali Chicken', 'Soya Sauce', 'Spices (মশলা)', 'Steel Majoni', 'Sugar', 'Tangra Fish', 'Termaric powder', 'Tomato', 'Tomato Sauce', 'Vermichilli', 'পাঁচফোড়ন (Panch Phoron)', 'ফুলকপি (Fulcopy): Cauliflower', 'বাঁধাকপি (Badhcopy / Badcopy): Cabbage']
UNITS = ["kg", "litre", "pcs", "dozen", "packet", "bag", "cylinder", "gram"]

def recent_box(sub, key, limit=15):
    """Last saved entries of one category, with delete for admin"""
    cid = find_cat.get(("Food", sub))
    if not cid:
        return
    rows = sb.table("adm_expenses").select("id,date,purpose,item,qty,unit,person,amount,note") \
        .eq("category_id", cid).order("id", desc=True).limit(limit).execute().data
    st.markdown("**Recently saved**")
    if not rows:
        st.caption("Nothing saved yet.")
        return
    df = pd.DataFrame(rows)
    if sub == "Grocery":
        df["Rate"] = (df.amount.astype(float) / df.qty.astype(float)).round(2)
        df["Category"] = df.purpose.str.replace("Groceries - ", "", regex=False)
        df = df[["id", "date", "Category", "item", "qty", "Rate", "amount", "note"]]
    df = df.rename(columns=str.title).rename(columns={"Note": "Remarks"})
    ev = st.dataframe(df, hide_index=True, use_container_width=True, on_select="rerun",
                      selection_mode="multi-row", key=key, **({"height": 320} if limit > 20 else {}),
                      column_config={"Id": None})
    if role == "admin" and ev.selection.rows and st.button("Delete selected entries", key=key + "del"):
        sb.table("adm_expenses").delete().in_("id", [int(rows[i]["id"]) for i in ev.selection.rows]).execute()
        st.rerun()

GRID_HTML = r"""<!doctype html><html><head><meta charset="utf-8"><style>
:root{--fg:#222;--bg:#fff;--line:rgba(128,128,128,.45);--soft:rgba(128,128,128,.14)}
body{margin:0;color:var(--fg);font:15px sans-serif;background:transparent}
.wrap{overflow-x:auto}table{width:100%;min-width:640px;border-collapse:collapse}
th{font-size:13px;text-align:left;padding:4px;opacity:.75}td{padding:3px}
input{width:100%;box-sizing:border-box;font-size:16px;padding:8px;color:var(--fg);background:var(--soft);border:1px solid var(--line);border-radius:6px}
input:focus{outline:2px solid #D9A441}.am{text-align:right;padding-right:8px;white-space:nowrap}.num{text-align:right}
button{font-size:15px;padding:6px 12px;color:var(--fg);background:var(--soft);border:1px solid var(--line);border-radius:6px;cursor:pointer}
.bar{display:flex;justify-content:space-between;align-items:center;padding:8px 2px}
#pop{position:absolute;z-index:9;display:none;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px;max-height:215px;overflow:auto;box-shadow:0 4px 14px rgba(0,0,0,.35)}
#pop div{padding:7px 10px;cursor:pointer}#pop div.on{background:#D9A441;color:#000}
</style></head><body>
<div class="wrap"><table><thead><tr><th style="width:34%">Item (type to search)</th><th style="width:10%">Qty</th><th style="width:13%">Unit rate</th>
<th class="am" style="width:12%">Amount</th><th>Remarks (optional)</th><th style="width:34px"></th></tr></thead><tbody id="tb"></tbody></table></div>
<div class="bar"><button id="add">+ Add row</button><b id="tot">Total: 0.00</b></div><div id="pop"></div>
<script>
const send = (type, data) => window.parent.postMessage(Object.assign({isStreamlitMessage: true, type}, data || {}), "*");
const tb = document.getElementById("tb"), pop = document.getElementById("pop"), num = v => parseFloat(String(v).replace(/,/g, "")) || 0;
let items = [], matches = [], idx = -1;
const fit = () => send("streamlit:setFrameHeight", {height: document.body.scrollHeight + 8});
function theme(){ try { const cs = window.parent.getComputedStyle(window.parent.document.querySelector(".stApp"));
  const r = document.documentElement.style; r.setProperty("--fg", cs.color);
  if (!/rgba\(0, 0, 0, 0\)|transparent/.test(cs.backgroundColor)) r.setProperty("--bg", cs.backgroundColor);
  document.body.style.fontFamily = cs.fontFamily; } catch (e) {} }
function calc(){ let t = 0; for (const tr of tb.rows) { const a = num(tr.querySelector(".qt").value) * num(tr.querySelector(".rt").value);
  tr.querySelector(".am").textContent = a.toFixed(2); t += a; }
  document.getElementById("tot").textContent = "Total: " + t.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2}); }
function push(){ const rows = []; for (const tr of tb.rows) { const r = [".it", ".qt", ".rt", ".rm"].map(c => tr.querySelector(c).value.trim());
  if (r.some(x => x)) rows.push(r); } send("streamlit:setComponentValue", {value: rows, dataType: "json"}); }
function hide(){ pop.style.display = "none"; matches = []; idx = -1; document.body.style.paddingBottom = "0"; fit(); }
function show(el){ const q = el.value.trim().toLowerCase(); if (!q) return hide();
  const rank = x => { x = x.toLowerCase(); return x === q ? 0 : x.startsWith(q) ? 1 : x.includes(q) ? 2 : 9; };
  matches = items.filter(x => rank(x) < 9).sort((a, b) => rank(a) - rank(b)).slice(0, 8); idx = -1;
  if (!matches.length) return hide();
  pop.innerHTML = ""; matches.forEach((m, i) => { const d = document.createElement("div"); d.textContent = m;
    d.onmousedown = e => { e.preventDefault(); el.value = m; hide(); calc(); push(); el.closest("tr").querySelector(".qt").focus(); }; pop.appendChild(d); });
  const r = el.getBoundingClientRect(); pop.style.left = (r.left + scrollX) + "px"; pop.style.top = (r.bottom + scrollY + 2) + "px";
  pop.style.width = r.width + "px"; pop.style.display = "block"; document.body.style.paddingBottom = "235px"; fit(); }
function mark(){ [...pop.children].forEach((d, i) => d.classList.toggle("on", i === idx)); if (pop.children[idx]) pop.children[idx].scrollIntoView({block: "nearest"}); }
function addRow(){ const tr = tb.insertRow();
  tr.innerHTML = '<td><input class="it" autocomplete="off" placeholder="Item"></td><td><input class="qt num" inputmode="decimal" placeholder="Qty"></td>' +
   '<td><input class="rt num" inputmode="decimal" placeholder="Rate"></td><td class="am">0.00</td><td><input class="rm" autocomplete="off"></td><td><button tabindex="-1">×</button></td>';
  const [it, qt, rt, rm] = [".it", ".qt", ".rt", ".rm"].map(c => tr.querySelector(c));
  const next = () => { if (!tr.nextElementSibling) addRow(); tr.nextElementSibling.querySelector(".it").focus(); push(); fit(); };
  [it, qt, rt, rm].forEach(el => { el.addEventListener("focus", () => el.select()); el.addEventListener("input", calc); el.addEventListener("change", push); });
  it.addEventListener("input", () => show(it));
  it.addEventListener("blur", () => setTimeout(hide, 150));
  it.addEventListener("keydown", e => {
    const open = pop.style.display === "block";
    if (e.key === "ArrowDown" && open) { e.preventDefault(); idx = Math.min(idx + 1, matches.length - 1); mark(); }
    else if (e.key === "ArrowUp" && open) { e.preventDefault(); idx = Math.max(idx - 1, 0); mark(); }
    else if (e.key === "Escape") hide();
    else if (e.key === "Enter" || e.key === "Tab") {
      if (open && matches.length) it.value = matches[idx >= 0 ? idx : 0];
      hide(); calc(); push();
      if (e.key === "Enter") { e.preventDefault(); qt.focus(); }
    }
  });
  qt.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); rt.focus(); } });
  rt.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); next(); } });
  rm.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); next(); } });
  tr.querySelector("button").onclick = () => { if (tb.rows.length > 1) tr.remove(); calc(); push(); fit(); };
  fit(); return tr; }
document.getElementById("add").onclick = () => { addRow().querySelector(".it").focus(); };
let ready = false;
window.addEventListener("message", e => {
  if (e.data.type !== "streamlit:render") return;
  items = e.data.args.items || [];
  if (!ready) { ready = true; theme(); for (let i = 0; i < 12; i++) addRow(); fit(); }
});
send("streamlit:componentReady", {apiVersion: 1});
</script></body></html>"""

def grocery_component():
    import pathlib, tempfile
    folder = pathlib.Path(tempfile.gettempdir()) / "rbl_grocery_grid"
    folder.mkdir(exist_ok=True)
    page = folder / "index.html"
    if not page.exists() or page.read_text(encoding="utf-8") != GRID_HTML:
        page.write_text(GRID_HTML, encoding="utf-8")
    return components.declare_component("rbl_grocery_grid", path=str(folder))

@st.fragment
def grocery_grid(d, target, choices, comp):
    ver = st.session_state.setdefault("gver", 0)
    value = comp(items=choices, key=f"gg{ver}", default=[]) or []
    ok = []
    for item, q, r, note in value:
        try:
            q, r = float(q.replace(",", "")), float(r.replace(",", ""))
        except ValueError:
            continue
        if item and q > 0 and r > 0:
            ok.append((item, q, r, note))
    total = sum(q * r for _, q, r, _n in ok)
    if len(value) > len(ok):
        st.warning(f"{len(value) - len(ok)} row(s) are incomplete and will not be saved.")
    if st.button(f"Save all  ({len(ok)} items, BDT {total:,.2f})", type="primary", use_container_width=True, disabled=not ok):
        rows = [{"date": d.isoformat(), "category_id": find_cat[("Food", "Grocery")], "purpose": f"Groceries - {target}",
                 "item": i, "qty": q, "amount": round(q * r, 2), "note": n or None} for i, q, r, n in ok]
        if target == "HOD":
            sb.table("adm_hod_cost").insert([{"date": x["date"], "kind": "Groceries", "item": x["item"], "qty": x["qty"],
                                              "amount": x["amount"], "note": x["note"]} for x in rows]).execute()
        else:
            sb.table("adm_expenses").insert(rows).execute()
        st.session_state.gver = ver + 1
        st.cache_data.clear()
        st.toast(f"Saved {len(rows)} items, BDT {total:,.2f}")
        st.rerun()

def groceries_page():
    st.subheader("Groceries purchase")
    c1, c2 = st.columns([1, 2])
    d = c1.date_input("Date", date.today(), format="DD/MM/YYYY", key="gdate")
    target = c2.radio("Purchased for", ["Buyer, QC & Guest", "HOD"], horizontal=True, key="gfor")
    choices = sorted(set(GROCERY) | set(db_items(sb)), key=str.casefold)
    st.caption("Type the item and press Enter (picks the top match) - Qty - Enter - Rate - Enter - next row. Press Tab from Rate to use Remarks. New names can be typed freely.")
    grocery_grid(d, target, choices, grocery_component())
    if target == "HOD":
        st.info("HOD purchases are saved in HOD Mess and are not counted in admin cost.")
        hod_recent()
    else:
        recent_box("Grocery", "grecent", 40)

def outside_food_page():
    st.subheader("Outside food purchase")
    with st.form("outfood", clear_on_submit=True):
        c1, c2 = st.columns(2)
        d = c1.date_input("Date", date.today(), format="DD/MM/YYYY")
        target = c2.radio("Purchased for", ["Buyer, QC & Guest", "HOD", "Office / Others"], horizontal=True)
        what = st.text_input("What was bought * (e.g. Lunch packets, Biryani, Tea & snacks)")
        buyer = c1.selectbox("Buyer (optional)", names("buyer"), index=None)
        purpose = c2.selectbox("Purpose", PURPOSES, index=None, accept_new_options=True)
        persons = c1.number_input("Number of persons", min_value=0, step=1)
        amount = c2.number_input("Total amount (BDT) *", min_value=0.0, step=50.0)
        shop = c1.text_input("Shop / Restaurant")
        voucher = c2.text_input("Voucher no.")
        by = c1.text_input("Paid by")
        if st.form_submit_button("Save", type="primary", use_container_width=True):
            if not what.strip() or amount <= 0:
                st.error("Enter what was bought and the amount.")
            elif target == "HOD":
                sb.table("adm_hod_cost").insert({"date": d.isoformat(), "kind": "Outside food", "item": what.strip(),
                                                 "amount": amount, "note": shop or None}).execute()
                st.toast("Saved to HOD mess (not admin cost)")
            else:
                sb.table("adm_expenses").insert({
                    "date": d.isoformat(), "category_id": find_cat[("Food", "Outside Food")], "amount": amount,
                    "purpose": purpose or f"Outside food - {target}", "item": what.strip(), "qty": persons or None,
                    "unit": "persons" if persons else None, "buyer": buyer, "voucher": voucher, "paid_by": by,
                    "note": f"{target}. {shop}".strip(". ")}).execute()
                st.toast("Saved")
    recent_box("Outside Food", "orecent")

SALARY_DAY = 7  # salary is posted on this day of every month

def month_opts(back, fwd):
    now = pd.Period(date.today(), "M")
    return [str(p) for p in pd.period_range(now - back, now + fwd, freq="M")]

def month_name(m):
    return pd.Period(m).strftime("%B %Y")

def salary_ids():
    return [c["id"] for c in cats if c["khat"] == "Food" and c["is_salary"]]

def post_salaries():
    """Posts every missing month (up to this month) at the salary that applies to that month"""
    rates = sb.table("adm_salary_rate").select("*").order("effective_from").order("id").execute().data
    if not rates:
        return 0
    today = date.today()
    last = pd.Period(today, "M") if today.day >= SALARY_DAY else pd.Period(today, "M") - 1
    first = pd.Period(min(r["effective_from"] for r in rates), "M")
    months = [str(p) for p in pd.period_range(first, last, freq="M")] if first <= last else []
    day = f"-{SALARY_DAY:02d}"
    existing = sb.table("adm_expenses").select("id,date,person,purpose").in_("category_id", salary_ids()) \
        .like("purpose", "Salary 2%").execute().data
    stale = [r["id"] for r in existing if not r["date"].endswith(day)]  # auto entries posted on another day
    if stale:
        sb.table("adm_expenses").delete().in_("id", stale).execute()
    done = {(r["person"], r["purpose"]) for r in existing if r["id"] not in stale}
    new = []
    for slot in {r["slot"] for r in rates}:
        mine = [r for r in rates if r["slot"] == slot]
        for m in months:
            known = [r for r in mine if r["effective_from"] <= m]
            if known and float(known[-1]["amount"]) > 0 and (known[-1]["person"], f"Salary {m}") not in done:
                r = known[-1]
                new.append({"date": f"{m}{day}", "category_id": find_cat[("Food", r["sub"])], "amount": float(r["amount"]),
                            "person": r["person"], "person_type": "Cook", "purpose": f"Salary {m}", "note": slot})
    if new:
        sb.table("adm_expenses").insert(new).execute()
    return len(new)

def slot_sub(slot):
    low = slot.lower()
    return "Asst. Cook Salary" if "asst" in low else "Cook Salary" if "cook" in low else "Helper Salary"

def food_salary_page():
    st.subheader("Kitchen staff salary")
    if role != "admin":
        st.info("Only admin can manage salary.")
        return
    try:
        rates = sb.table("adm_salary_rate").select("*").order("effective_from").order("id").execute().data
    except Exception:
        st.error("Run food3.sql in Supabase first.")
        return
    cooks = [n for n in names("person") if ptype.get(n) == "Cook"]
    def add_people(*people):
        for p in people:
            if p and p not in ptype:
                sb.table("adm_master").insert({"kind": "person", "name": p, "type": "Cook"}).execute(); st.cache_data.clear()
    this = str(pd.Period(date.today(), "M"))
    if not rates:
        st.info("Set the monthly salary once. It is posted automatically on the 7th of every month.")
        with st.form("salsetup"):
            start = st.selectbox("Start from month", month_opts(11, 0), index=11, format_func=month_name)
            entries = []
            for slot, amt in [("Cook", 40000.0), ("Helper 1", 16000.0), ("Helper 2", 16000.0)]:
                c1, c2 = st.columns([2, 1])
                who = c1.selectbox(slot, cooks, index=None, accept_new_options=True, placeholder="Select or type name", key=f"n{slot}")
                entries.append((slot, who, c2.number_input("Monthly salary", value=amt, step=500.0, key=f"s{slot}")))
            if st.form_submit_button("Save and start posting", type="primary", use_container_width=True):
                if not all(e[1] for e in entries):
                    st.error("Enter all names.")
                else:
                    add_people(*[e[1] for e in entries])
                    sb.table("adm_salary_rate").insert([{"slot": sl, "sub": slot_sub(sl), "person": w, "amount": a, "effective_from": start}
                                                        for sl, w, a in entries]).execute()
                    st.toast(f"Posted {post_salaries()} salary entries")
                    st.rerun()
        return
    now = {}
    for r in rates:
        if r["effective_from"] <= this:
            now[r["slot"]] = r
    table = pd.DataFrame([{"Staff": sl, "Name": r["person"], "Monthly salary": float(r["amount"]),
                           "Since": month_name(r["effective_from"])} for sl, r in now.items()])
    st.markdown("**Current monthly salary (posted automatically on the 7th)**")
    st.dataframe(table, hide_index=True, use_container_width=True)
    st.metric("Total per month (BDT)", f"{table['Monthly salary'].sum():,.2f}")
    slots = list(dict.fromkeys(r["slot"] for r in rates))
    with st.form("salchange", clear_on_submit=True):
        st.markdown("**Change salary / staff**")
        slot = st.selectbox("Staff", slots + ["+ New staff"])
        new_slot = st.text_input("New staff title (only for + New staff, e.g. Asst. Cook, Helper 3)")
        c1, c2 = st.columns(2)
        who = c1.selectbox("Name", cooks, index=None, accept_new_options=True, placeholder="Select or type name")
        amount = c2.number_input("New monthly salary", min_value=0.0, step=500.0)
        eff = st.selectbox("Effective from", month_opts(3, 6), index=3, format_func=month_name)
        stop = st.checkbox("Stop salary from this month (staff left)")
        if st.form_submit_button("Save change", type="primary", use_container_width=True):
            title = new_slot.strip() if slot == "+ New staff" else slot
            old = now.get(title, {})
            person = who or old.get("person")
            if not title or not person or (amount <= 0 and not stop):
                st.error("Choose the staff, name and the new salary.")
            else:
                add_people(person)
                sb.table("adm_salary_rate").insert({"slot": title, "sub": slot_sub(title), "person": person,
                                                    "amount": 0 if stop else amount, "effective_from": eff}).execute()
                gone = [p for p in {old.get("person"), person} if p]
                sb.table("adm_expenses").delete().in_("category_id", salary_ids()).in_("person", gone) \
                    .gte("purpose", f"Salary {eff}").like("purpose", "Salary 2%").execute()
                st.toast(f"Saved. {post_salaries()} entries posted")
                st.rerun()
    hist = sb.table("adm_expenses").select("purpose,person,amount,note").in_("category_id", salary_ids()) \
        .like("purpose", "Salary 2%").order("purpose", desc=True).limit(60).execute().data
    if hist:
        h = pd.DataFrame(hist)
        h["Month"] = h.purpose.str[7:].map(month_name)
        st.markdown("**Posted salary history**")
        st.dataframe(h[["Month", "note", "person", "amount"]].rename(columns={"note": "Staff", "person": "Name", "amount": "Amount"}),
                     hide_index=True, use_container_width=True)

def pdf_report(title, period, by_type, details, total):
    import re
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["BodyText"], fontSize=8, leading=10)

    def plain(v):  # the PDF font has no Bengali glyphs, so Bengali text is left out (Excel keeps it)
        t = re.sub(r"\(\s*[^\x00-\x7f]+\s*\)", "", str(v))
        return re.sub(r"[^\x00-\x7f]", "", t).strip()

    def table(df, widths, numeric=()):
        data = [list(df.columns)]
        for row in df.itertuples(index=False):
            line = []
            for col, v in zip(df.columns, row):
                if pd.isna(v):
                    line.append("")
                elif col in numeric:
                    line.append(f"{v:g}" if col == "Qty" else f"{v:,.2f}")
                else:
                    line.append(Paragraph(escape(plain(v)), small))
            data.append(line)
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F3D4C")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#BBBBBB")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F6")])]
            + [("ALIGN", (i, 0), (i, -1), "RIGHT") for i, c in enumerate(df.columns) if c in numeric]))
        return t

    def footer(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(812, 15, f"Page {doc.page}")

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=30, rightMargin=30, topMargin=30, bottomMargin=30)
    story = [Paragraph("Renaissance Barind Ltd.", styles["Title"]),
             Paragraph("Ishwardi EPZ, Pakshi, Pabna", styles["Normal"]), Spacer(1, 6),
             Paragraph(f"<b>{escape(title)}:</b> {escape(period)}", styles["Heading3"]),
             table(by_type, [200, 100], numeric=("Amount",)), Spacer(1, 6),
             Paragraph(f"<b>Grand total: BDT {total:,.2f}</b>", styles["Normal"]), Spacer(1, 10),
             table(details, [55, 70, 100, 200, 45, 55, 65, 192], numeric=("Qty", "Rate", "Amount"))]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()

def food_report_page():
    st.subheader("Food report")
    today = date.today()
    c1, c2 = st.columns(2)
    d1 = c1.date_input("From", today.replace(day=1), format="DD/MM/YYYY", key="fr1")
    d2 = c2.date_input("To", today, format="DD/MM/YYYY", key="fr2")
    ids = [c["id"] for c in cats if c["khat"] == "Food"]
    rows, start = [], 0
    while True:
        part = sb.table("adm_expenses").select("id,date,purpose,item,qty,amount,person,note,adm_categories(sub)") \
            .in_("category_id", ids).gte("date", d1.isoformat()).lte("date", d2.isoformat()) \
            .order("date").order("id").range(start, start + 999).execute().data
        rows += part
        if len(part) < 1000:
            break
        start += 1000
    if not rows:
        st.info("No food entries in this period.")
        return
    df = pd.DataFrame(rows)
    df["Type"] = df.adm_categories.str["sub"]
    df["For"] = df.purpose.fillna("").str.replace("Groceries - ", "", regex=False)
    df["Item / Description"] = df["item"].where(df["item"].notna(), df["person"])
    df["amount"], df["qty"] = df.amount.astype(float), df.qty.astype(float)
    df["Rate"] = (df.amount / df.qty).where(df.qty > 0).round(2)
    f1, f2 = st.columns(2)
    types = f1.multiselect("Type", sorted(df.Type.unique()))
    fors = f2.multiselect("For", sorted(x for x in df["For"].unique() if x))
    if types:
        df = df[df.Type.isin(types)]
    if fors:
        df = df[df["For"].isin(fors)]
    if df.empty:
        st.info("Nothing matches these filters.")
        return
    df["Date"] = pd.to_datetime(df.date).dt.strftime("%d/%m/%Y")
    details = df[["Date", "Type", "For", "Item / Description", "qty", "Rate", "amount", "note"]].rename(
        columns={"qty": "Qty", "amount": "Amount", "note": "Remarks"})
    by_type = df.groupby("Type", as_index=False).amount.sum().rename(columns={"amount": "Amount"})
    by_item = df[df.qty > 0].groupby("Item / Description", as_index=False)[["qty", "amount"]].sum() \
        .sort_values("amount", ascending=False).rename(columns={"qty": "Qty", "amount": "Amount"})
    by_day = df.groupby("Date", as_index=False, sort=False).amount.sum().rename(columns={"amount": "Amount"})
    total = float(df.amount.sum())
    m1, m2 = st.columns(2)
    m1.metric("Total (BDT)", f"{total:,.2f}")
    m2.metric("Entries", len(df))
    st.dataframe(by_type, hide_index=True, use_container_width=True)
    st.dataframe(details, hide_index=True, use_container_width=True)
    period = f"{d1:%d/%m/%Y} to {d2:%d/%m/%Y}"
    x, w = st.columns(2)
    x.download_button("Download Excel", excel({"Details": details, "By Type": by_type, "Item-wise": by_item, "Date-wise": by_day}),
                      f"Food_report_{d1}_{d2}.xlsx", use_container_width=True)
    w.download_button("Download PDF", pdf_report("Food Cost Report", period, by_type, details, total),
                      f"Food_report_{d1}_{d2}.pdf", use_container_width=True, mime="application/pdf")

HOD_SLOTS = {"lunch": "Lunch"}  # HODs have lunch only

def hod_recent(limit=30):
    rows = sb.table("adm_hod_cost").select("id,date,kind,item,qty,amount,note").order("id", desc=True).limit(limit).execute().data
    st.markdown("**Recently saved HOD mess purchases**")
    if not rows:
        st.caption("Nothing saved yet.")
        return
    ev = st.dataframe(pd.DataFrame(rows).rename(columns=str.title), hide_index=True, use_container_width=True,
                      on_select="rerun", selection_mode="multi-row", key="hodrecent", column_config={"Id": None})
    if role == "admin" and ev.selection.rows and st.button("Delete selected entries", key="hodrecentdel"):
        sb.table("adm_hod_cost").delete().in_("id", [int(rows[i]["id"]) for i in ev.selection.rows]).execute()
        st.rerun()

OPENING = "Opening balance"

def hod_month(key):
    c1, c2 = st.columns(2)
    y = c1.number_input("Year", 2025, 2040, date.today().year, key=key + "y")
    mo = c2.selectbox("Month", range(1, 13), index=date.today().month - 1, key=key + "m",
                      format_func=lambda m: date(2000, m, 1).strftime("%B"))
    return f"{y}-{mo:02d}"

def date_chart(rows, value, hods):
    """One line per date, one column per HOD, with totals"""
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([{"date": r["date"], "HOD": r["person"], "v": value(r)} for r in rows])
    t = df.pivot_table(index="date", columns="HOD", values="v", aggfunc="sum", fill_value=0)
    t = t[[h for h in hods if h in t.columns] + [h for h in t.columns if h not in hods]]
    t["Total"] = t.sum(axis=1)
    t.loc["TOTAL"] = t.sum()
    t.index = [d if d == "TOTAL" else f"{date.fromisoformat(d):%d/%m/%Y}" for d in t.index]
    t.columns.name = None
    return t.rename_axis("Date").reset_index()

@st.fragment
def hod_meal_body(hods, info):
    st.session_state.setdefault("hdate", date.today())
    a, b, c = st.columns([1, 2, 1])
    if a.button("◀ Previous day", use_container_width=True, key="hprev"):
        st.session_state.hdate -= timedelta(days=1)
    if c.button("Next day ▶", use_container_width=True, key="hnext"):
        st.session_state.hdate += timedelta(days=1)
    d = b.date_input("Date", key="hdate", format="DD/MM/YYYY").isoformat()
    saved = {r["person"]: r for r in sb.table("adm_hod_meal").select("*").eq("date", d).execute().data}
    st.markdown(f"#### {date.fromisoformat(d):%A, %d %B %Y}")
    every = st.checkbox("Tick all", key=f"all{d}")
    df = pd.DataFrame([{"SL": i, "Name": n, "Designation": info.get(n, {}).get("designation") or "",
                        "Lunch": every or bool(saved.get(n, {}).get("lunch"))} for i, n in enumerate(hods, 1)])
    new = st.data_editor(df, hide_index=True, use_container_width=True, disabled=["SL", "Name", "Designation"],
                         column_config={"Lunch": st.column_config.CheckboxColumn("Lunch")},
                         height=38 + 35 * len(df), key=f"lunch{d}{every}")
    people = list(new.loc[new["Lunch"], "Name"])
    st.metric("Total lunch", len(people))
    if st.button("Save lunch", type="primary", use_container_width=True, key="hsave"):
        if people:
            sb.table("adm_hod_meal").upsert([{"date": d, "person": p, "lunch": True} for p in people],
                                            on_conflict="date,person").execute()
        gone = [p for p in saved if p in hods and p not in people]  # keep meals of deleted HODs
        if gone:
            sb.table("adm_hod_meal").delete().eq("date", d).in_("person", gone).execute()
        st.success(f"Saved: {len(people)} lunch on {date.fromisoformat(d):%d/%m/%Y}")
    with st.expander("Date-wise lunch chart of this month"):
        chart = date_chart([r for r in fetch("adm_hod_meal") if r["date"][:7] == d[:7] and r["lunch"]], lambda r: 1, hods)
        if chart.empty:
            st.caption("No lunch saved this month.")
        else:
            st.dataframe(chart, hide_index=True, use_container_width=True)

def hod_meal_page():
    st.subheader("HOD daily lunch")
    info = hod_info()
    hods = hod_names(info)
    if not hods:
        st.info("Add the HODs first (HOD List page).")
        return
    hod_meal_body(hods, info)

def hod_payment_page():
    st.subheader("HOD deposits")
    info = hod_info()
    hods = hod_names(info)
    with st.form("hodpay", clear_on_submit=True):
        c1, c2 = st.columns(2)
        d = c1.date_input("Date", date.today(), format="DD/MM/YYYY")
        who = c2.selectbox("HOD", hods, index=None, placeholder="Select HOD")
        amount = c1.number_input("Deposit amount (BDT)", min_value=0.0, step=500.0)
        note = c2.text_input("Note (cash, bKash ...)")
        if st.form_submit_button("Save deposit", type="primary", use_container_width=True):
            if not who or amount <= 0:
                st.error("Select the HOD and enter the amount.")
            else:
                sb.table("adm_hod_payment").insert({"date": d.isoformat(), "person": who, "amount": amount,
                                                    "note": note or None}).execute()
                st.toast(f"Saved: {who} deposited {amount:,.2f}")
    if role == "admin":
        with st.expander("Previous balance (enter once, when you start using the app)"):
            with st.form("hodopen", clear_on_submit=True):
                st.caption("Balance at the end of last month from your old sheet. Due is minus, for example -1388.20")
                c1, c2 = st.columns(2)
                start = c1.date_input("Last day of the old sheet", date.today().replace(day=1) - timedelta(days=1), format="DD/MM/YYYY")
                who = c2.selectbox("HOD", hods, index=None, placeholder="Select HOD")
                bal = st.number_input("Balance (BDT)", value=0.0, step=100.0, format="%.2f")
                if st.form_submit_button("Save previous balance", use_container_width=True):
                    if not who:
                        st.error("Select the HOD.")
                    else:  # saving again replaces the old figure
                        sb.table("adm_hod_payment").delete().eq("person", who).eq("note", OPENING).execute()
                        sb.table("adm_hod_payment").insert({"date": start.isoformat(), "person": who, "amount": bal,
                                                            "note": OPENING}).execute()
                        st.toast("Saved")
    st.markdown("**Date-wise deposits**")
    month = hod_month("dep")
    rows = sorted((r for r in fetch("adm_hod_payment") if r["date"][:7] == month and r["note"] != OPENING),
                  key=lambda r: (r["date"], r["id"]))
    if not rows:
        st.info("No deposit in this month.")
        return
    st.metric("Total deposit (BDT)", f"{sum(float(r['amount']) for r in rows):,.2f}")
    view = pd.DataFrame([{"Date": f"{date.fromisoformat(r['date']):%d/%m/%Y}", "Name": r["person"],
                          "Designation": info.get(r["person"], {}).get("designation") or "",
                          "Amount": float(r["amount"]), "Note": r["note"] or ""} for r in rows])
    ev = st.dataframe(view, hide_index=True, use_container_width=True, on_select="rerun",
                      selection_mode="multi-row", key=f"hodpay{month}")
    if role == "admin" and ev.selection.rows and st.button("Delete selected deposits", key="hodpaydel"):
        sb.table("adm_hod_payment").delete().in_("id", [int(rows[i]["id"]) for i in ev.selection.rows]).execute()
        st.rerun()
    st.markdown("**Date and HOD chart**")
    st.dataframe(date_chart(rows, lambda r: float(r["amount"]), hods), hide_index=True, use_container_width=True)

def hod_info():
    """HOD details keyed by name (table adm_hod_info, see hod.sql)"""
    try:
        return {r["name"]: r for r in sb.table("adm_hod_info").select("*").execute().data}
    except Exception:
        st.warning("Run hod.sql in Supabase to see HOD details.")
        return {}

def hod_names(info):
    hods = [n for n in names("person") if ptype.get(n) == "HOD"]
    return sorted(hods, key=lambda n: (info.get(n, {}).get("sl") or 9999, n))

def save_hod_list(rows, old_names):
    """rows = [(old name or None, new name, designation)]; returns an error message, or None when saved"""
    finals = [new for _, new, _ in rows]
    if len(finals) != len(set(finals)):
        return "The same name is written twice."
    used = {r["person"] for t in ("adm_hod_meal", "adm_hod_payment") for r in fetch(t)}
    for old, new, _ in rows:
        if old and old != new and (new in ptype or new in used):
            return f"'{new}' already exists, so '{old}' was not renamed."
        if not old and new in ptype and ptype[new] != "HOD":
            return f"'{new}' is already in Setup as {ptype[new]}."
    for name in set(old_names) - {old for old, _, _ in rows}:  # deleted rows; past meals and payments stay
        sb.table("adm_master").delete().eq("kind", "person").eq("name", name).execute()
        sb.table("adm_hod_info").delete().eq("name", name).execute()
    for sl, (old, new, designation) in enumerate(rows, 1):
        if old and old != new:  # carry the history to the new name
            sb.table("adm_master").update({"name": new}).eq("kind", "person").eq("name", old).execute()
            for t in ("adm_hod_meal", "adm_hod_payment"):
                sb.table(t).update({"person": new}).eq("person", old).execute()
            sb.table("adm_hod_info").delete().eq("name", old).execute()
        elif not old and new not in ptype:
            sb.table("adm_master").insert({"kind": "person", "name": new, "type": "HOD"}).execute()
        sb.table("adm_hod_info").upsert({"name": new, "sl": sl, "designation": designation or None},
                                        on_conflict="name").execute()
    return None

def hod_list_page():
    st.subheader("HOD list")
    info = hod_info()
    hods = hod_names(info)
    df = pd.DataFrame([{"old": n, "name": n, "designation": info.get(n, {}).get("designation") or ""} for n in hods],
                      columns=["old", "name", "designation"])
    st.metric("Total HOD", len(df))
    conf = {"old": None, "name": "Name", "designation": "Designation"}
    if role == "viewer":
        st.dataframe(df, column_config=conf, hide_index=True, use_container_width=True)
    else:
        st.caption("Edit: click a cell and type. Add: use the empty row at the bottom. "
                   "Delete: tick the box on the left of the row and press Delete. Then press Save.")
        ver = st.session_state.setdefault("hodver", 0)
        new = st.data_editor(df, column_config=conf, num_rows="dynamic", hide_index=True, use_container_width=True,
                             height=38 + 35 * (len(df) + 2), key=f"hodlist{ver}")
        if st.button("Save", type="primary", use_container_width=True):
            text = lambda v: "" if pd.isna(v) else str(v).strip()
            rows = [(text(r["old"]) or None, text(r["name"]), text(r["designation"])) for r in new.to_dict("records")]
            if any(old and not name for old, name, _ in rows):
                st.error("A name is empty. To remove someone, delete the whole row.")
            else:
                error = save_hod_list([r for r in rows if r[1]], hods)
                if error:
                    st.error(error)
                else:
                    st.session_state.hodver = ver + 1
                    st.cache_data.clear()
                    st.toast("Saved")
                    st.rerun()
    if len(df):
        out = df[["name", "designation"]].rename(columns={"name": "Name", "designation": "Designation"})
        st.download_button("Download Excel", excel({"HOD List": out}), "HOD_list.xlsx", use_container_width=True)

def hod_account_excel(month_title, header, table, others):
    """One sheet: month totals on top, HOD account table below"""
    wb = openpyxl.load_workbook(io.BytesIO(excel({"HOD Account": table, **others})))
    ws = wb["HOD Account"]
    top = len(header) + 3
    ws.insert_rows(1, top)
    ws["A1"] = f"Renaissance Barind Ltd. - HOD Meal Account, {month_title}"
    ws["A1"].font = Font(bold=True, size=14, color="0F3D4C")
    for i, (label, value) in enumerate(header, 3):
        ws.cell(i, 2, label).font = Font(bold=True)
        ws.cell(i, 3, value).number_format = "#,##0" if label == "Total meals" else "#,##0.00"
    ws.column_dimensions["B"].width = 34
    ws.freeze_panes = ws.cell(top + 2, 3)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9A441")
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()

def hod_summary_page():
    from collections import defaultdict
    st.subheader("HOD lunch summary")
    month = hod_month("sum")
    subsidy = st.number_input("Company pays per meal (BDT)", min_value=0.0, value=50.0, step=5.0)
    meals, costs, pays = fetch("adm_hod_meal"), fetch("adm_hod_cost"), fetch("adm_hod_payment")
    ym = lambda r: r["date"][:7]
    eaten, month_meals, month_cost = defaultdict(int), defaultdict(int), defaultdict(float)
    paid, start = defaultdict(float), defaultdict(float)
    groceries, outside = defaultdict(float), defaultdict(float)
    for r in meals:
        if r["lunch"]:
            eaten[(r["person"], ym(r))] += 1
            month_meals[ym(r)] += 1
    for r in costs:
        month_cost[ym(r)] += float(r["amount"])
        (groceries if r["kind"] == "Groceries" else outside)[ym(r)] += float(r["amount"])
    for r in pays:
        (start if r["note"] == OPENING else paid)[(r["person"], ym(r))] += float(r["amount"])
    rate = lambda m: month_cost[m] / month_meals[m] if month_meals[m] else 0
    payable = lambda p, m: eaten[(p, m)] * max(rate(m) - subsidy, 0)
    before = sorted(m for m in {m for _, m in [*eaten, *paid]} if m < month)
    info = hod_info()
    listed = hod_names(info)
    people = listed + sorted({p for p, _ in [*eaten, *paid, *start]} - set(listed))
    actual = rate(month)
    company, own = min(subsidy, actual), max(actual - subsidy, 0)
    rows = []
    for p in people:
        previous = sum(paid[(p, m)] - payable(p, m) for m in before)
        previous += sum(v for (who, m), v in start.items() if who == p and m < month)
        n, deposit = eaten[(p, month)], paid[(p, month)]
        balance = round(previous + deposit - n * own, 2)
        if p not in listed and not n and not deposit and abs(previous) < 0.005:
            continue  # deleted and nothing left to settle
        rows.append({"SL": len(rows) + 1, "Name": p, "Designation": info.get(p, {}).get("designation") or "",
                     "Meals": n, "Actual meal rate": actual, "Total cost": n * actual,
                     "Company per meal": company, "Company total": n * company,
                     "HOD per meal": own, "HOD cost": n * own, "Previous balance": previous,
                     "Deposit": deposit, "Total amount": previous + deposit, "Balance": balance,
                     "Status": "Due" if balance < 0 else "Advance" if balance > 0 else "Clear"})
    if month_cost[month] and not month_meals[month]:
        st.warning("There are purchases but no lunch this month, so the cost is not shared to anyone.")
    if not rows:
        st.info("Add the HODs first (HOD List page).")
        return
    table = pd.DataFrame(rows).round(2)
    header = [("Groceries cost (BDT)", groceries[month]), ("Outside food cost (BDT)", outside[month]),
              ("Total mess cost (BDT)", month_cost[month]), ("Total meals", month_meals[month]),
              ("Actual meal rate (BDT)", actual), ("Total company pay (BDT)", month_meals[month] * company),
              ("Total due (BDT)", float(-table.Balance[table.Balance < 0].sum())),
              ("Total advance (BDT)", float(table.Balance[table.Balance > 0].sum()))]
    for i in (0, 4):
        for col, (label, value) in zip(st.columns(4), header[i:i + 4]):
            col.metric(label, f"{value:,.0f}" if label == "Total meals" else f"{value:,.2f}")
    sums = ["Meals", "Total cost", "Company total", "HOD cost", "Previous balance", "Deposit", "Total amount", "Balance"]
    total = {"Name": "TOTAL", "Designation": "", "Status": "", **{c: round(float(table[c].sum()), 2) for c in sums}}
    table = pd.concat([table, pd.DataFrame([total])], ignore_index=True)
    table["SL"], table["Meals"] = table["SL"].astype("Int64"), table["Meals"].astype(int)
    money = {c: st.column_config.NumberColumn(format="%.2f") for c in table.columns[4:-1]}
    title = pd.Period(month).strftime("%B %Y")
    st.markdown(f"#### HOD Lunch - {title}")
    st.dataframe(table, hide_index=True, use_container_width=True, column_config=money, height=38 + 35 * len(table))
    st.caption("Balance = previous balance + deposit - HOD cost. Minus means due, plus means advance. "
               "HOD mess is not part of admin cost.")

    in_month = lambda r: r["date"][:7] == month
    deposits = date_chart([r for r in pays if in_month(r) and r["note"] != OPENING], lambda r: float(r["amount"]), listed)
    lunches = date_chart([r for r in meals if in_month(r) and r["lunch"]], lambda r: 1, listed)
    buys = pd.DataFrame([r for r in costs if in_month(r)], columns=["date", "kind", "item", "qty", "amount", "note"]).rename(columns=str.title)
    st.markdown("**Who deposited on which date**")
    if deposits.empty:
        st.caption("No deposit in this month.")
    else:
        st.dataframe(deposits, hide_index=True, use_container_width=True)
    with st.expander("Date-wise lunch chart"):
        st.dataframe(lunches, hide_index=True, use_container_width=True)
    with st.expander("Groceries and food purchases"):
        st.dataframe(buys, hide_index=True, use_container_width=True)
    data = hod_account_excel(title, header, table.astype(object).where(table.notna(), None),
                             {"Deposits": deposits, "Daily lunch": lunches, "Purchases": buys})
    st.download_button("Download Excel", data, f"HOD_lunch_{month}.xlsx", use_container_width=True)

def dashboard_page():
    st.subheader(f"This month: {date.today():%B %Y}")
    data = fetch("adm_expenses", "id,date,amount,adm_categories(khat)")
    month = date.today().isoformat()[:7]
    rows = [(r["adm_categories"]["khat"], float(r["amount"])) for r in data if r["date"][:7] == month]
    if not rows:
        st.info("No expenses entered this month.")
        return
    t = pd.DataFrame(rows, columns=["Module", "BDT"]).groupby("Module").BDT.sum()
    st.metric("Total admin cost (BDT)", f"{t.sum():,.2f}")
    cols = st.columns(3)
    for i, (name, value) in enumerate(t.items()):
        cols[i % 3].metric(name, f"{value:,.0f}")
    st.bar_chart(t)

def report_page(khat=None):
    st.subheader(f"{khat or 'All'} cost details")
    data = fetch("adm_expenses", "*, adm_categories(khat,sub)")
    if not data:
        st.info("No expenses yet.")
        return
    df = pd.DataFrame(data)
    df["khat"] = df.adm_categories.str["khat"]
    df["sub"] = df.adm_categories.str["sub"]
    df["date"] = pd.to_datetime(df.date)
    df = df.drop(columns=["adm_categories", "category_id", "created_by", "is_salary"])
    df["vehicle_type"] = df.vehicle.map(vtype)
    if khat:
        df = df[df.khat == khat]
    with st.expander("Filters", expanded=True):
        a, b = st.columns(2)
        d1 = a.date_input("From", date.today().replace(day=1))
        d2 = b.date_input("To", date.today())
        df = df[df.date.between(pd.Timestamp(d1), pd.Timestamp(d2))]
        labels = {"buyer": "Buyer", "person": "Person", "person_type": "Person type", "khat": "Category",
                  "sub": "Sub-category", "purpose": "Purpose", "vehicle": "Vehicle", "vehicle_type": "Vehicle type", "visit": "Visit"}
        for col, label in labels.items():
            pick = st.multiselect(label, sorted(df[col].dropna().unique()))
            if pick:
                df = df[df[col].isin(pick)]
    km = (df.end_km.astype(float) - df.start_km.astype(float)).sum()
    litres = df.litres.astype(float).sum()
    a, b, c = st.columns(3)
    a.metric("Total cost (BDT)", f"{df.amount.sum():,.2f}")
    b.metric("Total km", f"{km:,.0f}")
    c.metric("Km per litre", f"{km / litres:.1f}" if litres else "-")

    df = df.assign(month=df.date.dt.strftime("%Y-%m"), date=df.date.dt.date).fillna(
        {k: "(none)" for k in ["buyer", "person", "vehicle", "purpose"]})
    views = {"Buyer": ["buyer", "purpose"], "Person": ["person", "purpose"], "Category": ["khat", "sub"],
             "Vehicle": ["vehicle", "sub"], "Month": ["month", "khat"]}
    if df.empty:
        st.info("No data for these filters.")
        return
    views["Vehicle type"] = ["vehicle_type", "sub"]
    sums = {n: df.groupby(g, as_index=False).amount.sum() for n, g in views.items()}
    if "item" in df and df["item"].notna().any():
        sums["Item"] = df.groupby(["item", "unit"], as_index=False, dropna=False)[["qty", "amount"]].sum()
    for tab, (n, t) in zip(st.tabs(list(sums)), sums.items()):
        tab.dataframe(t, hide_index=True, use_container_width=True)
        if n != "Vehicle":
            tab.bar_chart(t.groupby(t.columns[0]).amount.sum())
    st.subheader("Details")
    st.dataframe(df, hide_index=True, use_container_width=True)

    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as xl:
        for n, t in {"Details": df, **sums}.items():
            t.to_excel(xl, sheet_name=n, index=False)
    st.download_button("Download Excel", out.getvalue(), "admin_cost.xlsx", use_container_width=True)

    with st.expander("View voucher / Delete entry"):
        rid = st.selectbox("Entry ID", df.id, index=None)
        if rid:
            path = df.loc[df.id == rid, "receipt_path"].iloc[0]
            if path and role != "entry":
                url = sb.storage.from_("adm-vouchers").create_signed_url(path, 300)["signedURL"]
                st.link_button("Open voucher", url)
            if role == "admin" and st.checkbox(f"#{rid} - confirm delete") and st.button("Delete"):
                sb.table("adm_expenses").delete().eq("id", int(rid)).execute()
                st.rerun()

def master_page():
    kinds = {"Buyer": "buyer", "Person": "person", "Vehicle": "vehicle", "Visit / Shipment": "visit"}
    if role == "admin":
        kinds["Category"] = "cat"
    kind = kinds[st.selectbox("What to add", list(kinds))]
    with st.form("m", clear_on_submit=True):
        if kind == "cat":
            khat, sub = st.text_input("Category"), st.text_input("Sub-category")
            salary = st.checkbox("This is a salary")
            row, table = {"khat": khat.strip(), "sub": sub.strip(), "is_salary": salary}, "adm_categories"
            ok = khat.strip() and sub.strip()
        else:
            name = st.text_input("Name")
            typ = st.selectbox("Type", TYPES if kind == "person" else VTYPES) if kind in ("person", "vehicle") else None
            row, table = {"kind": kind, "name": name.strip(), "type": typ}, "adm_master"
            ok = name.strip()
        if st.form_submit_button("Add") and ok:
            try:
                sb.table(table).insert(row).execute(); st.cache_data.clear()
                st.success("Added")
            except Exception as e:
                st.error(f"Not added (it may already exist): {e}")

GH = {"101", "102", "301", "302", "303", "304", "401", "402", "403", "404", "405", "406", "407", "408"}
LISTED = GH | {"Bepza rest house", "A-Type"}
MEALS = ["breakfast", "lunch", "snacks", "dinner"]
STAY = {"name": "Guest Name", "role": "Work details", "brand": "Buyer / Brand / Dept", "category": "Category Type", "room": "Room No.", "purpose": "Purpose",
        "in_date": "In Date", "out_date": "Out Date", "days": "Days (blank = auto)",
        "manual_cost": "Room Cost (outside stay only)", "remarks": "Remarks"}
MEAL = {"date": "Date", "brand": "Buyer / Brand / Dept", "breakfast": "Breakfast", "lunch": "Lunch",
        "snacks": "Evening snacks", "dinner": "Dinner", "extra_food": "Extra Food (BDT)", "remarks": "Remarks"}
RATE = {"rent": "Monthly house rent", "staff_salary": "Guest house staff salary", "others": "Others (soap, tissue etc.)",
        "rooms": "Total rooms", "room_days": "Room rate divisor (days)", "breakfast": "Breakfast rate",
        "lunch": "Lunch rate", "snacks": "Evening snacks rate", "dinner": "Dinner rate",
        "cook_salary": "Cook team monthly salary", "meals_served": "Total meals in month (0 = auto)",
        "transport": "Total HiAce transport cost", "share": "Buyer/QC share (0.35 = 35%)"}
DATES, NUMS = {"in_date", "out_date", "date"}, {"days", "manual_cost", "extra_food", *MEALS}

def clean(v):
    if pd.isna(v):
        return None
    if isinstance(v, pd.Timestamp):
        return v.date().isoformat()
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v.item() if hasattr(v, "item") else v

def frame(rows, cols):
    df = pd.DataFrame(rows, columns=["id", *cols])
    for c in cols:
        if c in DATES:
            df[c] = pd.to_datetime(df[c])
        elif c in NUMS:
            df[c] = pd.to_numeric(df[c]).astype(float)
        else:
            df[c] = df[c].astype("string")
    return df

def grid(sb, role, table, rows, cols, month, brands):
    df = frame(rows, cols)
    conf = {c: st.column_config.Column(label) for c, label in cols.items()}
    conf["id"] = None
    conf["brand"] = st.column_config.SelectboxColumn(cols["brand"], options=brands)
    for c in DATES & set(cols):
        conf[c] = st.column_config.DateColumn(cols[c], format="DD-MM-YY")
    if role == "viewer":
        st.dataframe(df, column_config=conf, hide_index=True)
        return
    new = st.data_editor(df, column_config=conf, num_rows="dynamic", hide_index=True, key=f"{table}{month}")
    if st.button("Save changes", use_container_width=True):
        records = [{k: clean(v) for k, v in r.items()} for r in new.to_dict("records")]
        removed = set(df.id.dropna().astype(int)) - {int(r["id"]) for r in records if r["id"] is not None}
        if removed:
            sb.table(table).delete().in_("id", list(removed)).execute()
        old = [{**r, "id": int(r["id"]), "month": month} for r in records if r["id"] is not None]
        add = [{**{c: r[c] for c in cols}, "month": month} for r in records
               if r["id"] is None and any(r[c] is not None for c in cols)]
        if old:
            sb.table(table).upsert(old).execute()
        if add:
            sb.table(table).insert(add).execute(); st.cache_data.clear()
        del st.session_state[f"{table}{month}"]
        st.rerun()

RATE_DEFAULTS = {"rent": 105322, "staff_salary": 30000, "others": 10000, "rooms": 14, "room_days": 10,
                 "breakfast": 85, "lunch": 185, "snacks": 100, "dinner": 136,
                 "cook_salary": 72000, "meals_served": 0, "transport": 592130, "share": 0.35}
ZERO_OK = {"others", "share", "meals_served"}  # these may really be 0

def with_defaults(row):
    """A saved 0 (or empty) in a cost that cannot be 0 falls back to the workbook value"""
    out = dict(row)
    for k, v in RATE_DEFAULTS.items():
        val = row.get(k)
        if val is None or (not val and k not in ZERO_OK):
            out[k] = v
    return out

RATE_SECTIONS = [("A. Guest house fixed cost", ["rent", "staff_salary", "others", "rooms", "room_days"]),
                 ("B. Meal rate card (per person per meal)", MEALS),
                 ("C. Cook team cost", ["cook_salary", "meals_served"]),
                 ("D. Transport cost (Buyer / QC share)", ["transport", "share"])]

def room_calc(s, room_rate):
    days, cost = [], []
    for x in s.itertuples():
        room = "" if pd.isna(x.room) else x.room.strip()
        d = x.days
        if pd.isna(d):
            ok = (room in LISTED or "," in room) and pd.notna(x.in_date)
            d = max(1, ((x.out_date if pd.notna(x.out_date) else pd.Timestamp(date.today())) - x.in_date).days) if ok else 0
        count = len(room.split(",")) if "," in room else int(room in GH)
        days.append(d)
        cost.append(x.manual_cost if pd.notna(x.manual_cost) else d * room_rate * count)
    return days, cost

def room_rate_of(rate):
    r = {k: float(rate.get(k) or 0) for k in ("rent", "staff_salary", "others", "rooms", "room_days")}
    return (r["rent"] + r["staff_salary"] + r["others"]) / r["rooms"] / r["room_days"] if r["rooms"] and r["room_days"] else 0

def calculate(stay, meals, rate):
    r = {k: float(rate.get(k) or 0) for k in RATE}
    room_rate = r["rent"] + r["staff_salary"] + r["others"]
    room_rate = room_rate / r["rooms"] / r["room_days"] if r["rooms"] and r["room_days"] else 0
    s = frame(stay, STAY)
    days, cost = room_calc(s, room_rate)
    s["room_days"], s["room_cost"] = days, cost
    m = frame(meals, MEAL)
    m[[*MEALS, "extra_food"]] = m[[*MEALS, "extra_food"]].fillna(0)
    m["total_meals"] = m[MEALS].sum(axis=1)
    m["food_cost"] = sum(m[c] * r[c] for c in MEALS)
    served = r["meals_served"] or m.total_meals.sum()
    for df in (s, m):
        df["brand"] = df.brand.fillna("(none)").str.strip()
        df["key"] = df.brand.str.casefold()
    names = pd.concat([s[["key", "brand"]], m[["key", "brand"]]]).drop_duplicates("key").set_index("key").brand
    t = pd.DataFrame(index=names.index)
    t["Buyer / Brand / Dept"] = names
    t["Room Days"] = s.groupby("key").room_days.sum()
    for c in MEALS:
        t[MEAL[c]] = m.groupby("key")[c].sum()
    t["Total Meals"] = m.groupby("key").total_meals.sum()
    t["Room Cost"] = s.groupby("key").room_cost.sum()
    t["Food Cost"] = m.groupby("key").food_cost.sum()
    t["Extra Food"] = m.groupby("key").extra_food.sum()
    t = t.fillna(0)
    t["Cook Team Cost"] = t["Total Meals"] * (r["cook_salary"] / served if served else 0)
    t["Transport Cost"] = t["Total Meals"] * (r["transport"] * r["share"] / served if served else 0)
    t["Grand Total"] = t[["Room Cost", "Food Cost", "Extra Food", "Cook Team Cost", "Transport Cost"]].sum(axis=1)
    total = t["Grand Total"].sum()
    t["% Share"] = (t["Grand Total"] / total * 100) if total else 0
    return t.reset_index(drop=True), s.drop(columns=["id", "key"]), m.drop(columns=["id", "key"])

def excel(sheets):
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as xl:
        for name, df in sheets.items():
            df.to_excel(xl, sheet_name=name, index=False)
            ws = xl.sheets[name]
            ws.freeze_panes = "B2"
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1F4E78")
                ws.column_dimensions[cell.column_letter].width = 18
            for row in ws.iter_rows(min_row=2):
                for cell in row:
                    if isinstance(cell.value, float):
                        cell.number_format = "#,##0.00"
    return out.getvalue()

def read_excel(file):
    v = openpyxl.load_workbook(file, data_only=True)
    f = openpyxl.load_workbook(file)
    c = v["Cost"]
    cells = "C7 C8 C9 C6 C11 C17 C18 C19 C20 C28 C30 C37 C38".split()
    rate = {k: c[a].value for k, a in zip(RATE, cells)}
    def day(x):
        d = pd.to_datetime(x, dayfirst=True, errors="coerce")
        return None if pd.isna(d) else d.date().isoformat()
    def text(x):
        return None if x is None else str(x).strip()
    stay, meals, s = [], [], v["Stay & meal"]
    for i in range(4, s.max_row + 1):
        g = lambda col: s[f"{col}{i}"].value
        if not g("B"):
            continue
        room = text(g("F"))
        typed = any(not str(f["Stay & meal"][f"{col}{i}"].value).startswith("=") for col in "JK")
        stay.append({"name": text(g("B")), "purpose": text(g("C")), "brand": text(g("D")), "category": text(g("E")), "room": room,
                     "in_date": day(g("G")), "out_date": day(g("H")),
                     "days": None if room in LISTED else g("I"),
                     "manual_cost": g("K") if typed else None, "remarks": text(g("L"))})
    for row in v["Brand meal"].iter_rows(min_row=4, max_col=10, values_only=True):
        d, brand, b, l, sn, dn, _, _, extra, note = row
        if brand:
            meals.append({"date": day(d), "brand": text(brand), "breakfast": b, "lunch": l, "snacks": sn,
                          "dinner": dn, "extra_food": extra, "remarks": text(note)})
    return rate, stay, meals

def rooms_of(text):
    return [x.strip() for x in str(text or "").split(",") if x.strip()]

def clash(a, b):
    """a, b = (rooms, in_date, out_date). Returns the guest-house rooms both stays use on the same nights."""
    shared = set(rooms_of(a[0])) & set(rooms_of(b[0])) & GH
    if not shared or not a[1] or not b[1]:
        return set()
    def span(i, o):
        start = date.fromisoformat(i)
        return start, (max(date.fromisoformat(o), start + timedelta(days=1)) if o else date.max)
    (s1, e1), (s2, e2) = span(a[1], a[2]), span(b[1], b[2])
    return shared if s1 < e2 and s2 < e1 else set()

def guest_pages(sb, role, fetch, brands):
    def month_pick():
        c1, c2 = st.columns(2)
        y = c1.number_input("Year", 2025, 2040, date.today().year)
        mo = c2.selectbox("Month", range(1, 13), index=date.today().month - 1)
        return f"{y}-{mo:02d}"
    def of(table, month):
        return [r for r in fetch(table) if r["month"] == month]

    OTHER_LOCS = ["Bepza rest house", "A-Type", "Pakshey Hotel", "Other Hotel", "N/A"]

    def room_options(extra=()):
        base = sorted(GH) + ["Bepza rest house", "A-Type", "Pakshey Hotel", "Other Hotel", "N/A"]
        return base + sorted({x for x in extra if x and x not in base})

    def add_guest():
        n = st.session_state.setdefault("ci", 0)
        k = lambda x: f"{x}{n}"
        c1, c2 = st.columns(2)
        cat = c1.selectbox("Category *", CATEGORIES, index=None, placeholder="Buyer / QC / Guest ...", key=k("cat"))
        brand = c2.selectbox("Buyer / Brand / Dept *", brands, index=None, placeholder="Select", key=k("brand"))
        name = c1.text_input("Guest name *", key=k("name"))
        purpose = c2.selectbox("Purpose *", PURPOSES, index=None, accept_new_options=True,
                               placeholder="Select or type", key=k("pur"))
        d1 = c1.date_input("In date", date.today(), format="DD/MM/YYYY", key=k("d1"))
        d2 = c2.date_input("Out date (leave empty until the guest leaves)", value=None, format="DD/MM/YYYY", key=k("d2"))
        i1, i2 = d1.isoformat(), (d2.isoformat() if d2 else None)
        taken = {}
        for r in fetch("adm_guest_stay"):
            for room in clash((r["room"], r["in_date"], r["out_date"]), (",".join(GH), i1, i2)):
                taken[room] = r["name"]
        vacant = [x for x in sorted(GH) if x not in taken]
        st.info("Vacant for these dates: " + (", ".join(vacant) or "none"))
        if taken:
            st.caption("Occupied: " + ", ".join(f"{r} ({who})" for r, who in sorted(taken.items())))
        rooms = st.multiselect("Room(s) * (only vacant rooms are listed)", vacant + OTHER_LOCS,
                               placeholder="Choose one or more rooms", key=k("rooms"))
        work = c1.text_input("Work details", key=k("work"))
        cost = c2.number_input("Outside stay cost (hotel / rest house, BDT)", min_value=0.0, step=100.0, key=k("cost"))
        if d2 and d2 < d1:
            st.error("Out date is before the in date.")
        if st.button("Check in guest", type="primary", use_container_width=True, key=k("go")):
            if not (cat and brand and name.strip() and purpose and rooms) or (d2 and d2 < d1):
                st.error("Fill all * fields and check the dates.")
                return
            if set(rooms) & set(taken):
                st.error("A selected room is already booked for these dates.")
                return
            sb.table("adm_guest_stay").insert({
                "month": i1[:7], "name": name.strip(), "brand": brand, "category": cat, "purpose": purpose,
                "role": work, "room": ", ".join(rooms), "in_date": i1, "out_date": i2,
                "manual_cost": cost or None}).execute()
            st.session_state.ci = n + 1
            st.toast(f"{name} checked in: {', '.join(rooms)}")
            st.rerun()

    def checkout_guest():
        st.markdown("**Check-out**")
        inhouse = {r["id"]: r for r in fetch("adm_guest_stay") if r["in_date"] and not r["out_date"]}
        if not inhouse:
            st.caption("No guest is waiting for check-out.")
            return
        pick = st.selectbox("Guest leaving", list(inhouse), index=None, placeholder="Select guest",
                            format_func=lambda i: f'{inhouse[i]["name"]} | {inhouse[i]["brand"]} | '
                                                  f'Room {inhouse[i]["room"]} | in {inhouse[i]["in_date"]}')
        out = st.date_input("Out date", date.today(), format="DD/MM/YYYY", key="outdate")
        if pick and st.button("Confirm check-out", type="primary", use_container_width=True):
            if out.isoformat() < inhouse[pick]["in_date"]:
                st.error("Out date is before the in date.")
                return
            sb.table("adm_guest_stay").update({"out_date": out.isoformat()}).eq("id", pick).execute()
            st.success(f'{inhouse[pick]["name"]} checked out')
            st.rerun()

    def meal_history(d):
        with st.expander(f"Edited meals of {d[:7]} (guests not listed ate all 4 meals)"):
            stays = {r["id"]: r for r in fetch("adm_guest_stay")}
            hist = [{"Date": r["date"], "Room": stays[r["stay_id"]]["room"], "Guest": stays[r["stay_id"]]["name"],
                     "Brand": stays[r["stay_id"]]["brand"], **{MEAL[c]: int(r[c]) for c in MEALS}}
                    for r in fetch("adm_guest_meal") if r["date"][:7] == d[:7] and r["stay_id"] in stays]
            if not hist:
                st.caption("No meals saved this month.")
                return
            t = pd.DataFrame(hist).sort_values(["Date", "Room"])
            st.markdown("**Daily totals**")
            st.dataframe(t.groupby("Date", as_index=False)[[MEAL[c] for c in MEALS]].sum(), hide_index=True,
                         use_container_width=True)
            st.markdown("**Guest-wise**")
            st.dataframe(t, hide_index=True, use_container_width=True)

    def guest_meals_page():
        st.subheader("Daily guest meals")
        st.session_state.setdefault("mdate", date.today())
        a, b, c = st.columns([1, 2, 1])
        if a.button("◀ Previous day", use_container_width=True):
            st.session_state.mdate -= timedelta(days=1)
        if c.button("Next day ▶", use_container_width=True):
            st.session_state.mdate += timedelta(days=1)
        d = b.date_input("Meal date (any date)", key="mdate", format="DD/MM/YYYY").isoformat()
        st.markdown(f"#### {date.fromisoformat(d):%A, %d %B %Y}")
        st.caption("Tick to add a meal, untick to remove it, then press Save meals.")
        here = [r for r in fetch("adm_guest_stay")
                if r["in_date"] and r["in_date"] <= d and (not r["out_date"] or d <= r["out_date"])]
        if not here:
            st.info("No guest on this date. Check in a guest first.")
            meal_history(d)
            return
        used = {r["room"] for r in here}
        c1, c2 = st.columns(2)
        c1.metric("Guests", len(here))
        c2.metric("Vacant rooms", len(GH - used))
        st.caption("Vacant: " + (", ".join(sorted(GH - used)) or "none"))
        saved = {r["stay_id"]: r for r in fetch("adm_guest_meal") if r["date"] == d}
        tick = True
        st.caption("All 4 meals are auto-filled for every guest in the house. Untick what a guest did not eat, then press Save meals.")
        df = pd.DataFrame([{"id": r["id"], "Date": d, "Room": r["room"], "Guest": r["name"], "Brand": r["brand"],
                            **{MEAL[c]: saved.get(r["id"], {}).get(c, tick) for c in MEALS}}
                           for r in sorted(here, key=lambda x: str(x["room"]))])
        new = st.data_editor(df, hide_index=True, column_config={"id": None}, key=f"gm{d}{tick}",
                             disabled=True if role == "viewer" else ["Date", "Room", "Guest", "Brand"])
        a, b, c, e = st.columns(4)
        for col, meal in zip([a, b, c, e], MEALS):
            col.metric(MEAL[meal], int(new[MEAL[meal]].sum()))
        if role != "viewer" and st.button("Save meals", type="primary", use_container_width=True):
            rows = [{"stay_id": int(x["id"]), "date": d, **{c: bool(x[MEAL[c]]) for c in MEALS}}
                    for x in new.to_dict("records")
                    if int(x["id"]) in saved or not all(x[MEAL[c]] for c in MEALS)]
            sb.table("adm_guest_meal").upsert(rows, on_conflict="stay_id,date").execute()
            st.success("Saved")
        meal_history(d)

    def day_meals(month):
        """One row per guest per day (check-in to check-out, up to today): all 4 meals unless edited"""
        first = date.fromisoformat(month + "-01")
        last = (pd.Timestamp(first) + pd.offsets.MonthEnd(0)).date()
        edits = {(r["stay_id"], r["date"]): r for r in fetch("adm_guest_meal") if r["date"][:7] == month}
        out = []
        for g in fetch("adm_guest_stay"):
            if not g["in_date"]:
                continue
            start = max(date.fromisoformat(g["in_date"]), first)
            end = min(date.fromisoformat(g["out_date"]) if g["out_date"] else date.today(), last, date.today())
            for k in range((end - start).days + 1):
                day = (start + timedelta(days=k)).isoformat()
                e = edits.get((g["id"], day))
                out.append({"stay": g, "date": day, **{c: int(e[c]) if e else 1 for c in MEALS}})
        return out

    def meal_rows(month):
        return [{"date": x["date"], "brand": x["stay"]["brand"], "remarks": x["stay"]["name"], "extra_food": 0,
                 **{c: x[c] for c in MEALS}} for x in day_meals(month)]

    def register_page():
        st.subheader("Monthly guest register")
        month = month_pick()
        rows = [{"Brand": x["stay"]["brand"], "Guest": x["stay"]["name"], "Room": x["stay"]["room"],
                 **{MEAL[c]: x[c] for c in MEALS}} for x in day_meals(month)]
        if not rows:
            st.info("No guest stayed in this month.")
            return
        df = pd.DataFrame(rows)
        cols = [MEAL[c] for c in MEALS]
        for title, keys in [("Brand wise", ["Brand"]), ("Guest wise", ["Brand", "Guest", "Room"])]:
            t = df.groupby(keys, as_index=False, dropna=False)[cols].sum()
            t["Total Meals"] = t[cols].sum(axis=1)
            st.markdown(f"**{title}**")
            st.dataframe(t, hide_index=True, use_container_width=True)

    def daily_meals():
        d = st.date_input("Meal date", date.today(), format="DD/MM/YYYY").isoformat()
        rows = [r for r in fetch("adm_brand_meal") if r["date"] == d]
        rows += [{"brand": b} for b in brands if b not in {r["brand"] for r in rows}]
        df = frame(rows, MEAL)
        conf = {c: st.column_config.Column(label) for c, label in MEAL.items()}
        conf.update(id=None, date=None)
        new = st.data_editor(df, column_config=conf, disabled=["brand"], hide_index=True, key=f"day{d}")
        if st.button("Save this day", type="primary", use_container_width=True):
            old, add = [], []
            for rec in new.to_dict("records"):
                r = {k: clean(v) for k, v in rec.items()}
                r.update(date=d, month=d[:7])
                if r["id"] is not None:
                    old.append({**r, "id": int(r["id"])})
                elif any(r[c] is not None for c in [*MEALS, "extra_food", "remarks"]):
                    r.pop("id")
                    add.append(r)
            if old:
                sb.table("adm_brand_meal").upsert(old).execute()
            if add:
                sb.table("adm_brand_meal").insert(add).execute()
            del st.session_state[f"day{d}"]
            st.success("Saved")

    def stay_page():
        st.subheader("Guest register")
        month = month_pick()
        rows = of("adm_guest_stay", month)
        rate = (of("adm_month_rate", month) or [None])[0] if role != "entry" else None
        df = frame(rows, STAY)
        rr = room_rate_of(rate) if rate else 0
        auto, _ = room_calc(df.assign(days=float("nan")), rr)
        days, cost = room_calc(df, rr)
        today = pd.Timestamp(date.today())
        k = st.columns(4)
        k[0].metric("Guests", len(df))
        k[1].metric("Staying today", int(((df.in_date <= today) & (df.out_date.isna() | (df.out_date >= today))).sum()))
        k[2].metric("Room nights", f"{sum(days):,.0f}")
        if rate:
            k[3].metric("Room cost (BDT)", f"{sum(cost):,.0f}")
        tabs = list(st.tabs((["Check-in"] if role != "viewer" else []) + ["Guest Register", "Room Board"]))
        if role != "viewer":
            with tabs.pop(0):
                add_guest()
                st.divider()
                checkout_guest()
        with tabs[0]:
            st.caption("Edit like Excel. Leave Out empty until the guest leaves; days are counted up to today meanwhile. Days and room cost are automatic. For a hotel or rest house type the amount in "
                       "'Outside stay cost'. Add rows at the bottom, select a row and press Delete to remove it, "
                       "then press Save.")
            def opts(base, col):
                return list(base) + sorted({x for x in df[col].dropna() if x not in base})
            view = df.assign(days=days)
            if rate:
                view["room_cost"] = cost
            order = ["name", "category", "brand", "purpose", "room", "in_date", "out_date", "days", "manual_cost"]
            order += (["room_cost"] if rate else []) + ["remarks"]
            conf = {"id": None, **{c: st.column_config.Column(STAY[c]) for c in order if c in STAY}}
            conf.update(
                category=st.column_config.SelectboxColumn("Category", options=opts(CATEGORIES, "category")),
                brand=st.column_config.SelectboxColumn("Buyer / Brand / Dept", options=opts(brands, "brand")),
                purpose=st.column_config.SelectboxColumn("Purpose", options=opts(PURPOSES, "purpose")),
                room=st.column_config.SelectboxColumn("Room / Location", options=room_options(df.room.dropna())),
                in_date=st.column_config.DateColumn("In", format="DD-MM-YY"),
                out_date=st.column_config.DateColumn("Out", format="DD-MM-YY"),
                days=st.column_config.NumberColumn("Days (auto)", min_value=0, step=1),
                manual_cost=st.column_config.NumberColumn("Outside stay cost", min_value=0),
                room_cost=st.column_config.NumberColumn("Room cost (auto)", format="%.0f"))
            key = f"reg{month}"
            new = st.data_editor(view[["id", *order]], column_config=conf, hide_index=True, key=key,
                                 num_rows="dynamic" if role != "viewer" else "fixed",
                                 disabled=True if role == "viewer" else ["room_cost"], use_container_width=True)
            if role != "viewer" and st.button("Save register", type="primary", use_container_width=True):
                auto_of = dict(zip(df.id, auto))
                recs = [{c: clean(v) for c, v in r.items()} for r in new.to_dict("records")]
                orig = {r["id"]: (r["room"], r["in_date"], r["out_date"]) for r in rows}
                entries = [(r["name"], (r["room"], r["in_date"], r["out_date"]), False)
                           for r in fetch("adm_guest_stay") if r["month"] != month]
                for r in recs:
                    if r["in_date"] and (r["name"] or r["brand"]):
                        t = (r["room"], r["in_date"], r["out_date"])
                        entries.append((r["name"], t, r["id"] is None or orig.get(int(r["id"])) != t))
                errs = sorted({f"{a[0]} and {b[0]}: room {', '.join(sorted(sh))}"
                               for i, a in enumerate(entries) if a[2]
                               for j, b in enumerate(entries) if i != j and (sh := clash(a[1], b[1]))})
                if errs:
                    st.error("Room already booked, nothing was saved:\n\n" + "\n".join(f"- {e}" for e in errs))
                    return
                keep = {int(r["id"]) for r in recs if r["id"] is not None}
                gone = set(df.id.astype(int)) - keep
                if gone:
                    sb.table("adm_guest_stay").delete().in_("id", list(gone)).execute()
                old, add = [], []
                for r in recs:
                    row = {c: r[c] for c in order if c != "room_cost"}
                    if r["id"] is not None:
                        row["days"] = None if row["days"] == auto_of.get(r["id"]) else row["days"]
                        old.append({**row, "id": int(r["id"]), "month": month})
                    elif row["name"] or row["brand"]:
                        add.append({**row, "month": month})
                if old:
                    sb.table("adm_guest_stay").upsert(old).execute()
                if add:
                    sb.table("adm_guest_stay").insert(add).execute()
                st.session_state.pop(key, None)
                st.rerun()
        with tabs[1]:
            d = st.date_input("Date", date.today(), format="DD/MM/YYYY", key="board").isoformat()
            occ = {}
            for r in fetch("adm_guest_stay"):
                if r["in_date"] and r["in_date"] <= d and (not r["out_date"] or d <= r["out_date"]):
                    for rm in str(r["room"]).replace(" ", "").split(","):
                        occ.setdefault(rm, []).append(f'{r["name"]} ({r["brand"]})')
            board = pd.DataFrame([{"Room": rm, "Status": "Occupied" if rm in occ else "Vacant",
                                   "Guest": " | ".join(occ.get(rm, []))} for rm in sorted(GH)])
            st.dataframe(board, hide_index=True, use_container_width=True)
            other = {k: v for k, v in occ.items() if k not in GH}
            if other:
                st.markdown("**Outside / other locations**")
                st.dataframe(pd.DataFrame([{"Location": k, "Guest": " | ".join(v)} for k, v in other.items()]),
                             hide_index=True, use_container_width=True)
            st.caption("Check-out day is counted as occupied.")

    def meal_page():
        st.subheader("Brand-wise Meal Entry")
        if role != "viewer":
            daily_meals()
        st.markdown("**Monthly list (edit or delete here)**")
        month = month_pick()
        grid(sb, role, "adm_brand_meal", of("adm_brand_meal", month), MEAL, month, brands)

    def summary_page():
        st.subheader("Guest Cost Summary")
        month = month_pick()
        saved = of("adm_month_rate", month)
        everything = fetch("adm_month_rate")
        base = saved[0] if saved else (max(everything, key=lambda r: r["month"]) if everything else RATE_DEFAULTS)
        extra = of("adm_brand_meal", month)
        use_auto = st.checkbox("Include auto-filled meals of guests in house", value=not extra, key=f"auto{month}")
        named = meal_rows(month) if use_auto else []
        base = with_defaults(base)
        if not saved:
            base = {**base, "meals_served": 0}
        if role == "admin":
            with st.expander("Cost settings (same as your Excel Cost sheet, edit when needed)"):
                with st.form(f"rate{month}"):
                    values = {}
                    for title, keys in RATE_SECTIONS:
                        st.markdown(f"**{title}**")
                        cols = st.columns(2)
                        for i, k in enumerate(keys):
                            v = float(base.get(k) or 0)
                            if k == "share":  # typed as a percentage, stored as a fraction
                                values[k] = cols[i % 2].number_input("Buyer / QC share (%)", min_value=0.0, max_value=100.0, step=1.0,
                                                                     format="%.1f", key=f"sharepct{month}",
                                                                     value=v * 100 if v <= 1 else v) / 100
                            else:
                                values[k] = cols[i % 2].number_input(RATE[k], step=1.0, format="%.2f", key=f"{k}{month}", value=v)
                    if st.form_submit_button("Save settings", type="primary", use_container_width=True):
                        sb.table("adm_month_rate").upsert({"month": month, **values}, on_conflict="month").execute()
                        st.rerun()
        if not saved:
            st.caption("This month uses the same cost settings as the last month. Open Cost settings and press Save to change them.")
            saved = [{**base, "month": month}]
        saved[0] = with_defaults(saved[0])
        share = float(saved[0].get("share") or 0)
        saved[0]["share"] = share / 100 if share > 1 else share  # an old value like 30 means 30%
        if extra and named:
            st.warning("This month has both guest meals and group meals. Make sure none is entered twice.")
        t, s, m = calculate(of("adm_guest_stay", month), extra + named, saved[0])
        meals, served = t["Total Meals"].sum(), float(saved[0]["meals_served"] or 0)
        a, b = st.columns(2)
        a.metric("Grand total (BDT)", f"{t['Grand Total'].sum():,.2f}")
        b.metric("Total meals entered", f"{meals:,.0f}")
        if served and served != meals:
            st.warning(f"Rate setting has {served:,.0f} meals but entries have {meals:,.0f}, "
                       "so cook and transport cost are not fully allocated.")
        rate, all_meals = saved[0], (served or meals)
        cook = float(rate["cook_salary"] or 0) / all_meals if all_meals else 0
        move = float(rate["transport"] or 0) * float(rate["share"] or 0) / all_meals if all_meals else 0
        food = sum(float(rate[c] or 0) for c in MEALS)
        days_in_month = pd.Period(month).days_in_month
        st.markdown("**Cost sheet (automatic)**")
        fixed = sum(float(rate[k] or 0) for k in ("rent", "staff_salary", "others"))
        r0 = st.columns(3)
        r0[0].metric("Total monthly fixed cost", f"{fixed:,.2f}")
        r0[1].metric("Monthly cost per room", f"{fixed / float(rate['rooms'] or 1):,.2f}")
        r0[2].metric("Transport (Buyer/QC share)", f"{float(rate['transport'] or 0) * float(rate['share'] or 0):,.2f}")
        r1 = st.columns(4)
        r1[0].metric("Room rate per day", f"{room_rate_of(rate):,.2f}")
        r1[1].metric("Cook cost per meal", f"{cook:,.2f}")
        r1[2].metric("Transport per meal", f"{move:,.2f}")
        r1[3].metric("Full day all-in", f"{food + 4 * (cook + move):,.2f}")
        r2 = st.columns(4)
        r2[0].metric("Full day food only", f"{food:,.2f}")
        r2[1].metric("Avg meals per day", f"{all_meals / days_in_month:,.1f}")
        r2[2].metric("Cook cost per day", f"{float(rate['cook_salary'] or 0) / days_in_month:,.2f}")
        r2[3].metric("Transport per day", f"{float(rate['transport'] or 0) * float(rate['share'] or 0) / days_in_month:,.2f}")
        st.caption("Full day all-in = 4 meals of food + 4 x (cook + transport per meal).")
        total = t.sum(numeric_only=True).to_dict()
        t = pd.concat([t, pd.DataFrame([{"Buyer / Brand / Dept": "TOTAL", **total}])], ignore_index=True)
        st.dataframe(t.round(2), hide_index=True)
        rates = pd.DataFrame({"Item": list(RATE.values()), "Value": [saved[0][k] for k in RATE]})
        sheets = {"Cost": rates, "Stay & meal": s.rename(columns={**STAY, "room_days": "Days", "room_cost": "Room Cost (BDT)"}),
                  "Brand meal": m.rename(columns={**MEAL, "total_meals": "Total Meals", "food_cost": "Food Cost (BDT)"}),
                  "Summary": t}
        st.download_button("Download Excel", excel(sheets), f"Guest_cost_{month}.xlsx", use_container_width=True)

    def import_page():
        st.subheader("Import guest Excel")
        month = month_pick()
        file = st.file_uploader("Excel file", type="xlsx")
        if file and st.button("Import"):
            if any(of(t, month) for t in ["adm_guest_stay", "adm_brand_meal", "adm_month_rate"]):
                st.error("This month already has data, so nothing was imported.")
                return
            rate, stay, meals = read_excel(file)
            for b in sorted({r["brand"] for r in stay + meals if r["brand"]} - set(brands)):
                sb.table("adm_master").insert({"kind": "buyer", "name": b}).execute(); st.cache_data.clear()
            for table, rows in [("adm_guest_stay", stay), ("adm_brand_meal", meals)]:
                if rows:
                    sb.table(table).insert([{**r, "month": month} for r in rows]).execute(); st.cache_data.clear()
            sb.table("adm_month_rate").insert({**rate, "month": month}).execute()
            st.success(f"Imported {len(stay)} guest rows and {len(meals)} meal rows.")

    result = {"Guest Register": stay_page, "Daily Meals": guest_meals_page, "Monthly Register": register_page,
              "Brand Meals": meal_page}
    if role != "entry":
        result["Guest Summary"] = summary_page
    if role == "admin":
        result["Import Guest Excel"] = import_page
    return result

def logout_page():
    if st.button("Log out", type="primary"):
        sb.auth.sign_out({"scope": "local"})
        st.session_state.clear()
        st.session_state.logged_out = True
        st.rerun()

def page(title, fn, *args):
    slug = title.lower().replace(" ", "-")
    return st.Page(lambda: fn(*args), title=title, url_path=slug)

g = guest_pages(sb, role, fetch, names("buyer"))
can_edit = role != "viewer"
menu = {"Home": [page("Dashboard", dashboard_page)]}
menu["Guest"] = [page(n, g[n]) for n in ["Guest Register", "Daily Meals", "Monthly Register", "Guest Summary", "Import Guest Excel"] if n in g] + [page("Group Meals", g["Brand Meals"])]
vehicle = [page(f"{k} Vehicle", trip_page, k) for k in VTYPES] if can_edit else []
if can_edit:
    vehicle.append(page("Other Vehicle Cost", expense_page, ["Transport"]))
menu["Vehicle"] = vehicle + [page("Vehicle Cost Details", report_page, "Transport")]
food = [page("Groceries", groceries_page), page("Outside Food", outside_food_page)] if can_edit else []
if role == "admin":
    food.append(page("Food Staff Salary", food_salary_page))
menu["Food"] = food + [page("Food Report", food_report_page)]
if can_edit:
    menu["Other Cost"] = [page("Stay and Other Cost", expense_page, ["Accommodation", "Guest House", "Others"])]
menu["HOD Mess"] = [page("HOD List", hod_list_page)] + ([page("Daily Lunch", hod_meal_page), page("HOD Deposits", hod_payment_page)] if can_edit else []) + [page("HOD Mess Summary", hod_summary_page)]
menu["Reports"] = [page("All Reports", report_page), page("Food Cost Details", report_page, "Food")]
menu["Account"] = ([page("Setup", master_page)] if can_edit else []) + [page("Logout", logout_page)]
if role == "admin" and not st.session_state.get("sal_posted"):
    try:
        post_salaries()
    except Exception:
        pass  # salary table not created yet
    st.session_state.sal_posted = True
st.navigation(menu, position="top").run()
