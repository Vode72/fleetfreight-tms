# Tarjouslaskenta ja spot-hinta

Tila: **Ehdotus** 21.12.2026, ei hyväksytty. D-numero annetaan, kun Toni päättää.
Rakentuu D124:n päälle: tarjous on order tiloissa Tarjous → Tarjottu → Avoin tai Hylätty. Kaikki hinnat ja nimet ovat keksittyjä demoarvoja.

**Periaatteet:** ei erillistä tarjoustaulua (D124). Johdettua ei tallenneta, mutta lähetetyn tarjouksen hinta ja ehdot
jäädytetään tilannekuvaksi. Järjestelmä ehdottaa hinnan, ihminen päättää (sääntö 8). Raha D28:n mukaan.

## A. Hintarivit
- Tarjouksen hinta rakennetaan samoihin tuloriveihin kuin tilauksella. Kun tarjous hyväksytään, rivit jäävät sellaisinaan eikä mitään kopioida.
- `orders.pricing_mode`: `contract` tai `spot`.
  - **contract:** rahtirivi asiakkaan hinnastosta ja lisät; asiakaskohtainen hinta voittaa.
  - **spot:** yksi kokonaishintarivi. Lisät lasketaan silti tietoriveinä, jotta näkyy, mitä ne olisivat olleet.
- Järjestelmä ehdottaa tapaa `contract`, kun reitille on voimassa oleva hinta, muuten `spot`.

## B. Kustannusarvio ja kate
- Kustannusarvio kirjataan arviotason kuluina (D132). Lähde on oma laskenta (km, lautta ja tiemaksut) tai kuljetusliikkeen hinta (kohta C).
- Näkyvissä tuotto, kustannusarvio, kate euroina ja prosentteina sekä tavoitekate (demossa 15 %, I71).
- Alle tavoitteen tulee varoitus. Alle nollan vaatii toisen hyväksynnän ennen lähetystä.
- "Laske hinta katteesta": ehdotettu hinta = kustannusarvio / (1 − kate-%).

## C. Kuljetusliikkeiden hintapyynnöt
- `carrier_quote_requests`: order, kuljetusliike, lähetetty, vastausaika, hinta, voimassaolo, kommentti ja tila (pyydetty, vastattu, hylätty tai valittu).
- Useat hinnat näkyvät vertailutaulukkona, ja valitusta hinnasta tulee kustannusarvion rivi. Estot ja vakuutukset tarkistetaan valinnassa (D125).
- Valitsematta jääneet hinnat säilyvät hintatason seurantaan.

## D. Versiot ja lähetys
- `quote_versions`: versio, lähetysaika, vastaanottaja, kanava ja tilannekuva riveistä, summasta, voimassaolosta ja ehdoista. Uusi versio syntyy vain uudesta lähetyksestä.
- Tarjous-PDF on dokumentti (D127), ja lähetys kirjataan lähetyslokiin.
- Hyväksyntä tallentaa, mikä versio hyväksyttiin. Sen jälkeinen hinnan muutos vaatii muutospyynnön.
- Kun `quote_valid_until` on ohi, tarjous näkyy vanhentuneena ja hyväksyntä vaatii uuden version.

## E. Hylkäys ja seuranta
- Hylkäys vaatii syyn (D124): hinta, kuljetusaika, kapasiteetti, asiakas perui, toinen tarjous valittiin tai muu.
- Raportit vaiheessa 6: osumaprosentti, hylkäyssyyt, tarjottu ja toteutunut kate sekä spot-hinta verrattuna sopimushintaan.
- Työjonot: luonnokset, odottaa vastausta, vanhenee kahden päivän sisällä ja vanhentuneet.

## Ei v1:een
Automaattinen hinnoittelu markkinadatasta, asiakkaan itsepalvelu, usean valuutan tarjoukset ja usean reitin tarjouskilpailut.

## Toteutusjärjestys
1. `pricing_mode`, tarjouksen hintarivit ja kate kustannusarviolla
2. `quote_versions`, tarjous-PDF ja hyväksytty versio
3. Hylkäyssyyt, työjonot ja osumaprosentti
4. `carrier_quote_requests` ja vertailu
5. Raportit
