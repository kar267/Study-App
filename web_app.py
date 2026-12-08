import tempfile
from pathlib import Path
import streamlit as st
from supabase import Client, create_client

from study_planner import extract_text_from_file, generate_plan, parse_notes_into_topics

st.set_page_config(page_title="Exam Revision App — Cloud Account", layout="wide")


@st.cache_resource
def get_supabase() -> Client:
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])


supabase = get_supabase()


def _authed_client(access_token: str) -> Client:
    # Create a request-scoped client with the user's JWT so RLS checks auth.uid()
    client = create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])
    client.postgrest.auth(access_token)
    return client


def load_user_state(user_id: str, access_token: str) -> dict:
    db = _authed_client(access_token)
    res = (
        db.table("user_study_plans")
        .select("state")
        .eq("user_id", user_id)
        .execute()
    )
    if res.data and isinstance(res.data[0].get("state"), dict):
        state = res.data[0]["state"]
        return {
            "settings": state.get("settings", {}),
            "plan": state.get("plan", []),
            "checks": state.get("checks", {}),
        }
    return {"settings": {}, "plan": [], "checks": {}}


def save_user_state(user_id: str, access_token: str, state: dict) -> None:
    db = _authed_client(access_token)
    db.table("user_study_plans").upsert(
        {
            "user_id": user_id,
            "state": state,
            "updated_at": "now()",
        },
        on_conflict="user_id",
    ).execute()


def read_uploaded_inputs(files, pasted_text: str) -> str:
    chunks: list[str] = []
    if pasted_text and pasted_text.strip():
        chunks.append(pasted_text.strip())

    for uf in files or []:
        suffix = Path(uf.name).suffix or ".txt"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(uf.getvalue())
            tmp_path = tmp.name
        try:
            chunks.append(extract_text_from_file(tmp_path))
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    return "\n\n".join(c for c in chunks if c and c.strip())


# --- 1. Sign Up / Log In Gate ---
if "auth_session" not in st.session_state:
    st.title("Exam Revision App — Account Sign In")
    st.caption("Sign in with your account to sync your study schedule, flashcards, and checklist progress across devices.")

    mode = st.radio("Account action", ["Log In", "Create Account"], horizontal=True)
    email = st.text_input("Email")
    password = st.text_input("Password", type="password")

    if st.button(mode, type="primary"):
        if not email.strip() or not password:
            st.warning("Enter both an email address and a password.")
        else:
            try:
                if mode == "Create Account":
                    auth_res = supabase.auth.sign_up(
                        {"email": email.strip(), "password": password}
                    )
                    if auth_res.session:
                        st.session_state["auth_session"] = auth_res.session
                        st.rerun()
                    else:
                        st.success("Account created! Check your email to confirm your address, then log in.")
                else:
                    auth_res = supabase.auth.sign_in_with_password(
                        {"email": email.strip(), "password": password}
                    )
                    st.session_state["auth_session"] = auth_res.session
                    st.rerun()
            except Exception as exc:
                st.error(f"Sign-in failed: {exc}")
    st.stop()


# --- 2. Authenticated Study Workspace ---
session = st.session_state["auth_session"]
user_id = session.user.id
access_token = session.access_token

if "user_state" not in st.session_state:
    try:
        st.session_state["user_state"] = load_user_state(user_id, access_token)
    except Exception as exc:
        st.error(f"Could not load saved progress from Supabase: {exc}")
        st.session_state["user_state"] = {"settings": {}, "plan": [], "checks": {}}

saved_state = st.session_state["user_state"]
saved_cfg = saved_state.get("settings", {})

with st.sidebar:
    st.markdown(f"Signed in as:\n**{session.user.email}**")
    if st.button("Log Out"):
        try:
            supabase.auth.sign_out()
        except Exception:
            pass
        for k in ("auth_session", "user_state"):
            st.session_state.pop(k, None)
        st.rerun()

    st.divider()
    st.header("Schedule Settings")
    study_days = st.slider(
        "Total days", 1, 21, int(saved_cfg.get("days", 7))
    )
    rest_every = st.slider(
        "Rest after every N study days (0 = none)", 0, 7, int(saved_cfg.get("rest_every", 3))
    )
    hours_per_day = st.slider(
        "Hours per study day", 0.5, 10.0, float(saved_cfg.get("hours_per_day", 4.0)), 0.5
    )

st.title("Interactive Exam Revision & Flashcard App")

col1, col2 = st.columns(2)
with col1:
    s1_name = st.text_input("Subject 1", saved_cfg.get("s1_name", "BI2023 Genetics"))
    s1_weak = st.slider("Subject 1 weakness (1–5)", 1, 5, int(saved_cfg.get("s1_weak", 4)), key="w1")
    s1_files = st.file_uploader(
        "Upload Subject 1 files (.pdf, .pptx, .md, .txt, .csv)",
        type=["pdf", "pptx", "md", "txt", "csv"],
        accept_multiple_files=True,
        key="f1",
    )
    s1_paste = st.text_area("Or paste Subject 1 notes", height=110, key="p1")

with col2:
    s2_name = st.text_input("Subject 2", saved_cfg.get("s2_name", "BI2020 Ecology"))
    s2_weak = st.slider("Subject 2 weakness (1–5)", 1, 5, int(saved_cfg.get("s2_weak", 5)), key="w2")
    s2_files = st.file_uploader(
        "Upload Subject 2 files (.pdf, .pptx, .md, .txt, .csv)",
        type=["pdf", "pptx", "md", "txt", "csv"],
        accept_multiple_files=True,
        key="f2",
    )
    s2_paste = st.text_area("Or paste Subject 2 notes", height=110, key="p2")

if st.button("Generate & Save Plan to Account", type="primary"):
    try:
        text1 = read_uploaded_inputs(s1_files, s1_paste)
        text2 = read_uploaded_inputs(s2_files, s2_paste)
        topics = []
        if text1.strip():
            topics.extend(parse_notes_into_topics(text1, s1_name.strip() or "Subject 1", s1_weak))
        if text2.strip():
            topics.extend(parse_notes_into_topics(text2, s2_name.strip() or "Subject 2", s2_weak))

        if not topics:
            st.warning("Upload at least one file or paste notes first.")
        else:
            new_plan = generate_plan(topics, study_days, rest_every, hours_per_day)
            new_state = {
                "settings": {
                    "s1_name": s1_name,
                    "s1_weak": s1_weak,
                    "s2_name": s2_name,
                    "s2_weak": s2_weak,
                    "days": study_days,
                    "rest_every": rest_every,
                    "hours_per_day": hours_per_day,
                },
                "plan": new_plan,
                "checks": {},
            }
            save_user_state(user_id, access_token, new_state)
            st.session_state["user_state"] = new_state
            st.success("Generated your plan and saved it to your account!")
            st.rerun()
    except Exception as exc:
        st.error(f"Could not generate or save plan: {exc}")

current_state = st.session_state["user_state"]
plan = current_state.get("plan", [])
checks = current_state.get("checks", {})
live_checks = dict(checks)

for entry in plan:
    with st.expander(
        f"Day {entry['day']} — {entry['type']} ({entry['allocated_minutes']} mins)",
        expanded=(entry["day"] == 1),
    ):
        for block in entry["blocks"]:
            if isinstance(block, str):
                st.info(block)
                continue

            st.subheader(f"{block['subject']}: {block['topic']} ({block['minutes']} mins)")

            for idx, item in enumerate(block["checklist"]):
                ckey = f"d{entry['day']}_{block['topic']}_{idx}"
                checked = st.checkbox(item, value=bool(checks.get(ckey, False)), key=ckey)
                live_checks[ckey] = checked

            st.markdown("**Flashcards**")
            for fc in block["flashcards"]:
                with st.expander(f"Card: {fc['front']}"):
                    st.write(fc["back"])

            st.markdown("**Practice Questions**")
            for pq in block["practice_questions"]:
                with st.expander(f"[{pq['type']}] {pq['question']}"):
                    st.write(pq["guide"])

if plan:
    if st.button("Save Checklist Progress to Account"):
        try:
            current_state["checks"] = live_checks
            save_user_state(user_id, access_token, current_state)
            st.session_state["user_state"] = current_state
            st.success("Checklist progress saved to your account!")
        except Exception as exc:
            st.error(f"Failed to save progress: {exc}")