# In'li Paris new-listing email monitor

Checks the public In'li Paris offers page every 15 minutes, every day, using GitHub Actions and emails newly discovered listing URLs.

- Monitored page: https://www.inli.fr/locations/offres/paris-departement_d:75
- Alert recipient: \`chemsseddine.hadiby@gmail.com\`
- Runs on GitHub-hosted runners; your computer can be off.

## Email setup

1. Open **Settings → Secrets and variables → Actions**.
2. Add repository secret \`RESEND_API_KEY\`.
3. \`EMAIL_FROM\` is optional; when absent the scripts use \`onboarding@resend.dev\`.
4. The destination address is configured in the workflows.

Resend's default test sender is restricted to the email address associated with your Resend account. For other recipients, verify a domain in Resend and use a sender on that domain. Secrets are repository-specific. Never commit API keys.

## Test Resend

Open **Actions → Resend email delivery test → Run workflow**. The test sends a clearly labelled sample email and does not change apartment history.

## Apartment monitor

Open **Actions → Inli Paris new-listing alerts → Run workflow** for a manual run. The first run creates a baseline and deliberately sends no alert. Later runs email only for new listing URLs.

Scheduled runs use \`7,37 * * * *\` (every 30 minutes, UTC); GitHub can delay scheduled jobs during busy periods.

## Extraction and validation

The parser prefers structured JSON in page scripts, including JSON-LD and embedded JSON, then falls back to readable page text and listing-card text. It never invents missing values. Each alert identifies its extraction source.

Basic quality checks flag implausible rent, surface area, arrondissement, or URL values. Warnings are printed in the workflow log and included in the alert where applicable. These are sanity checks, not a guarantee that every value on In'li is correct; site markup can change.

Parser regression tests are stored in \`tests/test_monitor_inli.py\`, with a representative HTML fixture in \`tests/fixtures/listing_structured.html\`. The monitor workflow runs these tests before fetching live listings. To run locally:

\`\`\`bash
pip install requests
python -m unittest discover -s tests -v
\`\`\`

## Delivery monitoring

When Resend accepts a listing alert, the script stores its message ID and acceptance timestamp in \`data/email_delivery.json\`. On later monitor runs it queries Resend for the message's latest event and records changes such as delivered, bounced, or complained when available. The most recent 100 messages are retained.

A successful API response means Resend accepted the email request; it does not by itself prove inbox delivery. Delivery status polling depends on Resend retaining the message record and reporting \`last_event\`. This is API polling, not a real-time webhook. If status checks fail temporarily, the monitor logs the issue and continues; it does not resend the original email.

## Persistent state and safety

- \`data/inli_seen.json\` stores listing URLs already seen.
- \`data/email_delivery.json\` stores Resend message IDs and observed status events.
- Both files are committed by the workflow after successful runs.
- Temporary page-fetch failures are retried up to three times with increasing delays.
- If the listing page returns no recognizable listing URLs, the run fails and does not overwrite the saved listing history.
- The monitor detects new URLs, not edits to details on already-known URLs.


## Optional monthly rent filter

When you manually start **Inli Paris new-listing alerts**, the **max_rent_eur** input lets you set a maximum monthly rent in euros. Leave it blank to receive alerts for all newly discovered listings. For example, enter `1300` to skip listings whose extracted monthly rent (charges included) is above €1,300.

For scheduled runs, you can set a persistent repository variable named `MAX_RENT_EUR` under **Settings → Secrets and variables → Actions → Variables**. Leave that variable unset for no filter. A value entered when manually running the workflow takes priority over the repository variable.

Listings with an unrecognized rent are kept so the filter does not accidentally hide a potentially suitable apartment; the email will show that the rent was not extracted. URLs excluded by an active price cap are still marked as seen, so changing the cap later applies to future new listings rather than replaying previously skipped ones.
