# Regulatory sources — South Africa employment equity sectoral targets

**Package:** `regulatory_packages/za-ee-sectoral-targets-2025.json`
(package_id `za-ee-sectoral-targets-2025`, version `2025.04.15`)
**Retrieval date for every source below:** 2026-12-14
**Official domains used:** `www.gov.za` only for the documents actually
retrieved. `www.labour.gov.za` and `www.statssa.gov.za` were searched for
the standalone EEA8/EAP percentage tables (see “Not retrieved” below) —
nothing from them is encoded in the package.

## Verdict

`activation_ready: true`, `status: "verified"` — **for the sectoral
numerical-target values published in Gazette No. 52514, within the scope
stated under “What the package does / does not encode.”** Every published
cell of that table (18 sectors × 13 rows = 234 values) was extracted from
the official PDF, cross-checked with two independent text extractors, and
the Male + Female = Total arithmetic holds for all 72 sector × level
combinations. No value was guessed. Items that do **not** come from the
Determination table (standalone EAP percentages, race-specific target
splits, semi-skilled/unskilled sectoral targets) are absent from the
package — missing is not encoded as 0 — and are documented below.

No `active.json` is shipped in `regulatory_packages/`; activation is a
runtime act (`activate_package(...)` in `equity_insights/regulatory/registry.py`)
and the tests exercise it in temporary directories only.

## Sources retrieved

Checksums are SHA-256 of the PDF files stored under
`regulatory_packages/sources/`. The PDFs are the authoritative copies;
the `.txt` companions for the two 2025 gazettes are `pypdf` text
extractions kept as an audit aid only.

### 1. Determination of sectoral numerical targets — Gazette No. 52514

| Field | Value |
|---|---|
| Title | Employment Equity Act, 1998 (Act 55 of 1998 as amended) — Determination of Sectoral Numerical Targets |
| Gazette / notice | Government Gazette No. 52514, Government Notice No. 6124 |
| PDF URL | https://www.gov.za/sites/default/files/gcis_document/202504/52514gon6124.pdf |
| Landing page | https://www.gov.za/documents/notices/employment-equity-act-determination-sectoral-numerical-targets-14-apr-2025 (URL slug says 14 Apr; the gazette itself is dated 15 April 2025 — the gazette controls) |
| Publication date | 2025-04-15 (signed 10 April 2025, printed p.3) |
| Effective date | 2025-04-15 — “effective from the date of publication” (p.3); “operative from the date of publication” (cl. 2.2, printed p.5) |
| Page / table / clause | §1 sector identification, printed p.4 (cl. 1.1–1.18); §§2–3, printed p.5; “5-Year Sectoral Numerical Targets” table, printed pp.6–10 (sectors 1–4 p.6, 5–8 p.7, 9–12 p.8, 13–16 p.9, 17–18 p.10) |
| Local file | `regulatory_packages/sources/52514gon6124.pdf` (275,650 bytes) + `52514gon6124.txt` |
| SHA-256 | `05d8b13677a1fee218b8f3b782f6464fd792350681a5f98c4afd553a4ebc6177` |
| Verification status | `verified` — full extraction, dual-extractor agreement, arithmetic check |
| Legal basis cited in gazette | s15A(1)–(2) of the Employment Equity Act, 1998, after consulting sectors and with Commission for Employment Equity advice (p.3) |

### 2. Employment Equity Regulations, 2025 — Gazette No. 52515

| Field | Value |
|---|---|
| Title | Repeal of Employment Equity Regulations, 2014, and Employment Equity Regulations, 2025 (Government Notice No. 6125) |
| Gazette / notice | Government Gazette No. 52515, Government Notice No. 6125 |
| PDF URL | https://www.gov.za/sites/default/files/gcis_document/202504/52515gon6125.pdf |
| Landing page | https://www.gov.za/documents/notices/employment-equity-act-repeal-employment-equity-regulations-2014-14-apr-2025 (slug 14 Apr; gazette dated 15 April 2025). The landing title names only the repeal; the PDF also contains the new Regulations in the Schedule. |
| Publication date | 2025-04-15 (signed 10 April 2025, printed p.3) |
| Effective date | 2025-04-15 — repeal notice and Regulations each “effective from the date of publication” (printed p.3) |
| Page / table / clause | GoN 6125 + Regulations preamble, printed p.3; arrangement of regulations, p.4; reg. 8 (analysis; EEA8/EEA9 referral), printed pp.5–6; reg. 9 (EE plan; sectoral-target duties), printed pp.6–7; EEA8 demographic-profile guidance, printed p.51 (regulation p.49); EEA9 occupational levels, printed pp.52–53 (level table p.53); EEA17 economic sectors/sub-sectors, printed pp.98–101 |
| Local file | `regulatory_packages/sources/52515gon6125.pdf` (1,692,626 bytes) + `52515gon6125.txt` |
| SHA-256 | `a4c5e2a568348b6e01880434568a7624d0882e11f0028f97a06edbdd948f1eda` |
| Verification status | `verified` for all parts relied on (repeal, reg. 8–9, EEA8, EEA9, EEA17) |

Key regulation provisions relied on:

- Reg. 9(1): EE plans for 1 September 2025 – 31 August 2030 (employers
  becoming designated after 1 April 2025: remainder of that period).
- Reg. 9(5): employers set annual numerical targets taking into account
  their workforce profile, the 5-year sectoral numerical targets, and the
  applicable EAP.
- Reg. 9(7): employer must comply with the s15A(3) sectoral target for its
  sector (sector determined via the s15A notice and EEA17; multi-sector
  employer uses the sector where most employees are engaged).
- Reg. 9(8): the 5-year sectoral targets are “key milestones” within the
  four upper occupational levels in relation to the applicable EAP, and
  for persons with disabilities.
- Reg. 9(9): annual targets for all designated groups in each of the four
  upper levels (in relation to sector targets and EAP), and for persons
  with disabilities.
- Reg. 9(12): semi-skilled and unskilled levels — employers set goals/
  annual targets taking into account the applicable EAP. **The
  Determination publishes no sectoral percentages for these two levels.**
- Reg. 9(13)–(14): compliance assessed against annual targets towards the
  5-year targets; no penalty/disadvantage where reasonable grounds justify
  non-compliance (Act ss.53(6)(b), 42(4)).

### 3. Employment Equity Amendment Act, 2022 (Act No. 4 of 2022)

| Field | Value |
|---|---|
| Title | Employment Equity Amendment Act, 2022 (Act No. 4 of 2022) |
| Gazette / notice | Government Gazette No. 48418, Notice No. 3280 |
| PDF URL | https://www.gov.za/sites/default/files/gcis_document/202304/48418employment-equity-amendment-act42022.pdf |
| Landing page | https://www.gov.za/documents/acts/employment-equity-amendment-act-4-2022-english-xitsonga-14-apr-2023 |
| Publication date | 2023-04-14 (assented 6 April 2023, printed p.2) |
| Effective date | **Not established from this document** — cl. 16 (printed p.10): “takes effect on a date fixed by the President by proclamation in the Gazette.” The separate commencement proclamation was not retrieved, so `effective_date` is `""` in the package source record. |
| Page / table / clause | Cl. 4 inserting s15A (printed p.4); cl. 6 inserting s20(2A) (p.4); cl. 11 inserting s42(1)(aA) and cl. 12 inserting s53(6) (printed p.8); cl. 16 (p.10) |
| Local file | `regulatory_packages/sources/employment-equity-amendment-act-4-2022.pdf` (199,073 bytes) |
| SHA-256 | `11d6fca68560fbd4c92aa1de0adde8132a24191996196f72ee791b974556744d` |
| Verification status | `verified` (file retrieved with checksum; relied on for s15A’s existence and content) |

Section 15A (inserted by cl. 4): (1) Minister may identify national
economic sectors in the Gazette having regard to Stats SA Standard
Industrial Classification codes; (2) after consulting sectors and with
Commission advice, Minister may set numerical targets to ensure equitable
representation of suitably qualified people from designated groups at all
occupational levels; (3) different targets may be set per occupational
level/sub-sector/region; (4) draft notice must be published for at least
30 days’ comment.

### 4. Employment Equity Act, 1998 (Act No. 55 of 1998), as originally published

| Field | Value |
|---|---|
| Title | Employment Equity Act, 1998 (Act No. 55 of 1998) |
| Gazette / notice | Government Gazette No. 19370, No. 1323 |
| PDF URL | https://www.gov.za/sites/default/files/gcis_document/201409/a55-98ocr.pdf |
| Landing page | https://www.gov.za/documents/employment-equity-act |
| Publication date | 1998-10-19 (assented 12 October 1998, printed p.1) |
| Effective date | **Not established from this document** — s65(2) (printed p.50): takes effect on presidential proclamation date(s). `effective_date` is `""` in the package. |
| Page / table / clause | Act as published (s15A did not exist in this pre-amendment copy); s65, printed p.50 |
| Local file | `regulatory_packages/sources/employment-equity-act-55-1998-a55-98ocr.pdf` (969,973 bytes, scanned/OCR copy) |
| SHA-256 | `58c66358e5bc1b3d2e8221f1093c2bf980588cb0265b1d08448306f9ad03782c` |
| Verification status | `verified` (file retrieved with checksum; **limitation:** this is the original 1998 text, so post-1998 amendments other than via source 3 are not evidenced by this copy) |

## Not retrieved

| Item | Status | What was attempted / what is missing |
|---|---|---|
| EEA8 underlying EAP percentage tables (national/provincial Economically Active Population by population group and gender, from Stats SA Quarterly Labour Force Survey Q3) | `not_retrieved` | The EEA8 *guidance text* was retrieved and verified inside Gazette 52515 (printed p.51): Stats SA provides the data via QLFS; employers **must use the QLFS of the third quarter** for analysis (s19), EE plans (s20) and reporting (s21); national vs provincial EAP choice rules and annual review (also via Commission for Employment Equity Annual Reports on labour.gov.za) are stated there. The standalone percentage dataset itself was searched on gov.za, labour.gov.za (SharePoint search centre — no extractable document retrieved) and statssa.gov.za (no usable dataset retrieved) without success. **No EAP percentage appears anywhere in the package.** Downstream users must obtain the current EEA8/EAP dataset separately before any race/gender disaggregation or EAP-relative assessment. |
| Commencement proclamations for the 1998 Act and the 2022 Amendment Act | `not_retrieved` | Neither is included in the retrieved Act PDFs (see effective-date notes above). Not needed for target values: the Determination’s own effective date (2025-04-15) is established by Gazette 52514. |
| Codes of Good Practice under s54 referred to in Determination §3.2 and Regs. 8(4)/9(3) | `not_retrieved` | Referenced instruments; not used for any extracted value and not retrieved for this package. |
| Draft s15A notices published for comment under s15A(4) | `not_retrieved` | The Determination states sector consultation occurred (p.3); the draft-gazette history was not retrieved and is not needed for the final published values. |

## Extraction status per gazette

- **Gazette 52514 (Determination): `verified`.** Text extracted with
  `pypdf` and independently with Poppler `pdftotext -layout`; the two
  extractions agree on all 65 table rows (5 printed pages × 13 rows).
  All 234 values parsed; for every sector and each of the four levels,
  Male + Female = Total exactly (at the published one-decimal precision),
  confirming column alignment. The parsed values were also checked
  against the structured text of each printed page.
- **Gazette 52515 (Regulations): `verified` for the parts relied on.**
  99-page PDF read in full for reg. 8, reg. 9, EEA8, EEA9 and EEA17.
  Unrelated forms (e.g. EEA16 series) were not relied on.
- **Gazette 48418 (Amendment Act 4 of 2022): `verified` for s15A and
  related clauses** (cl. 4, 6, 11, 12, 16).
- **Gazette 19370 (1998 Act as published): `verified` as a file**;
  OCR quality is imperfect and the text predates s15A — relied on only
  for Act identity/dates and s65.

## What the package does / does not encode

**Encoded (exactly as published in Gazette 52514, table pp.6–10):**

- 18 sectors, named as in §1.1–§1.18 (title case preserved; table-header
  upper-casing and minor variants — e.g. EEA17’s “AIR CONDITION SUPPLY”
  at #7 — are noted here, not encoded).
- Four upper occupational levels under their Determination labels:
  `Top Management`, `Senior Management`,
  `Professionally Qualified & Middle Management`, `Skilled Technical`
  (capitalisation normalised from “Top management”; the words are as
  printed — note the Determination shortens the last two levels relative
  to the fuller EEA9 names in Gazette 52515, printed p.53).
- Per level, the published **Designated Groups** aggregate by gender:
  `Designated groups — Male`, `Designated groups — Female`, and
  `Designated groups — Total`. Total rows are preserved as published;
  each Total footnote warns not to add Male + Female + Total together.
- Disability row: occupational_level `Disability only`, group
  `Persons with disabilities — All`, 3% for every sector, exactly as the
  single published row (Gender “All”).

**Not encoded — deliberately:**

- **No population-group (African/Coloured/Indian/White) split of the
  sectoral percentages.** The Determination table does not publish one:
  its columns are simply “DESIGNATED GROUPS” with Male/Female/Total rows.
  Employers derive group targets in relation to the applicable EAP
  (Reg. 9(9)) — see the `not_retrieved` EAP item above.
- **No semi-skilled/unskilled sectoral targets** — none are published in
  the Determination (Reg. 9(12) leaves these to employer goals using EAP).
- **No breakdown of the disability 3% by level or gender** — the table
  publishes a single “Disability only / All” row per sector (cf. Reg.
  9(8)–(9), which treats persons with disabilities alongside, not inside,
  the four-level split).
- **No EAP percentages, no foreign-national or white-male components.**
  Determination §3.1: targets exclude white males with no disabilities
  and foreign nationals, so Male + Female need not (and generally does
  not) sum to 100%.
- **No asserted derivation for recurring values** (e.g. the frequently
  repeated 49.8 / 46.1 figures are transcribed as printed; the
  Determination states no formula, and none is inferred here).
- **No calendar end-date for the “5-year” targets** is asserted: the
  Determination says only “operative from the date of publication”
  (2025-04-15). The Regulations’ EE-plan period (1 Sep 2025–31 Aug 2030,
  Reg. 9(1)) is a related but distinct period and is recorded here, not
  encoded as the Determination’s expiry.
- Targets are **milestones with a reasonable-grounds defence**, not
  automatic quotas/penalties (Determination §3.3; Reg. 9(14); Act
  ss.42(4), 53(6)(b)) — downstream code must not treat them as hard
  per-employer pass/fail quotas without that context.

**Denominator (per target record):** for the four levels,
“Share of the sector workforce at that occupational level” — i.e. the
percentage is the share of employees in that sector *and* occupational
level who fall in the stated designated-group/gender row (Determination
§2.1 read with Reg. 9(8)). For the disability row the denominator is
recorded verbatim with its limitation: “Share of the sector workforce
(disability-only row as published; not broken down by occupational level
in the Determination table)”.

Minor source defects noted, not “corrected” in data: Determination §1
cites “Act No. 5 of 1998” (sic) for the Employment Equity Act; recurring
49.8%/46.1% ceilings appear across many cells without explanation in the
notice.

## Method

1. Located documents via the gov.za document search index; downloaded
   the PDFs above from `www.gov.za` on 2026-12-14 into
   `regulatory_packages/sources/` and computed SHA-256 checksums.
2. Extracted Gazette 52514’s table programmatically from the `pypdf`
   text layer (row-pattern parse of printed pp.6–10), then re-parsed an
   independent Poppler `pdftotext -layout` extraction — identical.
3. Verified Male + Female = Total for all 72 sector × level cells and
   13-rows-per-sector completeness (18 × 13 = 234).
4. Read Gazette 52515 reg. 9, EEA8, EEA9, EEA17 and the Amendment Act’s
   s15A for interpretation, citations and limitations.
5. `pypdf` was installed into the project venv (`.venv`) for extraction
   only; it is not a runtime dependency of `equity_insights/regulatory/`
   (pure standard library).

---

# Addendum v0.2.0 — re-verification, commencement, EEA8/EAP, corrections & litigation

**Retrieval date for everything in this addendum:** 2026-12-14.
**Official domains used:** `www.gov.za`, `www.statssa.gov.za`,
`www.labour.gov.za` (navigation/search only — no figure in any package
comes from a labour.gov.za page that could not be retrieved as a document).
Nothing in the v0.1 body above is rewritten; where this addendum supersedes
a v0.1 “Not retrieved” row, it says so explicitly.

## v0.2 re-verification of the 234-target package (Task 1)

Recomputed programmatically on 2026-12-14; **no change made** — no error
was proven:

- SHA-256 of every stored PDF recomputed (`sha256sum`) and matched
  against the `checksum` fields of
  `regulatory_packages/za-ee-sectoral-targets-2025.json`:
  `52514gon6124.pdf` `05d8b136…c6177`,
  `52515gon6125.pdf` `a4c5e2a5…1eda`,
  `employment-equity-amendment-act-4-2022.pdf` `11d6fca6…744d`,
  `employment-equity-act-55-1998-a55-98ocr.pdf` `58c66358…3782c`
  (all four identical to the values in the package and in §§1–4 above).
- `validate_package(...) == []`; 234 targets; 18 sectors.
- Male + Female = Total re-checked for all 72 sector × level cells
  (18 sectors × 4 levels) — exact at the published one-decimal precision,
  no failures. The same checks are now encoded as tests in
  `tests/test_regulatory_v2.py`.

## Commencement proclamation — Amendment Act 4 of 2022 (Task 3a)

**Status: retrieved.** This supersedes the v0.1 “Not retrieved” row for
the Amendment Act commencement proclamation (the 1998 Act proclamation
remains not retrieved and is still not needed for any package value).

| Field | Value |
|---|---|
| Title | Proclamation Notice 231 of 2024 — Commencement of the Employment Equity Amendment Act, No. 4 of 2022 |
| Gazette / notice | Government Gazette No. 51684, Proclamation Notice No. 231 of 2024 |
| PDF URL | https://www.gov.za/sites/default/files/gcis_document/202411/51684proc231.pdf |
| Landing page | https://www.gov.za/documents/notices/employment-equity-amendment-act-commencement-english-afrikaans-28-nov-2024 |
| Publication date | 2024-11-28 (printed pp.3–6: English proclamation p.3, Afrikaans p.4, President’s Minute English p.5, Afrikaans p.6) |
| Commencement in the proclamation | **1 January 2025** — “sections 1, 8, 14, 15A, 16, 20, 21, 27, 36, 37, 42, 53, 64A and Schedule 4 of the Employment Equity Amendment Act, No. 4 of 2022 shall come into operation” (English text, printed p.3 and President’s Minute p.5; made in terms of s65(2) of the Employment Equity Act, 1998 as cited in the proclamation) |
| Corroboration on gov.za | The Act landing page (https://www.gov.za/documents/acts/employment-equity-amendment-act-4-2022-english-xitsonga-14-apr-2023) has a “Commencement” section listing the same date, the same section list and “Gazette 51684 of 28 November 2024”, linking the landing page above. Departmental statements on gov.za dated 2024-12-05 (“Minister Nomakhosazana Meth announces Employment Equity Amendment Act will come into effect on 1 January 2025”) say the same — guidance, not the proclamation itself. |
| Local file | `regulatory_packages/sources/51684proc231.pdf` (1,806,055 bytes) + `51684proc231.txt` (OCR companion) |
| SHA-256 | `b11c39bf5327008c9954cc892205ebaac2d821a162bb8d9ab3372422182f89b0` |
| Verification status | `verified` as a file, with a stated limitation: the gazette PDF is a scanned image with no text layer. The operative English text was read by OCR (`tesseract`, audit aid only — the `.txt` is **not** authoritative) and corroborated word-for-word on the date and section list by the two gov.za landing pages. OCR of the scanned Afrikaans pages is materially less reliable and was not relied on for any English-law proposition. |

Classification: **statute** (presidential proclamation fixing commencement).
Note the commencement is **partial** (listed sections only). The v0.1
targets package is **not modified** by v0.2 (per instructions and the
ownership rule against editing its values): its Amendment Act source
record still carries `effective_date: ""`. A future package version could
now record `2025-01-01` with the section list above — flagged here for
the primary integrator, not done unilaterally.

## EEA8 / EAP — applicability determination (Task 2)

### What the regulation actually requires (statute)

Read in `regulatory_packages/sources/52515gon6125.txt`
(Gazette No. 52515, GoN 6125):

- **Reg. 8(5)(a)** (printed pp.5–6): an employer conducting the s19
  analysis “may refer to EEA8, a guide on the applicable national and
  regional economically active population (EAP)”; **reg. 8(6)** requires
  recording on EEA12 whether national or regional EAP is used.
- **Reg. 9(5)(c), 9(8), 9(9), 9(12)** (printed pp.6–7): annual numerical
  targets and semi-skilled/unskilled goals must be set in relation to
  “the applicable EAP” / the demographics of the applicable EAP.
- **EEA8 annexure** (“Demographic profile of the national and/or regional
  economically active population”, printed p.51): “Statistics South
  Africa provides demographic data using Quarterly Labour Force Surveys
  (QLFS) from time to time. The Quarterly Labour Force Surveys provide
  statistics on the national and provincial Economically Active
  Population (EAP) in terms of race and gender. **Designated employers
  are required to use the Labour Force Survey of the third quarter** for
  employment equity (EE) purposes when conducting an analysis (Section
  19), preparing and implementing an EE plan (Section 20) and when
  reporting (Section 21)… This information is **reviewed annually**, and
  also made available in the Commission for Employment Equity (CEE)
  Annual Reports, which may be accessed from… www.labour.gov.za.”
  Multi-province employers adopt national or regional EAP (predominantly-
  one-province employers may use that province); provincial variation
  must still be had regard to.

**Determination:** the legally applicable EEA8 EAP reference is therefore
the **Stats SA QLFS third-quarter (Q3) vintage** — national and/or
provincial EAP **by population group (race) and gender** — as made
available through the **CEE Annual Report demographic profile** referred
to in EEA8. It is *not* an arbitrary recent QLFS headline, *not* an
expanded-definition-of-unemployment table, and *not* an employed-only
share. No retrieved gazette/regulation pins a single calendar year: the
rule pins the *series + quarter* and an annual review. Any static
package is therefore a **vintage** of that rule for a stated cycle, and
must carry a review-due date rather than claim permanent currency.

### Vintage determination for the shipped package

- QLFS **Q3 2024** (fieldwork Jul–Sep 2024) was released **2024-11-12**
  (12 Nov 2024, 11:30 embargo — cover of P0211 Q3 2024; gov.za Stats SA
  advisory of 2024-11-07 corroborates the release briefing date). It was
  the latest third-quarter survey published when the 2025 Regulations
  and the sectoral-target Determination took effect (2025-04-15) and
  when the reg. 9(1) EE-plan period commenced (2025-09-01).
- QLFS **Q3 2025** was released **2025-11-11** (cover of
  `P0211-3rdQuarter2025.pdf`, stored for comparison, **not encoded** in
  any package) and supersedes Q3 2024 for later annual EE cycles. The
  new EAP package therefore carries `currency_review_due: "2025-11-11"`.
- Corroborating interpretation (not proof of a derivation formula — the
  Determination states none, per v0.1): in QLFS Q3 2024, women are
  11,505k of the 24,957k labour force = **46.1%**, the recurring female
  ceiling in Gazette 52514; this is consistent with Q3 2024 being the
  vintage underlying the 2025 targets. Classification: **interpretation**.

### What was retrieved from Stats SA — and what the release does not publish

Retrieved from `www.statssa.gov.za` (static PDF pattern
`publications/P0211/P0211<Quarter> <Year>.pdf`, e.g.
`P02113rdQuarter2024.pdf`; the Stats SA HTML site is Incapsula-blocked
from this environment, the static PDFs are not):

| Source | URL | Publication | Local file | SHA-256 | Status |
|---|---|---|---|---|---|
| QLFS Quarter 3: 2024, Statistical release P0211 (132 pp.) | https://www.statssa.gov.za/publications/P0211/P02113rdQuarter2024.pdf | 2024-11-12 | `regulatory_packages/sources/P0211-3rdQuarter2024.pdf` (4,961,051 bytes) | `81bf8db7d009340f64e7be1616c2ba849fc3d1beaf3027717adfde867ac381f3` | `verified` |
| QLFS Quarter 3: 2025, Statistical release P0211 (140 pp.) — vintage comparison only, **not encoded** | https://www.statssa.gov.za/publications/P0211/P02113rdQuarter2025.pdf | 2025-11-11 | `regulatory_packages/sources/P0211-3rdQuarter2025.pdf` (5,305,900 bytes) | `a7f28a33d6c74ecfe4459256ce0ba0c27a12d7246803d05e9fb12cf78b1356ff` | `verified` as a file |

Critical finding: the QLFS statistical release publishes **marginals
only** for the labour force (persons aged 15–64, the population the
report presents; the survey collects 15+, the report covers 15–64 — see
QLFS §1):

- Table 2 (printed pp.20–21): by **sex** (Women / Men / Both sexes),
  all population groups — Jul–Sep 2024 labour force (thousands):
  Both 24,957; Women 11,505; Men 13,452.
- Table 2.1 (printed pp.22–23): by **population group**, both sexes —
  Black African 20,225; Coloured 2,188; Indian/Asian 669; White 1,875
  (sum = 24,957k exactly).
- Table 2.3 (printed pp.26–37): by **province** (and metro), all groups —
  Western Cape 3,419; Eastern Cape 2,312; Northern Cape 484; Free State
  1,212; KwaZulu-Natal 4,128; North West 1,511; Gauteng 7,630;
  Mpumalanga 1,947; Limpopo 2,314 (sum = 24,957k exactly).

There is **no population-group × sex cross-tabulation and no
province × population-group × sex cross-tabulation in the release**.
The EEA8 demographic profile employers actually use (race × gender,
nationally and provincially) is the CEE Annual Report table EEA8
points to — presumably derived by the Department/CEE from QLFS
microdata or a Stats SA special tabulation. That derivation cannot be
reproduced from the published release without inventing cells, and the
CEE table itself was **not retrieved**:

- `www.labour.gov.za` search and DocumentCenter library are broken for
  anonymous retrieval in this environment: SharePoint search REST
  returns a server error (“SafeQueryPropertiesTemplateUrl … is not a
  valid URL”); the “Employment Equity” DocumentCenter folder page
  renders only via JavaScript and its underlying list returns “List
  does not exist”; the sitemap is empty. Direct-PDF filename guessing
  for CEE Annual Reports 2022–23 / 2023–24 (six patterns) all returned
  404. `ee.labour.gov.za` (EE online reporting) is login-only; no
  public table was taken from it.
- `www.gov.za` carries CEE Annual Reports only up to **2014–2015**
  (document search, newest-first) plus launch advisories (e.g. 22nd
  CEE report launch, 2022-06-23, which links no PDF) — no post-2015
  CEE demographic-profile table was found there.
- General web search engines were bot-blocked/unusable from this
  environment and were not used as a source for any figure in any case.

**Status: the EEA8 race × gender (national) and race × gender
(provincial) cross-tabulations remain `not_retrieved`.** This supersedes
the corresponding part of the v0.1 “Not retrieved” EAP row: the
underlying QLFS Q3 2024 release and its marginals *have* now been
retrieved and verified; the CEE EEA8 profile *has not*.

### New package: `regulatory_packages/za-eea8-eap-2024q3.json`

`package_id` `za-eea8-eap-2024q3`, version `2024Q3`, `kind`
`eap_reference`, **`activation_ready: false`, `status: "incomplete"`**
(because the applicable cross-tabulations are not_retrieved — see
`equity_insights/regulatory/eap.py`), `currency_review_due: "2025-11-11"`,
`applicable_basis` citing reg. 8(5)(a), reg. 9(5)(c)/9(9)/9(12) and EEA8
as above. Retrieval date for all sources: 2026-12-14.

Records (132): **16 verified** marginal shares, each computed from the
published Jul–Sep 2024 labour-force counts above (counts are published
rounded to the nearest thousand, so shares carry ≈±0.1pp rounding vs a
microdata computation — stated in every record’s `denominator`), plus
**116 `not_retrieved` stubs** (`percentage: null`, never 0) for the
missing cross-tabulations: national population-group × {Men, Women}
(8) and province × population-group × {Men, Women, Both sexes} (108).

Verified records (percentage of the national labour force, 24,957k):

| Geography | Population group | Gender | % |
|---|---|---|---|
| South Africa | Black African | Both sexes | 81.0 |
| South Africa | Coloured | Both sexes | 8.8 |
| South Africa | Indian/Asian | Both sexes | 2.7 |
| South Africa | White | Both sexes | 7.5 |
| South Africa | All population groups | Both sexes | 100.0 |
| South Africa | All population groups | Women | 46.1 |
| South Africa | All population groups | Men | 53.9 |
| Western Cape | All population groups | Both sexes | 13.7 |
| Eastern Cape | All population groups | Both sexes | 9.3 |
| Northern Cape | All population groups | Both sexes | 1.9 |
| Free State | All population groups | Both sexes | 4.9 |
| KwaZulu-Natal | All population groups | Both sexes | 16.5 |
| North West | All population groups | Both sexes | 6.1 |
| Gauteng | All population groups | Both sexes | 30.6 |
| Mpumalanga | All population groups | Both sexes | 7.8 |
| Limpopo | All population groups | Both sexes | 9.3 |

Rounded national-group shares sum to 100.0; rounded provincial shares
of the national EAP sum to 100.1 (rounding of published thousands;
unrounded counts sum exactly). **Limitations:** these are marginals,
not the EEA8 race × gender profile — they must not be used as if they
were within-province or within-group distributions; population-group
labels are Stats SA’s published labels (“Black African” = “African” in
EE Act usage); the base is the QLFS report’s 15–64 presentation;
expanded-definition Tables 2.4–2.7 were deliberately not used (official
labour force = EAP). Whether the CEE profile uses the identical 15–64
base is **unresolved** until the CEE table is retrieved.

## Corrections / amendments to Gazettes 52514 and 52515 (Task 3b)

**Finding: none found on gov.za as at 2026-12-14.** Searches of the
gov.za document index (`search_query` + documents facet) for
“52514 correction”, “52515 correction”, “Government Notice 6124
correction”, “Government Notice 6125 correction”, “Employment Equity
Act correction notice 2025” and “Employment Equity Regulations
amendment 2025 Gazette” all returned *no results*; the gov.za landing
pages for the Determination (52514) and the Regulations (52515) carry
no correction/amendment related-links. Classification: **no amending
statute/gazette located** — with the caveat that gov.za search is
imperfect (relevance ranking is unreliable; exact-phrase queries
return empty where keyword queries return hits), so this is a
documented negative search, not proof that no correction exists in
print gazettes not indexed by gov.za. No package value was changed on
this basis.

## Court decisions — official statements retrieved; judgments not retrieved (Task 3c)

Only `www.gov.za`-hosted Department of Employment and Labour
statements were retrieved. The judgment texts themselves were **not**
retrieved from SAFLII (attempted; SAFLII is Cloudflare-blocked here
and a guessed case URL returned 404). Everything below is therefore
**Departmental guidance summarising litigation**, not the courts’
reasoning, and must not be cited as ratio. No package value depends on
it.

| Matter | Official statement (gov.za) | What it reports | Classification |
|---|---|---|---|
| *NEASA & Sakeliga NPC v Minister of Employment and Labour & Others*, Gauteng Division, Pretoria, Case No. 107022/2025 (Moshoana J), judgment 2025-08-28 | “Minister Nomakhosazana Meth welcomes High Court ruling upholding legality of Employment Equity Regulations”, 2025-08-29 — https://www.gov.za/news/media-statements/minister-nomakhosazana-meth-welcomes-high-court-ruling-upholding-legality | Part A (urgent interim relief to interdict/suspend the sectoral targets in GN 6124/Gazette 52514 and regs 9(1), 9(2), 9(5)(b), 9(7)–(14) in GN 6125/Gazette 52515) **dismissed**; consultation preceding the targets held lawful (per statement); s42(4) deviation flexibility noted; Solidarity’s amicus application refused. Part B (declaration that ss15A, 20(2A), 42(1)(aA), 53(6)(a)–(b) are unconstitutional; review/set-aside of targets and regulations) **pending**. | **Interpretation** (interim-relief outcome as reported by a party); Part B **unresolved** |
| Leave-to-appeal chain on Part A: High Court (heard 2025-10-16, s17 Superior Courts Act), SCA (2026-03-13), Constitutional Court Case No. CCT 86/26 (judgment 2026-05-22) | “Minister Nomakhosazana Meth welcomes Constitutional Court dismissal of Part A of the Application of NEASA and Sakeliga”, 2026-05-28 — https://www.gov.za/news/media-statements/minister-nomakhosazana-meth-welcomes-constitutional-court-dismissal-part | Leave to appeal against the Part A dismissal refused at each level (no reasonable prospects / no urgency); the Constitutional Court **expressed no opinion on Part B**, which remains pending in the High Court as at 2026-05-28. No interdict is in force, per the statement. | **Interpretation** re Part A appeals; Part B **unresolved** |

Downstream consequence: do not encode the targets as either finally
constitution-proof or invalidated. As at the last official statement
retrieved (2026-05-28), Part B — which could in principle set them
aside — is still pending, and no interdict suspends them.

## Tooling added in v0.2 (code, stdlib only)

- `equity_insights/regulatory/eap.py` — `load_eap_package(path)`;
  `validate_eap_package(pkg) -> list[str]` (activation_ready=true
  additionally requires: every record `verified` with a numeric
  percentage, every source carrying a checksum, and a non-empty
  `applicable_basis`; `not_retrieved` records must carry a null
  percentage — missing is never 0); `compare_packages(a, b)` (targets:
  key `sector|occupational_level|group`, value `target_percent`; EAP:
  key `geography|population_group|gender`, value `percentage`;
  returns sorted `added`/`removed` key lists and
  `changed: [{key, old, new}]`); `verify_source_files(pkg, base_dir)`
  (recomputes SHA-256 of stored files under `base_dir`, recursively —
  honouring an explicit `local_file` field when present — and returns
  `{source_id: bool}`; all four shipped targets-package sources verify
  `True`).
- `equity_insights/regulatory/currency.py` —
  `regulatory_currency(package, today) -> {status, age_days, reason}`
  from the latest source `publication_date` and the package’s
  `currency_review_due` if present. Without a parseable review-due
  date the status is `unknown` (age is still reported) — the indicator
  never claims legal currency beyond documented dates. On the shipped
  EAP package at 2026-12-14 it returns `stale` (review due 2025-11-11);
  on the shipped targets package it returns `unknown` (no
  `currency_review_due` recorded) — both honest, by design.
- `tests/test_regulatory_v2.py` — EAP good/bad validation,
  activation-refusal logic, hand-case comparisons (both shapes),
  currency unknown/stale/current, `verify_source_files` on the shipped
  targets package (all `True`) with a tamper-detection case, the
  shipped 234 package still validating `[]` with M+F=T re-checked, and
  the shipped EAP package’s incomplete status and record counts.
  Run: `.venv/bin/python -m pytest tests/test_regulatory_v2.py -q`.

Known integration limitation (not changed in v0.2): the existing
targets registry (`registry.py`, unchanged) is targets-shaped —
`list_packages` will list the EAP package with `target_count: 0`, and
`validate_package`/`activate_package` do not activate EAP-shaped
packages. That is consistent with the EAP package’s
`activation_ready: false`; wiring EAP activation into the registry is
a follow-up for the primary integrator.

## v0.2 “Not retrieved” (superseding the v0.1 table where stated)

| Item | Status | Detail |
|---|---|---|
| CEE Annual Report EEA8 demographic profile (national/provincial EAP by race × gender) | `not_retrieved` | labour.gov.za search/library broken for anonymous retrieval (documented above); gov.za CEE holdings end at 2014–2015; no specific report/table retrieved. This is the sole blocker to an activation-ready EAP package. |
| Commencement proclamation, Employment Equity Act 55 of 1998 | `not_retrieved` | Still not retrieved; irrelevant to 2022 Amendment Act commencement (now retrieved) and to all package values. |
| Judgment texts: Gauteng High Court 107022/2025 (Part A), SCA and CC CCT 86/26 orders | `not_retrieved` | SAFLII inaccessible from this environment (Cloudflare; guessed URL 404). Only gov.za-hosted Departmental statements retrieved — see litigation table; treat as guidance, not ratio. Part B outcome **unresolved** at last statement (2026-05-28). |
| Codes of Good Practice (s54), draft s15A consultation gazettes | `not_retrieved` | Unchanged from v0.1; not used for any value. |

---

# Addendum v0.3.0 — EEA8 EAP cross-tabulations retrieved (CEE 25th Annual Report)

**Retrieval date for everything in this addendum:** 2026-12-14.
**Official domains used:** `www.labour.gov.za` (documents actually
retrieved and encoded), `www.gov.za` and `www.statssa.gov.za` (searched /
inspected — no figure in the new package comes from them beyond the
already-verified Gazette 52515 and QLFS Q3 2024 sources carried over).
Nothing in the v0.1/v0.2 body above is rewritten; where this addendum
supersedes a v0.2 “Not retrieved” row, it says so explicitly.

## Verdict

**The outstanding EEA8 cross-tabulations are retrieved.** The
population-group × gender national EAP and the province × population-group
× gender (within-province) EAP percentages for QLFS Quarter 3: 2024 are
published in **§6 of the Commission for Employment Equity (CEE) 25th
Annual Report 2024/25** (Department of Employment and Labour, final
16 May 2025) — the very CEE Annual Report demographic profile that the
EEA8 annexure in Gazette 52515 (printed p.51) points employers to. A new
completed package, `regulatory_packages/za-eea8-eap-2024q3-complete.json`
(`activation_ready: true`, `status: "verified"`, 150 records, all
verified), supersedes the incomplete `za-eea8-eap-2024q3.json`, which is
left unchanged on disk. This supersedes the v0.2 “Not retrieved” row for
the CEE EEA8 demographic profile **for the Q3 2024 vintage**. No cell was
reconstructed from marginals: every percentage is transcribed as published
in the CEE tables.

## How the reports were found (the v0.2 blocker, resolved)

The v0.2 attempts against `www.labour.gov.za` failed because they used
the root web and its broken search centre (see search log below). The
DocumentCenter document libraries live in the `/DocumentCenter` subsite,
whose REST API answers anonymous queries:

- `GET https://www.labour.gov.za/DocumentCenter/_api/web/lists?$select=Title,ItemCount&$top=200`
  → 200; libraries include **Publications (1,427 items)** and
  **Reports (859 items)**.
- OData `substringof` filters on `FileLeafRef` over those two libraries
  (`CEE`, `Commission`, `Annual`) located the CEE annual-report series
  under `/DocumentCenter/Reports/Annual Reports/Employment Equity/<year>/`,
  including the 23rd–26th reports. Direct anonymous download of those
  PDFs returns `200 application/pdf`.

## Source retrieved and encoded

| Field | Value |
|---|---|
| Title | Commission for Employment Equity (CEE) 25th Annual Report 2024/25, Department of Employment and Labour (final, 16 May 2025) |
| URL | https://www.labour.gov.za/DocumentCenter/Reports/Annual%20Reports/Employment%20Equity/2025/25th%20CEE%20Annual%20Report%20Final%2016%20May%202025%20%28Website%29%20%283%29.pdf |
| Publication date | 2025-05-16 — filename “Final 16 May 2025” and PDF metadata `CreationDate 2025-05-16` agree |
| Local file | `regulatory_packages/sources/cee-25th-annual-report-2024-25.pdf` (11,674,954 bytes, 108 pp.) |
| SHA-256 | `96de924bb89b77cb3b2a02537b6c2e207247b5ec09ea7d802b4f44f37358fcde` |
| Verification status | `verified` |
| Pages relied on | Cover/ministerial release (PDF p.2) and Introduction (printed p.1: report covers 1 April 2024–31 March 2025, submitted under s33 of the EE Act); **§6 (printed p.15): Table 1 National EAP by Population and Gender Group, sourced therein to Stats SA QLFS Quarter 3: 2024; Table 2 Provincial EAP by Population and Gender Groups (printed p.16), same source.** EAP defined there as persons aged 15–64 employed or unemployed seeking employment — the same 15–64 base as the QLFS release presentation. |

Table 1 (national, % of national EAP): African Male 43.5 / Female 37.5 /
Total 81.0; Coloured 4.6 / 4.2 / 8.8; Indian 1.7 / 1.0 / 2.7; White 4.1 /
3.4 / 7.5; totals Male 53.9 / Female 46.1 / 100.0.

Table 2 (provincial, % **within** each province’s EAP): for every province
and population group, Male / Female / TOTAL, plus the all-groups gender
totals — e.g. Western Cape African 22.5 / 20.7 / 43.2 (province total
100.0); Gauteng White 5.8 / 5.0 / 10.8. Full values are in the package
records; the table’s internal arithmetic was rechecked programmatically
(men + women = both-sexes total per group; group rows sum to the published
gender totals and to 100.0 per province — zero mismatches at the published
one-decimal precision). The §8 workforce-profile tables in the same report
repeat the Table 1 EAP row (43.5 / 4.6 / 1.7 / 4.1 / 37.5 / 4.2 / 1.0 /
3.4) consistently — unlike the 24th report, whose §8 EAP row carries an
Indian-Male 1.3% against its own Table 1’s 1.6% (a defect in that earlier
report, not relied on here).

**Cross-check against the underlying survey:** the CEE national totals
(African 81.0, Coloured 8.8, Indian 2.7, White 7.5; Women 46.1, Men 53.9)
agree exactly, at one-decimal precision, with shares computed from the
published QLFS Q3 2024 labour-force counts (20,225 / 2,188 / 669 / 1,875k
of 24,957k; women 11,505k, men 13,452k) already verified in the incomplete
package. The CEE table publishes percentages only (no counts), so the
package percentages are transcribed as published, not recomputed; the
QLFS release remains in the package as corroboration.

## New package: `regulatory_packages/za-eea8-eap-2024q3-complete.json`

`package_id` `za-eea8-eap-2024q3-complete`, version `2024Q3`, `kind`
`eap_reference`, **`activation_ready: true`, `status: "verified"`**,
`currency_review_due: "2025-11-11"`, `applicable_basis` citing reg.
8(5)(a), 8(6), 9(5)(c)/9(9)/9(12) and EEA8 (Gazette 52515, printed p.51)
plus CEE 25th Annual Report §6. Sources (all `verified`, all checksummed,
all `verify_source_files == True`): Gazette 52515 (carried over,
`a4c5e2a5…1eda`), CEE 25th Annual Report (`96de924b…8fcde`, above), QLFS
Q3 2024 P0211 (carried over, `81bf8db7…81f3`, corroboration only).

Records (150, all `verified`, every published Table 1/2 cell):

- **National (15):** 4 population groups + all-groups × {Men, Women, Both
  sexes} — denominator: share of the **national** EAP.
- **Provincial (135):** 9 provinces × (4 groups + all-groups) × {Men,
  Women, Both sexes} — denominator: share **within that province’s**
  regional EAP, as published in CEE Table 2.

**Denominator warning (load-bearing):** provincial records in this
package use the within-province denominator, whereas the same-shaped
`province | All population groups | Both sexes` keys in the incomplete
`za-eea8-eap-2024q3.json` encode the province’s *share of the national*
EAP (e.g. Gauteng 30.6 there vs 100.0 within-province here). The two
packages must not be merged or summed across; every provincial record’s
`denominator` states this. Label mapping (documented per record): CEE
“African/Indian/Male/Female” → package “Black African” / “Indian/Asian” /
“Men” / “Women” (Stats SA / EE Act labels). `currency_review_due`
2025-11-11 stands: QLFS Q3 2025 has since been published and encoded by
the CEE 26th report (below), so this package is the correct completed
**2024Q3 vintage** for its cycle and is superseded for later cycles —
`regulatory_currency` will report it `stale` after that date, by design.

## Also retrieved in v0.3 (inspected, deliberately not encoded)

All from `www.labour.gov.za/DocumentCenter/Reports/Annual Reports/Employment Equity/…`
unless stated; each opened and its §6 EAP tables inspected:

| Document | Vintage encoded there | SHA-256 of retrieved PDF | Disposition |
|---|---|---|---|
| 23rd Annual CEE Report (2022-2023 folder) | QLFS Q3 2022, §6 Tables 1–2 (printed pp.31–32) | `19c256e270840b74d122fdda50561195b6dffb91499bcad871762a07f1fd9263` | Retrieved; older vintage, not encoded |
| 24th Commission for Employment Equity Annual Report (2023/24, 2024 folder) | QLFS Q3 2023, §6 Tables 1–2 (printed pp.12–13) | `12a12af5df23cd05e4514f9907cb19047391b7caa5b7a8e6b75804c5eea2b846` | Retrieved; older vintage, not encoded (note its §8 EAP-row inconsistency above) |
| 26th CEE Report (2025/26, 2026 folder) | QLFS Q3 2025, §6 Tables 1–2 (printed p.21ff.) | `77f0c0ba15b64358bb994eef7aa23ae402ab24712ce171f4f3e398b42f2d9677` | Retrieved; current vintage for the *next* cycle — candidate for a future `za-eea8-eap-2025q3` package, not encoded here |
| `noticeeap16.pdf` (Publications → Employment Equity → National and Provincial EAP) | 2016-era EAP notice, 1 p. | `bfa2cb15a218e7d185ad4b0260939d4d4e5a1b4105e1d0c1b3f59eb89440d288` | Retrieved; scanned image with no text layer (pypdf and pdftotext both yield no text), superseded by the CEE report series; not encoded |

## Exhaustive search log (v0.3, 2026-12-14, plus v0.2 routes retested)

| Avenue / URL | Outcome |
|---|---|
| `https://www.labour.gov.za/DocumentCenter/_api/web/lists?$select=Title,ItemCount` with `substringof(…,FileLeafRef)` over Publications/Reports | **Success** — located the CEE report series (see “How the reports were found”) |
| `https://www.labour.gov.za/_api/web/GetFolderByServerRelativeUrl('/DocumentCenter/Publications/Employment Equity')/Files` and `/Folders`; same for `/DocumentCenter/Reports` | `200 {"d":{"results":[]}}` — root-web folder REST returns empty for the subsite libraries |
| `https://www.labour.gov.za/_api/web/lists` (root web) | `200` but lists no DocumentCenter libraries (they belong to the subsite) |
| `https://www.labour.gov.za/_api/search/query?querytext='Commission for Employment Equity annual report'` | `500` — “The SafeQueryPropertiesTemplateUrl … is not a valid URL” (same failure as v0.2) |
| `https://www.labour.gov.za/SearchCenter/Pages/results.aspx?k=…` | `200` JavaScript shell only; no extractable results |
| `https://www.labour.gov.za/sitemap0.xml` | `200` with an empty `<urlset/>` |
| `https://www.labour.gov.za/DocumentCenter/Pages/Reports.aspx`; `https://www.labour.gov.za/DocumentCenter/Reports` | `200` empty JS-rendered view / “Error loading navigation: TermStore not found” shell; no document list extractable |
| `https://www.labour.gov.za/DocumentCenter/Pages/Publications.aspx?RootFolder=…/Employment Equity…` | `200` folder list, items 1–31: legacy registers/roadshows only, no CEE annual-report folder; paging is a JavaScript postback |
| Direct PDF downloads (23rd, 24th, 25th, 26th CEE reports; `noticeeap16.pdf`) | `200 application/pdf` each (8.5–14.3 MB; checksums above) |
| `https://www.gov.za/search?query=…&f[0]=content_type:gcis_document` (“25th Commission for Employment Equity annual report”; “…annual report 2024/25”) | `200`, newest-first generic document results; no CEE report hit (v0.2 finding stands: gov.za CEE holdings end at 2014–2015, plus launch advisories linking no PDF) |
| `https://www.statssa.gov.za/publications/P0211/P02113rdQuarter2024.pdf` (stored copy re-inspected in v0.3) | Table inventory re-verified: Tables 2, 2.1, 2.2, 2.3 (+ expanded-definition 2.4–2.7, sampling-variability 2A/2.1A/2.3A, 2B/2.1B/2.3B) — **marginals only, no race × sex or province × race × sex cross-tabulation** |
| `https://www.statssa.gov.za/publications/P0211/P02113rdQuarter2024.xlsx`; `…/P0211_3rdQuarter2024.xlsx` | No spreadsheet retrieved (404 / HTML block page); the PDF is the release of record |
| `https://ee.labour.gov.za/` | Redirects to `/DMISO/` — “Log In to Employment Equity – Online Services”; login-only, no public table (unchanged from v0.2) |
| `https://www.labour.gov.za/media-desk/media-statements` | `200` generic newsroom; not needed once the DocumentCenter library answered |
| Web-search tool (4 queries, discovery only) | Failed `HTTP 402` from this environment; not used as a source for any figure |

## Remaining blockers / limitations (precise)

- **None for the QLFS Q3 2024 vintage:** the EEA8 national and provincial
  race × gender profile is now encoded from the official CEE publication
  the regulation points to, with checksums and `validate_eap_package == []`.
- The CEE tables publish **percentages only, rounded to one decimal**;
  counts are not published there, so no count-level recomputation of the
  cross-tab cells is possible. National totals are corroborated exactly
  against QLFS published counts (above); provincial cells stand as
  published.
- The CEE report does not state its derivation (microdata tabulation vs
  Stats SA special tabulation). The percentages are encoded as the
  published EEA8 profile, which is the instrument Gazette 52515 (EEA8,
  printed p.51) directs employers to; no derivation is asserted.
- A **2025Q3-vintage** package remains to be built from the CEE 26th
  Annual Report (retrieved, checksum above) when the primary integrator
  wants the current cycle encoded; this v0.3 task completes the 2024Q3
  vintage only.

## Tests (v0.3)

`tests/test_eap_v3.py` (13 tests): shipped 2024q3 package still validates
`[]` in its incomplete status and refuses activation while stubs remain;
`not_retrieved` percentages are `None`, never 0; marginal counts parsed
from the shipped denominators cross-sum to the published 24,957k totals;
completed package validates `[]`, is activation-ready, all source
checksums verify (`verify_source_files`); national and within-province
cross-sums hold; provincial denominator semantics differ from the
incomplete package as documented; shipped→complete diff surfaces the
provincial denominator change. Run:
`.venv/bin/python -m pytest tests/test_eap_v3.py -q` — **13 passed**.
Only this test file was run (own-tests rule); the full suite was not run.

Files added/changed in v0.3: `regulatory_packages/za-eea8-eap-2024q3-complete.json`
(new), `regulatory_packages/sources/cee-25th-annual-report-2024-25.pdf`
(new), `tests/test_eap_v3.py` (new), this addendum. The incomplete
`za-eea8-eap-2024q3.json`, the sectoral-targets package, and all existing
source PDFs are untouched.

---

# Appendix — v0.3 independent review (Agent 2, 2026-12-14)

Independent re-verification (read-only) and official-source legal scan.
Official domains used: `www.gov.za`, `www.saflii.org` (judgment texts).
The web-search tool failed (`HTTP 402`, 4 queries) and was not relied on;
direct `urllib` fetch of SAFLII returned `403`, while the SAFLII indexes
and judgment texts below were retrieved via webfetch. Nothing in this
appendix changes any package value.

## 1. Re-verification — PASS (with stored-but-not-encoded notes)

Recomputed 2026-12-14 from disk (`.venv/bin/python`, `sha256sum`):

| Stored PDF (`regulatory_packages/sources/`) | Bytes | SHA-256 recomputed | In which original package source? |
|---|---|---|---|
| `52514gon6124.pdf` | 275,650 | `05d8b136…c6177` | targets: verified, matches |
| `52515gon6125.pdf` | 1,692,626 | `a4c5e2a5…1eda` | targets + EAP: verified, matches |
| `employment-equity-amendment-act-4-2022.pdf` | 199,073 | `11d6fca6…744d` | targets: verified, matches; `effective_date` now `2025-01-01` with `effective_date_basis` citing Gazette 51684 Proc. 231 |
| `employment-equity-act-55-1998-a55-98ocr.pdf` | 969,973 | `58c66358…3782c` | targets: verified, matches |
| `P0211-3rdQuarter2024.pdf` | 4,961,051 | `81bf8db7…81f3` | EAP: verified, matches |
| `51684proc231.pdf` | 1,806,055 | `b11c39bf…89b0` | **not a source record in either original package**; checksum matches the v0.2 addendum value above and is referenced by the Amendment Act source's `effective_date_basis` |
| `P0211-3rdQuarter2025.pdf` | 5,305,900 | `a7f28a33…6ff` | stored for comparison only, **not encoded** in either original package (matches v0.2 value) |
| `cee-25th-annual-report-2024-25.pdf` (Agent 1, v0.3) | 11,674,954 | `96de924b…8fcde` | new complete EAP package only; independently spot-checked: `validate_eap_package == []`, `verify_source_files` all `True` |

Full SHA-256 strings are in the package JSONs / v0.2 tables above; the
recomputed values are identical at full length (not only the prefixes).

- **Validation:** `validate_package(za-ee-sectoral-targets-2025) == []`;
  `validate_eap_package(za-eea8-eap-2024q3) == []` (incomplete,
  `activation_ready: false`, 132 records: 16 verified + 116
  `not_retrieved`). `verify_source_files`: targets package all 4 `True`;
  EAP package verified sources `True`, CEE-profile source `False`
  (documented `not_retrieved` in that package).
- **Arithmetic:** 234 targets (72 Male + 72 Female + 72 Total + 18
  disability; 18 sectors × 4 levels); Male + Female = Total holds for
  all 72 sector × level cells, 0 failures.
- **Active package:** `regulatory_packages/active.json` →
  `active_package_id: "za-ee-sectoral-targets-2025"`;
  `get_active_package(...)` returns that package with 234 targets. PASS.

## 2. Legal developments scan — findings by classification

Gov.za searches used `https://www.gov.za/search?search_query=…` (the
working parameter; `search_api_fulltext` returns generic latest news).
Queries included “52514 correction”, “52515 correction”, “Government
Notice 6124/6125 correction”, “51684 correction”, “Employment Equity
correction”, “NEASA Sakeliga”, “Sakeliga”, “Part B Employment Equity”,
“107022/2025”, “CCT 86/26”. Landing-page PDFs for the two public-register
corrections and the draft Code were downloaded to a scratch directory
(not the repo) and read with `pdftotext`.

| Finding | Classification | Evidence / limit |
|---|---|---|
| No correction/amendment to Gazette 52514, 52515 or 51684 located on gov.za as at 2026-12-14 (“52514 correction” etc. → “Sorry, no results were found”) | **unresolved** (documented negative search, not proof of absence in GPW print gazettes) | gov.za search only; no GPW index search performed |
| Gazette 52727, GoN 6221 (2025-05-23) “2024 Employment Equity Public Register: Correction” and Gazette 52781, GoN 6260 (2025-05-30) “Public Register Notice: Correction” amending the notice in Gazette 52712 p.27 | **regulation** (correction notices) — **not** corrections to 52514/52515/51684; no package value affected | gov.za landing pages + PDFs (`52781gon6260.pdf`, `52727gon6221.pdf`, read directly) |
| Draft Reviewed Code of Good Practice on Preparation and Implementation of the EE Plan, Gazette 55046 GoN 7719 (2026-07-24), 60 days for comment; gov.za statement 2026-07-27 | **official guidance** (draft for comment; final form **unresolved**) | gov.za landing page + PDF first pages; not encoded |
| Minister “notes DA’s challenge on Employment Equity Amendments”, gov.za statement 2025-05-05 (DA attack said to rest on s15A unconstitutionality) | **official guidance** reporting litigation; outcome **unresolved** | gov.za statement only; no case number/text located in SAFLII ZAGPPHC 2025 index search for the DA v Minister of Employment |
| EE Certificate of Compliance validity “12 months … or until next report date”, gov.za statement 2025-06-10 (workshop summary of s53 conditions incl. s15A compliance / s42(4) reasonable grounds) | **official guidance** (not a regulation amendment) | gov.za statement |
| NEASA & Sakeliga Part A: Gauteng Division, Pretoria, 107022/2025, `[2025] ZAGPPHC 865` (2025-08-28, Moshoana J) — Part A interdict/suspension dismissed; court held consultation/draft-publication duties in s15A(2)/(4) were satisfied on the facts argued, targets are a lawful exercise of statutory power unless set aside in Part B | **judicial finding** (judgment text retrieved) | SAFLII: https://www.saflii.org/za/cases/ZAGPPHC/2025/865.html |
| Leave to appeal Part A refused, High Court `[2025] ZAGPPHC 1257` (2025-10-16, s17 Superior Courts Act; no prospects/compelling reasons; Part B practical effect noted) | **judicial finding** (transcript retrieved) | SAFLII: https://www.saflii.org/za/cases/ZAGPPHC/2025/1257.html |
| SCA (2026-03-13) and Constitutional Court CCT 86/26 (2026-05-22) dismissals of Part A leave appeals; CC expressed no opinion on Part B | **judicial finding as reported by gov.za** statement 2026-05-28; order/judgment texts **not located** in SAFLII 2026 ZASCA/ZACC indexes (searched) — reasoning must not be cited | gov.za statement only for these two steps |
| NEASA/Sakeliga **Part B** (declaration that ss15A, 20(2A), 42(1)(aA), 53(6)(a)–(b) are unconstitutional; review/set aside targets + regs 9(1),(2),(5)(b),(7)–(14)) | **unresolved** — pending at last gov.za statement (2026-05-28); no later gov.za statement found (“Sakeliga” search → only that statement) and no `107022/2025` entry in SAFLII ZAGPPHC 2026 index (searched) | gov.za negative search + SAFLII index search |
| Labour-law reform bills (LRA/BCEA/EEA/NMWA) unveiled early 2026, comments closed Feb 2026, Nedlac finalisation expected after Jul 2026, promulgation “target for 2028” per EE workshops statement 2026-07-21 | **unresolved** (proposed legislation, not enacted) | gov.za statement |

No **legislation** amending the EEA/s15A scheme was located in this scan.

## 3. Code added in this review (stdlib only)

- `equity_insights/regulatory/currency.py` — new `effective_status(package, today)
  -> {status, effective_dates, basis}`: `"in_force"` iff today is on/after
  every parseable documented source `effective_date`, `"not_yet_effective"`
  iff today is before the latest such date, `"unknown"` iff today/package/
  dates are missing or unparseable. Undated sources are excluded and named
  in `basis`, never assumed. `regulatory_currency` is unchanged.
- `equity_insights/regulatory/update_report.py` (new) — `build_update_report(
  old_pkg, new_pkg, today) -> {generated, package_ids:{old,new}, changes
  (verbatim `compare_packages`), currency_old, currency_new
  (verbatim `regulatory_currency`), recommendation, notes}` with
  `recommendation` ∈ `review_required | no_change_detected |
  insufficient_information`; procedural only, never activates anything.
  `unresolved_questions()` returns 8 documented entries
  `{question, why_it_matters, what_would_resolve}` (Part B, SCA/CC texts,
  DA challenge, EAP vintage, CEE package/denominator choice, gazette
  corrections, draft Code/reform bills, further commencements).
- `tests/test_regulatory_qa_v3.py` (new, 16 tests): effective_status
  before/on/after 2025-01-01 (Amendment Act fixture + shipped package),
  hand-case changed target → `review_required` with the changed entry,
  identical packages → `no_change_detected`, insufficient-information
  cases, unresolved_questions non-empty/JSON-serializable/fresh copies,
  shipped packages validate + verified-source checksums `True`, 234-target
  Male+Female=Total, `active.json` → targets package (234).

Run (own tests only): `.venv/bin/python -m pytest
tests/test_regulatory_qa_v3.py -q` — **16 passed**.
