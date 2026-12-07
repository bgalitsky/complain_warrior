# Complaint Warrior Form Assistant 0.4.6

This extension fills supported blank fields in the current website form from the
Complaint Warrior case selected in the same browser profile. The server may enrich
the case with a small allow-list of facts extracted from attached PDF/text documents.

## Install in Microsoft Edge

1. Extract this ZIP to a permanent folder. Do not run it from inside the ZIP.
2. Open `edge://extensions`.
3. Turn on **Developer mode**.
4. Click **Load unpacked**.
5. Select the extracted `complaint-warrior-extension-0.4.6` folder - the folder
   that directly contains `manifest.json`.
6. Open Edge's Extensions menu and pin **Complaint Warrior Form Assistant**.

## Install in Google Chrome

Follow the same procedure at `chrome://extensions`: enable **Developer mode**,
click **Load unpacked**, and select the extracted folder containing `manifest.json`.

## Update an older unpacked version

Extract this release into a new permanent folder. On the extensions page, remove the
old Complaint Warrior extension, then load the new folder. Confirm version **0.4.6**.
Using a new folder avoids a half-old, half-new extension.

## Use it

1. Sign in to Complaint Warrior in this same Edge/Chrome profile.
2. Open the complaint and select it in Complaint Warrior.
3. Attach relevant PDF or text documents to the complaint and save the complaint.
4. Open the company's saved portal in the same browser profile. Sign in directly
   on the company site and click the pinned **CW** icon once in that tab.
5. CW follows the case through new pages and forms on the saved portal. It fills
   supported blank fields and advances a navigation-only page with a single
   **Proceed** control.
6. Review and submit each form yourself. CW detects the next form in the same
   tab. Use **Stop following portal** in the message to end the workflow.
7. If the site moves you to a different domain or tab, click CW when you reach
   the intended form on the saved portal. On other form sites, clicking CW
   performs a single fill.

CW maps known fields locally. It uses OpenAI to match remaining blank field labels
and types when enabled on the server. Your portal sign-in stays in your browser.
To review a separate set of matches yourself, select **Inspect this form with
OpenAI** in the CW message, then **Match fields from my browser** in Complaint
Warrior. Approve with **Use these matches for autofill** and click **CW** on the
original form within 15 minutes. Clear any existing value you want CW to replace.

## Attachment facts

The server currently extracts only an allow-list of form facts such as rental
agreement/order/invoice/reservation identifiers, profile numbers, and vehicle
registration. Explicit database values win. Passwords, passport and driving-licence
numbers, payment cards, signatures, and credentials are not extracted.

PDFs must contain extractable text; scanned image-only PDFs require OCR and are left
manual. Supported text files are TXT, MD, CSV, and LOG. Limits are applied to file
count, file size, pages, and extracted text.

## Troubleshooting

- **CW returned invalid complaint data**: update both the server files and extension.
- **No supported fields found**: open the actual form page, not its login or landing page.
- **Login expired**: sign in to Complaint Warrior again in the same browser profile.
- **No complaint selected**: reopen CW and select the desired complaint.
- **Rental number was not filled**: confirm the document is attached to that complaint,
  contains selectable text, restart the updated server, and click CW again.


