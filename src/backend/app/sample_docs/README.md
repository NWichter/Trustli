# Team Latent sample letters (fictitious)

Three letters for the demo persona Daniela Rüegg, written by Team Latent. They are **not** part of the ti&m starter
kit (`starter/` stays unchanged); the samples list shows them as "from Team Latent (fictitious)". Each letter exists
as a clean PDF and as a phone photo (JPEG of page 1, slightly rotated, shaded), so both upload paths can be shown.

Rebuild: `python src/backend/scripts/make_demo_letters.py` (reportlab, PyMuPDF, Pillow, numpy).

| File stem | Letter | Fits Daniela's data |
| --- | --- | --- |
| `Praemien_2027_Assura_Daniela_Rueegg` | Assura-Basis SA, premiums 2027 (basic insurance for Daniela and Lina), 22.10.2026 | premium now CHF 271.40 = her eBill debits 2026; new CHF 289.60 = upcoming eBill due 23.12.2026; increase CHF 18.20 per month; cancel by 30.11.2026 for 31.12.2026; nothing to do if she stays |
| `Rechnung_Hort_Dezember_2026_Daniela_Rueegg` | Stadt Winterthur, Betreuung Schule: Hort and Mittagstisch December 2026, invoice BS-2026-12-04417, 24.11.2026 | CHF 348.00 = upcoming QR bill due 10.12.2026, IBAN CH71 0630 0000 0003 3465 8 as in her payees; monthly fee CHF 312.00 until July 2026 and CHF 348.00 since August 2026 as in her bookings; QR slip with creditor reference RF89 2026 1204 4170 7; fee reduction applications by 15.01.2027 |
| `Mietzinsanpassung_Talgut_2027_Daniela_Rueegg` | Wohnbaugenossenschaft Talgut: rent adjustment from 01.04.2027, 16.11.2026 | rent CHF 1'640.00 = her standing order (paid on the 28th for the following month); the reference rate fell from 1.25 % to 1.00 % (Jana's lease of Sept 2025 states 1.25 %), net rent 1'460.00 → 1'417.50 (−2.91 %), new total CHF 1'597.50 from the April rent, paid end of March 2027, so no booking or upcoming payment contradicts it; objections in writing by 31.12.2026 |

Companies other than the payee names in Daniela's CSVs are not used; addresses, phone numbers and e-mail domains are
made up (`.example`). Every page carries the footer "Musterdokument mit fiktiven Daten – Team Latent, Hack Apertus 2026".
