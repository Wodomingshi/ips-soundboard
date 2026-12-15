# Deploy your own private copy (open it from your phone)

Streamlit Community Cloud runs the dashboard online at a fixed address. Made private, only the
email addresses you allow can open it. Your holdings and IPS are stored as the app's secrets, so
nothing has to be uploaded from the phone.

What is stored where: the code comes from this public repository; your portfolio lives only in the
app's secrets on Streamlit's servers, visible to you as the app's owner. If you prefer not to store
it there, skip step 1 and use "Upload files" in the app instead.

## 1. Prepare your secrets (in your Codespace or on a computer with the repo)

```bash
git pull origin main
python tools/make_secrets.py private
```

This writes `private/streamlit-secrets.toml` (git-ignored). Open it and copy **all** of its content.

## 2. Create the app (about 5 minutes, easiest on a computer)

1. Go to [share.streamlit.io](https://share.streamlit.io) and **sign in with GitHub**. Allow access
   to your repositories when asked.
2. Click **Create app** → **Deploy a public app from GitHub** (it is made private in step 3).
3. Fill in:
   - **Repository:** `<your-github-name>/ips-soundboard`
   - **Branch:** `main`
   - **Main file path:** `app/dashboard.py`
   - **App URL:** pick a name you will recognise
4. Open **Advanced settings**:
   - **Python version:** 3.12
   - **Secrets:** paste the content you copied in step 1
   - **Save**
5. Click **Deploy**. The first start takes a few minutes (installing packages).

## 3. Make it private

1. In the app, open **Share** (top right).
2. Under who can view, choose **Only specific people can view this app**.
3. Add your email address (the one you will sign in with on your phone) and save.

## 4. Open it on your phone

1. Open the app's address in your phone's browser and sign in with the email you added.
2. Add it to your home screen: Safari → **Share** → **Add to Home Screen**; Chrome → **⋮** →
   **Add to Home screen**.
3. "My portfolio" is selected automatically. The sidebar (tap **»**) also offers the demo and uploads.

## Updating after a trade

Edit `private/holdings.csv` as usual, run `python tools/make_secrets.py private` again, and paste the
new content into the app: **your workspace at share.streamlit.io** → the app's **⋮** → **Settings** →
**Secrets** → **Save**. The app restarts with the new data within a minute.

## Optional: read your holdings from a private Google Sheet

The app then reads your sheet each time you open it, so there is nothing to paste after a trade.
Your IPS stays in the secrets. Allow about 10 minutes, on a computer.

**The sheet** needs a tab called `App` whose first row holds the same column names as a holdings CSV
(`name`, `account`, `currency`, `ticker`, `quantity`, ...). Write dates as text, like `2026-01-31`.
The tab can be filled by formulas from another tab.

1. In [console.cloud.google.com](https://console.cloud.google.com), create a project (any name).
2. Search for **Google Sheets API**, open it and click **Enable**.
3. Go to **IAM & Admin** → **Service Accounts** → **Create service account**. Give it a name and
   finish. It needs no roles.
4. Open the account → **Keys** → **Add key** → **Create new key** → **JSON**. A file downloads. It
   works like a password: never share it or put it in this repository.
5. In your Google Sheet, click **Share**, paste the service account's email address (it ends in
   `.iam.gserviceaccount.com`), choose **Viewer** and share.
6. In the app's **⋮** → **Settings** → **Secrets**, add this **at the top**, then **Save**:

   ```toml
   holdings_sheet = "https://docs.google.com/spreadsheets/d/..."
   google_service_account = '''
   (the whole content of the JSON file)
   '''
   ```

   If your tab is not called `App`, add `holdings_tab = "its name"`.

The sheet now replaces `holdings_csv`, which you can delete from the secrets. Changes appear within
5 minutes, or at once with **Reload my Google Sheet** in the sidebar. If the sheet cannot be read,
the app says why and shows no figures, rather than old ones.

To cut the app's access, stop sharing the sheet with that address.

## Optional: let the app read IPS documents with Claude

With your Claude API key in the app's secrets, "Upload files" also accepts an IPS document (txt, md
or pdf) instead of an `ips.yaml`. Claude drafts the settings; you review every value, fix what's
needed, then use it or download it as `ips.yaml` for next time.

1. In the app's **⋮** → **Settings** → **Secrets**, add this line at the top (your key, from
   [console.anthropic.com](https://console.anthropic.com) → API keys):

   ```toml
   ANTHROPIC_API_KEY = "sk-ant-..."
   ```

   Keep it when you paste new portfolio secrets later: the Secrets box is replaced as a whole.
2. **Save**. The app restarts within a minute.
3. Recommended: set a monthly spending limit in the Anthropic console (**Settings → Limits**).

Each reading costs about 1–3 cents with Haiku, the default. To use another model, add
`IPS_SOUNDBOARD_MODEL = "claude-sonnet-5-5"`. A visit can read at most 3 documents.

Who can use it: anyone who can open the app uses your key. With **Only specific people can view
this app** (step 3 above), that's only the email addresses you added.

The document is sent to Anthropic's API to be read; of the holdings, only sleeve and account names.

## Good to know

- Apps that nobody opens for 12 hours go to sleep; the next visit wakes them in about 30 seconds.
- Prices come from Yahoo. If a price fails on the hosted app (cloud servers are sometimes
  throttled), the dashboard says which holdings could not be priced instead of breaking.
- Reading an IPS document is the only Claude step in the app (see above). Classifying holdings and
  the written report stay on the command line.
