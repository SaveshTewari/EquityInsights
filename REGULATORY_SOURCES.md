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
runtime act (`activate_package(...)` in `equitylens/regulatory/registry.py`)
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
   only; it is not a runtime dependency of `equitylens/regulatory/`
   (pure standard library).
