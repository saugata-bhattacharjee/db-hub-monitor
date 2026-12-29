"""Start the app with:  streamlit run app.py"""
import streamlit as st

from views import ui

st.set_page_config(page_title="Verspätungsradar", page_icon=":material/train:", layout="wide")
ui.style()

pages = {
    "": [st.Page("views/overview.py", title="Overview", icon=":material/hub:", default=True)],
    "For travellers": [st.Page("views/trip.py", title="Plan a trip", icon=":material/directions_walk:")],
    "For operations": [
        st.Page("views/stations.py", title="Stations", icon=":material/location_on:"),
        st.Page("views/origins.py", title="Where delay starts", icon=":material/route:"),
        st.Page("views/whatif.py", title="What if", icon=":material/tune:")],
    "Behind the numbers": [
        st.Page("views/ask.py", title="Ask the data", icon=":material/forum:"),
        st.Page("views/trust.py", title="Data and definitions", icon=":material/fact_check:")],
}
page = st.navigation(pages)
ui.sidebar()
page.run()
ui.footer()
