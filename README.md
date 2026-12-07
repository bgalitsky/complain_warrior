# Complaint Warrior

**Complaint Warrior** is a human-supervised, AI-assisted system for managing consumer disputes from the initial complaint through negotiation, phone follow-up, chargeback, regulatory escalation, public escalation, and California small-claims preparation.

The project combines a Streamlit interface, Gmail and Seznam email integration, automated phone calls, evidence management, business-contact discovery, and SQLite-backed case tracking. The system is designed to keep the user in control of consequential actions such as sending messages, placing calls, filing disputes, and submitting court documents.

> **Important:** Complaint Warrior is an experimental research and workflow-support system. It does not provide legal advice, represent users in court, guarantee a refund, or guarantee that a filing will be accepted.

---

## Main capabilities

- Create and manage consumer complaints.
- Rewrite an informal complaint into a professional demand.
- Extract the requested remedy and resolution strategy.
- Draft follow-up emails using the complaint and communication history.
- Send email through a connected Gmail account or a Complaint Warrior account backed by Seznam.
- Detect and process company replies.
- Classify a response as resolved, rejected, partial, or unclear.
- Schedule phone follow-up after unanswered email.
- Call the company and capture the response transcript.
- Discover missing business email, phone, and website information.
- Preserve user-entered business contacts as authoritative.
- Share verified business contacts across Complaint Warrior modules.
- Upload receipts, screenshots, contracts, and other evidence.
- Generate an evidence-summary PDF.
- Track chargeback, regulatory, social-media, and court escalation.
- Generate California small-claims packets and EFSP-ready filing bundles.
- Delete unwanted complaints with an explicit permanent-deletion confirmation.

---

## Workflow

```mermaid
flowchart LR
    A[Create complaint] --> B[Professional initial demand]
    B --> C[Discover or confirm business contact]
    C --> D[Draft and send email]
    D --> E{Company response?}
    E -- Yes --> F[Evaluate satisfaction]
    F -- Resolved --> G[Close complaint]
    F -- Partial or unclear --> H[Continue negotiation]
    F -- Rejected --> I[Escalation recommendation]
    E -- No --> J[Phone follow-up]
    J --> F
    H --> D
    I --> K[Chargeback]
    K --> L[Regulatory escalation]
    L --> M[Public escalation]
    M --> N[Small-claims preparation]
```

Complaint-wide milestones currently include:

- `resolved`
- `social_network_shared`
- `charge_back_initiated`
- `submitted_to_small_claim_court`
- `escalated_to_authorities`

A resolved complaint and a complaint submitted to small-claims court pause ordinary automated negotiation. Regulatory escalation pauses further action until a later inbound response is recorded.

---

## Interface behavior

### 1. Initial demand

The left-side form operates in two modes.

#### Create a new complaint

Click **Create new complaint** to clear and initialize the form. Enter:

- User name
- Company name
- Company/business email
- Company phone
- Company website
- Subject
- Complaint description
- Communication policy

Click **Add complaint** to save the complaint and select it.

#### Load an existing complaint

Selecting an entry such as:

```text
CMP-20260702-132250 — Unfair toll activation charge
```

loads the complaint into the Initial demand section. Stored or discovered business contact values are displayed with the complaint.

Uploads are disabled while an unsaved new complaint is being prepared, preventing evidence from being attached to the previously selected case.

### 2. Resolution strategy and current status

The selected complaint displays:

- Primary resolution goal
- Current status
- Final conclusion
- Module milestones
- Resolution strategy details
- Thread/lane state
- Recommended next action

### Complaint deletion

The complaint selector includes a guarded **Delete** action. Permanent deletion requires a second confirmation and removes complaint-scoped database records, including compatible phone-result and small-claims records. Gmail messages and local evidence files are retained to avoid unintentionally destroying external records.

---

## Business-contact discovery

Complaint Warrior uses action-specific contact resolution.

### User-entered values are authoritative

A user-specified email, phone, or website is not overwritten by automatic discovery.

- **Draft next message** does not search for an email when a business email is already stored.
- **Send selected drafts** does not search for an email when a business email is already stored.
- **Call company now** does not search for a phone when a business phone is already stored.
- Discovery fills blank fields only.

When a contact is discovered, it is written to the complaint and appears in:

- **Company / business email**
- **Company phone**
- **Company website**

The user can review or correct these values before the next action.

### Discovery sequence

When a required contact is missing, the manager checks:

1. Contact values already saved in the complaint.
2. The original complaint and actual communication history.
3. The shared `business_contacts` table.
4. Existing `subscribed_companies` contact data.
5. A website inferred from a known business email domain.
6. Google Places Text Search when configured.
7. An optional private contact-resolution endpoint.
8. Public `mailto:` and `tel:` links on the official website and a limited set of contact/support pages.

The user's own email and common personal-email domains are excluded from business-email inference.

### Shared business directory

Discovered or user-confirmed contacts are stored in `cw_companies.sqlite` so they can be reused by other complaints and Warrior modules.

```text
business_contacts
├── normalized company key
├── company name
├── email
├── phone
├── website
├── confidence
├── source history
├── verification timestamp
└── last-used timestamp
```

This table is separate from `subscribed_companies`. Discovering a contact does not make a business a subscribed company.

### Hosted form inspection

Open **Inspect form with OpenAI** beside the saved company portal to inspect a
public form. The inspection panel shows any missing server configuration. If the
saved address leads to sign-in, choose **Sign in on the portal** and open the
complaint form in your own browser.

Start the inspection and approve access to the displayed website. The hosted browser
looks for the form and proposes matches between visible labels and case fields.
Complaint Warrior adds the case values and attachment facts locally. Review the
matches, then select **Use these matches for autofill**. Open the inspected page in
the same browser profile and click **CW**. Form Assistant 0.4.6 applies the reviewed
matches to unique blank fields on that exact page for 15 minutes. You can also copy
individual values from the review panel.

OpenAI's hosted browser receives the public portal URL with its query and fragment
removed, plus the names of the supported case fields. The inspection runs in a
fresh browser with network access limited to the approved portal host. Sign in,
complete CAPTCHAs and declarations, attach files, and submit in your own browser.
Portals that hide the form behind login, require another origin, or depend on URL
parameters may need the local Form Assistant from the start.

On a form behind sign-in, click **CW**, then **Inspect this form with OpenAI**.
The extension sends the labels and types of supported blank fields to the
Complaint Warrior server. Click **Match fields from my browser** to request
matches through the OpenAI Responses API. Login, form contents, and case values
stay outside this model request. The app combines the returned mapping with
case values for the same review and autofill workflow.

On the case's saved portal, clicking **CW** also starts autofill across consecutive
forms in that tab. CW maps available case values into blank fields on new pages
and on new forms rendered within the current page. It can advance a navigation-only
page with a single **Proceed** control. The user signs in and submits each form.
After a submission, CW follows the next form on the same portal. **Stop following
portal** ends the workflow.

#### Get OpenAI API access

1. [Sign in to OpenAI Platform](https://platform.openai.com/signup) and select an API
   organization you own. Add a payment method and, when prompted, prepaid credits
   in [API billing](https://platform.openai.com/settings/organization/billing/overview).
   [API billing is separate from ChatGPT billing](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform).
2. Create or select a project and enable the desired model in its Limits settings.
   The integration defaults to `gpt-6-astra`, the model in the hosted browser
   example. Create a [project API key](https://platform.openai.com/api-keys) or a
   [project service account](https://help.openai.com/en/articles/9186755-managing-projects-in-the-api-platform)
   for deployment. Give the key `api.agents.read`, `api.agents.write`, and
   `api.responses.write`. [Agents API quickstart](https://developers.openai.com/api/docs/guides/agents-api/quickstart).
3. Check hosted browser access from a shell with that project key set in
   `OPENAI_API_KEY`. This Bash example requires `curl` and `jq`. It creates an
   empty hosted browser session and deletes it without opening a website.
   [OpenAI-hosted computer use guide](https://developers.openai.com/api/docs/guides/agents-api/tools/computer-use).

   ```bash
   (
     cw_browser_check_url=https://api.openai.com/v1/agents/sessions
     cw_browser_check_response=$(curl --silent --show-error --fail-with-body "$cw_browser_check_url" \
       -H "Authorization: Bearer $OPENAI_API_KEY" \
       -H "OpenAI-Beta: agents=v1" -H "Content-Type: application/json" \
       --data '{"agent":{"model":"gpt-6-astra","tools":[{"type":"computer_use"}]},"environment":{"type":"openai_hosted","desktop":{"enabled":true},"network":{"access":"disabled"}}}') || {
         printf '%s\n' "$cw_browser_check_response" >&2
         exit 1
       }
     cw_browser_check_id=$(jq -er '.id | select(type == "string" and length > 0)' <<< "$cw_browser_check_response") || exit 1
     curl --silent --show-error --fail-with-body --request DELETE "$cw_browser_check_url/$cw_browser_check_id" \
       -H "Authorization: Bearer $OPENAI_API_KEY" -H "OpenAI-Beta: agents=v1"
   )
   ```

   A successful create confirms that the project key can start a hosted browser.
   For HTTP 403, check project permissions and model access, and complete API
   organization verification if prompted. For HTTP 429, check API credits and
   project limits. [Organization verification](https://help.openai.com/en/articles/10910291-api-organization-verification).

#### Enable it in Complaint Warrior

Set `CW_HOSTED_PORTAL_ENABLED=1` in the Streamlit and Flask service environments.
Set `CW_HOSTED_PORTAL_API_KEY` to the project secret, or reuse the service's
`OPENAI_API_KEY` if it has the required permissions. Store the key server-side.
To choose a different supported model, set `CW_HOSTED_PORTAL_MODEL`.

Run the following command from the repo root to build the Chrome/Edge extension.
Restart the Streamlit and Flask sign-in services after deploying this PR so they
share the updated authenticated form bridge. Use the same token database path
for both services.

```bash
python3 browser_extension/build_extension_zip.py phone_call/complaint-warrior-extension-0.4.6.zip
```

If Streamlit runs from another working directory, point `CW_EXTENSION_ZIP_PATH`
at the built ZIP. See the [extension installation guide](browser_extension/INSTALL.md).

---

## Email behavior

**Sign in with Google** uses the existing Gmail mailbox, OAuth tokens and Gmail threads.
**New account** creates a Complaint Warrior username and password. Returning users choose
**Sign in to Complaint Warrior**. These accounts use one operator-owned Seznam mailbox.
Users read full messages, reply history and attachments in **Case correspondence**.

#### Configure Seznam case mail

1. In Seznam Email Profi, connect the mail domain you control and create a real mailbox
   for the application. Enable the domain's catch-all and direct it to this mailbox.
   Use a domain dedicated to case mail if your existing domain already receives mail elsewhere.
   [Seznam domain setup](https://o-seznam.cz/napoveda/email/profi/pridani-domeny/napojeni-existujici-domeny/)
   and [catch-all instructions](https://o-seznam.cz/napoveda/email/profi/organizace-domeny-a-schranky/domenovy-kos/).
2. Set `CW_SEZNAM_MAILBOX` to that full email address and `CW_SEZNAM_PASSWORD` to its
   mail-client credential in the service environment. Supply `CW_SEZNAM_REPLY_DOMAIN` only
   when the catch-all uses another domain. The Python client uses TLS on SMTP port 465
   and IMAP port 993. [Provider settings](https://o-seznam.cz/napoveda/email/mohlo-by-se-hodit/postovni-programy-a-aplikace/).
3. Use the same `GMAIL_TOKEN_DB` path and `PUBLIC_BASE` for the Flask sign-in service
   and Streamlit. Expose `/auth/account/new` and `/auth/account/login` over HTTPS using
   the supplied nginx routes. Restart both services after updating the environment.

Each case thread gets a random reply address. The app associates inbound mail with the
address or a reference to a message sent in that thread. It checks for replies when the
case is opened, every minute while displayed, on **Check for replies**, and during an
automated step. Seznam holds incoming mail while the user is away. An inbox refresh
only imports correspondence. The existing communication policy controls workflow sends.
If SMTP delivery is uncertain, the conversation marks the message and automatic retries
of that draft are suppressed.

Local accounts and revocable sessions live in the sign-in database. Seznam cases and
the full MIME messages live in `seznam/cw_store.sqlite` beside the default case database
(override with `CW_SEZNAM_CASE_DB`). Back up both databases. The standalone Gmail-based
tools continue to use their existing case database. Development recipient redirects
also apply to Seznam.

Supported operations include:

- Drafting a message from the complaint state
- Sending selected drafts
- Reading replies in the associated Gmail thread or in the Seznam case inbox
- Marking processed replies with a Gmail label or in the Seznam case history
- Combining email and phone history for the next decision

### Production safety

Production detection is intentionally strict.

- `CW_DEPLOY_ENV=prod` enables sends to the real business address.
- Development and debug modes redirect outbound mail to the configured test inbox.
- `CW_FORCE_TEST_INBOX=1` forces safe redirection even in a production-named directory.

When no usable business email can be found, production sending is blocked. The UI explains that the user can enter an email manually or allow Complaint Warrior to search the complaint, communication history, shared directory, known website/domain, and configured lookup providers.

---

## Phone behavior

The phone module can:

- Determine when phone follow-up is due after unanswered email.
- Limit automatic attempts for a given sent message.
- Place a call through the configured call provider.
- Store the returned transcript.
- Re-evaluate the complaint after the call.

### Direct-number safety

The selected stored phone number must be passed directly to the call layer. When a user supplied the number, automatic routing must not replace it.

Before a call, Complaint Warrior records an activity similar to:

```text
Phone call initiated
Calling Example Company at +12095551212.
```

The activity metadata includes the target number and its source. The call is blocked if the call agent cannot accept the selected direct number safely.

---

## Small Claim Court Warrior

The California small-claims extension can:

- Load eligible Complaint Warrior cases from SQLite.
- Prepare an SC-100-oriented case packet.
- Generate damages, timeline, and exhibit tables.
- Fill an uploaded or official SC-100 PDF on a best-effort basis.
- Validate PDF integrity, encryption, form fields, size, and searchability.
- Flatten the final filing PDF.
- Build an EFSP-ready ZIP with a filing manifest and SHA-256 hashes.
- Track e-filing status, envelope number, court case number, receipt, and rejection reason.
- Update Complaint Warrior only after actual submission is confirmed.

The assisted e-filing flow supports a conservative allow-list of California counties whose public materials identify small claims as electronically fileable. Availability must still be checked at submission time because a court may exclude a specific filing type or filing code.

Electronic filing normally requires an approved Electronic Filing Service Provider. The project supports:

1. A configured enterprise/private EFSP API.
2. Human-assisted upload through an approved provider portal.
3. Mail or in-person fallback when e-filing is unavailable.

Court filing and service of process are separate steps.

---

## Representative project structure

The exact repository layout may evolve, but the core deployment typically contains:

```text
complain_warrior/
├── cw_app_phone.py                    # Main Streamlit interface
├── complaint_manager_phone.py         # Complaint workflow and contact logic
├── text_processor.py                  # LLM/rule-based text and decision processing
├── storage.py                         # Complaint and call-result SQLite stores
├── call.py                            # Phone-agent/Twilio integration
├── gmail_oauth_server.py              # Gmail OAuth callback service
├── gmail_token_store.py               # Gmail token persistence
├── small_claim_court_warrior.py       # California court-packet application
├── charge_back_initiator/             # Optional chargeback module
├── cw_regulatory/                     # Optional regulatory module
├── cw_uploads/                        # User-uploaded evidence
├── cw_store.sqlite                    # Complaint state database
├── cw_companies.sqlite                # Shared company/contact database
├── cw_gmail_tokens.sqlite             # Gmail OAuth token database
├── requirements.txt
└── README.md
```

---

## Requirements

- Python 3.9 or newer
- Streamlit 1.41 or newer
- Flask and Werkzeug 2.3 or newer for sign-in
- SQLite
- `requests`
- Google API client and OAuth libraries
- ReportLab
- `pypdf`
- `pandas`
- Twilio or the phone provider expected by `call.py`
- Access to the configured LLM provider when AI-assisted text processing is enabled

The application has been kept compatible with Python 3.9. Use `Optional[str]`, rather than `str | None`, when adding annotations that must run on Python 3.9.

---

## Quick start

### 1. Clone the repository

```bash
git clone https://github.com/bgalitsky/complain_warrior.git
cd complain_warrior
```

### 2. Create a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

On Windows:

```powershell
py -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

At minimum, the small-claims module requires:

```text
streamlit>=1.41
pandas>=2.2
requests>=2.31
pypdf>=5.0
reportlab>=4.2
```

The primary application additionally requires the Google/Gmail, phone-provider, and LLM dependencies imported by its modules.

### 4. Configure environment variables

Create a local shell configuration or service environment. Never commit real secrets.

```bash
export CW_DB_PATH="$PWD/cw_store.sqlite"
export CW_COMPANIES_DB="$PWD/cw_companies.sqlite"
export CW_SUBSCRIPTIONS_DB="$PWD/cw_companies.sqlite"
export GMAIL_TOKEN_DB="$PWD/cw_gmail_tokens.sqlite"

export CW_DEPLOY_ENV="dev"
export CW_FORCE_TEST_INBOX="1"
export PUBLIC_BASE="https://your-public-host.example"

# Optional business discovery
export CW_GOOGLE_PLACES_API_KEY=""
export CW_CONTACT_LOOKUP_API_URL=""
export CW_CONTACT_LOOKUP_API_TOKEN=""

# Optional external modules
export CW_CHARGE_BACK_APP_URL="/charge_back_initiator/"
export CW_REGULATORY_APP_URL="/cw_regulatory/"
export CW_SMALL_CLAIMS_APP_URL="/small_claim_court_warrior/"
export CW_SOCIAL_SHARE_URL=""

# Optional EFSP gateway
export CW_EFSP_API_URL=""
export CW_EFSP_API_TOKEN=""
export CW_EFSP_PROVIDER_NAME="Configured EFSP API"
```

Configure the credentials expected by `text_processor.py`, `call.py`, and the Gmail OAuth service separately. Common deployments may require variables such as an LLM API key and phone-provider credentials.

### 5. Start Gmail OAuth

Run the OAuth callback service used by your deployment, for example:

```bash
python gmail_oauth_server.py
```

Set `PUBLIC_BASE` to the externally reachable base URL. The Streamlit sidebar uses:

```text
${PUBLIC_BASE}/auth/start
```

for the Gmail connection flow.

### 6. Start Complaint Warrior

```bash
streamlit run cw_app_phone.py
```

For a server deployment:

```bash
streamlit run cw_app_phone.py \
  --server.address 0.0.0.0 \
  --server.port 8501
```

### 7. Start Small Claim Court Warrior

```bash
streamlit run small_claim_court_warrior.py \
  --server.address 0.0.0.0 \
  --server.port 8502
```

---

## Important environment variables

| Variable | Purpose | Default |
|---|---|---|
| `CW_DB_PATH` | Complaint and call-result database | `cw_store.sqlite` |
| `CW_COMPANIES_DB` | Shared business-contact database | `cw_companies.sqlite` |
| `CW_SUBSCRIPTIONS_DB` | Subscription database; can share the company DB | `cw_companies.sqlite` |
| `GMAIL_TOKEN_DB` | Gmail OAuth token database | `cw_gmail_tokens.sqlite` |
| `PUBLIC_BASE` | Public base URL for OAuth links | Empty |
| `CW_AUTH_GUIDE_URL` | Gmail setup guide | `${PUBLIC_BASE}/downloads/Gmail%20Authentication.pdf` |
| `CW_DEPLOY_ENV` | `prod`, `dev`, `development`, `test`, or `debug` | Directory-based detection |
| `CW_FORCE_TEST_INBOX` | Force safe email redirection | Disabled |
| `CW_PROD_DIR_NAME` | Directory name treated as production | `prod` |
| `CW_LOGO_PATH` | Logo displayed by Streamlit | `complaint_warrior.png` |
| `CW_GOOGLE_PLACES_API_KEY` | Optional business phone/website discovery | Empty |
| `CW_CONTACT_LOOKUP_API_URL` | Optional private contact resolver | Empty |
| `CW_CONTACT_LOOKUP_API_TOKEN` | Bearer token for private resolver | Empty |
| `CW_CONTACT_LOOKUP_TTL_HOURS` | Lookup cache period | `24` |
| `CW_CONTACT_HTTP_TIMEOUT` | Public lookup timeout in seconds | `12` |
| `CW_CONTACT_MAX_HTML_BYTES` | Maximum downloaded HTML per page | `2000000` |
| `CW_EFSP_API_URL` | Optional filing gateway | Empty |
| `CW_EFSP_API_TOKEN` | Filing gateway bearer token | Empty |
| `CW_EFSP_PROVIDER_NAME` | Display name of filing gateway | `Configured EFSP API` |

---

## Database model

### `cw_store.sqlite`

The main database stores complaint ownership and serialized complaint state. Depending on enabled modules, it can also contain:

- `complaints`
- `call_results`
- `small_claim_packets`
- `small_claim_efilings`

Each complaint is scoped to an application-user email. External modules must apply the same owner filter before showing cases.

### `cw_companies.sqlite`

The shared company database can contain:

- `subscribed_companies`
- `business_contacts`

The business-contact table is a reusable directory. The subscription table controls subscribed-company workflow and must not be inferred merely from contact discovery.

### `cw_gmail_tokens.sqlite`

Stores OAuth token JSON by Gmail identity key. Restrict file permissions and do not commit it.

---

## Manual, draft-only, and automated modes

Complaint Warrior supports three communication policies:

- `manual` — generate drafts and require explicit user actions.
- `draft_only` — prepare drafts without sending.
- `auto_send` — allow eligible automated sends when the application is trusted and configured.

The Streamlit **Trusted** toggle should only be enabled after the user has verified:

- The selected complaint
- The business identity
- Email and phone contacts
- Deployment mode
- Connected Gmail identity
- Phone-provider configuration

---

## Deployment notes

A typical EC2 deployment uses:

- A production directory such as `/home/ec2-user/prod`
- A separate development directory
- Streamlit processes on internal ports
- Nginx for reverse proxying and static downloads
- A public HTTPS endpoint or tunnel for OAuth and phone callbacks
- Shared absolute paths for SQLite databases

Use absolute database paths so every module reads and writes the same files:

```bash
export CW_DB_PATH=/home/ec2-user/shared/cw_store.sqlite
export CW_COMPANIES_DB=/home/ec2-user/shared/cw_companies.sqlite
export CW_SUBSCRIPTIONS_DB=/home/ec2-user/shared/cw_companies.sqlite
export GMAIL_TOKEN_DB=/home/ec2-user/shared/cw_gmail_tokens.sqlite
```

Back up databases before deploying schema or workflow changes:

```bash
cp cw_store.sqlite "cw_store.sqlite.$(date +%Y%m%d-%H%M%S).bak"
cp cw_companies.sqlite "cw_companies.sqlite.$(date +%Y%m%d-%H%M%S).bak"
```

---

## Security and privacy

- Do not commit API keys, OAuth tokens, SQLite user databases, call recordings, or evidence files.
- Apply restrictive filesystem permissions to token and complaint databases.
- Use HTTPS for OAuth and phone callbacks.
- Keep production and development email-routing modes visibly distinct.
- Never place a phone call unless the exact target number is shown and logged.
- Treat automatically discovered contacts as candidates until reviewed.
- Avoid collecting information unrelated to the consumer dispute.
- Redact payment-card numbers, government identifiers, medical information, and unrelated personal data from court exhibits.
- Use an approved payment-token mechanism for any court filing fees; do not store raw card numbers.
- Review provider terms before automating website, directory, Gmail, phone, or EFSP interactions.

Recommended `.gitignore` entries:

```gitignore
.venv/
__pycache__/
*.py[cod]
.env
.streamlit/secrets.toml

*.sqlite
*.sqlite3
*.db
*.bak

cw_uploads/
*.mp3
*.wav
*.mp4

client_secret*.json
token*.json
```

---

## Troubleshooting

### `unsupported operand type(s) for |: 'type' and 'NoneType'`

The server is running Python 3.9 or older. Replace annotations such as:

```python
selected_complaint_id: str | None
```

with:

```python
from typing import Optional
selected_complaint_id: Optional[str]
```

### `st.session_state.<key> cannot be modified after the widget ... is instantiated`

Do not reset widget-backed keys after rendering the widget in the same run. Use `on_click` callbacks so form initialization occurs before Streamlit reconstructs the widgets.

### User-entered phone was replaced by a discovered phone

Verify that:

1. The phone is saved in the complaint.
2. Its field source is recorded as user-entered/confirmed.
3. `ensure_business_contacts(..., require_phone=True)` exits when the phone exists.
4. `call.py` accepts the selected direct phone argument.
5. The log displays the exact number before calling.

### Production email is blocked

Confirm the Company/business email field. When it is blank, Complaint Warrior searches the complaint and actual communication history, shared business contacts, known website or email domain, and configured lookup providers. If no reliable result is found, enter or verify the address manually.

### Gmail is not connected

Confirm that:

- The OAuth service is running.
- `PUBLIC_BASE` points to the reachable callback host.
- `GMAIL_TOKEN_DB` points to the same token database used by the OAuth service.
- The selected Gmail identity exists in the sidebar.

### Small-claims e-filing is unavailable

A county may support civil e-filing but exclude initial small-claims claims or a specific filing code. Verify the exact court, case type, document, and approved EFSP before submission. Use the generated printable packet when electronic filing is not available.

---

## Development guidelines

- Keep consequential actions human-reviewable.
- Preserve owner isolation in every module.
- Add database migrations defensively with `CREATE TABLE IF NOT EXISTS` and column checks.
- Do not mark a complaint as submitted to court merely because a packet was generated.
- Do not overwrite user-confirmed contacts.
- Do not infer subscription status from a discovered business contact.
- Do not silently route a phone call to a number different from the displayed target.
- Log important state transitions without exposing tokens or sensitive infrastructure details.
- Maintain Python 3.9 compatibility unless the minimum version is intentionally raised.

Before deployment:

```bash
python -m py_compile cw_app_phone.py complaint_manager_phone.py small_claim_court_warrior.py
```

Then test at minimum:

1. User isolation between two accounts.
2. New complaint initialization and addition.
3. Existing complaint loading.
4. User-entered contact authority.
5. Shared contact reuse.
6. Draft generation and production recipient preview.
7. Direct-number phone routing and visible logging.
8. Complaint deletion confirmation.
9. Small-claims packet generation without premature submission status.
10. Database backup and restart behavior.

---

## Roadmap

Potential future work:

- Provider-neutral contact-resolution adapters with confidence comparison.
- Contact verification and correction history.
- Structured evidence extraction and duplicate detection.
- Expanded chargeback and regulatory agency integrations.
- State-specific small-claims modules outside California.
- Process-server integration and proof-of-service tracking.
- Court status synchronization through contracted provider APIs.
- Test fixtures and CI workflows for database and Streamlit state transitions.
- Role-based access and encrypted secret storage.
- Audit export for all externally consequential actions.

---

## Disclaimer

Complaint Warrior supports organization, drafting, communication, and workflow tracking. Users remain responsible for verifying facts, recipients, telephone numbers, filing deadlines, jurisdiction, service requirements, court forms, fees, and legal strategy. Court rules and provider capabilities can change. Consult the relevant court, agency, financial institution, service provider, or qualified attorney when appropriate.

---

## License

Add a `LICENSE` file before distributing the project publicly, and replace this section with the selected license and copyright notice.
