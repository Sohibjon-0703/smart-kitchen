"""Smart Kitchen Safety Monitor - Streamlit dashboard with a Supabase backend.

Pages: live dashboard, remote control (incl. voice commands), history and analysis.
Secrets needed (.streamlit/secrets.toml or Streamlit Cloud secrets): SUPABASE_URL, SUPABASE_KEY
"""

import hashlib
import io
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from supabase import create_client

st.set_page_config(page_title="Smart Kitchen Safety", page_icon="🔥", layout="wide")

SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]
LOCAL_TZ = ZoneInfo("Asia/Tashkent")
REFRESH_EVERY = "5s"
OFFLINE_AFTER_SECONDS = 60


# ---------------------------------------------------------------- Supabase

def client():
    """One Supabase client per browser session, so each user keeps their own login."""
    if "sb" not in st.session_state:
        st.session_state.sb = create_client(SUPABASE_URL, SUPABASE_KEY)
    return st.session_state.sb


def latest_reading():
    rows = client().table("readings").select("*").order("created_at", desc=True).limit(1).execute().data
    return rows[0] if rows else None


def latest_alert():
    rows = client().table("alerts").select("*").order("created_at", desc=True).limit(1).execute().data
    return rows[0] if rows else None


def fetch_since(table, hours):
    """All rows of a table from the last `hours` hours (pages through the 1000-row API limit)."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    rows, start, page = [], 0, 1000
    while True:
        batch = (
            client().table(table).select("*").gte("created_at", since)
            .order("created_at").range(start, start + page - 1).execute().data
        )
        rows.extend(batch)
        if len(batch) < page:
            break
        start += page
    df = pd.DataFrame(rows)
    if not df.empty:
        df["time"] = pd.to_datetime(df["created_at"], utc=True).dt.tz_convert(LOCAL_TZ)
    return df


def get_commands():
    return client().table("commands").select("*").eq("id", 1).single().execute().data


def update_commands(**fields):
    fields["updated_at"] = datetime.now(timezone.utc).isoformat()
    client().table("commands").update(fields).eq("id", 1).execute()


# ---------------------------------------------------------------- Voice

def speak(text):
    """Text-to-speech: turn text into an MP3 with gTTS and play it in the browser."""
    from gtts import gTTS

    buf = io.BytesIO()
    gTTS(text=text, lang="en").write_to_fp(buf)
    st.audio(buf.getvalue(), format="audio/mp3", autoplay=True)


def transcribe(audio_file):
    """Speech-to-text with the SpeechRecognition library (Google Web Speech API)."""
    import speech_recognition as sr

    recognizer = sr.Recognizer()
    with sr.AudioFile(audio_file) as source:
        audio = recognizer.record(source)
    return recognizer.recognize_google(audio).lower()


def status_sentence(r):
    """Short spoken summary of a reading."""
    parts = [f"The kitchen is {(r.get('status') or 'safe').lower()}."]
    if r.get("temperature") is not None:
        parts.append(f"Temperature {r['temperature']:.0f} degrees.")
    if r.get("humidity") is not None:
        parts.append(f"Humidity {r['humidity']:.0f} percent.")
    return " ".join(parts)


def run_voice_command(text):
    """Map a spoken sentence to a command. Returns a confirmation sentence."""
    if "message" in text:
        msg = text.split("message", 1)[1].strip().upper()[:16]
        update_commands(lcd_message=msg)
        return f"Showing '{msg}' on the kitchen display."
    if "clear" in text and ("display" in text or "screen" in text or "lcd" in text):
        update_commands(lcd_message="")
        return "Display message cleared."
    if ("buzzer" in text or "alarm" in text) and ("off" in text or "stop" in text or "silence" in text):
        update_commands(buzzer=False)
        return "Buzzer turned off."
    if ("buzzer" in text or "alarm" in text) and "on" in text.split():
        update_commands(buzzer=True)
        return "Buzzer turned on."
    if "manual" in text:
        update_commands(mode="manual")
        return "Manual mode on. The website now controls the buzzer."
    if "auto" in text:
        update_commands(mode="auto")
        return "Automatic mode on. The system reacts to the sensors."
    if "status" in text or "temperature" in text:
        r = latest_reading()
        return status_sentence(r) if r else "There are no readings yet."
    return ""


# ---------------------------------------------------------------- Login

def login_page():
    st.title("🔥 Smart Kitchen Safety Monitor")
    st.write("Log in to monitor and control your kitchen.")
    with st.form("login"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in", type="primary")
    if submitted:
        try:
            res = client().auth.sign_in_with_password({"email": email, "password": password})
            client().postgrest.auth(res.session.access_token)
            st.session_state.user = res.user.email
            st.rerun()
        except Exception:
            st.error("Login failed. Check your email and password.")


def sidebar():
    with st.sidebar:
        st.write(f"Logged in as **{st.session_state.user}**")
        st.toggle("Spoken alerts", key="voice_alerts",
                  help="Reads new alerts aloud. Click anywhere on the page once so the browser allows sound.")
        if st.button("Log out"):
            try:
                client().auth.sign_out()
            except Exception:
                pass
            st.session_state.clear()
            st.rerun()


# ---------------------------------------------------------------- Pages

@st.fragment(run_every=REFRESH_EVERY)
def live_panel():
    reading = latest_reading()
    if reading is None:
        st.info("No readings yet. Power on the NodeMCU and check its Wi-Fi and Supabase settings.")
        return

    ts = pd.to_datetime(reading["created_at"], utc=True)
    age = (datetime.now(timezone.utc) - ts.to_pydatetime()).total_seconds()
    status = reading.get("status") or "SAFE"

    if status == "DANGER":
        st.error("🔥 DANGER: flame detected in the kitchen!")
    elif status == "WARNING":
        st.warning("⚠️ WARNING: high temperature or unusual light")
    else:
        st.success("✅ SAFE: everything looks normal")

    c1, c2, c3, c4, c5 = st.columns(5)
    temp = reading.get("temperature")
    hum = reading.get("humidity")
    c1.metric("Temperature", f"{temp:.1f} °C" if temp is not None else "–")
    c2.metric("Humidity", f"{hum:.0f} %" if hum is not None else "–")
    c3.metric("Light level", reading.get("light", "–"))
    c4.metric("Flame", "DETECTED" if reading.get("flame") else "None")
    c5.metric("Window", "Open" if reading.get("window_open") else "Closed")

    local_time = ts.tz_convert(LOCAL_TZ).strftime("%d %b %Y, %H:%M:%S")
    if age > OFFLINE_AFTER_SECONDS:
        st.caption(f"⚠️ Device may be offline. Last reading: {local_time} ({int(age)} s ago)")
    else:
        st.caption(f"Last reading: {local_time}. Updates every few seconds.")

    # New alert -> toast + optional spoken alert
    alert = latest_alert()
    if alert:
        if "last_alert_id" not in st.session_state:
            st.session_state.last_alert_id = alert["id"]  # don't announce old alerts on first load
        elif alert["id"] != st.session_state.last_alert_id:
            st.session_state.last_alert_id = alert["id"]
            st.toast(alert["message"], icon="🚨")
            if st.session_state.get("voice_alerts"):
                speak(alert["message"])


def dashboard_page():
    st.subheader("Live kitchen status")
    live_panel()
    if st.button("🔊 Read the status aloud"):
        r = latest_reading()
        speak(status_sentence(r) if r else "There are no readings yet.")


def control_page():
    cmd = get_commands()

    st.subheader("Mode")
    mode = st.radio(
        "How should the system behave?",
        ["auto", "manual"],
        index=0 if cmd["mode"] == "auto" else 1,
        format_func=lambda m: "Automatic: react to sensors" if m == "auto" else "Manual: I control the buzzer",
        horizontal=True,
    )
    if mode != cmd["mode"]:
        update_commands(mode=mode)
        st.toast(f"Mode set to {mode}")

    st.subheader("Buzzer")
    b1, b2, b3 = st.columns([1, 1, 3])
    if b1.button("Buzzer ON", type="primary", width="stretch"):
        update_commands(buzzer=True)
        st.toast("Buzzer ON sent")
    if b2.button("Buzzer OFF", width="stretch"):
        update_commands(buzzer=False)
        st.toast("Buzzer OFF sent")
    b3.caption("In automatic mode, Buzzer ON is an alarm test. In manual mode it switches the alarm itself.")

    st.subheader("Kitchen display (LCD)")
    with st.form("lcd"):
        msg = st.text_input("Message (max 16 characters)", value=cmd["lcd_message"], max_chars=16)
        s1, s2 = st.columns(2)
        send = s1.form_submit_button("Send to display", type="primary", width="stretch")
        clear = s2.form_submit_button("Clear display message", width="stretch")
    if send:
        update_commands(lcd_message=msg.strip())
        st.toast("Message sent")
    if clear:
        update_commands(lcd_message="")
        st.toast("Message cleared")

    st.subheader("🎙️ Voice commands")
    st.caption("Try: “buzzer on”, “buzzer off”, “manual mode”, “auto mode”, "
               "“message check the stove”, “clear display”, “status”.")
    audio = st.audio_input("Record a command")
    if audio is not None:
        digest = hashlib.md5(audio.getvalue()).hexdigest()
        if st.session_state.get("last_voice") != digest:  # run each recording only once
            st.session_state.last_voice = digest
            try:
                text = transcribe(audio)
            except Exception:
                st.warning("Sorry, I couldn't understand that. Please try again.")
            else:
                st.write(f"You said: **{text}**")
                reply = run_voice_command(text)
                if reply:
                    st.success(reply)
                    speak(reply)
                else:
                    st.info("No matching command.")


def history_page():
    hours = st.selectbox(
        "Period",
        [1, 6, 24, 72, 168],
        index=2,
        format_func=lambda h: {1: "Last hour", 6: "Last 6 hours", 24: "Last 24 hours",
                               72: "Last 3 days", 168: "Last 7 days"}[h],
    )
    df = fetch_since("readings", hours)
    alerts = fetch_since("alerts", hours)

    if df.empty:
        st.info("No readings in this period yet.")
        return

    chart_df = df.set_index("time")
    st.subheader("Temperature and humidity")
    st.line_chart(chart_df[["temperature", "humidity"]])
    st.subheader("Light level")
    st.line_chart(chart_df[["light"]])

    st.subheader("Analysis")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Average temperature", f"{df['temperature'].mean():.1f} °C")
    m2.metric("Max temperature", f"{df['temperature'].max():.1f} °C")
    m3.metric("Average humidity", f"{df['humidity'].mean():.0f} %")
    m4.metric("Readings", len(df))

    share = (df["status"].value_counts(normalize=True) * 100).reindex(["SAFE", "WARNING", "DANGER"]).fillna(0)
    a1, a2, a3 = st.columns(3)
    a1.metric("Time SAFE", f"{share['SAFE']:.1f} %")
    a2.metric("Time in WARNING", f"{share['WARNING']:.1f} %")
    a3.metric("Time in DANGER", f"{share['DANGER']:.1f} %")

    window_open_share = df["window_open"].mean() * 100 if "window_open" in df else 0
    flame_readings = int(df["flame"].sum()) if "flame" in df else 0
    st.write(
        f"- The window was open in **{window_open_share:.0f} %** of readings.\n"
        f"- A flame was detected in **{flame_readings}** readings.\n"
        f"- Temperature ranged from **{df['temperature'].min():.1f}** to **{df['temperature'].max():.1f} °C**."
    )

    st.subheader("Alerts")
    if alerts.empty:
        st.write("No alerts in this period. 🎉")
    else:
        alerts["day"] = alerts["time"].dt.strftime("%Y-%m-%d")
        per_day = alerts.pivot_table(index="day", columns="type", values="id", aggfunc="count", fill_value=0)
        st.bar_chart(per_day)
        latest = alerts.sort_values("time", ascending=False).head(20)
        st.dataframe(
            latest.assign(time=latest["time"].dt.strftime("%d %b %H:%M:%S"))[["time", "type", "message"]],
            hide_index=True,
            width="stretch",
        )

    st.download_button(
        "Download readings (CSV)",
        df.drop(columns=["time"]).to_csv(index=False).encode(),
        file_name="kitchen_readings.csv",
        mime="text/csv",
    )


# ---------------------------------------------------------------- App

if "user" not in st.session_state:
    login_page()
else:
    sidebar()
    st.title("🔥 Smart Kitchen Safety Monitor")
    tab_live, tab_control, tab_history = st.tabs(["Dashboard", "Remote control", "History & analysis"])
    with tab_live:
        dashboard_page()
    with tab_control:
        control_page()
    with tab_history:
        history_page()
