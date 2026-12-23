# Orderin avausnäkymä: kuvaus ennen 2C-1:tä

> **Kuvaus 6.12.2026, hyväksytty 7.12.2026 (Toni).** Päätökset: D130 (avausnäkymä, ohut v1 ja orderin uudet kentät) ja D131 (Order-tila Luonnos), [suunnitelma.md](../suunnitelma.md) luku 2. Toteutus: [vaihe-2.md](../vaihe-2.md), 2C-1. Kuvaukseen on tehty hyväksynnän muutokset: rahdituspainon kertoimet D40:n mukaan, yksi tilauskoodisarja, Luonnos Order-ketjun tilana, esto D117:n mukaan ja hajuluokka tilausrivillä. Ristiriidan sattuessa päätösrekisteri ratkaisee.

Kuvaus kokoaa jo tehdyt päätökset (D37, D40, D44, D52, D54, D56, D80, D82, D110, D117, D120–D124, D129) ja havainnot T1–T67 yhdeksi näkymäkuvaukseksi. Kaikki esimerkit ovat keksittyjä demoarvoja.

**Periaatteet:** johdettua ei syötetä käsin (T17), järjestelmä ehdottaa ja ihminen päättää (sääntö 8), toteutunutta ei poisteta (sääntö 9), muutokset `audit_log`iin (D129).

---

## 1. Rajaus

| | Ohut v1 (heti 2C-1:n tietomallin jälkeen) | Vaihe 4 (täysi) |
|---|---|---|
| Asettelu | Yksi sivu, osiot allekkain | Välilehdet, sivupaneeli, pikavalikko |
| Luontitapa | Tyhjä lomake, monista (T6) | + käänteinen (T6), pohja (I62), tekoäly (I8) |
| Sisältö | Luvut 3.1–3.4 | + palvelut, tulli, liitteet, kartta |
| Hinnoittelu | Ei | Vaihe 3/6 |
| Trippi | Ei luonnostrippiä | Luonnostrippi ensimmäisestä orderista (D52) |

---

## 2. Otsikkorivi (aina näkyvissä)

- Tilauskoodi `order_code` (T1), yksi juokseva sarja, esim. `FF-000123`; luonnoksella "Luonnos" (koodi annetaan vasta vahvistuksessa, D130).
- Tila Order-ketjusta (D50, D124, D131). Suunnittelu- ja laskutusmerkki johdetaan tilasta (T4; Avoin = suunnittelematon), hinnoittelutila vaiheessa 3.
- Aktiiviset estot (D117) merkkinä syineen; asiakkaan esto näkyy heti asiakkaan valinnan jälkeen.
- Painikkeet: **Tallenna luonnos**, **Vahvista**, Monista, Peruuta (luonnoksella Poista).

---

## 3. Osiot

### 3.1 Perustiedot

| Kenttä | Huom. | Päätös |
|---|---|---|
| Orderin tyyppi | Tavara / tyhjä kuormatila / huolto / pesu / katsastus / siirto | D54 |
| Kuormatyyppi | FTL / PTL / LTL (pakollinen tavara-orderilla); ehdotus vaihtaa, jos rivit ylittävät rajan. Kylmä ei ole oma tyyppi vaan lämpötilavaatimus (merkki) | D37, D40, D121, D130 |
| Tilaaja (asiakas) | Haku nimellä tai tunnuksella; satunnainen asiakas lippuna | D122, T11 |
| Yhteyshenkilö | Oletus asiakkaan ensisijainen, vaihdettavissa tälle orderille | D123, I66 |
| Osasto | Ehdotus tilaajalta, muuten käyttäjän oma; pakollinen vahvistuksessa, sen jälkeen "Siirrä osastolle" | D141 |
| Asiakasviite, PO | PO pakollinen, jos asiakkaalla lippu | T60 |
| Rahtiehto + toimitusehto | Prepaid / collect + Incoterms → ehdottaa maksajan | T44, T54 |
| Rahdinmaksaja | `payer_customer_id`; oletus johdetaan ehdoista, käsin ohitus kirjataan; osapuolen maksava yhtiö (D142) | D123, D130, D142, T12 |
| Tavaralaji | Elintarvike, rehu, lääke, kemikaali, yleinen | D56 |
| Ilmoitettu arvo, riskilaji | Valinnainen | D121 |
| Muistiinpanot | Sisäinen / kuljetusliikkeelle / pörssiin | D121 |

### 3.2 Nouto ja toimitus

- Osapuoli (lähettäjä / vastaanottaja) ja paikka erikseen; valinta "paikka = osapuolen osoite" (T8).
- Aikaikkuna Earliest–Latest noudolle ja toimitukselle; aikatyyppi FIX / Termin / ETA / Sovittava vain toimitukselle, oletus asiakkaalta (D80, D82).
- Jos paikalla `booking_required` → muistutus "aikavaraus tarvitaan"; varaus tehdään Nodelle 2C-2:ssa (D120).
- Ohje per paikka (nouto / toimitus), näkyvyys sisäinen / tuloste (T24); uuden orderin oletus tuloste (D99, 22.12.2026).

### 3.3 Tavara (rivit)

- Rivi: määrä + kuormayksikkötyyppi, sisempi määrä + tyyppi, pituus × leveys × korkeus, paino, pinottava, kuvaus (T16), hajua levittävä / hajuherkkä (D110).
- Otsikon summat johdetaan riveistä: kpl, kg, m³, LDM, rahdituspaino (T17); niitä ei tallenneta (D130).
- ADR: rivikohtainen DG-tieto (UN-numero, kuljetusnimi, luokka, pakkausryhmä, määrä; muut D44:n kentät taulussa) (D44).
- Lämpötila: orderikohtainen vaatimus, asetus, min–max ja aikatoleranssi (D121).

### 3.4 Historia

- `audit_log`-merkinnät: aika, käyttäjä, kenttä, vanha → uusi (D129). Vain luku.

---

## 4. Pakolliset tiedot

| Tieto | Luonnos | Vahvistus |
|---|---|---|
| Tilaaja | ✔ | ✔ |
| Orderin tyyppi | – | ✔ |
| Kuormatyyppi | – | ✔ (tavara-orderilla) |
| Noutopaikka + aikaikkuna | – | ✔ |
| Toimituspaikka + aikaikkuna + aikatyyppi | – | ✔ (siirto- ja huolto-orderilla paikka voi olla sama kuin nouto) |
| Vähintään yksi tavararivi | – | ✔ (tavara-orderilla) |
| Rahdinmaksaja | – | ✔ (ehdotus kelpaa) |
| PO | – | ✔ jos asiakkaalla "PO pakollinen" |
| DG-tiedot | – | ✔ jos rivi on ADR |

Keskeneräisen luonnoksen voi tallentaa milloin tahansa. Rakenteelliset ristiriidat (esim. lämpötila min > max, Latest ennen Earliestiä) ovat tietokannan ehtoja ja estävät myös luonnoksen tallennuksen.

---

## 5. Validointi

**Estävät (punainen, Vahvista ei toimi):**

- Pakollinen tieto puuttuu (luku 4).
- Latest ennen Earliestiä; toimitus ennen noutoa; kesäaikaan siirryttäessä puuttuva kellonaika.
- Lämpötila min > max.
- ADR-rivi ilman UN-numeroa tai luokkaa; ADR-luokka 1 (D110).
- PO puuttuu, kun pakollinen.

**Varoittavat (keltainen, ihminen päättää):**

- Rivien LDM tai paino ylittää kuormatyypin rajan (D40) → ehdotus vaihtaa tyyppi.
- Paikka vaatii aikavarauksen (D120).
- Vapaatekstissä lämpötila, aikavaraus, viite tai sähköposti → ehdotus siirtää oikeaan kenttään (T25).
- Hajua levittävä tavara (D110): muistutus yhdistelykielloista.
- Sama asiakas + sama viite jo avoimena → mahdollinen tuplatilaus.
- Asiakkaalla tai orderilla aktiivinen esto (D117): vahvistus onnistuu, mutta suunnitteluesto estää suunnittelun.

---

## 6. Mitä tapahtuu tallennuksessa

| Toiminto | Tila | Lisäksi |
|---|---|---|
| Tallenna luonnos | Luonnos (D131) | Ei tilauskoodia; ei näy suunnittelussa |
| Vahvista | Avoin | Tilauskoodi (T1), alkuperäisten arvojen tilannekuva (T7), tilarivi muutoslokiin (`handling_events` 2C-2:ssa), reititysehdotus näkyviin (D64) |
| Monista | Uusi luonnos | `copied_from_order_id` + lokimerkintä (T6) |
| Poista (vain luonnos) | – | Poistomerkintä vanhoine arvoineen muutoslokiin (D131) |
| Peruuta | Peruttu | D50:n ehdoin; syy pakollinen; ei poistoa (sääntö 9); peruutusmaksu D102:n hyväksynnän jälkeen |

---

## 7. Orderilista (ohut v1)

- **Sarakkeet:** tilauskoodi, tila, asiakas, nouto (paikka + aika), toimitus (paikka + aika), kuormatyyppi, kpl / kg / LDM, ADR- ja lämpötilamerkki, estomerkki.
- **Suodattimet:** tila, asiakas, noutopäivä (tänään / huomenna / viikko), kuormatyyppi.
- Rivin klikkaus avaa orderin; "Uusi order" -painike.
- Tallennetut näkymät (I2) vasta vaiheessa 4.

---

## 8. Demoesimerkki

Asiakas "Demo Kuljetusasiakas Oy", FTL, tavara.
Rivit: 20 EUR-lavaa 120 × 80, 5 000 kg, ei pinottava → 8,0 LDM.
Rahdituspaino = max(5 000; 8,0 × 1 850) = **14 800 kg** (D40:n demokertoimet).
Nouto aikaikkunalla, toimitus aikatyypillä Termin. Vahvistus → `FF-000001`, tila Avoin (suunnittelematon).

---

## 9. Päätökset 7.12.2026 (Toni)

1. **Kuormatyypit:** FTL, PTL ja LTL; kylmä on lämpötilavaatimus ja näkyy merkkinä, ei oma tyyppi (D130).
2. **Rahdituspainon kertoimet:** D40 pysyy (1 850 kg/LDM, 333 kg/m³, 740 kg/lavapaikka); kuvauksen ehdotus 300 kg/m³ ja 1 750 kg/LDM kumottiin.
3. **Maksaja:** `payer_customer_id`; oletus johdetaan rahtiehdosta (T44) ja toimitusehdosta (T54), käsin ohitus kirjataan. Jaettu maksu (`order_payers`) vasta tarvittaessa (D130).
4. **Tilauskoodi:** yksi sarja `FF-000123`, annetaan vasta vahvistuksessa, eikä sarjaan jää aukkoja (D130).
5. **Luonnos** on Order-ketjun tila; luonnos poistetaan eikä sitä peruta, ja poistosta jää merkintä muutoslokiin (D131).
6. **Esto** D117:n mukaan: varoitus vahvistuksessa, esto suunnittelussa.
7. **`holds` ja `audit_log`** tehdään jo 2C-1:ssä (D117- ja D129-tarkennus).

### 21.12.2026: D140:n tarkennukset (Toni)

1. **Toimitusehdon paikka vs. nouto- tai toimituspaikka** (esim. FCA terminaaliin: esikuljetuksen maksaa myyjä) siirtyy ideapankkiin (I99), ei tähän tarkennukseen.
2. **Rahtiehto johdetaan lopullisesta maksajasta,** ei suoraan Incotermistä: maksaja = lähettäjä → prepaid, = vastaanottaja → collect, muu → kolmas osapuoli (third party). Johdetaan aina maksajasta, myös meriehdoilla (FAS, FOB, CFR, CIF) ja ilman Incotermiä. Ilman käsin ohitusta tulos on sama kuin ennen niillä 7 koodilla, joilla on maksajapuoli.
3. **"Tarkista"-löydös** (maksaja ehdotettu tilaajan mukaan) annetaan ilman käyttökelpoista Incotermiä vain, kun tilaaja ei ole lähettäjä eikä vastaanottaja (tarkennettu alla, PR #69:n avoimet kohdat 1–2).
4. **Ehdotetulla maksajalla ei aktiivista asiakkuutta:** varoittava löydös vain, kun ehdotetun maksajan asiakaskortti on arkistoitu. Satunnainen asiakas (T11) ei ole tällainen tapaus. Luottorajaa ei toisteta tässä: luottoesto näkyy vain estolöydöksenä, ja kun esto koskee maksajaa, tekstissä on rooli ("Maksajalla luottorajaesto"). Asiakashinnastoa ei vielä ole tietomallissa (vaihe 3), joten "ei voimassa olevaa hinnastoa" jää myöhemmäksi.

### 21.12.2026: PR #69:n avoimet kohdat (Toni)

1. **Tarkista maksaja (T2):** löydös ("Tarkista maksaja: tilaaja ei ole lähettäjä eikä vastaanottaja") annetaan aina, kun tilaaja ei ole lähettäjä eikä vastaanottaja, myös kun käyttökelpoinen Incoterm on annettu; korvaa ehdon "ilman käyttökelpoista Incotermiä". Ehdotus on silloin edelleen Incotermin osapuoli. Käsin valittu maksaja ei saa löydöstä: valinta on jo liikenteenohjaajan päätös.
2. **Puuttuva osapuoli (T4):** jos lähettäjä tai vastaanottaja puuttuu niin, ettei maksajan suhdetta osapuoliin voi päätellä, rahtiehto on tyhjä eikä Tarkista-löydöstä anneta. Maksaja = lähettäjä antaa silti prepaid ja maksaja = vastaanottaja collect; third party vain, kun molemmat osapuolet on annettu. Pakollisuussääntöihin ei muutoksia. Esim. DEMO-REF-1005 (ei lähettäjää eikä vastaanottajaa): ei rahtiehtoa eikä löydöstä.
3. **Lomakkeen ennuste (P6):** lomake lukee orderin tyypin ja sisäisyyden samasta lähteestä kuin backend (asiakkaan tyyppi oma yritys, `own_company`); sisäisellä ja muulla kuin tavara-orderilla ennuste on tyhjä kuten tallennettu arvo.
4. **Arkistoitu maksaja (P7):** varoitus "Maksajalla ei aktiivista asiakkuutta" annetaan myös käsin valitulle maksajalle, jos asiakaskortti on arkistoitu. Maksajavalitsin ei tarjoa arkistoituja asiakkaita (D72).

### 22.12.2026: keikan avauksen täydennys, 2C-1d PR 1 (Toni)

1. **Osasto (D141):** orderille osasto listalta; ehdotus tilaajan oletusosastosta, muuten käyttäjän omasta. Osasto on valinta ja suodatin, ei näkyvyysrajaus. Vahvistetulla orderilla "Siirrä osastolle" syyn kanssa.
2. **Laskutetaan yhtiöltä (D142):** osapuolen maksava yhtiö maksaa; rahtiehto on osapuolen, ei kolmannen osapuolen.
3. **Vahvistuksen säännöt (D143):** jokaisella tavararivillä paino, kuvaus, kollilaji tai lavatyyppi sekä lavametrit tai tilavuus; kollimäärä PTL:llä ja LTL:llä. Varoitukset lavametrien poikkeamasta (yli 20 % ja yli 0,5 LDM) sekä puuttuvasta lähettäjästä tai vastaanottajasta.
4. **Ohjeen näkyvyys (D99):** uuden orderin oletus "tulosteeseen"; olemassa olevat orderit ennallaan.
