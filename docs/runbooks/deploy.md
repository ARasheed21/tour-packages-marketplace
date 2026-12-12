# Deploying

One hosted environment, called `staging`: the API on Render (free, Docker, Frankfurt), the database and the image bucket on Neon (free, Frankfurt). Render blueprints (`render.yaml`) need a credit card, so the service is set up by hand with the values below.

## Every change

1. Open a pull request. CI must be green.
2. Merge it. CI runs again on `main`, and Render deploys when it passes.
3. The container waits for the database, applies the migrations, and starts. Render only switches over once `/health` answers.
4. Check it:
   ```bash
   curl https://<service>.onrender.com/ready
   ```

Migrations must work with the version of the code that is still running: first add, and remove in a later release. Otherwise a rollback breaks.

## The first setup

1. **Neon:** create a project in AWS Europe (Frankfurt), Postgres 17. In **Object storage**, create the bucket `tour-images` with access level `public_read` (it cannot be changed later).
2. **Neon → Connect:** copy the connection string with *connection pooling off*. On the **Storage** tab, copy the endpoint, key id and secret.
3. **Render → New → Web Service:** choose this repository, then:
   - Language Docker, branch `main`, region Frankfurt, root directory `backend`, instance type Free.
   - Health check path `/health`. Not `/ready`: a sleeping database must not fail a deploy.
   - Auto-deploy: after CI checks pass.
   - The settings in the next section. Choose the admin's email and password there.
4. Log in as the admin, then delete `ADMIN_PASSWORD` in Render.

To set a new admin password later, run this on your own machine:

```bash
cd backend
ENVIRONMENT=staging REFRESH_COOKIE_SECURE=true DATABASE_URL='<Neon address>' JWT_SECRET='<any 32+ characters>' \
ADMIN_EMAIL=... ADMIN_PASSWORD=... uv run python scripts/create_admin.py --reset-password
```

## Settings

| Variable | Hosted value |
| --- | --- |
| `ENVIRONMENT` | `staging` |
| `DATABASE_URL` | Secret. Neon's address as shown there. `sslmode` and `channel_binding` are translated |
| `JWT_SECRET` | Secret. Let Render generate it. Changing it ends every access token; people stay signed in through their refresh cookie |
| `METRICS_TOKEN` | Secret. Let Render generate it. Send it as a bearer token to read `/metrics` |
| `CLIENT_IP_HEADER` | `cf-connecting-ip`. Where the visitor's address is. Only safe while every request comes through Cloudflare |
| `FORWARDED_ALLOW_IPS` | `10.0.0.0/8`. The proxies whose `X-Forwarded-Proto` is believed |
| `BOOKING_EXPIRY_INTERVAL_SECONDS` | `900`. Every check wakes the database, and its free hours are limited |
| `S3_BUCKET`, `S3_REGION` | `tour-images`, `eu-central-1` |
| `S3_ENDPOINT_URL` | From Neon. Public: every image address starts with it |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Secret, from Neon. Without `S3_BUCKET`, images go to the server's disk and are lost at every restart |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | The first admin. Remove the password after the first login |
| `BREVO_API_KEY`, `EMAIL_FROM` | Optional. Real emails. Without them, password reset codes are only logged as sent |
| `CORS_ORIGINS` | Later. JSON list of frontend addresses, such as `["https://app.example.com"]` |

The API refuses to start when hosted with the example secret, insecure cookies or a local database.

## Limits of the free plans

- The API sleeps after 15 minutes without visitors. The next request takes about a minute.
- While it sleeps, unanswered booking requests are not closed. It catches up as soon as it wakes.
- Neon: 1 GB database, 5 GB images, 100 compute hours a month, and a restore window of 6 hours.
