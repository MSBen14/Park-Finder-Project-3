# Used only by the Parks_v4.ipynb notebook. Copy to config.py (git-ignored)
# and fill in your own keys. Never commit config.py.
import os

weather_key = os.environ.get("OPENWEATHER_API_KEY", "")
geoapify_key = os.environ.get("GEOAPIFY_API_KEY", "")
api_key = os.environ.get("NPS_API_KEY", "")
