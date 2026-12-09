# Haʻikū Climate Calendar

Your Ambient Weather station, filed by Hawaiian moon night, season (Kau / Hoʻoilo) and El Niño / La Niña year. A GitHub job pulls the previous day every night at about 12:23 am HST and the website updates itself.

## One-time setup (about 15 minutes)

1. **Get your Ambient keys.** At ambientweather.net, go to Account → API Keys. Create an **API Key**, then an **Application Key**. Keep this tab open.
2. **Create a GitHub account** at github.com (free) if you don't have one.
3. **Create a repository.** Click **+ → New repository**, name it `climate-calendar`, choose **Public** (free GitHub Pages needs public), click **Create**.
4. **Upload these files.** On the new repo page, click **uploading an existing file**, then drag in everything from this folder: `docs`, `sync`, `.github`, `README.md`. Click **Commit changes**.
   - The `.github` folder is hidden on Mac. In Finder press **Cmd + Shift + .** to show it.
5. **Add your keys as secrets.** Repo **Settings → Secrets and variables → Actions → New repository secret**. Add two:
   - `AMBIENT_API_KEY` = your API Key
   - `AMBIENT_APP_KEY` = your Application Key
6. **Turn on the website.** **Settings → Pages**. Under *Build and deployment*, Source: **Deploy from a branch**, Branch: **main**, folder **/docs**. Save.
7. **Run the first backfill.** **Actions** tab → **Nightly station sync** → **Run workflow**, type `365` in *Days to backfill*, click **Run workflow**. It takes about 6–7 minutes.

Your site is then at `https://<your-username>.github.io/climate-calendar/`. Bookmark it or add it to your phone's home screen. From here on it runs every night by itself.

## Good to know

- **Public data.** With a free account, the site and the daily weather CSV are public. They contain no address or coordinates, but the page title says Haʻikū. Change the title in `docs/index.html` if you prefer.
- **Your keys stay private.** GitHub secrets are encrypted and never appear in the site or the logs.
- **If a night fails** (Ambient down, etc.), the next night catches up automatically from the last saved day.
- **Older history.** Export CSVs from your ambientweather.net dashboard, then run `python3 sync/ambient_calendar_sync.py --import-csv yourfile.csv --out docs/station_daily.csv` on your computer and upload the updated `docs/station_daily.csv`. Optional; only needed for years before what the API returns.
- **GitHub email alerts.** GitHub emails you if a run fails. That's the only time you'd need to look.
