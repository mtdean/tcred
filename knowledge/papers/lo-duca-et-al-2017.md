# A new database for financial crises in European countries (Lo Duca et al., 2017)

**Citation:** Lo Duca, M., Koban, A., Basten, M., Bengtsson, E., Klaus, B., Kusmierczyk, P., Lang, J. H., Detken, C. (ed.), & Peltonen, T. (ed.) (2017). "A new database for financial crises in European countries — ECB/ESRB EU crises database." ECB Occasional Paper No. 194 / ESRB Occasional Paper No. 13, July 2017 (text updated December 2021).
**Link:** https://www.ecb.europa.eu/pub/pdf/scpops/ecb.op194.en.pdf · database page: https://www.esrb.europa.eu/pub/financial-crises/html/index.en.html · the file we load: https://www.esrb.europa.eu/pub/fcdb/esrb.fcdb20220120.en.xlsx
**Family:** credit
**Status:** summarized

> **Source and page convention.** The PDF retrieved from the ECB URL above is the version
> "Updated December 2021" (cover page), still numbered "No 194 / July 2017". Page numbers are the
> paper's printed page numbers. Quotes are verbatim from the text layer with line breaks joined.
> The ESRB Occasional Paper 13 URL tried (`esrb.europa.eu/pub/pdf/occasional/20170707_occasional_paper_13.en.pdf`)
> returned 404, so all quotes come from the ECB copy.

## One-line contribution

This is the official EU crisis chronology. It finds candidate crises with a financial stress
index plus a real-economy filter, and national authorities then confirm or reject them. It gives
**monthly** dates and, unusually, separates the **acute crisis phase** from the **post-crisis
adjustment phase**. That separation is what an early-warning model needs to avoid post-crisis
bias.

## Model (how crises are identified)

**Two steps** (p. 8):

> "There is a two-step approach for identifying crises: the first step consists of a
> quantitative analysis to identify historical episodes of elevated financial stress which were
> also associated with economic slowdowns […] In the second step, National Authorities review
> the potential list of events in order to identify potential type I errors, and add events,
> which were not detected by the quantitative approach." (p. 8)

**Step 1, candidates** (following Duprey et al. 2015). A country-specific financial stress index
goes into a Markov-switching model that sorts periods into low and high stress, and a real-economy
filter is then applied:

> "In particular, the events identified in this first step are characterised by six consecutive
> months of real economic slowdown occurring within one year of financial market stress." (p. 9)

Real activity is industrial production growth (footnote 9, p. 9). Episodes in Laeven & Valencia
(2013) and Babecký et al. (2012) are added if the stress index missed them (p. 9).

**Step 2, the systemic-crisis definition** (p. 10):

> "In particular, events of financial stress are classified as systemic crises if they fulfil
> one or more of the following three criteria.
> • The financial system played a role in originating or amplifying shocks, thereby contributing
> substantially to negative economic outcomes. A contraction in the supply of financial
> intermediation or funding to the economy took place during the financial stress event. […]
> • The financial system was distressed: market infrastructures were dysfunctional and/or there
> were bankruptcies among large/significant financial institutions.
> • Policies were adopted to preserve financial stability (or bank stability). These policies
> include: different forms of external support (e.g. IMF interventions), extraordinary provision
> of central bank liquidity; direct interventions of the state in support of the banking system
> (liability guarantees, recapitalisation or nationalisation of banks, assisted/forced mergers
> among institutions; and creation of bad banks and/or asset management companies)." (p. 10)

The executive summary puts the same thing in one sentence:

> "consists of a core set of 50 systemic crises, which fulfil a number of conditions including
> (i) the financial system acting as a shock originator or amplifier and/or (ii) systemic
> financial intermediaries experiencing distress or going bankrupt and/or (iii) substantial
> crisis management policy interventions." (p. 3)

Stress episodes that fail these criteria are reported on a separate sheet as "residual episodes
of elevated financial (market) stress", with a dummy for macroprudential relevance (p. 11).

## Key assumptions: how dates are set

**Phases** (p. 12):

> "Specifically, it separates the acute phase of the event, which occurs between the starting
> date and the date when the last crisis management policy was adopted, and the post crisis
> adjustment period, which occurs between the end of crisis management and the moment when the
> system is considered to be back to a “normal mode”." (p. 12)

> "The approach facilitates addressing the “post-crisis bias” (Bussière and Fratzscher, 2008),
> which arises when crisis/post-crisis periods (i.e. the period when economic and financial
> variables go through an adjustment process before returning to a more sustainable level or
> growth path) are not accounted for in modelling choices." (p. 12)

The paper cites the Bussière-Fratzscher post-crisis bias as "2008". The idea is from their
2002 ECB WP 145 / 2006 *JIMF* paper; see `bussiere-fratzscher-2006.md`.

**Start date** (§2.2.1, p. 12):

> "The start date relates to either (i) the emergence of systemic financial stress in asset
> markets, (ii) the first policy response in relation to the crisis or (iii) the first failure of
> a major market player, depending on which date is earlier and/or considered appropriate by NAs."
> (p. 12)

National authorities could move the stress-index start date to a bankruptcy or policy date
"when sufficient reasoning was provided" (p. 13).

**End of crisis management**, the end of the acute phase (§2.2.2, p. 13):

> "The end of the crisis management and resolution phase is marked by the last of the policy
> interventions aimed at containing the crisis. This can be considered as the end of the acute
> phase of the crisis and the start of the period of post-crisis adjustment (Bussière and
> Fratzscher, 2008)." (p. 13)

For EU/IMF programme countries, the end of crisis management "coincides with the exit from the
adjustment programme, unless NAs suggest a valid alternative date" (p. 13).

**System "back to normal"**, the end of post-crisis adjustment (§2.2.3, pp. 13–14; definition
revised December 2021):

> "The system is considered to be back to a normal mode when the recovery is on a firm path and
> the fiscal and monetary policy become broadly neutral." (p. 13)

For post-2007 crises (p. 14):

> "the “back to normal” date does not exclude further post-crisis adjustment and is defined
> using one of the two following criteria: when 20% of the NPL-ratio increase following the start
> of the crisis has been reabsorbed or, alternatively, when the output gap has been closed"
> (p. 14)

The output gap counts as closed once it has been "strictly positive for two consecutive quarters"
(footnote 17, p. 14). BE, DE, LU and SI chose different dates (footnote 18).

**Classification:** every event gets one or more non-exclusive categories:
"currency/balance of payment/capital flow, sovereign, banking, significant asset price
correction, transition" (p. 12). Each is also tagged domestic or imported.

## Data

- All EU Member States and Norway, monthly, **1970–2016** in the 2017 text:
  > "The dataset includes 50 systemic crises and 43 residual events of elevated financial stress
  > that have occurred in EU countries and Norway since 1970." (p. 15)
- Of the 50 systemic crises, 33 (66 %) are "complex crisis: multiple risks", and 31 of those
  involve banking risk (Table 1, p. 16).
- The release we load (`esrb.fcdb20220120`) extends to 2021 and includes a March 2020 COVID
  episode for every country. Our parser keeps 77 events (`docs/INTERNATIONAL_SOURCES.md`).

## Results to reproduce

These are database checks, not estimates:

1. With COVID excluded, the 2008–09 GFC events appear in most EU countries, with start months in
   2007–2008.
2. Every systemic event has a start date, and the end-of-crisis-management date is never before
   the start.
3. For the post-2007 sovereign and banking crises, the "back to normal" date is on or after the
   end of crisis management (pp. 13–14).

## Reproduction notes

- **Module:** `src/macrobot/data/intl/crises.py`, `ESRBCrisesSource.events()`. It reads sheet
  "Systemic crises" and keeps rows with `Systemic crisis == "1"`. Country codes are mapped
  `UK`→`GB` and `EL`→`GR`, with the trailing `*` stripped. Start is `Start date` and
  **end is `End of crisis management date`**, both at month precision. 2020 starts get
  `covid=True` and are excluded from targets by `crisis_indicator(exclude_covid=True)`.
- **Which end date we use (our interpretation):** our `end` is the **end of the acute phase**,
  not the "back to normal" date. In `crisis_indicator()` the in-crisis mask therefore stops at
  the last policy intervention. The post-crisis adjustment period that Lo Duca et al. built for
  post-crisis-bias handling is **not** masked. A Bussière-Fratzscher-consistent alternative would
  mask through the "back to normal" date column of the same sheet. This note does not implement
  that.
- **Merge:** `merge_events()` merges ESRB with JST and LV when same-country starts fall within 24
  months, keeping the earliest start (often LV's 1 January start-of-year). When the merged event
  has no end yet, it inherits the ESRB end.
- **Definition mismatch with LV:** ESRB needs **one or more** of three broad criteria, and it
  includes currency, sovereign and asset-price crises. LV needs distress **plus** at least 3 of 6
  quantified bank-policy measures. ESRB is therefore the looser, broader label. This is why the
  database counts more EU events than LV.

## Relevance to credit / rates

The ESRB chronology is the label set European macroprudential authorities use to calibrate
countercyclical capital buffers and early-warning models, so models built on it are comparable
with ECB/ESRB work. Its monthly dates and separate acute and adjustment phases let a credit desk
distinguish "in the crisis" (spreads blowing out, policy firefighting) from "in the repair phase"
(NPL workout, deleveraging). Those phases call for different positioning.

---

## Plain-English filing

**Core assumptions (in words).** A period counts as a systemic crisis when markets are badly
stressed, the economy slows for at least six months, and national experts agree that the
financial system caused or amplified the damage, that big institutions failed, or that the state
had to step in.

**Core modeling technique (in words).** First a statistical screen: a stress index and a
two-state switching model flag high-stress months that coincide with real slowdowns. Then expert
review by each national authority, which also sets three dates: start, end of firefighting, and
back to normal.

**How to read the output.** Each event has a start month, the month of the last crisis-fighting
measure (the end of the acute phase), and a later "back to normal" month (the end of the repair
phase). Macrobot uses start and end-of-firefighting. The repair phase is the window that
early-warning models should keep out of their "normal times" sample.
