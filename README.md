# Nero Telegram Bot

This bot runs in webhook mode. Telegram sends updates to the web service instead of the bot polling Telegram.

## Local setup

1. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

2. Create `.env` from `env.example` and fill in:

   ```bash
   TELEGRAM_BOT_TOKEN=your_bot_token_here
   TELEGRAM_GROUP_CHAT_ID=your_group_id_here
   TELEGRAM_WEBHOOK_SECRET=any_long_random_secret
   WEBHOOK_URL=https://your-public-url
   ```

3. Run the bot:

   ```bash
   python main.py
   ```

For local webhook testing, `WEBHOOK_URL` must be public HTTPS, such as an ngrok or Cloudflare Tunnel URL pointed at port `5000`.

## Render setup

1. Push this project to GitHub.
2. In Render, create a new **Web Service** from the repo.
3. Use these settings:

   ```text
   Runtime: Python
   Build Command: pip install -r requirements.txt
   Start Command: python main.py
   ```

4. Add environment variables:

   ```text
   TELEGRAM_BOT_TOKEN=your_bot_token_here
   TELEGRAM_GROUP_CHAT_ID=your_group_id_here
   TELEGRAM_WEBHOOK_SECRET=any_long_random_secret
   WEBHOOK_URL=https://your-render-service-name.onrender.com
   ```

5. Deploy. The app sets the Telegram webhook on startup.

After deploy, open:

```text
https://your-render-service-name.onrender.com/
```

You should see:

```json
{"mode":"webhook","status":"ok"}
```
# paulmetasolbot
