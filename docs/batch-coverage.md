# Which brokers can I contact together?

Run `python fuck_data_brokers.py optout-all --preview` to see eligible names, email destinations and sources for your location. Omit `--preview` to approve one batch. Use the [broker source table](batch-sources.csv) to look up a specific provider or registration. The [second review of 24 brokers](market-review.md) explains the new routes and their limits.

**Coverage describes a market.** It does not establish that a company knows you, that a particular county is covered or that a deletion will succeed. The figures below are upper bounds before skips, pending requests and past results. Distinct companies sometimes share a privacy inbox. The table counts each company separately even then.

## How a broker qualifies

* The [California](https://cppa.ca.gov/data_broker_registry/), [Oregon](https://dfr.oregon.gov/business/licensing/data-broker-registry/Pages/index.aspx) and [Texas](https://texas-sos.appianportalsgov.com/data-broker-registry) lists establish a state-specific route. The bundled California file dated 30 October 2026 was checked against the public CSV on 21 December 2026. The Oregon and Texas imports date from 26 and 19 November 2026 respectively. A registration is evidence for that state only. A second registration can add a second state to the same broker.
* The [published market list](../src/fuck_data_brokers/data/batch_markets.json) links providers to particular countries, territories or states using local directories, product coverage or reviewed provider information. For example, [Lusha](https://www.lusha.com/data/) and [MoltSets](https://moltsets.com/our-data/global-coverage/) publish contact or profile counts. Some local listings come from the project's [previously reviewed reports](../src/fuck_data_brokers/data/more_brokers.json). Pages and registrations can change. Some pages could not be reopened during this update. The batch uses the shipped evidence and does not query a broker about you.
* [Mainland China, Hong Kong, Macao and Taiwan](regional-coverage.md) retain their own source and destination checks. Account platforms, phone carriers, custom addresses, excluded entries and unverified markets stay out of the batch.
* Missing geographic restrictions never qualify a broker. An EEA-wide preview without a country requires evidence across all 30 countries. The US-wide list requires nationwide coverage. Choosing a state or country adds local entries. **Anywhere else** requires a recognised country or territory. It never means every broker.
* The source table uses two-letter market codes, plus `US-XX` for a US state or DC and `CA-QC` for Quebec. `CA` means Canada. US nationwide entries apply to states. DC needs its own listing. Market codes, registration IDs and provider names can repeat when the evidence differs.

The review includes **926 distinct service records** across all locations, including 909 available outside the original four markets. A provider can have several routes. The counts below overlap and should not be added together.

## Setup locations

| Location | Emails | Forms | Browser or phone |
| --- | ---: | ---: | ---: |
| California | 614 | 29 | 0 |
| Colorado | 9 | 16 | 0 |
| Connecticut | 9 | 15 | 0 |
| Delaware | 7 | 14 | 0 |
| Indiana | 8 | 17 | 0 |
| Iowa | 8 | 16 | 0 |
| Kentucky | 8 | 15 | 0 |
| Maryland | 8 | 15 | 0 |
| Minnesota | 8 | 17 | 0 |
| Montana | 8 | 15 | 0 |
| Nebraska | 8 | 15 | 0 |
| New Hampshire | 8 | 16 | 0 |
| New Jersey | 8 | 18 | 0 |
| Oregon | 377 | 26 | 0 |
| Rhode Island | 7 | 14 | 0 |
| Tennessee | 8 | 15 | 0 |
| Texas | 424 | 26 | 0 |
| Utah | 9 | 15 | 0 |
| Virginia | 9 | 17 | 0 |
| Another US state (without further detail) | 7 | 14 | 0 |
| Quebec | 5 | 2 | 0 |
| Canada, outside Quebec | 5 | 2 | 0 |
| European Union, Norway, Iceland or Liechtenstein (without further detail) | 0 | 0 | 0 |
| Spain | 19 | 3 | 0 |
| Austria | 5 | 0 | 0 |
| Netherlands | 3 | 1 | 0 |
| United Kingdom | 41 | 6 | 0 |
| Brazil | 6 | 3 | 0 |
| Australia | 10 | 5 | 0 |
| New Zealand | 5 | 1 | 0 |
| Switzerland | 9 | 1 | 0 |
| Mexico | 3 | 1 | 0 |
| South Africa | 3 | 2 | 0 |
| Japan | 3 | 1 | 0 |
| Chile | 3 | 0 | 0 |
| Argentina | 4 | 1 | 0 |
| Colombia | 2 | 1 | 0 |
| Ecuador | 2 | 0 | 0 |
| Peru | 2 | 0 | 0 |
| Uruguay | 2 | 0 | 0 |
| Israel | 2 | 2 | 0 |
| India | 3 | 3 | 0 |
| Nepal | 2 | 0 | 0 |
| Bhutan | 3 | 0 | 0 |
| Türkiye | 2 | 0 | 0 |
| South Korea | 2 | 0 | 0 |
| Singapore | 2 | 1 | 0 |
| Hong Kong | 1 | 1 | 1 |
| Taiwan | 1 | 1 | 2 |
| Thailand | 5 | 0 | 0 |
| Albania | 2 | 0 | 0 |
| Bosnia and Herzegovina | 1 | 0 | 0 |
| Kosovo | 1 | 0 | 0 |
| Montenegro | 2 | 0 | 0 |
| North Macedonia | 1 | 0 | 0 |
| Serbia | 2 | 0 | 0 |
| Ukraine | 2 | 0 | 0 |
| Moldova | 1 | 0 | 0 |
| Costa Rica | 2 | 0 | 0 |
| El Salvador | 1 | 0 | 0 |
| Nicaragua | 1 | 0 | 0 |
| Panama | 1 | 0 | 0 |
| Dominican Republic | 1 | 0 | 0 |
| Jamaica | 1 | 0 | 0 |
| Barbados | 1 | 0 | 0 |
| The Bahamas | 1 | 0 | 0 |
| Belize | 1 | 0 | 0 |
| Guatemala | 1 | 1 | 0 |
| Honduras | 2 | 0 | 0 |
| Trinidad and Tobago | 1 | 0 | 0 |
| Guyana | 1 | 0 | 0 |
| Suriname | 1 | 0 | 0 |
| Paraguay | 1 | 1 | 0 |
| Philippines | 2 | 1 | 0 |
| Mainland China | 8 | 4 | 1 |
| Macao | 0 | 0 | 1 |
| Anywhere else | Depends on country | Depends on country | 0 |

## Other US states and DC

Use a full state name or a code such as `US-OH`.

| Location | Emails | Forms | Browser or phone |
| --- | ---: | ---: | ---: |
| Alabama | 8 | 17 | 0 |
| Alaska | 7 | 14 | 0 |
| Arizona | 8 | 17 | 0 |
| Arkansas | 8 | 16 | 0 |
| Florida | 8 | 19 | 0 |
| Georgia | 8 | 17 | 0 |
| Hawaii | 8 | 14 | 0 |
| Idaho | 8 | 15 | 0 |
| Illinois | 8 | 17 | 0 |
| Kansas | 8 | 15 | 0 |
| Louisiana | 7 | 15 | 0 |
| Maine | 8 | 15 | 0 |
| Massachusetts | 7 | 17 | 0 |
| Michigan | 8 | 17 | 0 |
| Mississippi | 8 | 16 | 0 |
| Missouri | 8 | 15 | 0 |
| Nevada | 8 | 16 | 0 |
| New Mexico | 8 | 16 | 0 |
| New York | 8 | 17 | 0 |
| North Carolina | 8 | 18 | 0 |
| North Dakota | 8 | 15 | 0 |
| Ohio | 8 | 18 | 0 |
| Oklahoma | 8 | 16 | 0 |
| Pennsylvania | 8 | 17 | 0 |
| South Carolina | 8 | 16 | 0 |
| South Dakota | 8 | 14 | 0 |
| Vermont | 8 | 14 | 0 |
| Washington | 8 | 15 | 0 |
| West Virginia | 8 | 15 | 0 |
| Wisconsin | 8 | 15 | 0 |
| Wyoming | 8 | 15 | 0 |
| District of Columbia | 3 | 8 | 0 |

## EEA countries

| Country | Emails | Forms | Browser or phone |
| --- | ---: | ---: | ---: |
| Austria | 5 | 0 | 0 |
| Belgium | 3 | 2 | 0 |
| Bulgaria | 2 | 1 | 0 |
| Croatia | 2 | 0 | 0 |
| Cyprus | 2 | 0 | 0 |
| Czechia | 3 | 1 | 0 |
| Denmark | 3 | 3 | 0 |
| Estonia | 2 | 0 | 0 |
| Finland | 3 | 3 | 0 |
| France | 25 | 4 | 0 |
| Germany | 11 | 4 | 0 |
| Greece | 2 | 1 | 0 |
| Hungary | 2 | 1 | 0 |
| Iceland | 4 | 0 | 0 |
| Ireland | 2 | 1 | 0 |
| Italy | 11 | 3 | 0 |
| Latvia | 2 | 0 | 0 |
| Liechtenstein | 1 | 0 | 0 |
| Lithuania | 2 | 0 | 0 |
| Luxembourg | 2 | 0 | 0 |
| Malta | 2 | 0 | 0 |
| Netherlands | 3 | 1 | 0 |
| Norway | 7 | 2 | 0 |
| Poland | 4 | 1 | 0 |
| Portugal | 4 | 1 | 0 |
| Romania | 2 | 1 | 0 |
| Slovakia | 1 | 0 | 0 |
| Slovenia | 3 | 0 | 0 |
| Spain | 19 | 3 | 0 |
| Sweden | 8 | 5 | 0 |

## Still outside the batch

These records are excluded until both coverage and a request route are established.

* **Classmates.com** — The policy describes US users and state privacy rights. A current general removal destination could not be independently confirmed for those markets.
* **Clodura.AI** — Previously indexed contact directories now return 404. A global contact count does not identify current markets.
* **Fastbase** — Country counts were indexed, but the directories now redirect to a different product and the cited contact policy failed to load.
* **National Cellular Directory** — The service notes gaps by state. The listed opt-out page failed a certificate check during review.
* **PropertyIQ** — The removal form works, but the service advertises millions of US properties without specifying coverage by state or all 50 states.
* **Wyty** — The removal page returned a certificate error. State coverage also remains unconfirmed.
* **zeotap GmbH** — The old CDP contact stays separate. Use the verified Zeotap Data GmbH route only for its five audience markets.

## Sellers of work contacts

The batch leaves these out unless you choose otherwise. Run `optout-all --everyone` to include those your location allows, or choose one by its full name. A few also hold a California, Oregon or Texas registration and stay in that state's batch.

* Adresskontor GmbH
* AllPeople
* AroundDeal
* B2B DataMart
* B2B-Datenbank.de
* B2BHint
* beDirect GmbH & Co. KG
* Binary House LLC (Coresignal)
* Brekiadata, S.L.
* Camerdata, S.A.
* ContactOut
* Corpdata Ltd
* Data HQ Limited
* Datagma
* Dun & Bradstreet China
* Dun & Bradstreet Deutschland GmbH
* Dun & Bradstreet Hong Kong
* Dun & Bradstreet Taiwan
* Emailmovers Limited
* Fabian Wolf – Data Services
* Firmen-Radar UG (haftungsbeschränkt)
* FrescoData LLC
* Iberinform Internacional, S.A.U.
* India Biz Data
* InfobelPRO
* Infoempresa Europa, S.L.
* Kaspr
* Kerko
* Kompass International SASU
* LeadIQ, Inc
* LeadSetu
* Lusha Systems, Inc
* MoltSets
* RB Information Services
* RecordOwl
* Scott's Directories (MacRAE'S)
* SignalHire
* Sprouts.ai
* SS Base (Albaly Group Co., Ltd.)
* TodosBiz
* Vainu.io Software Oy
* Wiza

To update the table after reviewing sources, run `python docs/build_batch_coverage.py`. Use `--check` to compare without writing.
