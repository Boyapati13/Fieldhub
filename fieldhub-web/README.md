# FieldHub Portal (AWS Amplify Gen 3 Companion App)

A read-only Next.js 15 companion dashboard built to deploy directly on **AWS Amplify Gen 3** (Basic plan or higher).

It connects server-side to your FieldHub (Odoo 20) **JSON-2 API**—keeping your API key off the browser—and falls back cleanly to **Demo Preview** data until you configure your live FieldHub URL and key.

## Deploy on AWS Amplify Gen 3
1. Connect this repository in the **AWS Amplify Console** (`ap-south-1` or your preferred region).
2. Select branch **`feat/amplify-web`** (or merge it into `20.0`).
3. Set **App root** to `fieldhub-web` (or let Amplify detect [`amplify.yml`](./amplify.yml)).
4. Click **Save and deploy**.

The app deploys immediately in **Demo Preview** mode.

## Connect to live FieldHub (Odoo 20)
1. In FieldHub, create a dedicated user with read-only access to the records you want displayed (Projects, Site Register, Progress Claims, Material Requests).
2. Signed in as that user, open **Profile → Account Security → Create Read-only API Key**.
3. In your **AWS Amplify Console → Environment variables**, add:
   - `FIELDHUB_URL`: `https://erp.yourdomain.com` (must use `https://`)
   - `FIELDHUB_DB`: `fieldhub` (your database name)
   - `FIELDHUB_API_KEY`: your read-only API key (store as a secret)
4. Trigger a redeploy in Amplify.

## Local development
```bash
cd fieldhub-web
npm install
npm run dev
```
Open `http://localhost:3000`.
