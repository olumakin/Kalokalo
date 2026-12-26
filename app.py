"""
DVPE entry point (Streamlit):

    streamlit run app.py

Builds the page menu. Admin-only pages (Model Diagnostics, Backtest,
Ledger) are listed only for a signed-in admin; each page still calls
require_admin() itself, so a direct URL is refused too. The public
Matchday page lives in views/matchday.py.
"""
from __future__ import annotations

import streamlit as st

from src.webapp.auth import is_admin

pages = [st.Page("views/matchday.py", title="Matchday", icon="⚽", default=True)]
if is_admin():
    pages += [
        st.Page("pages/1_Model_Diagnostics.py", title="Model diagnostics", icon="📊"),
        st.Page("pages/2_Backtest.py", title="Backtest", icon="🧪"),
        st.Page("pages/3_Ledger.py", title="Ledger", icon="📒"),
    ]
pages.append(st.Page("pages/4_Terms.py", title="Terms", icon="📄"))

st.navigation(pages).run()
