# Smart Kitchen Safety Monitor

NodeMCU (ESP8266) + Supabase + Streamlit.

## 1. Supabase
1. Supabase → SQL Editor → New query → paste `supabase_setup.sql` → Run.
2. Authentication → Users → Add user (your email + password for the website login).
3. Project Settings → API: copy the **Project URL** and the **anon / publishable key**.

## 2. NodeMCU
1. Library Manager: install **ArduinoJson** (v7). LiquidCrystal I2C and DHT sensor library are already installed.
2. Open `kitchen_safety/kitchen_safety.ino`, fill in Wi-Fi name/password (2.4 GHz), Supabase URL and key.
3. Check `FLAME_DETECTED_VALUE` / `MAGNET_NEAR_VALUE` (LOW or HIGH) against your earlier tests.
4. Upload, open Serial Monitor at 9600: you should see readings and "Reading uploaded".

## 3. Streamlit (local test)
```
cd streamlit_app
pip install -r requirements.txt
copy .streamlit/secrets.toml.example to .streamlit/secrets.toml and fill it in
streamlit run app.py
```

## 4. Publish (Streamlit Community Cloud)
1. Push the `streamlit_app` folder to a GitHub repository (do NOT commit `secrets.toml`).
2. share.streamlit.io → New app → pick the repo and `app.py`.
3. App settings → Secrets → paste the two lines from `secrets.toml.example` with your values.

## Pins
| Part | Pin |
|---|---|
| DHT11 | D4 |
| Light sensor | A0 |
| Flame sensor DO | D6 |
| Reed switch DO | D5 |
| Passive buzzer | D8 |
| LCD SDA / SCL | D2 / D1 |
