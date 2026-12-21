# Systemic Banking Crises Revisited (Laeven & Valencia, 2018), with the 2026 update "Systemic Banking Crises Database: 1970-2025"

**Citation:** Laeven, L., & Valencia, F. (2018). "Systemic Banking Crises Revisited." IMF Working Paper WP/18/206. Update: Laeven, L., & Valencia, F. (2026). "Systemic Banking Crises Database: 1970-2025." IMF Working Paper WP/26/94 (May 2026). Our workbook calls it "Systemic Banking Crises: 1970-2025".
**Link:** 2018: https://www.imf.org/-/media/files/publications/wp/2018/wp18206.pdf (IDEAS: https://ideas.repec.org/p/imf/imfwpa/2018-206.html) · 2026: https://www.imf.org/-/media/files/publications/wp/2026/english/wpiea2026094-source-pdf.pdf (IDEAS: https://ideas.repec.org/p/imf/imfwpa/2026-094.html)
**Family:** credit
**Status:** summarized (both full texts retrieved; workbook `data/manual/laeven_valencia_2026.xlsx` inspected)

> **Source and page convention.** curl gets HTTP 403 from the IMF site. Both PDFs were fetched in
> this session with the WebFetch tool and their text extracted locally with `pypdf`. Page numbers
> are the papers' printed page numbers. "LV18" is WP/18/206 and "LV26" is WP/26/94. Quotes are
> verbatim from the text layer with line breaks joined. Footnote reference numbers inside a
> quote are omitted. For example, "have been used:" carries footnote 5 in LV18 and footnote 3
> in LV26. Where a quote crosses a page break, the footnotes printed between the two pages are
> left out.

## One-line contribution

LV built the standard cross-country chronology of **systemic banking crises**, now covering
1970–2025 and about 120 countries including emerging markets. Crises are dated by the
**intensity of the policy response**, using explicit quantitative thresholds, which keeps
subjective judgement to a minimum.

## Model (the crisis definition)

There is no econometric model. The "model" is the dating rule. LV26 keeps the LV13/LV18
definition word for word.

**Two conditions** (LV18 p. 4; LV26 p. 4, the same wording except "(2013, 2020)"):

> "we define a banking crisis as an event that meets two conditions:
> 1) Significant signs of financial distress in the banking system (as indicated by significant
> bank runs, losses in the banking system, and/or bank liquidations).
> 2) Significant banking policy intervention measures in response to significant losses in the
> banking system." (LV18 p. 4)

**Start date:**

> "We consider the first year that both criteria are met to be the year when the crisis became
> systemic. This is to ensure that we date the crisis at the first signs of major problems in
> the banking system." (LV18 p. 4)

**Severe losses alone are sufficient:**

> "When the losses in the banking sector and/or liquidations are severe, we treat the first
> criterion as a sufficient condition to date a systemic banking crisis. We operationalize this
> definition by considering that losses are severe when either (i) a country’s banking system
> exhibits significant losses resulting in a share of nonperforming loans above 20 percent of
> total loans or bank closures of at least 20 percent of banking system assets or (ii) fiscal
> restructuring costs of the banking sector are sufficiently high, exceeding 5 percent of GDP."
> (LV18 pp. 4–5)

LV26 adds (footnote 2, p. 5):

> "Fiscal restructuring costs exclude emergency liquidity assistance. The increase in the ratio
> of non-performing loans to total loans above 20 percent is considered a sufficient condition if
> the ratio at least doubled in three years."

**Significant policy intervention means at least 3 of 6 measures:**

> "We consider policy interventions in the banking sector to be significant if at least three
> out of the following six measures have been used:
> 1) deposit freezes and/or bank holidays;
> 2) significant bank nationalizations;
> 3) bank restructuring fiscal costs (at least 3 percent of GDP);
> 4) extensive liquidity support (at least 5 percent of deposits and liabilities to nonresidents);
> 5) significant guarantees put in place; and
> 6) significant asset purchases (at least 5 percent of GDP);" (LV18 p. 5; LV26 p. 5)

Threshold details (LV18 p. 6; LV26 pp. 5–6):

- Liquidity support is central bank claims on deposit institutions plus Treasury liquidity,
  divided by total deposits and liabilities to non-residents:
  > "We consider liquidity support to be extensive when this ratio exceeds 5 percent and more
  > than doubles relative to its pre-crisis level." (LV18 p. 6)
- Restructuring costs: "We consider restructuring costs to be significant if they exceed 3
  percent of GDP, excluding liquidity assistance provided directly from the treasury." (LV18 p. 6)
- Guarantees: "Actions that only raise the level of deposit insurance coverage are not
  included." (LV18 p. 6). There is no quantitative threshold for guarantees (LV18 footnote 7).
- Asset purchases: "We define significant asset purchases as those exceeding 5 percent of GDP."
  (LV18 p. 6)
- Why the thresholds are high: "setting thresholds sufficiently high helps us avoid labeling a
  non-systemic event or the preemptive use of some of these policies as a systemic banking
  crisis." (LV18 p. 5). LV26 says: "The above thresholds are based on judgment, as explained in
  (Laeven and Valencia, 2020)." (LV26 p. 5)

**End date and 5-year truncation:**

> "we also report end dates for each crisis episode, defined as the year before both real GDP
> growth and real credit growth are positive for at least two consecutive years." (LV18 p. 21;
> LV26 p. 18)

> "In all cases, we truncate the duration of a crisis at five years, starting from the first year
> of the crisis." (LV18 p. 22; LV26 p. 18)

> "Therefore, whenever we report a crisis lasting five years, it should be read as five years or
> more." (LV18 p. 22)

When credit data are missing, the end is "the first year before GDP growth is positive for at
least two years". If the end condition already holds in the first crisis year, "we set the crisis
end year equal to the starting year" (LV18 footnote 22, p. 21; LV26 footnote 11, p. 18).

**Borderline cases:**

> "The banking crises dates—years for all cases, and year and month whenever feasible—include
> borderline systemic crises, defined as cases where our definition is close to being met."
> (LV18 p. 8)

> "In earlier updates we have included cases where our definition is not met but some of the
> relevant indicators that are part of our definition get close to or cross some of our
> thresholds." (LV26 footnote 6, p. 7)

## Key assumptions

- Dating is driven by policy. A crisis that policy fully pre-empts below the thresholds is not a
  crisis. The 2023 cases show this:
  > "While these episodes did not trigger widespread contagion, and do not meet our criterion of
  > a systemic banking crisis" (LV26 p. 3, on SVB, Signature and Credit Suisse)

  > "Liquidity support provided by SNB represented 4.5 percent of total banking system
  > liabilities in Switzerland, below our 5 percent threshold" (LV26 p. 11)
- Annual dating. The start is the first year **both** criteria hold, or the first year of severe
  losses.
- LV26 screens candidates with text analysis of IMF reports and then reviews them by hand: "We
  rely on textual analysis to identify possible crisis episodes, using primarily publicly
  available International Monetary Fund (IMF) country reports." (LV26 p. 6)

## Data

- Coverage and counts:
  > "Our definition identifies 151 banking crises since 1970" (LV18 p. 8, for 1970–2017)

  > "Between 1970 and 2025, we record 164 banking crises (including borderline cases), dated
  > yearly and, where possible, monthly." (LV26 p. 3)

  LV18 also dates 236 currency crises and 74 sovereign crises (LV18 p. 3).
- LV26 adds 13 new episodes relative to LV20, three of them borderline:
  > "we also identify 3 borderline episodes where stress events, while significant, did not meet
  > our definition: Nicaragua (2018), Vietnam (2022), and Sri Lanka (2023)." (LV26 p. 7)
- Output loss: the cumulative gap between actual and HP-trend real GDP (λ = 100, with the trend
  fitted on [T−20, T−1]) over [T, T+3]. Fiscal costs are gross outlays on financial-sector
  restructuring. Peak liquidity and peak NPLs are also recorded (footnotes to LV18 Appendix
  Table 2 and LV26 Table A1).

## What footnote 5/ means in our 2026 workbook (resolved)

Our parser (`crises.py`, `laeven_valencia()`) and `docs/INTERNATIONAL_SOURCES.md` §10 make two
claims: that "the file truncates its footnote text", and that "in the 2018 edition 5/ marked
borderline". Checked against the retrieved papers and the workbook, **both claims are wrong**.

1. **The workbook's footnote text is complete.** The last row of sheet "Crisis Resolution and
   Outcomes" reads verbatim (from `data/manual/laeven_valencia_2026.xlsx`, read with openpyxl):
   "5/ We truncate the duration of crises at 5 years, starting with the first crisis year." and
   "6/ Borderline cases." The LV26 paper's Table A1 footnotes are identical (LV26 p. 29).
2. **In the 2018 edition, 5/ did not mean borderline.** In LV18 Appendix Table 2 (p. 38):
   - "5/ In percent of GDP. For episodes starting in 2007 and later, the increase in public debt
     is measured as the change in debt projections, …" (the public-debt column)
   - "7/ We truncate the duration of crises at 5 years, starting with the first crisis year."
   - "**8/ Borderline cases.**"

   The ten 2018 borderline cases carry 8/: Argentina 1995, Brazil 1990, Czech Republic 1996,
   France 2008, Hungary 2008, Kazakhstan 2008, Russia 2008, Sweden 2008, Switzerland 2008 and
   United States 1988.
3. **In the 2026 workbook, "5/" is used in two ways:**
   - **On an End year** (e.g. `1994 5/`, 56 rows), 5/ means **duration truncated at 5 years**,
     as the footnote says. Of those rows, 55 have End − Start = 4, and DR Congo 1991–1994 is the
     exception. LV18 marked these same rows 7/.
   - **On a country name**, 5/ marks the **borderline cases**. These are the ten LV18 8/ cases
     above plus Nicaragua 2018 and Sri Lanka 2023: 12 rows. LV26 names Nicaragua and Sri Lanka
     as borderline in its text (p. 7). This is a numbering slip in the workbook, because its own
     footnote list assigns borderline to 6/. The workbook uses 6/ only for Vietnam 2022, the
     third LV26 borderline case. The LV26 paper's Table A1 prints "Vietnam 5/" (p. 29). One
     other row carries a stray marker: "Armenia 4/" (1994), as in LV18.

**Implications for macrobot (our interpretation):**

- We keep all 13 borderline episodes as crises, including US 1988 and France, Sweden and
  Switzerland 2008. That stays defensible, because LV count them in their 164. A strict
  "systemic only" label set would drop the 12 country-level 5/ rows and Vietnam 6/.
- An LV end year that carries 5/ is a **lower bound** on the crisis end ("five years or more").
  `crisis_indicator()` masks quarters during a crisis using `end`, so for truncated crises the
  mask can be too short.

## Results to reproduce

These are counts and checks against our parsed file, not estimates:

1. The 2026 workbook has 164 episodes, matching "164 banking crises (including borderline
   cases)". Our docs say "164 crises, 120 countries, 1976-2023 starts".
2. The borderline set is 13 episodes: 12 country-level 5/ rows and Vietnam 6/.
3. No 2023 US or Swiss episode appears.

## Reproduction notes

- **Module:** `src/macrobot/data/intl/crises.py`, `laeven_valencia()`. It reads the hand-saved
  `data/manual/laeven_valencia_2026.xlsx`, which is git-ignored because the IMF returns 403 to
  scripts. It uses sheet "Crisis Resolution and Outcomes", with Country in col 0, Start in col 2
  and End in col 3. The regex `\s*\d/\s*$` strips the footnote markers. An End of "…" means
  ongoing (NaT). `LV_ALIASES` maps 12 or more country names.
- **Merge:** `merge_events()` combines LV with JST and ESRB. Same-country events starting within
  24 months merge, keeping the earliest start. The result is 277 events in 122 countries, 27 of
  them COVID-flagged (`docs/INTERNATIONAL_SOURCES.md`).
- **Precision:** LV events get `precision="year"`, with the start on 1 January and the end on
  31 December. LV also publishes start months for a subset (Appendix Table 3 / Table A2), which
  we do not use.
- **Suggested follow-ups (not done; this task was limited to writing notes):**
  1. Correct the `laeven_valencia()` docstring and `INTERNATIONAL_SOURCES.md` §10 to say:
     "country-level 5/ (and 6/) = borderline; End-year 5/ = truncated at 5 years; footnote text
     is complete".
  2. Optionally carry `borderline` and `end_truncated` flags in the event frame.

## Relevance to credit / rates

LV is the only free, consistent crisis chronology that covers emerging markets. It supplies
every EM crisis label in our crisis-target pipeline. Its definition is policy-based: a crisis is
an event bad enough to force bailouts and guarantees. That is close to what a credit investor
means by "systemic": it brings recapitalisations, guarantees, liquidity facilities and a
repricing of sovereign-bank risk. The policy basis also means that well-managed stress (2023)
is excluded by design.

---

## Plain-English filing

**Core assumptions (in words).** A banking crisis counts as "systemic" when banks are visibly
in trouble **and** the government has to step in heavily, using at least three of six emergency
tools. Alternatively, losses alone count if they are so large that a fifth of loans go bad or a
fifth of the banking system is shut.

**Core modeling technique (in words).** None. It is a rulebook applied country by country, with
numeric cut-offs for the measurable tools (3 % of GDP for recapitalisation costs, 5 % for
liquidity support and asset purchases). It now starts from a text search of IMF reports to find
candidates.

**How to read the output.** A row is a country, a start year (the first year both conditions
hold) and an end year (the year before credit and GDP both grow again for two years). Cases
flagged "borderline" came close but did not fully qualify. An end year marked as truncated means
"five years or more".
