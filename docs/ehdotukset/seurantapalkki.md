# Seurantapalkki ja "Ei etene" -hälytys

Tila: **Ehdotus** 21.12.2026, ei hyväksytty. D-numero annetaan, kun Toni päättää.
Kaikki koodit, ajat ja esimerkit ovat keksittyjä demoarvoja.

**Periaatteet:** palkki on johdettu näkymä, eikä orderille tule uusia tilasarakkeita. Järjestelmä hälyttää, ihminen päättää (sääntö 8).

## A. Yhteiset seurantavaiheet
- `tracking_stages`: koodi, nimi FI/EN, järjestys ja näkyvyys (sisäinen tai asiakas). Demossa **Vahvistettu → Noudettu → Terminaali → Matkalla → Toimitettu**.
- Lautan välivaiheet (Lastattu → Satamassa → Lautalla → Saapunut → Noudettu → Purettu) kootaan orderilla vaiheen "Matkalla" alle, joten order ja trippi eivät näytä ristiriitaisia tiloja.
- Vaihe johdetaan viimeisimmästä `handling_events`-tapahtumasta (D118).
- Estot (D117) ja muut rinnakkaiset tiedot näkyvät palkin vieressä merkkeinä, eivät vaiheina.

## B. Ulkoisten koodien vastaavuudet
- `status_mappings`: lähde (alihankkija, kuljettajan kuittaus tai integraatio) ja ulkoinen koodi → seurantavaihe ja tapahtumatyyppi.
- Tuntematon koodi: tapahtuma tallentuu, vaihe ei muutu ja rivi menee työjonoon "Koodille ei vastaavuutta".

## C. "Ei etene" -hälytys
- `stage_sla`: vaihe, orderin tyyppi, normaali enimmäisaika ja voimassaolo jaksoina (D67). Demossa Terminaali 24 h ja Matkalla suunniteltu ajoaika + 25 %.
- Ylitys lasketaan lennossa vaiheen aloittaneen tapahtuman tapahtuma-ajasta, ei kirjausajasta.
- Ylitys näkyy punaisena vaiheena, merkkinä ja rivinä Seurannan toimintalistassa (D100). Kuittaus "tiedossa" ja syy hiljentävät hälytyksen, kunnes seuraava raja ylittyy.
- Ei automaattista viestiä asiakkaalle v1:ssä.

## D. Näkymät
- **Orderin tiedot:** palkki yhteenvetokortissa, alla viimeisin tapahtuma ja esimerkiksi "Terminaalissa 31 h, normaali enintään 24 h".
- **Orderilista:** pieni palkki sarakkeena ja suodatin "Ei etene".
- **Asiakkaan seurantalinkki myöhemmin (I13):** sama komponentti, vain asiakkaalle näkyvät vaiheet, ei kustannuksia, sisäisiä muistiinpanoja eikä alihankkijan nimeä.

## Toteutusjärjestys
1. `tracking_stages`, johdettu vaihe ja palkki orderin tietoihin
2. `stage_sla`, "Ei etene" -merkki, työjono ja kuittaus
3. `status_mappings` ja sen työjono
4. Palkki orderilistaan
