import io, json, uuid
from datetime import date
import pandas as pd
import streamlit as st
from supabase import create_client
from streamlit_js_eval import streamlit_js_eval

st.set_page_config(page_title="RBL Admin Cost", page_icon="🧾", layout="wide")
TYPES = ["Buyer", "QC", "Auditor", "Visitor", "GO Staff", "Office Staff", "Guest House Staff", "Driver", "Cook"]

# one client per user so logins never mix
if "sb" not in st.session_state:
    st.session_state.sb = create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])
sb = st.session_state.sb

st.title("Renaissance Barind Ltd.")
st.caption("Ishwardi EPZ, Pakshi, Pabna | Admin Cost Tracking")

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

master, cats = fetch("adm_master"), fetch("adm_categories")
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

def common():
    d = st.date_input("Date", date.today())
    buyer = st.selectbox("Buyer", names("buyer"), index=None)
    visit = st.selectbox("Visit / Shipment", names("visit"), index=None)
    purpose = st.text_input("Purpose *")
    return {"date": d.isoformat(), "buyer": buyer, "visit": visit, "purpose": purpose.strip()}

def expense_page():
    with st.form("exp", clear_on_submit=True):
        cat = st.selectbox("Category *", list(cat_map), index=None)
        base = common()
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

def trip_page():
    with st.form("trip", clear_on_submit=True):
        base = common()
        vehicle = st.selectbox("Vehicle *", names("vehicle"), index=None)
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

def report_page():
    data = fetch("adm_expenses", "*, adm_categories(khat,sub)")
    if not data:
        st.info("No expenses yet.")
        return
    df = pd.DataFrame(data)
    df["khat"] = df.adm_categories.str["khat"]
    df["sub"] = df.adm_categories.str["sub"]
    df["date"] = pd.to_datetime(df.date)
    df = df.drop(columns=["adm_categories", "category_id", "created_by", "is_salary"])
    with st.expander("Filters", expanded=True):
        a, b = st.columns(2)
        d1 = a.date_input("From", date.today().replace(day=1))
        d2 = b.date_input("To", date.today())
        df = df[df.date.between(pd.Timestamp(d1), pd.Timestamp(d2))]
        labels = {"buyer": "Buyer", "person": "Person", "person_type": "Person type", "khat": "Category",
                  "sub": "Sub-category", "purpose": "Purpose", "vehicle": "Vehicle", "visit": "Visit"}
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
    sums = {n: df.groupby(g, as_index=False).amount.sum() for n, g in views.items()}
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
            typ = st.selectbox("Type", TYPES) if kind == "person" else None
            row, table = {"kind": kind, "name": name.strip(), "type": typ}, "adm_master"
            ok = name.strip()
        if st.form_submit_button("Add") and ok:
            try:
                sb.table(table).insert(row).execute()
                st.success("Added")
            except Exception as e:
                st.error(f"Not added (it may already exist): {e}")

pages = {"Report": report_page}
if role != "viewer":
    pages = {"Expense Entry": expense_page, "Vehicle Trip": trip_page, **pages, "Setup": master_page}
page = st.sidebar.radio("Menu", list(pages))
if st.sidebar.button("Logout"):
    sb.auth.sign_out({"scope": "local"})
    st.session_state.clear()
    st.session_state.logged_out = True
    st.rerun()
pages[page]()
