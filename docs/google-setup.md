# Gemini with a Google AI subscription

Google AI subscriptions include a monthly Gen AI & Cloud credit, $10 to $100
a month depending on the plan, that pays for the Gemini API. This guide sets
up `gemini-api`, which transcribes with Gemini Transcribe Live 1
(`gemini-transcribe-live-1`), so that dictation runs on that credit.

Gemini Transcribe Live 1 costs about $0.38 per hour of audio ($0.0038 per
minute of input audio plus $0.0026 per minute of text output), so $10 covers
about 26 hours of dictation a month. API use paid this way is on Google's paid
tier, where Google does not use what you send to improve its products.

## 1. Claim the monthly credit

The credit is claimed on the Google Builders Hub, signed in with the Google
account that holds the subscription:

1. Open [me.developers.google.com/benefits](https://me.developers.google.com/benefits).
2. Find the monthly Gen AI & Cloud credits card, titled with the plan's
   amount, such as **$10 monthly Gen AI & Cloud credits**. It shows the month
   and an **Expiring on** date one year later.
3. Choose a **Billing account**. Only active accounts are listed. If none
   appears, create one with a payment method in the
   [Cloud Console](https://console.cloud.google.com/billing).
4. Check **Always use this billing account** so future monthly credits apply
   automatically.
5. Click **Apply**. The card then shows the credit in the billing account's
   currency, with its **Remaining balance**.

## 2. Link the API project to billing

1. Sign in to [Google AI Studio](https://aistudio.google.com/) with the same
   account. The first visit asks you to accept the Gemini API Additional Terms
   and Google's privacy policy.
2. Open [API Keys](https://aistudio.google.com/api-keys) from the menu on the
   left. It lists a **Default Gemini API Key** in a **Default Gemini Project**
   that AI Studio created, on the free tier. Click **Set up billing** in its
   **Billing Tier** column.
3. Choose the billing account that received the credit and continue.
4. AI Studio opens **Buy credits**. The Gemini API draws from a **Cloud
   Prepay** balance, and the subscription's credit applies only while this
   balance is above zero, so a one-time purchase is required. Under
   **Payment amount**, choose the smallest amount and leave **Auto-reload**
   off. Purchased credit pays only for the Gemini API, is not refundable, and
   expires one year after purchase.
5. Click **Pay now**. Google opens a window for your card's 3-D Secure check,
   such as an approval in your bank's app.
6. AI Studio confirms the payment, then that the billing account and the
   project are linked and the paid tier is active.

The key's **Billing Tier** now shows the billing account with **Tier 1 ·
Prepay**. The [Billing](https://aistudio.google.com/billing) page shows the
purchased **Credit balance** and the subscription's credit as **eligible GCP
credits**.

## 3. Cap the monthly spend

A spend cap at or below the monthly credit keeps dictation from charging the
card:

1. Open [Spend](https://aistudio.google.com/spend).
2. Click **Set spend cap** (or **Edit spend cap** once one is set).
3. Under **Monthly spend cap**, enter an amount just below the monthly credit
   in the billing account's currency, and click **Save**.

## 4. Create a key for Voxmasq

1. On [API Keys](https://aistudio.google.com/api-keys), click **Create API
   key**.
2. Under **Name your key**, enter a name such as `Voxmasq`, keep the project
   under **Choose an imported project**, and click **Create key**.
3. **API key details** shows the key. Click **Copy key**.

A separate key can be deleted later without affecting other apps. Click the
key in its row to show **API key details** again.

## 5. Give the key to Voxmasq

```sh
voxmasq backend configure gemini-api
```

This prompts for the key, checks it with Google, and saves it to
`~/.config/voxmasq/credentials/gemini-api`. The settings app does the same on
the **Transcription** page. If `GEMINI_API_KEY` is set in the environment, it
takes precedence over the saved key.

To check the saved key manually:

```sh
curl -s -o /dev/null -w '%{http_code}\n' \
  -H "x-goog-api-key: $(cat ~/.config/voxmasq/credentials/gemini-api)" \
  https://generativelanguage.googleapis.com/v1beta/models/gemini-transcribe-live-1
```

It prints `200` for a working key and `401` for a rejected one.

## Where to watch usage

- [Billing](https://aistudio.google.com/billing): Credit balance, eligible
  credits, and cost. Costs take a few hours to appear, and sometimes more than
  a day.
- [Usage](https://aistudio.google.com/usage): Requests.
- [Spend](https://aistudio.google.com/spend): Spend against the monthly cap.

## Notes

- The monthly credit belongs to the subscription's primary account. It does not
  apply to Google Workspace accounts or family members.
- Google One AI credits are separate and do not pay for the API.
- AI Studio's chat quota from the subscription does not cover API calls.
- Without a subscription, the default key from step 2 works on the free tier
  without billing. Google may then use what you send to improve its products,
  and its terms allow only paid services for apps offered to users in the
  European Economic Area, Switzerland, or the United Kingdom.
