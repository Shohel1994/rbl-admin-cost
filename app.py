import io, uuid
from datetime import date
import pandas as pd
import streamlit as st
from supabase import create_client

st.set_page_config(page_title="RBL Admin Cost", page_icon="🧾", layout="wide")
TYPES = ["Buyer", "QC", "Auditor", "Visitor", "GO Staff", "Office Staff", "Guest House Staff", "Driver", "Cook"]

# প্রতি ব্যবহারকারীর আলাদা client, যাতে লগইন মিশে না যায়
if "sb" not in st.session_state:
    st.session_state.sb = create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])
sb = st.session_state.sb

st.title("Renaissance Barind Ltd.")
st.caption("Ishwardi EPZ, Pakshi, Pabna | Admin Cost Tracking")

if "role" not in st.session_state:
    with st.form("login"):
        email = st.text_input("Email")
        pw = st.text_input("Password", type="password")
        if st.form_submit_button("লগইন", use_container_width=True):
            try:
                user = sb.auth.sign_in_with_password({"email": email, "password": pw}).user
                r = sb.table("adm_profiles").select("role").eq("id", user.id).execute().data
                if r:
                    st.session_state.role = r[0]["role"]
                    st.rerun()
                st.error("এই অ্যাপে আপনার অনুমতি নেই।")
            except Exception as e:
                st.error(f"লগইন হয়নি: {e}")
    st.stop()
role = st.session_state.role

def fetch(table, cols="*"):
    rows, start = [], 0
    while True:  # Supabase একবারে সীমিত row দেয়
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
    """টাকা সমান ভাগ; km ও লিটার শুধু প্রথম row-তে থাকে"""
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
    d = st.date_input("তারিখ", date.today())
    buyer = st.selectbox("বায়ার", names("buyer"), index=None)
    visit = st.selectbox("ভিজিট / শিপমেন্ট", names("visit"), index=None)
    purpose = st.text_input("উদ্দেশ্য *")
    return {"date": d.isoformat(), "buyer": buyer, "visit": visit, "purpose": purpose.strip()}

def expense_page():
    with st.form("exp", clear_on_submit=True):
        cat = st.selectbox("খাত *", list(cat_map), index=None)
        base = common()
        people = st.multiselect("কার জন্য (একাধিক হলে টাকা সমান ভাগ হবে)", names("person"))
        amount = st.number_input("মোট টাকা *", min_value=0.0, step=50.0)
        voucher = st.text_input("ভাউচার নম্বর")
        paid_by = st.text_input("কে খরচ করেছে")
        note = st.text_area("মন্তব্য")
        photo = st.file_uploader("ভাউচারের ছবি", type=["jpg", "jpeg", "png", "pdf"])
        if st.form_submit_button("সেভ করুন", use_container_width=True):
            if not (cat and base["purpose"] and amount > 0):
                st.error("খাত, উদ্দেশ্য ও টাকা দিন। (ভুল হলে আবার পূরণ করতে হবে)")
                return
            path = None
            if photo:
                path = f"{uuid.uuid4()}.{photo.name.rsplit('.', 1)[-1]}"
                sb.storage.from_("adm-vouchers").upload(path, photo.getvalue(), {"content-type": photo.type})
            base.update(category_id=cat_map[cat], voucher=voucher, paid_by=paid_by, note=note, receipt_path=path)
            sb.table("adm_expenses").insert(split(base, amount, people)).execute()
            st.success("সেভ হয়েছে")

def trip_page():
    with st.form("trip", clear_on_submit=True):
        base = common()
        vehicle = st.selectbox("গাড়ি *", names("vehicle"), index=None)
        driver = st.selectbox("ড্রাইভার", [n for n in names("person") if ptype[n] == "Driver"], index=None)
        route = st.text_input("রুট (কোথা থেকে কোথায়)")
        people = st.multiselect("যাত্রী (খরচ সমান ভাগ হবে)", names("person"))
        start = st.number_input("শুরুর কিমি", min_value=0.0)
        end = st.number_input("শেষের কিমি", min_value=0.0)
        litres = st.number_input("ফুয়েল (লিটার)", min_value=0.0)
        costs = {s: st.number_input(f"{s} (টাকা)", min_value=0.0, step=50.0)
                 for s in ["Fuel", "Driver OT", "Vehicle Rent", "Toll/Parking"]}
        if st.form_submit_button("ট্রিপ সেভ করুন", use_container_width=True):
            if not (vehicle and base["purpose"]) or end < start:
                st.error("গাড়ি, উদ্দেশ্য ও সঠিক কিমি দিন।")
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
            st.success(f"সেভ হয়েছে। দূরত্ব {end - start:,.0f} কিমি")

def report_page():
    data = fetch("adm_expenses", "*, adm_categories(khat,sub)")
    if not data:
        st.info("এখনো কোনো খরচ নেই।")
        return
    df = pd.DataFrame(data)
    df["khat"] = df.adm_categories.str["khat"]
    df["sub"] = df.adm_categories.str["sub"]
    df["date"] = pd.to_datetime(df.date)
    df = df.drop(columns=["adm_categories", "category_id", "created_by", "is_salary"])
    with st.expander("ফিল্টার", expanded=True):
        a, b = st.columns(2)
        d1 = a.date_input("থেকে", date.today().replace(day=1))
        d2 = b.date_input("পর্যন্ত", date.today())
        df = df[df.date.between(pd.Timestamp(d1), pd.Timestamp(d2))]
        labels = {"buyer": "বায়ার", "person": "ব্যক্তি", "person_type": "ব্যক্তির ধরন", "khat": "খাত",
                  "sub": "উপখাত", "purpose": "উদ্দেশ্য", "vehicle": "গাড়ি", "visit": "ভিজিট"}
        for col, label in labels.items():
            pick = st.multiselect(label, sorted(df[col].dropna().unique()))
            if pick:
                df = df[df[col].isin(pick)]
    km = (df.end_km.astype(float) - df.start_km.astype(float)).sum()
    litres = df.litres.astype(float).sum()
    a, b, c = st.columns(3)
    a.metric("মোট খরচ (৳)", f"{df.amount.sum():,.2f}")
    b.metric("মোট কিমি", f"{km:,.0f}")
    c.metric("কিমি/লিটার", f"{km / litres:.1f}" if litres else "-")

    df = df.assign(month=df.date.dt.strftime("%Y-%m"), date=df.date.dt.date).fillna(
        {k: "(নেই)" for k in ["buyer", "person", "vehicle", "purpose"]})
    views = {"Buyer": ["buyer", "purpose"], "Person": ["person", "purpose"], "Category": ["khat", "sub"],
             "Vehicle": ["vehicle", "sub"], "Month": ["month", "khat"]}
    sums = {n: df.groupby(g, as_index=False).amount.sum() for n, g in views.items()}
    for tab, (n, t) in zip(st.tabs(list(sums)), sums.items()):
        tab.dataframe(t, hide_index=True, use_container_width=True)
        if n != "Vehicle":
            tab.bar_chart(t.groupby(t.columns[0]).amount.sum())
    st.subheader("বিস্তারিত")
    st.dataframe(df, hide_index=True, use_container_width=True)

    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as xl:
        for n, t in {"Details": df, **sums}.items():
            t.to_excel(xl, sheet_name=n, index=False)
    st.download_button("Excel ডাউনলোড", out.getvalue(), "admin_cost.xlsx", use_container_width=True)

    with st.expander("ভাউচার দেখা / এন্ট্রি মোছা"):
        rid = st.selectbox("এন্ট্রি ID", df.id, index=None)
        if rid:
            path = df.loc[df.id == rid, "receipt_path"].iloc[0]
            if path and role != "entry":
                url = sb.storage.from_("adm-vouchers").create_signed_url(path, 300)["signedURL"]
                st.link_button("ভাউচার খুলুন", url)
            if role == "admin" and st.checkbox(f"#{rid} মুছতে চাই") and st.button("মুছুন"):
                sb.table("adm_expenses").delete().eq("id", int(rid)).execute()
                st.rerun()

def master_page():
    kinds = {"বায়ার": "buyer", "ব্যক্তি": "person", "গাড়ি": "vehicle", "ভিজিট / শিপমেন্ট": "visit"}
    if role == "admin":
        kinds["খাত"] = "cat"
    kind = kinds[st.selectbox("কী যোগ করবেন", list(kinds))]
    with st.form("m", clear_on_submit=True):
        if kind == "cat":
            khat, sub = st.text_input("খাত"), st.text_input("উপখাত")
            salary = st.checkbox("এটি বেতন")
            row, table = {"khat": khat.strip(), "sub": sub.strip(), "is_salary": salary}, "adm_categories"
            ok = khat.strip() and sub.strip()
        else:
            name = st.text_input("নাম")
            typ = st.selectbox("ধরন", TYPES) if kind == "person" else None
            row, table = {"kind": kind, "name": name.strip(), "type": typ}, "adm_master"
            ok = name.strip()
        if st.form_submit_button("যোগ করুন") and ok:
            try:
                sb.table(table).insert(row).execute()
                st.success("যোগ হয়েছে")
            except Exception as e:
                st.error(f"যোগ হয়নি (আগে থেকে থাকতে পারে): {e}")

pages = {"রিপোর্ট": report_page}
if role != "viewer":
    pages = {"খরচ এন্ট্রি": expense_page, "গাড়ির ট্রিপ": trip_page, **pages, "সেটআপ": master_page}
page = st.sidebar.radio("মেনু", list(pages))
if st.sidebar.button("লগআউট"):
    sb.auth.sign_out()
    st.session_state.clear()
    st.rerun()
pages[page]()
