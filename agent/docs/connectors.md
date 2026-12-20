# Connectors

Connectors let Steadesk work with an account directly instead of clicking through its website. Open **Connectors** in the app to add one. Tools that only read run on their own; anything else asks you first.

Except for Spotify, Steadesk talks to the service's own hosted server. There is no third-party program in between. Logins are stored encrypted on your computer, with the key in the system keychain.

| Connector | What you need |
|---|---|
| GitHub | A personal access token |
| Linear, Notion | Sign in with your browser |
| Gmail, Google Calendar, Google Drive | Your own Google client ID, then sign in with your browser |
| Spotify | A separate program you install yourself |

## GitHub

1. Choose **Connect**, then follow the link to make a token.
2. Give it only the repositories and rights you need. Steadesk can do whatever the token allows.
3. Paste it into the app.

## Linear and Notion

Choose **Connect** and finish in your browser. There is nothing to set up.

## Gmail, Google Calendar and Google Drive

Google requires a client ID for each app that reads mail or files. Steadesk doesn't ship one, so you make your own. One client ID covers all three.

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project.
2. Enable the product API and its MCP API for each connector you want. For Gmail that is the Gmail API and the Gmail MCP API. Google's [setup guide](https://developers.google.com/workspace/guides/configure-mcp-servers) has the current list.
3. Set up the OAuth consent screen. If the app is in testing, add your own address as a test user.
4. Create an OAuth client ID of type **Desktop app**. If Google shows **Use this client for an AI-powered agent**, select it.
5. Add both values to Steadesk's `.env` file:

   ```
   GOOGLE_CLIENT_ID=...
   GOOGLE_CLIENT_SECRET=...
   ```

   The file is `~/.steadesk/.env` for the installed app, or `.env` in this folder when you run from source. Create it if it doesn't exist.
6. Restart Steadesk and choose **Connect**.

If you connected Gmail before December 2026, connect it again. The older version used a third-party package that has been removed.

## Spotify

Spotify has no hosted server. Install and sign in to [spotify-mcp-server](https://github.com/marcelmarais/spotify-mcp-server) by following its own instructions, then set the folder in `.env` (same file as above) and restart Steadesk:

```
SPOTIFY_MCP_DIR=/path/to/spotify-mcp-server
```

This is someone else's code running on your computer, so look it over first.

## Slack

Not supported yet. [Slack's server](https://docs.slack.dev/ai/slack-mcp-server/) accepts only registered Slack apps, and Steadesk isn't one.

## If something goes wrong

- **"Set GOOGLE_CLIENT_ID…"**: the values aren't in the `.env` file Steadesk reads, or it hasn't been restarted.
- **The browser finished but the app still waits:** choose **Connect** again. Each sign-in link works once.
- **It stopped working later:** access was probably withdrawn or expired. Disconnect, then connect again.
