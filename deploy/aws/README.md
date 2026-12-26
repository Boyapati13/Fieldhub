# Deploying FieldHub on AWS (Lightsail / EC2)

AWS Amplify Hosting cannot run FieldHub directly because FieldHub is an **Odoo 20.0** backend requiring a persistent Python server (`odoo-bin`), **PostgreSQL 16**, and persistent filestore storage.

The simplest low-cost setup in your AWS account (for example, in `ap-south-1` Mumbai) is a single **Amazon Lightsail** (or **EC2**) Ubuntu 24.04 instance running this Docker Compose stack with automatic HTTPS via **Caddy**.

## 1. Launch an instance
- **Region:** `ap-south-1` (Mumbai) or your preferred region.
- **OS:** Ubuntu 24.04 LTS.
- **Size:** **4 GB RAM / 2 vCPU** recommended (2 GB minimum).
- **Firewall / Security Group:** Open ports `22` (SSH), `80` (HTTP), and `443` (HTTPS). Do **not** expose `5432` or `8069`.
- **Static IP:** Attach a static IP and (optional) point your domain DNS `A` record (e.g. `erp.yourdomain.com`) to it.

## 2. Install Docker on the instance
```bash
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 git
sudo usermod -aG docker "$USER"
# Log out and back in so the docker group takes effect.
```

## 3. Clone and configure
```bash
git clone https://github.com/Boyapati13/Fieldhub.git
cd Fieldhub/deploy/aws
cp .env.example .env
nano .env
```
Set:
- `FIELDHUB_DOMAIN`: your domain (e.g. `erp.yourdomain.com`) for automatic HTTPS, or leave `:80` for temporary HTTP testing by IP.
- `POSTGRES_PASSWORD`: strong random password.
- `ODOO_ADMIN_PASSWD`: strong random password.
- `FIELDHUB_ADMIN_PASSWORD`: initial password for the `admin` user.

Generate random values with:
```bash
openssl rand -base64 24
```

## 4. Start FieldHub
```bash
docker compose up -d --build
docker compose logs -f fieldhub
```
First boot installs the full FieldHub and Odoo app suite (takes a few minutes). Once you see the HTTP service listening, visit `https://erp.yourdomain.com` (or `http://<INSTANCE_IP>`) and sign in with username `admin` and your `FIELDHUB_ADMIN_PASSWORD`.

## 5. Backups & upgrades
- **Manual backup:**
  ```bash
  ./backup.sh
  ```
  *(Consider enabling daily Lightsail automatic snapshots too.)*
- **Upgrade after pulling changes:**
  ```bash
  git pull
  cd deploy/aws
  docker compose up -d --build
  ```

## Pairing with AWS Amplify (optional)
If you later build a separate static/SSR frontend (e.g. React or Next.js) hosted in **AWS Amplify**, point that frontend to this server by adding an environment variable in the Amplify Console:
```text
NEXT_PUBLIC_FIELDHUB_URL=https://erp.yourdomain.com
```
