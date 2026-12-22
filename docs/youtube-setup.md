# Setting up YouTube uploads (Milestone 6)

The command centre uploads finished Shorts to your YouTube channel **as private videos**. Nobody else can see a
video until you make it public yourself in YouTube Studio. This page sets it up once; it takes about 15 minutes.

You need: the Google account that owns (or manages) your YouTube channel, and the command centre running on your
computer. Everything here is free: the YouTube Data API states no charge and its default quota needs no billing
account. If Google Cloud ever asks you to add a payment method for this, stop: it is not needed.

## What the command centre can and cannot do with your channel

| It can | It cannot |
| :- | :- |
| Upload a video as **private**, after you approve that upload | Make any video public, unlisted or scheduled |
| See your channel's name, to show which channel is connected | Change, delete or re-title any video |
| See how its own uploads are processing | Read comments, analytics or anything else |

It asks Google for two permissions only (`youtube.upload` and `youtube.readonly`); neither allows editing, publishing
or deleting videos (decision record: [ADR-031](decisions.md)). Your sign-in is kept in Windows Credential Manager,
never in the database, in `.env` or in Git ([ADR-032](decisions.md)).

## 1. Create a Google Cloud project and turn on the YouTube API

1. Open <https://console.cloud.google.com/> and sign in with the Google account of your YouTube channel.
2. In the project picker at the top, choose **New project**. Name it `AI Content Command Centre` and press
   **Create**. Make sure the new project is selected in the picker.
3. Open **APIs & Services → Library**, search for **YouTube Data API v3**, open it and press **Enable**.

## 2. Set up the sign-in screen

Google calls this the OAuth consent screen (in newer consoles: **Google Auth Platform**).

1. Open **APIs & Services → OAuth consent screen** (or **Google Auth Platform → Branding**) and press
   **Get started** if asked.
2. App name: `AI Content Command Centre`. Support email and contact email: your own address.
3. Audience: **External**. Accept Google's policy and press **Create**.
4. Under **Audience → Test users**, press **Add users** and add the Google account that owns your YouTube channel.
   Leave the app in **Testing**. Only accounts on this list can sign in, which is what you want for an app only you
   use.
   - **What it costs you:** Google ends the sign-ins of an app in Testing after **7 days**. About once a week the
     Channels page then says so: press **Connect again** there. It takes a few seconds, and nothing else is lost.
   - When you connect, Google shows "Google hasn't verified this app": that is expected for an app you made yourself.

**Optional: no weekly sign-in.** Sign-ins last longer once the app is **In production**. Since late 2026 Google only
lets you press **Publish app** after you fill in a **homepage** address and a **privacy policy** address under
**Branding** (seen on 21 December 2026; the button stays grey until then). Both must be public web pages of your own.
If you have such pages, fill them in and publish the app; if not, stay in Testing. Uploading works the same either way.

## 3. Create the command centre's sign-in client

1. Open **APIs & Services → Credentials** (or **Google Auth Platform → Clients**).
2. Press **Create credentials → OAuth client ID** (or **Create client**).
3. Application type: **Desktop app**. Name: `Command centre`. Press **Create**.
4. Google shows a **Client ID** and a **Client secret**. Keep this window open for the next step.

A "Desktop app" client needs no web address registered: Google sends your browser back to
`http://127.0.0.1:8000` on your own computer after you sign in.

## 4. Give the client to the command centre

In PowerShell, in your project folder (where `.env` is), run these two lines with your own values in place of the
capitals:

```powershell
Add-Content .env "ACCC_YOUTUBE_CLIENT_ID=PASTE-THE-CLIENT-ID"
Add-Content .env "ACCC_YOUTUBE_CLIENT_SECRET=PASTE-THE-CLIENT-SECRET"
```

Google says a desktop app's client secret is not really secret, but treat it like one anyway: `.env` is never
committed, and it does not belong in chats. Then restart the command centre (stop `uv run accc serve` with Ctrl+C
and start it again) and check:

```powershell
uv run accc doctor
```

It should show `[  OK] youtube` and `[  OK] credential-store`.

## 5. Connect your channel

1. In the dashboard, open **Channels**. In the **YouTube** section, press **Connect YouTube** next to the channel.
2. Google opens. Choose your Google account and, if you manage several YouTube channels, the channel to upload to.
3. On "Google hasn't verified this app", choose **Continue** (or **Advanced**, then **Go to AI Content Command
   Centre**).
4. Allow both permissions. Google sends you back to **Channels**, which says "YouTube is connected" and shows the
   YouTube channel's name. Check it is the right one.

Each command-centre channel connects to one YouTube channel. **Disconnect** withdraws the sign-in at Google and
forgets it on your computer.

## Uploading a video

1. Finish a Short as usual: the video passes its checks, you complete its editorial checklist and approve it.
2. Ask Claude Code, for example: "prepare the YouTube upload for the octopus Short". It writes the title,
   description and tags and prepares a private upload. (You can also use the form in the project's **YouTube**
   section.) The audience comes from the channel (made for kids or not), the AI label from your checklist, and the
   music's credit lines are added to the description automatically.
3. Open **Approvals**: the upload card shows everything that will be sent. Approve it, or reject it with a note.
4. The upload starts within seconds. The project page shows the progress, then **Open in YouTube Studio**.
5. In YouTube Studio, check the video and make it public (or schedule it) when you are ready.

## Limits (checked on 5 December 2026)

| What | Limit | Source |
| :- | :- | :- |
| Uploads | 100 a day for your Google Cloud project (1 unit each, a quota of its own) | [videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert) |
| Other API calls | 10,000 units a day (the command centre uses 1 unit for each processing check) | [Getting started](https://developers.google.com/youtube/v3/getting-started) |
| Quota reset | Midnight Pacific Time | [Quota costs](https://developers.google.com/youtube/v3/determine_quota_cost) |
| Sign-in lifetime | Ends after 7 days in "Testing"; after 6 months unused; when you remove access; at 100 sign-ins per account for one client | [OAuth 2.0 refresh token expiry](https://developers.google.com/identity/protocols/oauth2) |
| File size | 256 GB (Shorts are a few megabytes) | [videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert) |

## When something goes wrong

| You see | What to do |
| :- | :- |
| "YouTube is not set up yet" | The two `.env` lines are missing, misspelt, or the server was not restarted. |
| "Access was not allowed" | You pressed Cancel on Google's page. Connect again. |
| Google says "Access blocked" or "has not completed the Google verification process" | The account is not on the list: add it under **Audience → Test users** (step 2), then connect again. |
| **Publish app** is grey | Google wants a homepage and a privacy policy first. You do not need it: stay in Testing (step 2). |
| Google shows `redirect_uri_mismatch` or `invalid_client` | The client must be of type **Desktop app**; create a new one (step 3). |
| An upload failed with `quota_exceeded` | Wait until after midnight Pacific Time, then press **Retry** on the upload. |
| `reconnect_needed` | The sign-in ended, as it does every 7 days in Testing. Channels → **Connect again**, then **Retry**. |
| "no credential store" | Windows Credential Manager was not available; restart Windows and try again. |
| An upload waits with "trying again in ..." | Google or your connection had a problem; it retries by itself (1, 5, 15, 60 minutes). |

To remove the command centre's access completely, press **Disconnect** on the Channels page; you can also check
<https://myaccount.google.com/connections>.
