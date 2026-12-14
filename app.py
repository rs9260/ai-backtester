"""AI Strategy Backtester - Streamlit UI (Phase 0: hello world)."""

import streamlit as st

st.set_page_config(page_title="AI Strategy Backtester", page_icon="📈", layout="wide")

st.title("📈 AI Strategy Backtester")
st.write("Hello world! If you can read this, Streamlit is working.")

# Check that the Gemini key is set up, WITHOUT ever showing the key itself.
if "GEMINI_API_KEY" in st.secrets and st.secrets["GEMINI_API_KEY"] not in ("", "paste-your-key-here"):
    st.success("Gemini API key found in secrets.toml ✅")
else:
    st.warning("Gemini API key not found yet. Add it to .streamlit/secrets.toml.")

st.caption("Educational only, not investment advice.")
