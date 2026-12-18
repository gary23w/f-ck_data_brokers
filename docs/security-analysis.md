# Functional and security analysis

Date: 2026-12-13. Commit: `cbbfd5b` ("Broker list: 962 brokers").

This document describes what the tool does, which security controls it has, and
which weaknesses we found. We read all of the modules in
`src/fuck_data_brokers/` and the GitHub workflows. All 228 tests pass, and the suite skips 1 test. We confirmed findings 1, 2 and 4 with a short script that uses the
test helpers in `tests/support.py`. The other findings come from the code alone.

## What the tool does

The tool writes legal deletion and opt-out letters to data brokers and follows
each request until the broker closes it. It has two interfaces: a menu and
command line (`cli.py`, `commands.py`, `menu.py`), and an MCP server on stdin
and stdout with 21 tools (`mcp_server.py`).

The data moves through these steps:

1. `registry.gather` reads the California registry from its official URL. The
   Oregon and Texas registries come from files that a person downloads by hand,
   because those sites ask programs not to fetch them. `more_brokers.json` and
   `platforms.json` add brokers that are on no registry.
2. `registry.one_company` merges entries for one company, and `registry.usable`
   applies the corrections in `more_brokers.json` (`dead`, `found`,
   `left_out`, `same`).
3. `templates.py` writes each letter for the jurisdiction of the person.
4. `outbound.smtp_send` sends the letters through the person's own mailbox.
   Without an app password, `pages.py` writes a local HTML page with
   `mailto:` and Gmail links and copy buttons.
5. `inbound.inbox` reads replies over IMAP, or the person pastes a reply.
   `replies.read_reply` classifies it and writes an answer, a reminder, or a
   final notice (`tracker.py`).

The state is in `~/.fuck_data_brokers/state.json`. A save writes a temporary
file with mode 0600, keeps the previous state as `state.bak`, and replaces the
file atomically. A file lock (`storage.one_at_a_time`) lets only one run change
the state at a time. When it cannot read the state file, the tool stops and tells
the person what to do, so it never forgets a sent letter and sends it again.

Two optional features reach the network for other reasons.
`formcheck.py` reads a broker's web form to say what the form asks for.
`persona.py` and `browser.py` start a local Chromium-family browser that opens
the pages of an invented person, so that trackers record false interests.

## Security controls that work well

| Area | Control |
| --- | --- |
| SMTP | `starttls()` with `ssl.create_default_context()` comes before `login()`. `smtplib` stops when the server offers no STARTTLS, so no downgrade to plain text occurs. The tool reads the password with `getpass` or from `FDB_SMTP_PASS` and saves it only with explicit opt-in to the system password manager. The HELO name is `localhost`, so the computer name stays private. |
| IMAP | `IMAP4_SSL` or mandatory STARTTLS with certificate and hostname checks before login. The tool selects each folder read-only and fetches with `BODY.PEEK`, so it marks no message as read. `inbound.reading_server` changes only the first label of `smtp`, so the password goes only to a host of the same company. |
| Mail APIs | HTTPS requests go to fixed provider hosts. Redirects are rejected. Microsoft device sign-in and Google desktop sign-in use the person's own app registration. Google sign-in uses PKCE and a one-time state value on a loopback callback. Each session checks the mailbox address before access. Tokens stay in memory unless the person chooses to save a refresh token in the system password manager. |
| Trust in replies | A bounce counts only when it carries the Message-ID of a sent letter, or comes from the person's provider or the broker's own domain. The top `Authentication-Results` line can mark a reply as forged (DMARC or SPF failure). `addresses.plain_domain` rejects look-alike domains. `replies.without_our_words` removes the quoted text of our own letters before classification. |
| Requests to the network | `persona.PublicOnly` resolves the host, accepts only global IP addresses, and connects to the address that it checked. It also checks the host name when a proxy is in use. `formcheck.form_host_allowed` accepts only https, refuses `@` and `\` in a URL, and accepts only the broker's own domain or a known privacy form service. `formcheck.StayOnTheirSite` checks each redirect before the request goes out. |
| Browser | The browser takes remote commands only on a pipe (`--remote-debugging-pipe`), so no other program can connect to a port. It uses its own profile folder (mode 0700), refuses downloads, and declines page dialogs. |
| Output | `pages.py` passes every value through `html.escape`. `addresses.printable` removes control characters from text that the terminal shows. `EmailMessage` refuses a header that contains a new line. |
| MCP | A broker that an assistant adds gets the `unseen` flag, and `fdb_send` does not send to it until the person confirms the address. An assistant cannot change `alias_domain`. One bad message gives an error and does not stop the server. |
| Regular expressions | `replies.READ_LIMIT` limits the text that the rules read, and the comments name the issues where slow patterns were rewritten. |
| CI | Actions are pinned to commit SHAs, and `persist-credentials: false` keeps the token out of the test jobs. The deploy key opens only in a second job that runs no code from the repository and uses `python3 -I`. |

## Findings

The findings are in order of severity.

### 1. Medium: a reply can move a letter to any address on a shared mail domain

`replies.read_reply` (`replies.py:363`) accepts a new address from a "moved"
reply when the domain of that address is the same as the domain of the broker's
address. The check does not exclude shared mail domains such as `gmail.com`. In
the current list, 4 brokers use a `gmail.com` address and 1 broker uses an
`aol.com` address. For these brokers, a reply that names any other Gmail or AOL
address changes the broker's address to that address. The change does not set
the `unseen` flag, so `send_all` then sends the letter, with the person's
name and contact details, to the new address.

We confirmed this with a broker at `someone@gmail.com` and the reply "This
mailbox is not monitored. Please send your request to
avery@gmail.com instead." After the reply, the broker's address was
`avery@gmail.com`.

`inbound.read_message` (`inbound.py:182`) has the same gap. It acts on a reply
when the sender's domain is the broker's domain, but it does not exclude
`SHARED_MAIL`, which `inbound.inbox` does exclude when it matches replies by
domain alone. Over IMAP, a sender must also put the request reference
(`req-` and 8 hexadecimal digits) in the subject. Only the broker and the
person's mail providers see that reference, so the risk is low. A pasted reply
has no sender check at all (finding 7).

Recommended fix: skip the domain comparison in both places when the broker's
domain is in `inbound.SHARED_MAIL`. A new address from such a reply then goes
to the person for a check, as the `moved` message text already says.

### 2. Low to medium: text in a reply can steer an assistant to a tool that changes state

An assistant that uses the MCP server reads text that a broker or another
sender wrote: the `subject` of an `unconfirmed` item, and any text that the
assistant passes to `fdb_read_reply`. A crafted reply can ask the assistant to
call `fdb_teach` or `fdb_send`.

`fdb_teach` is the larger risk. `replies.classify` checks taught phrases before
the built-in rules, and a taught phrase applies to all brokers. A generic phrase
such as "your request" taught as `done` closes each open request whose next
reply contains those words. We confirmed this: with `your request` taught as
`done`, `classify` reads "We have received your request" as `done` instead of
`received`, and it reads "We cannot process your request without a copy of your
ID" as `done` too. The `NOT_IF` and `SET_ASIDE` checks did not stop either case.

Recommended fixes:

- In `replies.teach`, refuse a phrase that the built-in rules already read as
  another meaning, and a phrase that occurs in our own letters
  (`replies.our_letters`).
- In the `fdb_teach` description, tell the assistant to ask the person before
  each call, as the `fdb_send` description already does.

### 3. Low: shared rules in `learned.json` reach every copy of the tool

People send taught rules in issues, and the maintainers add them to
`learned.json`. Every copy then checks these rules before its built-in rules.
One bad rule can close requests for all users. Recommended fix: add a test that
runs each rule in `learned.json` against the refusal and identity-demand
replies in `tests/test_replies.py` and fails when a rule reads one of them as
`done` or `no_record`.

### 4. Low: a negative limit sends almost all letters

The MCP server passes `int(args.get('limit') or 20)` without a range check.
`tracker.prepare` writes nothing for a negative limit. `tracker.send_all`
(`tracker.py:120`) uses the limit as a slice end, so `limit=-1` sends all
waiting first letters except the last one. In our test, `send_all` with
`limit=-1` gave 9 of 10 drafts to the mail server. A large burst can also
reach the provider's hourly limit for a new account. Recommended fix: clamp the
limit to a range such as 1 to 500 in `mcp_server.run_tool` and in `send_all`.

### 5. Low: some form links use http

`addresses.web_address` accepts `http://` addresses. Five `rights_url` values in
`brokers.json` use http, and `pages.write_forms_page` links to them as they are.
On these pages the person types their name, email address, and location. A
network attacker can read or change an http page. `formcheck` already refuses
to read such a page, so the risk applies only to the link on the forms page.
Recommended fix: change `http://` to `https://` in `addresses.form_url`, or mark
the link on the forms page as not encrypted.

### 6. Information: the tool does not restrict a folder that `FDB_HOME` names

When `FDB_HOME` names a folder that already exists, `storage.home` does not
change its mode, by design. The state file has mode 0600 and the `outbox` and
`personas` folders have mode 0700, so the exposure covers only `state.lock`
and to files that the tool writes with the default umask directly in that
folder.

### 7. Information: a pasted reply has no sender check

`fdb_read_reply` and the `reply` command accept any text, because the person
pastes it from their own mail. The tool cannot check the sender of such text,
so it trusts the person, or the assistant, that gives it. This is a design
choice. Finding 2 describes the risk when an assistant gives the text.

## Fixes

The same branch fixes findings 1 to 5. Findings 6 and 7 are design choices and
stay as they are. Each fix has a test in `tests/test_hardening.py`, and each of
these tests fails without its fix. All 232 tests pass.

| Finding | Change | Test |
| --- | --- | --- |
| 1 | `replies.read_reply` accepts no new address when the broker's domain is in `inbound.SHARED_MAIL`. `inbound.read_message` accepts a reply from a shared domain only when it comes from the broker's exact address. | `test_a_reply_cannot_move_a_letter_to_a_stranger_at_a_shared_mail_domain` |
| 2 | In `replies.classify`, a taught rule that closes a request (`done`, `no_record`) gives way when the built-in rules find a demand, a refusal, a form, a link, a new address or a bounce (`HOLDS_OPEN`). `replies.teach` refuses a closing phrase that has only common words (`EVERYDAY_WORDS`), such as "your request". The `fdb_teach` description tells the assistant to ask the person first. | `test_a_taught_rule_never_closes_a_reply_that_still_wants_something` |
| 3 | The same test runs each rule in `learned.json` through `teach` and through a refusal and an ID demand, so a bad shared rule fails the tests. | (as for finding 2) |
| 4 | `mcp_server.how_many` accepts a limit from 1 to 500 and refuses any other value before the tool runs. `tracker.send_all` treats a negative limit as 0, which also protects the `send` command. | `test_an_assistant_cannot_give_a_limit_outside_one_to_five_hundred` |
| 5 | `addresses.form_url` changes `http://` to `https://`, so the forms page and `checkform` use https. | `test_a_form_page_registered_as_http_opens_as_https` |

The fix for finding 1 has a cost. A broker with an address on a shared domain
can no longer move a request to a new address with a reply, and the tool reads
IMAP replies to such a broker only from its exact address. The person sees the
`moved` message and checks the new address on the broker's website.
