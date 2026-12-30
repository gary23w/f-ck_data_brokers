# f*ck_data_brokers.py

![The man in the fedora gives the signal, a small shredder finds a data broker, buries him in letters and shreds the photos and IDs he collected](assets/banner.gif?raw=true)

[![Tests](https://img.shields.io/github/actions/workflow/status/gary23w/f-ck_data_brokers/tests.yml?branch=main&label=Tests&style=flat-square&labelColor=000000)](https://github.com/gary23w/f-ck_data_brokers/actions/workflows/tests.yml)
[![Stars](https://img.shields.io/github/stars/gary23w/f-ck_data_brokers?style=flat-square&labelColor=000000&color=2e2e2e)](https://github.com/gary23w/f-ck_data_brokers/stargazers)
[![Forks](https://img.shields.io/github/forks/gary23w/f-ck_data_brokers?style=flat-square&labelColor=000000&color=2e2e2e)](https://github.com/gary23w/f-ck_data_brokers/forks)
[![License](https://img.shields.io/github/license/gary23w/f-ck_data_brokers?style=flat-square&labelColor=000000&color=2e2e2e)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/gary23w/f-ck_data_brokers?style=flat-square&labelColor=000000&color=2e2e2e)](https://github.com/gary23w/f-ck_data_brokers/commits/main)

🌐 **[Language guides](https://github.com/gary23w/f-ck_data_brokers/wiki/Language-guides)**　[English](#use-it-without-ai) · [简体中文](https://github.com/gary23w/f-ck_data_brokers/wiki/Chinese-Simplified) · [繁體中文](https://github.com/gary23w/f-ck_data_brokers/wiki/Chinese-Traditional) · [Português](https://github.com/gary23w/f-ck_data_brokers/wiki/Portuguese) · [Español](https://github.com/gary23w/f-ck_data_brokers/wiki/Spanish) · [Français](https://github.com/gary23w/f-ck_data_brokers/wiki/French)

**[Opt out of all eligible brokers where you live](#opt-out-of-all-eligible-brokers)** · [Coverage by location](docs/batch-coverage.md) · [Broker-by-broker sources](docs/batch-sources.csv)

[Official website](https://databrokers.dev/) [Databrokers Myth Debunked](https://databrokers.dev/#myth)

[![Join the Agent Garrett Discord](https://img.shields.io/badge/Discord-Join%20Agent%20Garrett-2e2e2e?style=flat-square&labelColor=000000&logo=discord&logoColor=00ef72)](https://agent.garrettstimpson.ca/discord)

Are you a data broker? [Read this](https://garrettstimpson.ca/posts/2026/12/18/dear-data-brokers/)

> **Free and open source, for anyone to use. By using it you accept the [policy](policy.md):** you send the letters and you are responsible for them. The people who make this tool are not responsible for how anyone uses it.

I remove people's data from data brokers. It is one of my main part-time jobs, and it has been a wild ride.

All I want to do is help people. In the world of AI, that has become next to impossible. From where I sit, data brokers have ramped up production almost 1000x since GPT-4 came out. Every scraper got smarter, every profile got fatter, and every "people search" site got a hundred cousins.

Then it hit me: I do not have a trillion dollars. By my rough estimate that is what it would cost in compute to clean up everyone's data for them, properly and automatically. I cannot do it for everyone.

I am fed up with what everyone is put through. So here is my response:

**`f*ck_data_brokers.py`**

One Python file. No dependencies. Free. It runs on your computer, keeps your details on your computer, and makes data brokers delete you.

## Star this repository

Every star is one more person these companies have to answer. The more stars, the sooner they learn their lesson.

It costs you one click. It costs them a compliance department.

## The platinum option: let Agent Garrett do it

This tool is free and always will be. It is also work: nearly 900 companies, their excuses, their forms, their silence, and then next month they collect you again.

[Agent Garrett](https://agent.garrettstimpson.ca/remove) is the service I built to do all of it for you. Set it and forget it (you can do it for free with this tool if you cannot afford the subscription!).

**Persistence is the point.** Agent Garrett does not get bored and does not get tired. It sends every request, reads and answers what brokers write back, follows up when one goes quiet, and checks again every month.

## Who these people are

Data brokers are companies you have never heard of. They collect your name, your address, your phone number, your relatives and your habits, without asking. They sell all of it to anyone with a credit card. Then they write "we value your privacy" at the bottom of the page and expect you to keep a straight face.

More than 700 of them signed a government registry admitting, in writing, that selling people is their business. That makes them very easy to find.

## What this does to them

1. Gets the list of registered data brokers. All 600 and more.
2. Writes each one a real legal deletion and opt-out letter in your name, quoting the law where you live.
3. Sends the letters from your own free mailbox, or hands them to you ready to send.
4. Reads what they write back and tells you which excuse it is and what to answer.
5. Chases the ones that go quiet and tells you where to file a complaint about the ones that refuse.

The tool is rude about data brokers. The letters are not. They are firm, correct and legal, because the goal is to leave a broker with nothing to hide behind.

## What you need

- Python 3.8 or newer. Check with `python --version`. If you do not have it, get it free from [python.org](https://www.python.org/downloads/).
- An email address. A free one is fine.

That is all. No account, no subscription, no AI required.

## Use it without AI

Download the ZIP (the green **Code** button, then **Download ZIP**), unzip it, open a terminal in that folder, and run:

```
python fuck_data_brokers.py
```

You get a menu. Go down the list:

1. **Set up or edit your details.** Enter your name and email and choose the jurisdiction for your request. You can also provide [other emails brokers may know](#can-i-use-hide-my-email-for-broker-replies), a city, town or village, a county or other region, and a country or territory.
2. **Get the list of data brokers.**
3. **Write the deletion letters.** It writes 20 at a time.
4. **Send them.** See below.
5. Come back when a broker answers, and pick **A broker answered. What now?** Paste the reply. It tells you what they are up to and writes your answer.
6. Now and then, pick **Chase the quiet ones**. They will be quiet. They are counting on you giving up.

In menu option 2, choose a geographic region to list its brokers, or select all brokers. Entries without recorded regional coverage have their own option.

Every menu item is also a command, if you prefer: `python fuck_data_brokers.py --help`.

`list` shows every request on one line: its reference, when it went, where it stands, the company, and the company's own number for it once a reply gives one. A follow-up or a complaint that quotes their number shows the request reached them. To share the list, `list --hide` leaves out the companies and their numbers.

`list` also shows which companies you’ve written to share an email address. When a company names its subsidiaries in a filing or privacy notice, we can show those connections too. Run `status` for the source and date of each group. Each company gets its own letter and answers separately. `list --hide` leaves out these connections.

**Or install it** with pip, lists included:

```
pip install fuck-data-brokers
```

Then type `fuck-data-brokers` wherever this page says `python fuck_data_brokers.py`. Update with `pip install -U fuck-data-brokers`.

## AI providers: erasure and training objection

The `ai_providers` list in `src/fuck_data_brokers/data/platforms.json` is separate from data brokers and from the other `app-*` platforms. It currently covers Anthropic, OpenAI and Mistral AI, using only contact routes published by the companies. AI entries use `ai-*` keys and the type `ai-provider`.

Run `python fuck_data_brokers.py ai` to see their privacy routes. For writing, use the **exact full provider name or stable `ai-*` key**; partial matches are not accepted. Use `letters --match "Anthropic"` for an email route or `forms --match "Mistral AI"` for a form-only route. Use `skip "Full provider name"` to opt out. Nothing is sent automatically, and `auto --send` excludes all `ai-*` letters and follow-ups; review and send manually if you choose. These requests are available for every EU/EEA jurisdiction, using the national text where available and the generic GDPR text otherwise. `--everything` does not apply to AI providers and never closes their account.

The letter asks for erasure under Article 17 where a ground applies, objection to future training and improvement uses under Article 21(1), withdrawal of consent under Article 7(3), and notification of recipients under Article 19. It covers your own data, training and derived datasets, device and usage telemetry, and device-inspection or fraud-prevention data. The Umber Finch paragraph is included only for Anthropic. The letter asks for the legal basis, sources and datasets, the model's anonymity status, and proportionate measures if it is not anonymous; it does not promise that already-trained model weights can simply be deleted.

Official background: [Anthropic's account of the December 2026 test](https://support.claude.com/en/articles/19289096-removing-a-fraud-prevention-test-from-claude), [Anthropic's training-data rights notice](https://privacy.claude.com/en/articles/15865314-privacy-rights-requests-relating-to-anthropic-s-training-data), and [Anthropic's model-improvement controls](https://privacy.claude.com/en/articles/12109829-how-do-i-change-my-model-improvement-privacy-settings). The MCP tool `fdb_ai` exposes the same separate list.

## Sending the letters, for free

You do not need to pay for an email service. Pick whichever is easier.

**The send page (no setup at all).** After writing letters, the tool gives you a page called `send.html` in the `outbox` folder (`optout-send.html` if you ran `optout-all`). Open it in your browser. Each letter has a button that opens it in your email, already addressed and written. Press send. Next. If the button does not open your email, the page also has copy buttons for the address, the subject and the letter. When you are done, run `python fuck_data_brokers.py sent all` so the clock starts.

**Let the tool send them.** Run `python fuck_data_brokers.py send`. It knows the servers for Gmail, Yahoo and iCloud. For other providers, enter the sending server when asked. You can include a port, for example `127.0.0.1:1025`. Use your provider’s *app password*. By default the tool forgets it when it exits.

If your mail server refuses one letter, for example as spam or because the broker’s mailbox is full, that letter stays queued, the result says why and the others still go. The next run tries it after the rest. Three refusals in a row stop the run.

### Proton Mail Bridge and custom servers

Run `python fuck_data_brokers.py setup --mail bridge` to save the servers and usernames shown in Bridge. The defaults are SMTP at `127.0.0.1:1025` and IMAP at `127.0.0.1:1143`, both using STARTTLS. Match the ports and connection modes in [Bridge settings](https://proton.me/support/comprehensive-guide-to-bridge-settings). Use the password Bridge generates. If certificate verification fails, export Bridge’s TLS certificate and choose its PEM file inside your home directory in setup. For a certificate stored elsewhere, set `FDB_MAIL_CA_FILE`. Keep the private key separate. The tool checks the server’s name and certificate before login.

For other providers use `setup --mail smtp`. Choose `ssl` for TLS from the first byte or `starttls` to upgrade before login. Server settings go in `mail.json` beside your records. To let scheduled runs sign in, add `--remember` to either setup command. Passwords go to Windows Credential Manager, macOS Keychain or Linux Secret Service (requires `/usr/bin/secret-tool`). If the password manager is unavailable, use environment variables. Run `setup --mail clear` to remove saved settings and credentials.

Environment variables take precedence. Both `FDB_SMTP_` and `FDB_IMAP_` accept `HOST`, `PORT`, `SECURITY`, `USER` and `PASS` as suffixes. For example, use `FDB_IMAP_HOST=127.0.0.1`, `FDB_IMAP_PORT=1143`, and `FDB_IMAP_SECURITY=starttls`. IMAP otherwise defaults to TLS on 993 and can reuse the SMTP login. `FDB_MAIL_CA_FILE` adds a trusted certificate for these two connections. Saved passwords are tied to the configured server settings.

A separate mailbox can keep replies out of your main inbox. [Using Hide My Email or another alias?](#can-i-use-hide-my-email-for-broker-replies)

### Microsoft 365 or Outlook with Microsoft Graph

Run `python fuck_data_brokers.py setup --mail graph` with the client ID of your own [public client app registration](https://learn.microsoft.com/en-us/entra/identity-platform/scenario-desktop-app-registration). Enable public client flows. Use delegated `User.Read`, `Mail.Send` and `Mail.Read` permissions. Enter your tenant ID or use `common` for a registration that accepts your account type.

Run `send` or `inbox` and follow the [Microsoft device sign-in](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code) prompt. The primary signed-in mailbox must match your first address in setup. Use `setup --mail graph --remember` to request offline access and keep a refresh token in your system password manager. For unattended runs you can also supply a current `FDB_GRAPH_ACCESS_TOKEN`. No mailbox password is needed.

API inbox checks cover the Inbox and spam or junk folders and use read-only operations. The same sender and request checks apply as with IMAP. A provider accepting a message starts the reminder clock. It does not prove delivery. If the connection fails during submission, check Sent before retrying. OAuth is available from the CLI only.

### Gmail with Google sign-in

Enable the Gmail API in your own Google Cloud project and create a [desktop OAuth client](https://developers.google.com/identity/protocols/oauth2/native-app). Set `FDB_GMAIL_CLIENT_SECRET` from that client and enter its client ID when you run `python fuck_data_brokers.py setup --mail gmail`. Open the printed sign-in URL in a browser on the same computer. The tool requests Gmail send and read-only permissions and checks that you signed in to your first setup address.

Without `--remember`, sign-in happens during `send` or `inbox`. Add `--remember` to the setup command to store a refresh token for scheduled runs. Keep the desktop client secret available in the environment for token refresh. A current `FDB_GMAIL_ACCESS_TOKEN` also works for unattended runs.

### Send through SimpleLogin

Use the mailbox that owns the alias as your first email in setup. Mark it reply-only and give the addresses brokers know if you want to keep that mailbox out of the letter. Otherwise the letter still lists it for lookup.

1. Set `FDB_SIMPLELOGIN_API_KEY` to your [SimpleLogin API key](https://app.simplelogin.io/dashboard/api_key). Keep it out of command arguments and chat.
2. Run `python fuck_data_brokers.py setup --simplelogin auto` to create one random alias per broker when sending. To reuse a particular alias, replace `auto` with its numeric ID. Use an enabled alias that forwards only to your configured mailbox. In automatic mode make it your default SimpleLogin mailbox.
3. Run `send` or `auto --send`. SimpleLogin creates or reuses the broker contact and relays your message through its [reverse alias](https://simplelogin.io/docs/getting-started/send-email/). This requires a plan with sending enabled. A failed lookup leaves the letter queued. Forwarded replies with an unfamiliar sender need manual review with `reply`.

Draft files still address the broker directly. Use the CLI to send through SimpleLogin. To resume direct sending, run `setup --simplelogin off`. Local alias IDs are retained for reuse. No aliases are deleted.

## Put it on a schedule

One command does everything that needs no decision from you:

```
python fuck_data_brokers.py auto
```

It refreshes the broker list, writes the next 20 letters, writes reminders for brokers that are late, and rebuilds your send page. Run it as often as you like; it never writes to the same broker twice. Add `--send` and it also sends, using a saved mail credential or the app password in the `FDB_SMTP_PASS` environment variable.

The first time you write or send letters yourself, the tool says plainly that some companies may not hold you yet and that the letter gives them your name and email, then asks once whether to go ahead. It remembers a yes. A scheduled `auto --send` never waits for that answer: it follows what you saved, and holds new first letters until you have answered.

Run it once a week and the whole list is covered in a few months without you thinking about it. On Linux or macOS, add a line to your crontab. On Windows, create a weekly task in Task Scheduler that runs the same command.

```
0 9 * * 1  python3 /path/to/fuck_data_brokers.py auto
```

To send from the schedule, put the password and the command in a small script and run that from cron:

```
#!/bin/sh
export FDB_SMTP_PASS='your app password'
python3 /path/to/fuck_data_brokers.py auto --send
```

Run `send` by hand once first and answer the question it asks. Until then a scheduled run writes letters and holds them. If you write the script on Windows, save it with Unix line endings (LF). Otherwise the shell reads `--send` as `--send` plus an invisible carriage return and fails with "unrecognized arguments" or "invalid choice". On the server, `dos2unix script.sh` fixes it. Keep the script private (`chmod 600`), since it holds your app password.

It can read the replies too. `python fuck_data_brokers.py inbox`, or `auto --inbox`, signs in to your mailbox with the same app password, only looks, and acts only on mail from the broker's own domain that names your request. No app password? Paste each reply into `reply`. It reads your spam folder too, because brokers' replies land there. If a mail rule files their replies into a folder, set `FDB_IMAP_FOLDERS` to the folders to read, for example `INBOX,Brokers,Junk` (IMAP only). If the connection drops partway, mail it already read that needs your own look is kept: `status` lists it and the next `inbox` shows it.

A broker that reports a successful opt-out may still hold your information. The request list shows **opted out, deletion unconfirmed** separately. That finishes an opt-out form like [OpenPeopleSearch’s](https://openpeoplesearch.com/Consumer). An email request for deletion still gets a reminder if the broker never confirms deletion.

## When a broker says "use our form"

Some will not act on an email. They want you on their web form, behind a CAPTCHA, because a company that scrapes the internet with bots would like to be sure you are not a bot.

Run `python fuck_data_brokers.py forms`. You get a page with a link to each broker's own form and copy buttons for exactly what to paste. You fill it in, you do the CAPTCHA, you press submit. Then tell the tool: `python fuck_data_brokers.py sent req-1a2b3c4d`.

When `list` says **form sheet written, not submitted**, run `forms --limit 0` to see the forms already waiting. `send` only sends email. `sent all` leaves forms alone, so record each submitted form by its reference.

Before you open one, run `python fuck_data_brokers.py checkform req-1a2b3c4d` to see which fields the page marks as required. It reads the broker's site or a known privacy form service without cookies or personal details. It never fills in or submits the form.

**An unmarked field may still be required.** JavaScript, later steps and server checks can ask for more. Confirm that the page takes privacy requests before entering anything. A free trial or newsletter signup will not file your request. If the tool cannot identify a form, look for the broker's published privacy request link.

If your network requires an HTTPS proxy for a site, the tool skips that form check. It cannot verify which address the proxy would contact. You can still open the form yourself.

### What if the form or verification link fails?

Use the reference from `list`. If the form fails or a verification link has expired, ask for a working link or another way to finish by email.

```
python fuck_data_brokers.py formproblem req-1a2b3c4d broken
```

Leave optional fields blank. If a form requires your street address, phone number or other personal details you want to keep private, decline them.

```
python fuck_data_brokers.py formproblem req-1a2b3c4d details
```

`checkform` only reads the page. `formproblem` takes the form off the waiting list and drafts one follow-up to the broker using the original reference. Review it on the send page. It goes out with `send` or a scheduled `auto --send`. Use `skip REF` to cancel the draft and restore the previous status.

If you have no working email thread, the request goes on hold. Nothing is sent or marked submitted. Check the broker’s own privacy page for another way to reach them. When you are ready to try again, run `formproblem REF retry`.

### What if the form requires ID?

If a form demands a photo of your ID, close the tab. They sell personal data. They are not getting more of it from you.

Then tell the tool, so the request does not die there:

```
python fuck_data_brokers.py noid req-1a2b3c4d
```

The request carries on in writing without the form. See [What happens when I refuse to send ID?](#what-happens-when-i-refuse-to-send-id)

## Use it with your AI

The tool is also an MCP server, so an AI assistant that supports MCP can do the boring part for you. You can [inspect its tools and their inputs on Glama](https://glama.ai/mcp/servers/gary23w/f-ck_data_brokers) before installing it.

Replace the example path with the real path to the file and add this to your AI app's MCP settings.

```json
{
  "mcpServers": {
    "fuck_data_brokers": {
      "command": "python",
      "args": ["/path/to/fuck_data_brokers.py", "mcp"]
    }
  }
}
```

Then say: *"Use fuck_data_brokers to get me deleted from data brokers."*

Your AI will ask who you are, fetch the broker list, write the letters, read the replies you give it, and write the answers. It is told to ask you before sending anything, never to invent your details, never to send an ID, and never to click a link from a broker.

If your AI has a browser, it can fill in a broker's form while you watch. You still do the CAPTCHA and press submit yourself.

They used AI to build a file on you. Use AI to make them delete it.

## What the excuses mean

| They say | It means | The tool does |
|---|---|---|
| "Your data has been deleted" | They say it is done | Closes the request |
| "We found no records" | They hold nothing on you | Closes the request |
| "We received your request" | A robot said hello | Keeps the clock running |
| "Please send your ID" | A seller of personal data wants more personal data | Writes a refusal |
| "Use our form" | They prefer a CAPTCHA to a letter | Puts it on your forms page |
| "Click this link to confirm" | Maybe real, maybe not | Tells you to check where the link goes; never clicks it |
| "We need more details" | Same trick, different wording | Writes a refusal |
| "We cannot process this" | They refused and hoped you would go away | Writes one answer, then a final notice |

A broker that refuses twice gets a final notice with seven days to act. After that, the tool tells you which privacy regulator takes complaints for your law and how to file. Regulators read those.

## What it will never do

- Send your street address, your birthday or your ID.
- Click a link in a broker's email.
- Get past a CAPTCHA for you.
- Write to a broker twice with the same request.
- Tell you that you are deleted when all it knows is that a letter was sent.

## Opt out of all eligible brokers

Use the [main branch ZIP](https://github.com/gary23w/f-ck_data_brokers/archive/refs/heads/main.zip) if your installed version does not have the `optout-all` command. Extract it and run the commands from that folder.

Choose **A** on the first menu page or run the following command. It works with every setup location. **Anywhere else** needs a country or territory with documented coverage.

```
python fuck_data_brokers.py optout-all
```

**Review once.** The tool shows eligible recipients for your saved location. Sellers of work contacts are left out unless you want them. To opt out of everyone, press **E** at the review or run `optout-all --everyone`. On a first run it asks where you live, then for your name and email if you go ahead. Coverage does not prove a company has your data. Your request can give it your name and email. Use `optout-all --preview` to see the list without saving anything, or `skip NAME` after setup to exclude a provider.

**Use your actual location.** Enter a country, the full name of a US state, `US-CA` for California or `Quebec`. Type `list` for the setup choices. With a broad European profile, enter your country. With a broad US profile, you can enter your state to include local directories or leave it blank to include only nationwide sources. For **Anywhere else**, an unknown or missing location stops the batch.

[Check the coverage table](docs/batch-coverage.md), [review the latest 24 brokers](docs/market-review.md) or [look up a broker and its sources](docs/batch-sources.csv). A California, Oregon or Texas registration qualifies a company for that state. A separate source is needed elsewhere. The batch leaves out unverified markets, user-added addresses, account platforms and phone carriers. A broker may still need you to identify a listing or verify an address on its own site.

* **S** sends the listed first emails through your mailbox and prepares the forms. **D** saves drafts and forms only. **Enter** cancels. Existing first drafts are reused. Pending replies and reminders stay in their own queue.
* A new HKJunkCall or Whoscall request needs your own **+852** or **+886** number respectively. Press Enter to leave that request out. The number stays in that request and its draft.
* Open the local forms page shown by the command. Complete verification and submit forms yourself. Record each submitted form with `sent REF`. Browser and phone controls have no reference.

You can run the command again after an interruption. It keeps sent history and skips outstanding requests. The batch leaves `business` settings alone and keeps its unsent first letters out of scheduled sends. Your mailbox provider may limit daily sending, especially for states with hundreds of registrations. Resume with `optout-all` to keep delivery limited to this group. The separate `letters`, `auto` and `send` commands still use their existing rules and may include other recipients.

## Opt out in Chinese, English or Portuguese

**Mainland China, Hong Kong, Macao and Taiwan** each have a [reviewed list with sources for each region](docs/regional-coverage.md). These locations use the same one-time command.

| Where you live | Email drafts | Form sheets | Browser or phone controls |
| --- | ---: | ---: | ---: |
| Mainland China | 8 | 4 | 1 |
| Hong Kong | 1 | 1 | 1 |
| Macao | 0 | 0 | 1 |
| Taiwan | 1 | 1 | 2 |

These counts leave out sellers of work contacts. Use `optout-all --everyone` to include them.

To choose just one provider, leave `business` off and use its full name.

```
python fuck_data_brokers.py letters --match "Lusha Systems, Inc"
python fuck_data_brokers.py forms --match AroundDeal
```

The first command prepares a Chinese and English email for review. The second prepares a local form sheet for you to submit yourself. Neither command sends anything. Run only the one you need. If you live elsewhere, keep your actual location and choose a language separately for a blank request.

Run `python fuck_data_brokers.py find` for the exact command for each local provider. In mainland China, `letters --match 企查查` prepares a support request and `forms --match 水滴信用` prepares the steps for contact verification. For phone-label emails, use `letters --match HKJunkCall --my-number` in Hong Kong or `letters --match Whoscall --my-number` in Taiwan. The tool asks for your own number separately and includes it in the draft.

[See what can be automated](docs/regional-coverage.md#what-the-tool-can-do-for-the-16-previously-manual-services). The batch includes eligible services from the 16 previously listed as self-service. Eight accept email requests. Five form sheets need you to submit the request. The remaining three open local browser controls or instructions for calling from the affected line. Opening a cookie control may change that browser’s settings.

`business on` saves only the work-contact providers you enable. Earlier settings without a saved list need a fresh opt-in. Check the list before enabling scheduled requests. A scheduled sender can deliver drafts created separately with `letters`.

[Download the offline guide and 69 templates](https://raw.githubusercontent.com/wiki/gary23w/f-ck_data_brokers/guides/regional-opt-outs.zip) · [简体中文使用指南](https://github.com/gary23w/f-ck_data_brokers/wiki/Chinese-Simplified) · [繁體中文使用指南](https://github.com/gary23w/f-ck_data_brokers/wiki/Chinese-Traditional)

To contact one company yourself, print a blank request. This works without setup. It leaves your saved details, mailbox and send queue alone.

```
python fuck_data_brokers.py optout cn --kind removal
python fuck_data_brokers.py optout hk
python fuck_data_brokers.py optout mo --lang pt
python fuck_data_brokers.py optout tw
python fuck_data_brokers.py optout general --lang zh-Hans
```

Choose the law separately from the language. Use `general` if you are unsure. The first line is the subject. Replace the brackets with the least information a verified recipient needs. The default asks to stop marketing and keeps your account open.

[See the language options, official forms and limits](docs/regional-opt-outs.md) · [简体中文](docs/regional-opt-outs.md#简体中文) · [繁體中文](docs/regional-opt-outs.md#繁體中文) · [Português](docs/regional-opt-outs.md#português)

## Where it works

Pick where you live in setup. The tool uses that choice to select local brokers and the wording of your request. Places marked **privacy policy** let you reach those brokers with a general request while local rights and complaint routes are still being checked.

| You live in | The letter quotes | Who takes complaints |
|---|---|---|
| California | California Consumer Privacy Act | California Privacy Protection Agency |
| New Jersey | New Jersey Data Privacy Act | New Jersey Division of Consumer Affairs |
| Virginia | Virginia Consumer Data Protection Act | Virginia Attorney General |
| Minnesota | Minnesota Consumer Data Privacy Act | Minnesota Attorney General |
| Nebraska | Nebraska Data Privacy Act | Nebraska Attorney General |
| New Hampshire | RSA 507-H, Expectation of Privacy | New Hampshire Attorney General |
| Oregon | Oregon Consumer Privacy Act | Oregon Department of Justice |
| Delaware | Delaware Personal Data Privacy Act | Delaware Department of Justice |
| Montana | Montana Consumer Data Privacy Act | Montana Office of Consumer Protection |
| Iowa | Iowa Code chapter 715D | Iowa Attorney General |
| Texas | Texas Business and Commerce Code chapter 541 | Texas Attorney General |
| Utah | Utah Consumer Privacy Act | Utah Division of Consumer Protection |
| Indiana | Indiana Code article 24-15, Consumer Data Protection | Indiana Attorney General |
| Kentucky | KRS 367.3611 to 367.3629 | Kentucky Attorney General |
| Maryland | Maryland Online Data Privacy Act | Maryland Attorney General's Consumer Protection Division |
| Rhode Island | Rhode Island Data Transparency and Privacy Protection Act | Rhode Island Attorney General |
| Colorado | Colorado Privacy Act | Colorado Attorney General |
| Connecticut | Connecticut Data Privacy Act | Connecticut Attorney General |
| Tennessee | Tennessee Information Protection Act | Tennessee Attorney General |
| Another US state | Your state's privacy law | Your state attorney general |
| Canada, outside Quebec | PIPEDA | Office of the Privacy Commissioner of Canada |
| Quebec | Law 25 | Commission d'accès à l'information |
| European Union, Norway, Iceland or Liechtenstein | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Spain | GDPR, Articles 17, 19 and 21, with [Ley Orgánica 3/2018](https://www.boe.es/eli/es/lo/2018/12/05/3) | [Agencia Española de Protección de Datos (AEPD)](https://www.aepd.es/preguntas-frecuentes/13-reclamaciones-ante-aepd-y-ante-otros-organismos-competentes/FAQ-1303-puedo-interponer-una-reclamacion-respecto-al-ejercicio-de-los-derechos-de-proteccion-de-datos) |
| Austria | GDPR, Articles 17, 19 and 21 | [Österreichische Datenschutzbehörde (DSB)](https://dsb.gv.at/eingabe-an-die-dsb/beschwerde) |
| Netherlands | GDPR, Articles 17, 19 and 21 | [Autoriteit Persoonsgegevens (AP)](https://www.autoriteitpersoonsgegevens.nl/een-tip-of-klacht-indienen-bij-de-ap) |
| Sweden | GDPR, Articles 17, 19 and 21 | [Integritetsskyddsmyndigheten (IMY)](https://www.imy.se/en/individuals/forms-and-e-services/report-incorrect-processing-of-your-personal-data/) |
| France | GDPR, Articles 17, 19 and 21 | [Commission nationale de l'informatique et des libertés (CNIL)](https://www.cnil.fr/fr/adresser-une-plainte) |
| Belgium | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Bulgaria | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Croatia | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Cyprus | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Czechia | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Denmark | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Estonia | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Finland | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Germany | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Greece | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Hungary | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Iceland | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Ireland | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Italy | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Latvia | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Liechtenstein | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Lithuania | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Luxembourg | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Malta | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Norway | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Poland | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Portugal | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Romania | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Slovakia | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| Slovenia | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| United Kingdom | UK GDPR, Articles 17, 19 and 21 | Information Commission's Office (ICO) |
| Brazil | LGPD, Article 18 | ANPD |
| Australia | Privacy Act 1988, Australian Privacy Principles 7 and 11 | Office of the Australian Information Commissioner |
| New Zealand | Privacy Act 2020, information privacy principles 3A, 6, 9, 10 and 11 | Office of the Privacy Commissioner |
| Switzerland | Federal Act on Data Protection, Articles 25, 30 and 32 | Federal Data Protection and Information Commissioner |
| Mexico | LFPDPPP, Articles 7 and 24 | Secretaría Anticorrupción y Buen Gobierno |
| South Africa | POPIA, sections 11 and 24 | Information Regulator |
| Japan | Act on the Protection of Personal Information, Articles 27 and 35 | Personal Information Protection Commission |
| Chile | Law 19.628, Articles 3, 4 and 12 | A civil court (Chile's data protection agency starts in October 2027) |
| Argentina | Law 25,326, Articles 16 and 27 | Agencia de Acceso a la Información Pública |
| Colombia | Law 1581 of 2012, Articles 8 and 15 | Superintendencia de Industria y Comercio |
| Ecuador | Organic Law on Personal Data Protection, Articles 15 and 16 | Superintendencia de Protección de Datos Personales |
| Peru | Law 29733 and its Regulation, Article 26.5 | Autoridad Nacional de Protección de Datos Personales |
| Uruguay | Law 18,331, Articles 15 and 21 | Unidad Reguladora y de Control de Datos Personales |
| Israel | Protection of Privacy Law, sections 13 and 17F | Privacy Protection Authority |
| India | Your broker's privacy policy until 13 May 2027, then the DPDP Act where it applies | The company's grievance officer first, then the Data Protection Board of India for covered grievances from that date |
| Nepal | The broker's own privacy policy | No route configured in this tool |
| Bhutan | The broker's own privacy policy | No route configured in this tool |
| Türkiye | [Law No. 6698](https://www.kvkk.gov.tr/Icerik/6649/Personal-Data-Protection-Law), Articles 7, 11 and 13 | Personal Data Protection Board |
| South Korea | [Personal Information Protection Act](https://elaw.klri.re.kr/eng_mobile/viewer.do?hseq=62389&key=15&type=sogan), Articles 35, 36 and 37 | KISA Privacy Call Center |
| Singapore | [Personal Data Protection Act 2012](https://sso.agc.gov.sg/Act/PDPA2012?WholeDoc=1), sections 16 and 25 | Personal Data Protection Commission |
| Mainland China | [Personal Information Protection Law](https://www.cac.gov.cn/2021-08/20/c_1631050028355286.htm), Articles 15, 24, 27, 44, 47 and 50 | The authority responsible for the processing under Article 65 |
| Macao | [Law 8/2005](https://www.al.gov.mo/file/colect/col_lei-08/po/3a.htm), Articles 11 and 12 | [Personal Data Protection Bureau](https://www.dspdp.gov.mo/en/complaints.html) |
| Hong Kong | [Personal Data (Privacy) Ordinance](https://www.pcpd.org.hk/english/resources_centre/publications/files/GN_DM_e.pdf), sections 35G and 35L | Privacy Commissioner for Personal Data |
| Taiwan | [Personal Data Protection Act](https://law.pdpc.gov.tw/EngLawContent.aspx?id=5&lan=E), Articles 3, 11, 13 and 20 | The authority responsible for the broker's industry |
| Thailand | [Personal Data Protection Act, B.E. 2562 (2019)](https://www.pdpc.or.th/wp-content/uploads/2023/12/2_Personal-Data-Protection-Act-2019.pdf), sections 30, 32 and 33 | Office of the Personal Data Protection Committee |
| Vietnam | [Law on Personal Data Protection No. 91/2025/QH15](https://congbao.chinhphu.vn/van-ban/luat-so-91-2025-qh15-45578.htm), Articles 1, 4, 14, 15 and 23; [Decree No. 356/2025/ND-CP](https://congbao.chinhphu.vn/van-ban/nghi-dinh-so-356-2025-nd-cp-468371.htm), Article 5 | Specialised personal data protection agency under the Ministry of Public Security |
| Philippines | Data Privacy Act of 2012, section 16(e) | National Privacy Commission |
| Albania | [Law No. 124/2024](https://www.idp.al/wp-content/uploads/2025/08/Eng-_Law-124_2024-_On-Personal-Data-Protection.pdf), Articles 15 and 19 | Commissioner for the Right to Information and Protection of Personal Data |
| Bosnia and Herzegovina | [Law on Personal Data Protection](https://www.azlp.ba/Gradani/default.aspx?id=4702&langTag=bs-BA&pageIndex=1&template_id=149), Articles 19 and 23 | Personal Data Protection Agency |
| Kosovo | [Law No. 06/L-082](https://gzk.rks-gov.net/ActDetail.aspx?ActID=18616&langid=2), Articles 16 and 21 | Information and Privacy Agency |
| Montenegro | [Law on Personal Data Protection](https://www.azlp.me/storage/docs/zajednicka/zakoni/Zakon%20o%20zastiti%20podataka%20o%20licnosti%20-2024.pdf), Articles 15 and 44 until [19 March 2027](https://www.sluzbenilist.me/propisi/398066), then a policy request pending review | Agency for Personal Data Protection and Free Access to Information |
| North Macedonia | [Law on Personal Data Protection](https://azlp.mk/kontrolori/chpp/), Article 96 | Personal Data Protection Agency |
| Serbia | [Law on Personal Data Protection](https://poverenik.rs/zastita-podataka/kako-da-ostvarite-svoja-prava/?script=lat), Articles 30 and 37 | Commissioner for Information of Public Importance and Personal Data Protection |
| Ukraine | [Law No. 2297-VI](https://www.ombudsman.gov.ua/uk/zahist-personalnih-danih-faq), Article 8 | Ukrainian Parliament Commissioner for Human Rights |
| Moldova | [Law No. 195/2024](https://www.caa.md/sites/default/files/users-media/media-13/Cadrul%20Normativ/Legi%20%C8%99i%20HGRM/09%20RO.pdf), Articles 17 and 21 | National Centre for Personal Data Protection |
| Costa Rica | [Law No. 8968](https://www.tse.go.cr/pdf/normativa/leydeprotecciondelapersona.pdf), Article 7 | PRODHAB |
| El Salvador | [Decree No. 144](https://ace.gob.sv/documentos/decretos/decreto_144_proteccion_datos.pdf), Articles 10 and 12 | Agencia de Ciberseguridad del Estado |
| Nicaragua | [Law No. 787](https://sajurin.enriquebolanos.org/docs/G-2012-03-29.pdf), Articles 25 and 26 | Dirección de Protección de Datos Personales under Article 48. Filing service unverified |
| Panama | [Law No. 81 of 2019](https://antai.gob.pa/wp-content/uploads/2019/09/Ley-81-de-2019-Proteccion-de-Datos-Personales.pdf), Article 15 | ANTAI |
| Dominican Republic | [Law No. 172-13](https://dgii.gov.do/transparencia/marcoLegal/Documents/Leyes/172-13.pdf), Article 71 | A court through a habeas data action |
| Jamaica | [Data Protection Act, 2020](https://icta.gov.jm/wp-content/uploads/2025/10/The-Data-Protection-Act-2020-No.-7-July-10-2020.pdf), section 10 | Office of the Information Commissioner |
| Barbados | [Data Protection Act, 2019-29](https://oag.gov.bb/attachments/Data%20Protection%20Act%2C%202019-29.pdf), section 17 | Data Protection Commissioner |
| The Bahamas | [Data Protection (Privacy of Personal Information) Act](https://cdn.bahamas.gov.bs/tenant/tenantministryoffinance/documents/All%20Documents/DataProtectionAct2003-20240425052359.pdf), section 11 | Data Protection Commissioner |
| Belize | The broker's own privacy policy | No route configured in this tool |
| Guatemala | The broker's own privacy policy | No route configured in this tool |
| Honduras | The broker's own privacy policy | No route configured in this tool |
| Trinidad and Tobago | The broker's own privacy policy | No route configured in this tool |
| Guyana | The broker's own privacy policy | No route configured in this tool |
| Suriname | The broker's own privacy policy | No route configured in this tool |
| Paraguay | Privacy policy until [Law 7593/2025](https://www.bacn.gov.py/leyes-paraguayas/12924/ley-n-7593-2025-de-proteccion-de-datos-personales-en-la-republica-del-paraguay) takes effect | National Data Protection Agency once the law applies |
| Anywhere else | The broker's own privacy policy | No route configured in this tool |

**In Paraguay?** [Dateas lists graduates in Paraguay](https://www.dateas.com/es/explore/titulacion-grado-posgrado-paraguay). Its [removal form](https://www.dateas.com/es/baja_datos) asks for the exact listing URL. Article 57 of [Law 7593/2025](https://www.bacn.gov.py/leyes-paraguayas/12924/ley-n-7593-2025-de-proteccion-de-datos-personales-en-la-republica-del-paraguay) sets a 24-month delay after [publication on 27 November 2025](https://www.vouga.com.py/wp-content/uploads/2025/11/PROTECCION-DE-DATOS-PERSONALES.pdf#page=7). From 27 November 2027, new requests invoke Articles 26, 30 and 31. If an answer is inadequate, Article 51 allows only fifteen business days from that answer to file a complaint. Keep a copy and proof that you sent the request.

**In Guyana?** The tool uses the broker’s privacy policy. [Act 18 of 2023](https://officialegazette.gov.gy/publications/8c58dcd0-d965-40bc-98dc-d0d965f0bce7) requires a commencement order. We have yet to verify one.

**In the EU, UK or Brazil?** Use `optout-all --preview` to see market-specific sources. For an EU profile, enter your country to include local directories. The ordinary broker list also includes US registrations whose coverage outside their state may be unknown.

**In India?** Choose India in setup. The tool asks for deletion and written confirmation now. From [13 May 2027](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2336151), new requests also invoke sections 11 and 12 of the [Digital Personal Data Protection Act](https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf) for data you previously consented to have processed. Processing outside India must be linked to offering goods or services to people in India. Some public data and other processing are exempt. The [Rules](https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf) allow up to 90 days to answer a grievance. The tool's 30-day reminder is just a reminder.

**In Nepal?** Choose Nepal in setup. The tool asks for deletion under the broker's own privacy policy. The [Individual Privacy Act, 2075 (2018)](https://lawcommission.gov.np/content/12261/12261-the-privacy-act-2075/) and its Rules restrict the collection, use and disclosure of personal information and limit data collected with consent to the purpose it was collected for. The Act gives no general right to access or erase personal data, and Nepal has no data protection authority. Section 28's correction right applies only to information held by a public body, not a private company. Section 26 bars a company from using or giving out personal information it holds without consent, with exceptions such as information already published. The government prosecutes that offence, not you (section 29(3)); section 31 lets a person harmed by it ask the District Court for compensation. Ignoring or refusing a deletion request is not itself an offence under the Act. The Information Technology and Cyber Security Bill, 2082 lapsed in September 2025. The letter is a request, not a demand under a statutory erasure right. Add any Nepali broker with the `add` command.

**In Bhutan?** Choose Bhutan in setup. The tool asks for deletion under the broker's own privacy policy. Bhutan has no standalone data protection Act, general statutory right to erasure or data protection authority. Chapter 17 (sections 336–351) of the [Information, Communications and Media Act 2018](https://www.bicma.gov.bt/data/publications/act/BICM_Act_2018_English.pdf) requires an ICT or media facility or service provider and vendor to protect personal information, publish a privacy policy explaining how users can review, amend or remove their information, and use collected data only for its intended purpose; section 340 says information may be removed or withdrawn on the user's request. Chapter 21 (sections 384–386) requires a person to obtain written permission before collecting, collating or processing personal information unless the law permits or requires it, bars disclosure without written authorisation unless legally required or permitted, and requires obsolete data to be deleted or destroyed. Disclosing personal data without consent or against the Act is an offence, and a court can order compensation to the person harmed (section 391). The Act extends to Bhutan, and to offences committed abroad only where they involve a computer system or network located in Bhutan (sections 3 and 4), so it may not reach a foreign broker. The [National Data Governance Framework 2025](https://nsb.gov.bt/wp-content/uploads/2026/08/National-Data-Governance-Framework_2025-BHUTAN.pdf), in effect from 11 July 2025, directs the National Statistics Bureau to lead privacy and protection regulation, requires entities to apply minimum data safeguards while no national regulation is in place, and lists a Data Privacy and Protection Regulation or Guideline as a planned action. The letter is a request, not a demand under a general statutory erasure right. Add any Bhutanese broker with the `add` command.

**In Thailand?** Choose Thailand in setup. The letter invokes the [Personal Data Protection Act, B.E. 2562 (2019)](https://www.pdpc.or.th/wp-content/uploads/2023/12/2_Personal-Data-Protection-Act-2019.pdf) (PDPA), whose rights chapters have applied since 1 June 2022. Under section 32(2) a broker must stop using your data for direct marketing once you object, and sections 33(2) and (3) then require erasure where you withdraw consent or your direct-marketing objection stands. Section 30 gives access to, and a copy of, the data within 30 days, and section 33 paragraph three makes a controller that made the data public inform other controllers of the request. The Act sets no fixed deadline for erasure, so the tool's 30-day reminder is just a reminder. If a broker refuses, section 73 lets you complain to the Office of the Personal Data Protection Committee (PDPC): online at [complaint.pdpc.or.th](https://complaint.pdpc.or.th), in person or by post, using the address on its [contact page](https://www.pdpc.or.th/contact-us/). An official checks it within 15 days, and an expert committee can order action and impose an administrative fine; sections 77 and 78 allow compensation and punitive damages. Exemptions include legal claims, public interest and freedom of expression. Add any Thai broker with the `add` command.

**In Vietnam?** The letter uses the [Law on Personal Data Protection No. 91/2025/QH15](https://congbao.chinhphu.vn/van-ban/luat-so-91-2025-qh15-45578.htm) and [Decree No. 356/2025/ND-CP](https://congbao.chinhphu.vn/van-ban/nghi-dinh-so-356-2025-nd-cp-468371.htm). A broker has 2 working days to reply and 20 days to delete, or 30 if a processor or third party must delete too, and can extend that once by up to 20 days with a reason. The letter says you accept any risk deletion may bring you, because Article 14(1)(a) makes that a condition. Against a broker outside Vietnam, the Law covers Vietnamese citizens and certain people of Vietnamese origin living in Vietnam, not every resident.

**In Australia?** Australian law has no general right to have your data deleted yet. The letter uses what the law does give you: Australian Privacy Principle 7.6 lets you tell a company to stop sending you direct marketing, to stop using or disclosing your details to help others market to you, and to name where it got them; it must do so free and within a reasonable period, which the regulator generally treats as 30 days. The letter also withdraws your consent, and asks the broker to destroy or de-identify what it no longer needs, which APP 11.2 requires. Most businesses with turnover of $3 million or less are outside the Privacy Act, but not one that trades in personal information without consent (section 6D(4)). A company outside Australia is covered only if it carries on business in Australia (section 5B), and many brokers on the US registries do not; for those the letter is a request, not a demand. Add any Australian broker with the `add` command.

**In California?** Use the state's own free service too: [DROP](https://privacy.ca.gov/drop/). One request there reaches every broker registered in California, and they have to check it again at least every 45 days. This tool still covers brokers registered elsewhere, and it reads and answers what brokers write back.

**In Austria?** Choose Austria for the EU broker list and the English GDPR letter. The [DSB explains how to file a complaint in German](https://dsb.gv.at/eingabe-an-die-dsb/beschwerde). For personally addressed advertising mail, `more` explains who receives your details if you join the [WKO Robinsonliste](https://www.wko.at/robinsonliste).

**In the Netherlands?** Choose Netherlands for the EU broker list and the English GDPR letter. The AP explains how to file a complaint [in Dutch](https://www.autoriteitpersoonsgegevens.nl/een-tip-of-klacht-indienen-bij-de-ap) and [in English](https://www.autoriteitpersoonsgegevens.nl/en/submitting-a-tip-off-or-a-complaint-to-the-ap). For unsolicited addressed advertising mail, `more` explains who receives your details if you register with [Postfilter](https://postfilter.nl/over-postfilter).

**In Sweden?** Choose Sweden for the EU broker list and the English GDPR letter. IMY explains how to file a complaint [in English](https://www.imy.se/en/individuals/forms-and-e-services/report-incorrect-processing-of-your-personal-data/) and [in Swedish](https://www.imy.se/privatperson/utfora-arenden/lamna-ett-klagomal/). For direct mail and sales calls, `more` links to SPAR reklamspärr, NIX-Telefon and NIX adresserat.

**In France?** Choose France for the EU broker list and the English GDPR letter. The CNIL takes complaints in French only and explains [how to file one](https://www.cnil.fr/fr/adresser-une-plainte).

**Letters in German.** If you live in the EEA or Austria, run `python fuck_data_brokers.py setup --language de`. First letters to brokers marked as German-speaking then use the [reviewed German text](docs/german-letter-review.md), and unsent ones are written again. Every other broker still gets English, and so do reminders, answers and forms for now. Most replies in German come back as `unclear`, so read those yourself. `setup --language en` switches back.

**In Türkiye?** Choose Türkiye in setup. The letter asks the broker to erase or destroy your data under Articles 7 and 11 of [Law No. 6698 (KVKK)](https://www.kvkk.gov.tr/Icerik/6649/Personal-Data-Protection-Law). It also asks whether the broker processes your data and which third parties received it. The request is in Turkish and English.

Apply to the data controller first and keep proof of delivery. Under Article 13, the controller has at most **30 days** to respond. If it refuses or gives an inadequate answer within that time, [Article 14](https://www.kvkk.gov.tr/Icerik/6616/Right-to-Lodge-a-Complaint-with-the-Board-) gives you **30 days from learning of the answer** to complain to the Personal Data Protection Board. If the controller has not answered within 30 days, you can complain as soon as that period ends. In all cases you must file **no later than 60 days from the original application**. [A late reply does not restart the clock](https://www.kvkk.gov.tr/Icerik/5358/Kamuoyu-Duyurusu). The tool explains where to file. You must file the complaint yourself, so do not wait for reminders.

## Questions people ask

### Can I use Hide My Email for broker replies?

Yes, if you can send from that address and receive replies there. A new alias can keep replies separate, but a broker searching for it may miss a record filed under an older address. If the broker already knows an alias, you can give that alias without adding your main inbox.

1. In setup, enter the address you will send from and check for replies.
2. Under **Other emails brokers may have**, enter only the addresses you want the broker to look up. You can separate them with commas.
3. If the first address is new and only for these requests, answer **yes** when asked. This option appears after you enter another address.

**The broker can see both the sender and the addresses in the letter.** With only one address, the tool uses it for matching too. Review a draft before you send it.

[Apple’s Hide My Email](https://support.apple.com/en-ca/guide/iphone/iphf277f837e/ios) can forward replies. Check the **From** field when sending manually. For automatic sending, use a mailbox that lets the tool send from the address you chose over SMTP. Forwarding alone is not enough.

### I use a different address for every account. Do I have to list them all?

Not if they are all at a domain only you use. Give at least one address at it, then enter the domain in setup under **A domain only you use**. Letters then also ask for records under any other address ending in it, such as `shop@example.com` or `name+shop@example.com`, without listing those addresses. The letter does name the domain.

Leave it blank if anyone else has an address there, such as family, colleagues or other customers of your mail provider. It cannot be the domain of a first address you made only for these requests, or your catch-all domain. Some brokers can only search for exact addresses, so still list the ones they are most likely to have. The special letters for mainland China, Hong Kong, Macao and Taiwan do not use this setting.

### Am I handing my details to brokers who never heard of me?

Sometimes, yes. That is the honest trade-off, and you should make it with your eyes open.

A deletion request has to say who you are, or the broker cannot find you. Some of the companies on the list will hold nothing on you until your letter arrives. Here is what the tool does about it:

- **What a letter includes:** your name and email address, plus any other emails and location details you supplied. You can leave the locality, region and country or territory blank. No street address, no birthday, no phone number, no ID.
- **Every letter tells the broker** not to use those details for anything except the request.
- **You choose who gets a letter.** Look before you write, write to some, leave others out:

```
python fuck_data_brokers.py find "people"
python fuck_data_brokers.py letters --match "people"
python fuck_data_brokers.py skip "advertising"
```

- **Pick by type.** Each company has a type, such as people-search, marketing or location, and a note of how it takes an opt-out: by email, on its form, or with the address of your listing. `types` shows them all with counts. A type only narrows the list; companies you must name or switch on still need that. One nobody could settle shows as `unsorted`.

```
python fuck_data_brokers.py types
python fuck_data_brokers.py find --type people-search
python fuck_data_brokers.py find --optout listing
python fuck_data_brokers.py letters --type people-search
```

- **Want to avoid all app and platform entries (`app-*`, such as X (Twitter), Discord, Spotify)?** Plain `letters`, `forms` and `auto` already leave them alone, and turning them off stops new letters and forms even with `--match` (requests already sent carry on):

```
python fuck_data_brokers.py apps off
python fuck_data_brokers.py apps on
```

- **The law is on your side, up to a point.** In California, information a business collects to verify your request may be used only for that (Civil Code 1798.130(a)(7)). In the EU and UK, the general rule that data is used only for the purpose it was given for applies here too (GDPR and UK GDPR Article 5(1)(b)). Neither stops a dishonest company. Both give you something to complain about.

If you want to be careful, start with the brokers most likely to have you, such as the people-search sites, and skip the rest.

### What happens when I refuse to send ID?

The broker will try to treat that as the end of the matter. It is not.

Run `noid` with the request's reference and the tool keeps going:

1. It writes to the broker's privacy address, says you will not send an identity document, and asks them to verify you from what they already hold. At the very least it asks them to stop selling and sharing your data, which gives nothing away to the person asking.
2. If they refuse again, they get a final notice with seven days to act.
3. After that, the tool tells you which regulator takes complaints for your law and how to file.

A broker that publishes no email address and whose only form demands ID has refused you by design. For those, the tool goes straight to step 3.

One fair point for the brokers: a company with real doubts about who is asking may ask for something more to confirm it (in the EU and UK, GDPR and UK GDPR Article 12(6)). That is not the same as demanding a photo of your passport. In California, a business may not require a verified request at all for an opt-out of sale or sharing (11 CCR section 7026).

### Does it actually get me deleted?

It gets the request made properly, answered, chased and escalated. You have to take the broker's word for whether it really deleted you, and the tool says so: it reports "they say deleted", not "deleted".

For a public listing, save its URL privately and check the live page again after the broker's stated processing time. A search engine can keep showing an old snippet after the page disappears. That leftover needs its own request. For Google, use [Refresh outdated content](https://support.google.com/websearch/answer/6349986). For Bing, use the request forms linked from [DuckDuckGo's help page](https://duckduckgo.com/duckduckgo-help-pages/results/can-a-result-be-removed). DuckDuckGo takes most of its links from Bing and updates after Bing removes the result.

For **UnMask**, [a user reported](https://github.com/gary23w/f-ck_data_brokers/issues/134) that the first request went unanswered and a follow-up with the listing URL worked. They were told to allow 48 hours after confirmation. If your listing is still up, check [UnMask's current privacy options](https://unmask.com/privacy-rights/) before following up. The tool uses the registered contact. It won't forward your details to an address supplied only in a public report.

## Where your data lives

In one file, `state.json`, in a folder called `.fuck_data_brokers` in your home directory. Letters waiting to be sent are in `outbox` beside it. Nothing is uploaded anywhere. Delete the folder and it is gone.

Set **`FDB_HOME`** before running the tool to choose a different folder for your records, drafts and pages. For example, on Linux or macOS, run

```sh
export FDB_HOME="$HOME/.local/share/fdb"
python fuck_data_brokers.py status
```

In PowerShell, run

```powershell
$env:FDB_HOME = Join-Path $env:LOCALAPPDATA "fdb"
python fuck_data_brokers.py status
```

These settings last for the current shell. Put the setting in your shell profile to keep it, and set it separately for scheduled runs or an MCP server. If you already use the tool, stop any scheduled runs and move the **whole** existing folder to the new location first. An empty folder starts a fresh record and can lead to duplicate letters. Check `status` before you send again.

Use a separate folder for each person. For MCP, give each person an entry with `"env": {"FDB_HOME": "/path/to/their/folder"}`. Send each person's letters from their own mailbox.

Give `FDB_HOME` the full path of a private folder you own. Use the actual folder and leave out symbolic links, Windows junctions and `..` steps. On Linux and macOS, an existing folder you select must have group and other write permissions turned off. The tool leaves its permissions alone.

## The broker list

The list comes from official public registries, where companies have to register as data brokers:

- the [California Privacy Protection Agency](https://cppa.ca.gov/data_broker_registry/)
- the [Oregon Division of Financial Regulation](https://dfr.oregon.gov/business/licensing/data-broker-registry)
- the [Texas Secretary of State](https://texas-sos.appianportalsgov.com/data-broker-registry)

The three registries cover more than 700 companies. `optout-all` uses each registration in its own state and combines duplicate entries for the same broker. Separate legal entities may share a mailbox.

You can also [search Vermont’s registry](https://bizfilings.vermont.gov/databrokersearch/Search) by name or record number. The search requires human verification. The bundled list does not yet include a Vermont import. [Vermont’s spreadsheet requirement](https://legislature.vermont.gov/statutes/section/09/062/02446) takes effect on January 1, 2027.

The batch uses the [shipped sources](docs/batch-coverage.md) so that its review works offline. Oregon and Texas publish lists for manual import with `update-list --from`. The ordinary `brokers` command can also check California for updates.

The tool also fetches California's live registry when you ask for the list. A copy of everything, `brokers.json`, ships with the tool.

**Some brokers need a browser or device ID.** A letter with your name can give them personal details they cannot use to find your advertising record. Run `python fuck_data_brokers.py more` or choose **More you can do for free** to see their privacy pages. Open each link yourself in the browser or on the device you want to cover. An advertising opt-out and a deletion request can be separate choices.

The [reviewed list](src/fuck_data_brokers/data/more_brokers.json) includes Alphonso, Connatix, Dstillery, Hivestack (Perion), Kinesso (UK), Magnite and PubMatic. Look for `identifier_step` under `left_out`. The tool skips letters and form sheets for these brokers and never asks you to enter an advertising ID.

**Know a broker that is on no registry?** Open an issue with its name, its privacy page or privacy email, and a link showing that it sells or shares personal information. Reviewed reports go into `more_brokers.json`. Nothing gets on the list because a program guessed.

You can also add any broker for yourself:

```
python fuck_data_brokers.py add "Some Broker" privacy@somebroker.example
```

**Has the list got a broker wrong?** A registry entry can point to an inbox that no longer takes requests, or to a privacy policy instead of the request form. Correct it for yourself. Reading the list again will not undo it:

```
python fuck_data_brokers.py fix "Some Broker" --email privacy@somebroker.example --page https://somebroker.example/privacy-request
```

Use only an address or page published on the broker's own site, or one the broker gave you in a reply. A letter not yet sent is readdressed. A letter sent to the old address with no answer yet goes again to the new one. `fix "Some Broker" --undo` drops your correction, and the list's own value comes back the next time the list is read.

## Contributing

Two kinds of help are worth the most:

- **A place that is missing.** Adding a law is a few lines in one file: an entry in `PLACES`, the letter wording in `LAW_TEXT`, the complaint route in `REGULATOR`, and a test. Quote the law's own text and link to it. Wording from memory will not be merged.
- **A registry that is missing.** If your country or state publishes a list of data brokers, open an issue with the link. If its website allows programs to fetch the file, it can be checked every hour.

Know a broker that is on no registry? See [The broker list](#the-broker-list).

This repository looks after itself:

- **Every hour** it checks for newly registered brokers and commits them.
- **Every push and pull request** runs the tests on Linux, Windows and macOS. The tests include a leak check, so a change that adds a path from someone's computer, a real email address, a phone number or a key cannot be merged.
- **Every month** it opens an issue if a hand-kept registry list has gone stale.
- **Every week** it checks whether the parts its jobs are built from have newer versions.

## Tests

To rebuild the [offline guide](docs/regional-opt-outs.md) for the wiki, run `python docs/regional-guide/build.py PATH`. Choose a folder outside your checkout. The builder uses the shipped regional routes and the same text as `optout`. Upload `regional-opt-outs.zip` to the wiki's `guides` folder after checking the output.

```
python -m unittest
```

They use made-up people and brokers. Nothing is sent and nothing is downloaded.

The code carries type annotations, and the package ships a `py.typed` marker so programs that import it can use them. Check them with `basedpyright`.

## License

MIT. Take it, change it, share it. The broker list is a public record published by the State of California and is not covered by this license.

From data brokers with love.

## Policy

**By using this tool you accept the [policy](policy.md). Please read it.** In short:

- It is free, open source, and comes with no warranty or promise of any kind.
- It is not legal advice.
- You send the letters, in your own name, from your own mailbox. You alone are responsible for them.
- The people who make this tool never see your details, your letters, your passwords or the replies you get.
- The people who make this tool are not responsible for how anyone uses it.

The policy covers every version since the first release on 26 November 2026, and every version after it.
