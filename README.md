# Explore America’s Natural Wonders with ParkFinder! 

## Objective

Our ParkFinder application will provide a unique and engaging way for visitors to explore the National parks and their campgrounds. By creating interactive maps and data visualizations, users can gain insights into visitor information for each national park. This project will serve as a valuable resource for anyone interested in exploring the natural and cultural wonders of the United States, all in one convenient location!

- Topic: America's National Parks and Campgrounds
- Motivation: To build an interactive map application that serves as a starting place for visiting America's national parks and campgrounds
- Target Audience: Campers, Hikers, Teachers, Students, Researchers, Explorers of all kinds
- Value Proposition: This application will provide instant access to national park locations, info, and service alerts to help plan your next big adventure!

## Data

- National Park Service: https://www.nps.gov/subjects/developer/api-documentation.htm#/
- APIs: Parks, Campgrounds, Alerts

## Pipeline / Software

- Get Data: APIs - Parks, Alerts, Campgrounds
- ETL: Data - Manipulate, Clean, Merge, write in SQLite Database
- Flask App: Routes - Index, Data page
- HTML:
  -  CSS: Bootstrap Class Jumbotron 
  -  JS: Leaflet

## Challenges

- Getting familiar with dataset
- Mostly textual data, not much numerical data
- Determining best way to visualize data
- Events dataset returned segmented results
- Optimizing map functionality:
  - JS papa.parse difficult to utilize 
  - Converting CSV into GeoJson object
  - Anchoring Legend on the map

## Next Steps

- Enhance Data: add events, operating hours, entrance fees, weather forecasts, pictures, news releases
- Optimize Functionality: auto-zoom to location after selecting park in dropdown menu, maps marker group for NPS passport stamp locations.

## Running it

```bash
pip install -r requirements.txt
cp .env.example .env            # then paste your free NPS API key into .env
set -a; . ./.env; set +a        # or set NPS_API_KEY in your host's dashboard
python app.py                   # http://localhost:5000
pytest -q                       # run the tests
```

- **With `NPS_API_KEY` set:** parks, campgrounds and alerts come live from the NPS API (cached: parks and campgrounds 24h, alerts 15 min).
- **Without a key, or if the API is down:** the app falls back to the April 2023 CSV snapshot in `statics/data/` and shows a clear "out of date" banner.

API endpoints: `/api/parks`, `/api/campgrounds`, `/api/alerts?parkCode=yose`, `/healthz`.

### Deploying
[Deploy to Render](https://render.com/deploy?repo=https://github.com/MSBen14/Park-Finder-Project-3/tree/claude/practical-turing-hrl9oi) (uses `render.yaml`), or set it up by hand:

Any Python host works (Render, Railway, Fly.io, Heroku). Start command: `gunicorn app:app --workers 1 --threads 8` (see `Procfile`). Set `NPS_API_KEY` as an environment variable in the host's dashboard; never commit it.

### Partner links (commissions)
Park pages (`/parks/zion/zion-national-park`) show partner cards. Each card stays hidden until its ID is set in the host's dashboard:

| Variable | Partner | Where to get it |
|---|---|---|
| `STAY22_AID` | Hotels and cabins (Stay22) | Stay22 Hub |
| `VIATOR_PID` | Guided tours (Viator) | Viator Partner Program |
| `AMAZON_TAG` | Maps and guidebooks (Amazon) | Amazon Associates |
| `RV_AFFILIATE_URL` | RV rental (any network) | The full tracking link the network gives you |

Set `SITE_URL` to your public address too, then submit `/sitemap.xml` in Google Search Console. The park code is sent to Stay22 and Viator as the campaign, so their dashboards show which parks earn. After setting an ID, click each link once and check that the click shows up in the partner's dashboard.

### Ratings, insights and amenities
- **Ratings:** set `GOOGLE_PLACES_KEY` to show Google Maps ratings on park pages. Google bills lookups past a monthly free allowance. `RATINGS_DAILY_LIMIT` (default 30) caps them, but resets when the app restarts, so set a daily quota in the Google Cloud console too. Restrict the key to "Places API (New)". Without a key, pages link to Google Maps reviews.
- **Insights:** edit the notes for each national park in `insights.py`. Camping comparisons are calculated in `camping.py`.
- **Amenities and campground details:** live NPS data only, so they need `NPS_API_KEY`.

### Secrets
`config.py` and `.env` are git-ignored. The notebook reads keys from `config.py`; copy `config.example.py` to create it.

## ParkFinder

<img width="685" alt="PF 1" src="https://user-images.githubusercontent.com/118948437/230540126-44e10f41-f4ce-454e-903b-789360873668.png">
<img width="854" alt="PF 2" src="https://user-images.githubusercontent.com/118948437/230540143-4337eece-203b-46e6-a6b7-e5a1eb26d9f6.png">
<img width="875" alt="PF 3" src="https://user-images.githubusercontent.com/118948437/230540151-537f26a8-df41-42a7-979e-0fc3d60a3510.png">



## Installable app and trip checklist

- `/install` explains how to install ParkFinder on iPhone, Android, Windows and Mac. `statics/js/sw.js`
  keeps opened pages readable offline, and `statics/js/app.js` labels saved copies with their age.
- `essentials.py` builds the "Before you go" checklist from the NPS `feespasses`, `parkinglots` and
  amenities data. Anything NPS doesn't mention is shown as "Not listed", never as "No".

## Trip guides

`guides.py` compares all national parks from live NPS data (`/guides`). They return 503 instead of
publishing the 2023 snapshot. Set `GOOGLE_SITE_VERIFICATION` to the code from Google Search Console's
"HTML tag" option to prove you own the site.

`activities.py` groups each park's activities and lists the specific hikes and other things to do that NPS describes.

## Design and naming

- `SITE_NAME` changes the site's name everywhere, including the installed app.
- `tools/fetch_photos.py` refreshes the park photos in `statics/photos` (NPS photos only, credits kept).
- Leaflet, its cluster plugin and the National Park font are served from this repository; licences sit beside them.
- `gunicorn.conf.py` loads park data when the server starts, so the first visitor doesn't wait for it.
