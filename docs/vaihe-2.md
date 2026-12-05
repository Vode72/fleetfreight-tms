# Vaihe 2: tietomalli

Tila: **käynnissä** (2A, tietomalli v1, 2B-1, 2B-2, 2B-3a, 2B-3b ja 2B-3e valmiit; 2B-3c osat 1 ja 2 tehty, osa 3 kun 2C tarvitsee; D98 tehty, D97–D100 Ehdotus; rekisterinäkymät ja muokkaus (osat 1 ja 2a) yhdistetty, PR #46 ja #49–#54; turvaparkkien karttahaku (D114 osa 1) työn alla; D102, D112 ja D114 Ehdotus; tietomallin tarkennukset ennen 2C:tä D116–D120 sekä D80-, D82- ja D97-tarkennus hyväksytty 4.12.2026; tarkennukset ennen 2C-1:tä D121–D129 hyväksytty 5.12.2026, 2B-täydennys tulossa; D82:n FIX-tarkennus (myöhästyminen RISK, eri päivä BLOCKED) 5.12.2026) · Päivitetty 5.12.2026

Tavoite: koko tietomalli v1 (`suunnitelma.md` luku 3) Alembic-revisioina, tilakoneet testeineen ja
yhdistetty demodata, jonka päälle vaiheen 4 läpimenevä polku rakennetaan. Taulut luodaan luvun 3
järjestyksessä, ja viittaus osoittaa aina aiemmin luotuun tauluun. Vaiheessa ei vielä tehdä näkymiä
eikä Plan Check -sääntöjä (vaiheet 4 ja 5).

## Yhteiset käytännöt

| Asia | Käytäntö |
|---|---|
| Skeema | Jokainen muutos uutena Alembic-revisiona; valmiita revisioita ei muokata (sääntö 2) |
| Sallitut arvot | `VARCHAR` + `CHECK`, arvot domain-moduulin enumista; synkronointitesti pitää enumin ja kannan samana |
| Voimassaolot | `DATE`, molemmat päät mukaan lukien; jokainen jakso omana rivinään, ei päällekkäisiä jaksoja (D67) |
| Raha | `*_cents` ja `*_e4` (D28) |
| Demodata | `scripts/seed_demo_data.py`, idempotentti, vain kehityskäynnistyksellä, ei migraatioissa (säännöt 2 ja 5, D68) |
| Domain | puhtaat moduulit `backend/domain/`-kansiossa, ei FastAPI- eikä tietokantariippuvuutta (sääntö 6) |

## Alavaiheet

Jokainen on oma haaransa ja PR:nsä. ff-reviewer katselmoi jokaisen, eikä mitään yhdistetä automaattisesti.

### 2A Käyttäjän asetukset (D49) · valmis, PR #13
- Teema ja kieli `users`-tauluun uudella revisiolla, tallennus-endpoint, `/auth/me` palauttaa valinnat
- Selain muistaa valinnan välimuistina kirjautumissivua varten

### Tietomalli v1 · valmis, PR #14
- Luvun 3 tietomalli hyväksytty 17.11.2026 (D52–D61), täydennetty 18.11.2026 (D62–D69, ylempi paikka)

### 2B-1 Osapuolet ja paikat · valmis, PR #15
- Taulut: `customers` (asiakas / oma yritys, lavanvaihto sovittu D59), `locations` (tyypit, ylempi paikka,
  postinumero ja kaupunki D68, aikavyöhyke, aukioloajat), `carriers`, `drivers`, kuljettajien pätevyydet voimassaolojaksoina (D67)
- Demodata: oma yritys, terminaaliverkosto (D31–D33), satamat (D62), junaterminaalit (D63), tullitoimipaikat (D48),
  asiakkaat toimipaikkoineen, kuljetusliikkeet, kuljettajat ja pätevyydet
- GDP-koulutuksen oletusvoimassaolo asetuksena (D69)

### 2B-2 Kalusto · valmis, PR #17 ja #18
- `trucks` (vetäjä / kuorma-auto), `dollies` (D61), `load_units` (traileri, kiinteä kori; D60), `compartments`, `reefer_units` ja `reefer_evaporators` (D47, D76)
- Kaluston kelpoisuudet omassa taulussaan (`equipment_qualifications`, D70) voimassaolojaksoina (D67)
- Arkistointi (D72): `archived_at` rekistereihin (myös 2B-1:n taulut) ja `driver_qualifications` CASCADE → RESTRICT, uutena revisiona; samassa revisiossa oman kuljetusliikkeen linkki oman yrityksen asiakasriviin (D73)
- Demodata: kalusto kuljetusliikkeittäin, thermo-kuormatilat lohkoineen, junakelpoiset kuormatilat (D63), HCT-yhdistelmä dollyineen
- **Valmis kun:** kuormatila voidaan kuvata trailerina tai kiinteänä korina, ja kelpoisuuksien historia säilyy

### 2B-3 Asetustaulut (laajennettu D84) · käynnissä

Neljä PR:ää järjestyksessä a → b → c → d, kukin oma revisionsa, demodatansa ja testinsä. Demomaat: FI, SE, EE, LV, LT, PL, DE, NL, BE, DK, FR, ES ja IT.
**Säädösten ja viranomaisten raja-arvot** (painot, mitat, nopeudet, ajokiellot, pyhät, tiemaksut) haetaan virallisista lähteistä ennen kirjausta, ja jokaisella rivillä on lähdelinkki ja tarkistuspäivä. Mitään ei kirjoiteta muistista. Plan Check -tarkistukset tehdään vaiheessa 5.

#### 2B-3a Maat ja rajoitukset · osa 1 tehty (rakenne ja ajokiellot), osa 2a tehty (vetoauto, maiden yleissäännöt), osa 2b-1 tehty (Espanja, DGT), osa 2b-2 tehty (Baskimaa, Katalonia), osa 2b-3 tehty (tiemaksut), osa 2c tehty (painot, pituudet, HCT ja ADR-tunnelit; D89) · valmis
- **Osa 1, PR (2B-3a-1):** taulut `countries`, `country_rules`, `public_holidays`, `road_restrictions`, `road_restriction_windows` (revisio 2cb43f9f78c1), `domain/restrictions.py`, viitedatan lataaja `scripts.seed_reference_data` (JSON-tiedostot `backend/reference_data/`, ajetaan myös tuotannossa). Data: 13 maata; pyhät 2026–2027 DE (§ 30(4) StVO), FR (L3133-1) ja PL (asetuksen luettelo); ajokiellot DE (sunnuntai ja pyhät, kesälauantait FerReiseV), FR (viikonloppu ja pyhät, 2026 lisälauantait, Auvergne-Rhône-Alpes talvi), PL (pyhät, pyhien aatot 2026–2027, kesä 2026, yli 12 t) ja IT (vuoden 2026 kalenteri, 79 päivää)
- `public_holidays` sisältää ne pyhät, joihin maan liikennesäännöt viittaavat (esim. Saksassa vain § 30(4) StVO:n luettelo), ei kaikkia yleisiä vapaapäiviä
- **Osa 2a, PR (2B-3a-2):** kenttä `road_restrictions.solo_tractor` (D85: exempt, conditional, not_exempt; vain ajokielloille; revisio 9bb6eb8d032e): DE vapautettu, PL ei, IT ehdollinen, FR ei kirjattu. `country_rules` 13 maalle: kuorma-auton nopeusrajoitukset ajoneuvoluokkineen (D87: painoraja ja peruste ajoneuvo/yhdistelmä; revisio 47da3484520e; Your Europe, tarkistettu 19.11.2026; Suomi Finlexistä, VNa 1257/1992 3 § muutettuna 1310/2018: 80/80, Your Europen 60 km/h yli 7,5 t ei perustu säädökseen), raskaan kaluston talvirengaskausi Ruotsille (Transportstyrelsen 10.11.–10.4.; henkilöautosivujen kausia ei kirjata kausikenttiin, koska ne eivät kerro koskevatko raskasta kalustoa), lähetetyn työntekijän ilmoitus IMI-portaaliin (koskee kabotaasia ja cross-tradea, ei kahdenvälistä kuljetusta, kauttakulkua eikä omaa maata) ja kabotaasi (3 kuljetusta 7 päivässä, 4 päivän tauko). Maissa, joissa raja riippuu painosta, kirjataan yhdistelmän (yli 7,5 t tai yli 12 t) arvo ja muut arvot huomautukseen. Arvot, joille virallista lähdettä ei ole tarkistettu, jäävät tyhjiksi (NULL = ei kirjattu): painot, pituudet, HCT ja tiemaksujärjestelmä kaikille maille sekä Alankomaiden nopeudet. Siksi `toll_system` saa olla tyhjä (revisio c3888037643f). Lataaja täydentää myöhemmin tyhjät arvot, mutta ei koskaan korvaa kirjattuja.
- **Osa 2b-1, PR (2B-3a-3):** Espanjan tieosuuskohtaiset ajokiellot DGT:n päätöksestä BOE-A-2026-1255, liite II (DGT:n PDF, tarkistettu 20.11.2026): 557 riviä → 125 rajoitusta (tieosuus ja suunta) ja 594 aikaikkunaa, yli 7 500 kg ajoneuvo tai yhdistelmä. Toistuvat jaksot viikonpäiväikkunoina kausineen (jatkuvat vuoden 2027 päätöksen voimaantuloon asti), päiväkohtaiset kiellot päivämääräikkunoina. Toistuvien jaksojen pyhät BOE-A-2025-21667:n mukaan (15.8. kaikkialla, 28.7. Kantabriassa A-8:lla). Valencian moottoripyörä-GP:n päivät siirretty 27.–29.11. (BOE-A-2026-13892). Vapautukset B.1.2 ja N-230:n perjantaipoikkeus huomautuksessa. Ei koske Kataloniaa eikä Baskimaata (omat viranomaiset ja päätökset). Rivit on poimittu PDF:n taulukoista ohjelmallisesti, ja jokaisen rivin tie, PK-arvot, kellonajat ja otsikon viikonpäivät tarkistetaan; testit tekevät pistokokeita lähteeseen.
- **Osa 2b-2, PR (2B-3a-4):** Baskimaan ajokiellot päätöksestä BOE-A-2026-2625, liite II (tarkistettu 20.11.2026): 30 rajoitusta (alue ES-PV) ja 407 päivämääräikkunaa, yli 7 500 kg. Kesäjakso 6.6.–6.9.2026 puretaan päiviksi (koko alueen pyhät 25.7. ja 15.8. BOE-A-2025-21667:n mukaan). Rajat ylittävän liikenteen ryhmä (AP-8, N-I, A-15, AP-1 ja muut Irunin suunnan tiet; aattona klo 22 – päivänä klo 22) on omina rajoituksinaan, koska se koskee vain rajat ylittäviä kuljetuksia. Voimaan 17.2.2026 (kahdeksas arkipäivä julkaisusta 5.2.).
- **Osa 2b-2 jatkuu, Katalonia:** päätös ISP/300/2026 (BOE-A-2026-6095) ja muutos ISP/1933/2026 (BOE-A-2026-16758; liitteen A alaviitteet muutetussa muodossa, alkuperäisiä ei tarkistettu), alue ES-CT, voimaan 19.2.2026: 35 rajoitusta ja 196 aikaikkunaa (ennen voimaantuloa olevia päiviä ei kirjata). Liite A (kierretty taulukko, luettu sanojen sijainneista): 21 verkko-osuutta M 10–14, T 17–22, D 10–22; A-2:n suuntamerkinnät (L, B) ja alaviitteiden osuudet (AP-7 PK 84–149, 84,5–210, 265–344; C-35 PK 28–32) omina rajoituksinaan; matriisin C-32-sarake molemmille C-32-osuuksille. Kesä- ja talvijaksojen pyhät Katalonian kalenterista (24.6., 15.8., 11.9.; 6.1., 8.12., 25.12., 26.12.). Kohta 7 (Aranin tiet: N-230 suunnittain, C-28 molempiin suuntiin, koska päätös ei kerro sen ajorataa), kohta 8 (yli 26 t pysyvä kielto N-II La Jonquera–Fornells, N-240, N-340 kahdella osuudella) ja kohta 9 (C-153 Olot). ATP-pilaantuvat vapautettu Kataloniassa vain liitteen B 3 b reiteillä; euromodulaariyhdistelmien rajoitukset ja kauttakulun moottoritiepakko vain huomautuksessa.
- **Kelirikko ja siltojen painorajat (Tonin päätös 21.11.2026):** ei käsin syötettyjä rivejä; haetaan myöhemmin integraationa Väyläviraston ja Fintrafficin rajapinnoista (Digiroad, Digitraffic).
- **Osa 2b-3, PR (2B-3a-5):** tiemaksujärjestelmä kaikille 13 maalle virallisista lähteistä (tarkistettu 20.11.2026; lähde maan rivin huomautuksessa): ei maksuja FI; aikaperusteinen SE, EE, LV ja LT (vinjetit 31.12.2026 asti); matkaperusteinen PL, DE, BE, DK (1.1.2025 alkaen), FR, ES, IT, NL (1.7.2026 alkaen) ja LT (1.1.2027 alkaen, Via Toll). Muutos kesken jakson on uusi rivi (D67): NL 1.1.–30.6.2026 ja 1.7.2026–, LT 2026 ja 2027–. Lataaja sulkee avoimen jakson, kun tiedosto antaa sille päättymispäivän.
- **Osa 2c, PR (2B-3a-6, D89):** `country_rules`: puoliperävaunuyhdistelmän (5 akselia) paino ja pituus kotimaan liikenteessä ja `hct_allowed`-lippu 13 maalle kansallisista säädösteksteistä (tarkistettu 21.11.2026; lähde ja muut akselimäärät sekä täysperävaunuyhdistelmä maan rivin huomautuksessa). Paino: FI 44 t, LV, LT, PL ja DE 40 t, BE, FR, ES ja IT 44 t; ei kirjattu NL (50 t on yläraja, jota rajaavat myös vetoakselikuorma ja moottoriteho), SE (paino bruttopainotaulukosta kantavuusluokan ja akselivälin mukaan), EE (akselikohtaista lukua ei tarkistettu) ja DK (puoliperävaunuyhdistelmään sovelletaan yhdistelmien painoja, 5 akselia 47 t tai 44 t; tulkinta vahvistamatta). Pituus: 16,50 m, paitsi FI 23,00 m, SE 24,0 m ja DK 17,88 m. EU:n kansainvälinen raja (40 t, 16,50 m) kerran: `domain/eu_limits.py` (SWD(2023) 445) ja `strictest()`. HCT sallittu FI, SE, DE, NL, BE (vain Flanderi), DK ja ES; muut NULL. HCT-verkot `road_restrictions`-riveinä (tyyppi `hct_route`, rajat huomautuksessa): FI, SE (34,5 m nimetyillä teillä, BK4 74 t), DE (Lang-Lkw Positivnetz), NL (LZV), BE-VLG (LZV), DK (modulvogntog, BEK 1491/2025) ja ES (euromodulaarinen). Suomessa 34,5 m ja 76 t ovat yleisen tieverkon rajoja (rivi FI-HCT-GENERAL-NETWORK: yleinen tieverkko). Sallittu HCT-lippu tarkoittaa aina, että verkko on kirjattu. ADR-tunneliesimerkit Alankomaista Staatscourantista: Heinenoordtunnel A29 (C), Beneluxtunnel (C), Stadsbaantunnel Utrecht (E). Italian teksti luettu toisen käden julkaisusta (virallinen Normattiva), Belgian painot alueellisia (Flanderi uudistamassa).
- **Valmis kun:** demomaiden yleissäännöt, pyhät, keskeiset ajokiellot ja puoliperävaunuyhdistelmän painorajat (D89) ovat kannassa lähteineen; arvo, jolle virallista lähdettä ei tarkistettu, on NULL ja syy maan rivin huomautuksessa ✓

#### 2B-3b Paikat · osa a tehty (D92), osa b tehty (D93) · valmis
- **Osa a, PR (2B-3b-1, D92):** turvaparkit `parking_details` (paikat, yöhinta `*_cents` omassa valuutassaan, thermotrailerin sähköpistokkeet, varattavissa, ADR sallittu, palvelut; aukiolo ja varauspakko paikan kentissä) ja sertifikaatit `parking_certifications` voimassaolojaksoina (EU 2022/1012: pronssi–platina; TAPA PSR: tasot 1–3). Uusi paikkatyyppi `border_crossing` ja `border_crossing_details` (toinen maa, kummankin puolen tullitoimipaikka D48, raskas liikenne, tyypillinen odotus asetuksena) sekä tila `border_crossing_status_periods` (auki / kiinni / rajoitettu kellonaikajaksoina, lähde ja tarkistuspäivä). Lisätaulut sidotaan paikkatyyppiin yhdistelmä-FK:lla (revisio 988966e62624). Demo: neljä keksittyä turvaparkkia (Lübeck: molemmat sertifikaatit; Gdańsk: vanhentunut TAPA ja uusittu; hinnat EUR, PLN ja SEK), rajanylitykset Tornio–Haaparanta (sisäraja), Vaalimaa (suljettu 18.11.2023, auki 14.12.2023, suljettu 15.12.2023 klo 20 alkaen toistaiseksi; Tulli ja valtioneuvosto, tarkistettu 22.11.2026) ja Svinesund (Ruotsin ja Norjan tullitoimipaikat; auki tarkistuspäivänä, toll.no). Odotusajat tyhjiä (D95 lisää erilliset jonohavainnot).
- **Osa b, PR (2B-3b-2, D93):** asiakkaan toimipaikalle `forklift_available` ja `tail_lift_required` (laituri, sivulastaus, enimmäispituus ja ajanvarauspakko olivat jo `locations`-taulussa); trailerin säilytysehdot `trailer_storage_rules` satamille ja junaterminaaleille jaksoina (ilmaiset päivät, päivämaksu ja valuutta, sähköön kytkentä ja sen maksu; laituri perii satama-alueen säännön, `domain.locations.storage_rule_for`); pesupaikat `wash_details` (sisä/ulko, tasot yleinen, elintarvike, kemikaali, säiliö ja bulkki, pesutodistus ja ECD); turvaparkille `trailer_drop_allowed` (revisio 4523ff2f5448). Demo: säilytysehdot D62:n satamille ja kolmelle junaterminaalille keksityin summin (EUR, PLN, SEK; Lehmannkailla oma sääntö), pesupaikat Tampere (elintarvike) ja Kotka (säiliö, ECD), trailerin jättö Lübeckin ja Rostockin turvaparkeissa
- **Valmis kun:** demon turvaparkit, rajanylitykset ja satamat asetuksineen ovat kannassa ✓

#### 2B-3c Linjat ja reititys · osa 1 tehty (D94), osa 2 tehty (D96)
- **Osa 1, PR (2B-3c-1, D94):** `line_operators`, `vessels` ja `vessel_adr_classes` (sallittu, kielletty, ennakkohyväksyntä), `line_routes` (yksi suunta, check-in-, cut-off- ja DG-ilmoitusoletukset) ja `line_route_stops`, viikkorytmi `line_schedules` + `line_schedule_calls` (paikallisajat päiväsiirtymin) sekä **lähdöt** `line_departures` + `line_departure_calls` (pysähdyskohtaiset ajat, cut-off, arvio lähteineen, tila). Lähtöjen luonti lisää vain puuttuvat (`domain/lines.py`), revisio 8df1bdeac8a3. Demo: 5 operaattoria, 8 alusta, 22 reittiä (D62 molempiin suuntiin ja D63:n junat), lähdöt 8 viikoksi
- **Osa 2, PR (2B-3c-2, D96):** `routing_preferences` (D64; lähtö- ja kohdemaa, kauttakulkupiste ulkomaan puolella, lauttareitti, jatko maantie tai juna, rajanylityspaikka, prioriteetti; tarkempi korvaa) ja `ltl_linehauls` (runkolinjat terminaalien välillä, lähtöpäivät ja -aika, cut-off, saapuminen, toimitusaikalupaus arkipäivinä, thermo vain kylmäterminaalien välillä). `domain/routing.py` (ehdotusten haku, arkipäivälaskenta), revisio 6b0acbaf3f8c. Demo: 48 ehdotusta (13 maata vientiin ja tuontiin), 10 runkolinjaa ma–pe D+1, joista 6 thermo
- **Osa 3, PR (2B-3c-3):** `customs_areas` (D48) jaksoina virallisista lähteistä ja `adr_rules`-rakenne (sisältö ennen vaihetta 5, luku 3C)
- **Myöhemmin:** junan kuormaprofiili (vaihe 5), RID junan vaarallisille aineille (D46)
- **Valmis kun:** demon linjavuorot ja reititysehdotukset ovat kannassa, ja versioidut taulut tukevat voimassaoloa

#### 2B-3e Rahtirikosriski ja rajajonot (D95) · valmis, PR #39 ja #42
- **PR (2B-3e):** `cargo_crime_reports` ja `cargo_crime_counts` (luettu kuukausiraportti ja ilmoitusmäärät maittain; nimeämätön maa = ei riviä, tuntematon), `risk_areas` (maa, ISO 3166-2 -alue, valinnainen tie, taso 1–5, peruste, data tai asiantuntija-arvio, jaksot D67) ja `border_wait_observations` (rajanylitys, suunta, havaintoaika, odotus, lähdetyyppi; demo-merkintä kiinteä), revisio 7767d6908268. `domain/risks.py`: maan taso nimettyjen kuukausien mediaanina asetuksin (ikkuna 12 kk, vähintään 3 kk, alarajat demoarvoja), korkeampi taso voittaa, odotusarvio viikonpäivän ja paikallisen tunnin mediaanina ilman demoarvojen sekoittamista. Demo: TAPA EMEA:n luvut 12/2025–9/2026 (trans.info), Benelux-tiet TT Clubin raportista, Lyonin seutu ja AP-7 demoarvioina, Svinesundin keksityt jonohavainnot
- **Valmis kun:** maan taso voidaan laskea kannan raporteista, riskialueet ja jonohavainnot ovat kannassa lähteineen tai merkittyinä demoarvoiksi ✓

#### 2B-3d Kustannusasetukset (rakenne; laskenta vaiheessa 6)
- **Ennen 2B-3d:tä (D128):** CO₂-luokan `valid_until` pakollinen: luokat 1, 4 ja 5 domain-vakiolla `OPEN_ENDED_DATE` = 9999-12-31 (käyttöliittymässä "toistaiseksi", käännösavain en/fi), luokat 2 ja 3 todellisella päättymispäivällä (uudelleenluokittelu kuuden vuoden kuluttua ensirekisteröinnistä); uusi jakso alkaa vasta, kun vanha on päätetty (D67); `trucks.fuel_type` ja `trucks.emission_class` (domain-enumit), CO₂-luokka jaksoina `equipment_qualifications`-tauluun (tyyppi `co2_class`, arvo 1–5 `class_code`-sarakkeessa, vain vetäjälle tai kuorma-autolle: `EquipmentQualificationType`-enumiin `co2_class`, tyyppiluettelon CHECK `ck_equipment_qualifications_type` luodaan uudelleen, uusi CHECK `type <> 'co2_class' OR (truck_id IS NOT NULL AND class_code IN ('1'..'5'))` ja oma sääntö domainin kohdetarkistukseen) sekä valinnaiset `make`, `model`, `model_year` ja `vin` uudella revisiolla; tyhjä päästöluokka tai ajopäivänä voimassa olevan CO₂-luokan puuttuminen → tietullilaskenta OPEN; testit: luokan vaihtuessa ajopäivän luokka haetaan oikeasta jaksosta, jaksot eivät mene päällekkäin, arvo 1–5
- Tiemaksut maittain akselimäärän, päästöluokan ja CO2-luokan mukaan (käyttövoima, Euro-päästöluokka ja CO2-luokka kalustossa D128:n mukaan)
- Polttoainelisän indeksi, valuutat ja kurssit (SEK, PLN, DKK, NOK), `pallet_types`
- **Valmis kun:** tiemaksun, polttoainelisän ja valuuttamuunnoksen lähtötiedot ovat kannassa

### Kuljettajaohje ja kuljetustilaus (D97–D100, Ehdotus) · tietomallin osa B tehty
Lähde: Tonin dokumentti 28.–30.11.2026, suunnitelma ja rajaus hyväksytty 1.12.2026. Päätökset D97–D100 ovat tilassa Ehdotus.
Toteutusjärjestys: 1. tietomalli (laajennetaan olemassa olevia tauluja, ei rinnakkaisia), 2. domain ja API (hinta, korjaustila ja versiointi, dokumentit, lähetys ja loki), 3. näkymät.

| # | Kokonaisuus | Nyt (tämä PR) | 2C-2 |
|---|---|---|---|
| 1 | Vetäjän valinta ja kotimaan veloitus (B, D98) | `carriers.agreement` (sopimus / spot, oma = tyhjä) ja `carrier_rates` jaksoina (km-hinta `*_e4`, minimi `*_cents`, vain EUR), revisiot fe88a53ffce9 ja 10744b89c6a5; `domain/carrier_rates.py` (merkki, `rate_on`, `domestic_price` per Job merkin mukaan: oma / sopimus / spot, `price_jobs`, `opening_blockers`) ja `domain/money.py`; demo: Demo Kuljetus Oy sopimus 1,20 €/km ja 150 € / Job, Demo Trans GmbH spot ilman hinnastoa | Jobin kotimaan km (kuormattu + tyhjä) legeistä; Jobille spotin sovittu hinta (esto avattaessa, jos puuttuu) ja sopimuksen avauspäivän hinnasto lukittuna; hinta kuljetustilaukseen ja ratkaissut sääntö näkyviin |
| 2 | Korjaustila ja versiointi (A, D97) | kirjataan D97:ään | korjaustilan sarakkeet ja tripin versio `trips`-tauluun, "Aloita / Päätä korjaus", muutosilmoituksen kysyminen |
| 3 | Solmukentät (C, D99) | kirjataan D99:ään | `nodes`-taulun kentät: pysäköintipaikka, noudettavissa alkaen, lämpökone päälle, asetuslämpö ja lastauksen maksimilämpö (`Numeric(4,1)`), purun aikaikkuna ja aikatyyppi (D80), ennakkoilmoitus (kanava, numero, milloin), paluupaikka |
| 4 | Kuljettajaviesti, kuljetustilaus ja lähetysloki (C, D99) | kirjataan D99:ään | `instruction_dispatches` (kuka, milloin, tripin versio, dokumentti, kanava, kuittaus), pohjat FI/EN, validoinnin estot ja varoitukset |
| 5 | Lauttaosuus (A, D97) | kirjataan D97:ään ja luvun 3 Job/Leg-kuvaukseen | lähtö (lautta/juna) päättyy satamaan, kärry jää irtoperänä, satama → purku → terminaali omana Jobina, jossa vetäjä vaihtuu (alihankinta). Satamasolmun aikakentän nimi on "Noudettavissa alkaen" (lähdön saapumisaika), ei "Depart latest" |

`trips`- ja `nodes`-tauluja ei luoda tässä PR:ssä. Näkymät (D100) tehdään tietomallin jälkeen (vaihe 4, mobiili D81).

### Rekisterinäkymät (D72, D81) · lukuosa yhdistetty, PR #46
Tonin hyväksymä rajaus 1.12.2026: ensin pelkkä lukeminen, muokkaus omana PR:nään. Vetoautot-välilehdellä näytetään kaikki vetoyksiköt (vetoautot ja kuorma-autot, D78) tyyppisuodattimella.
- **API (vain luku, kaikki roolit):** `GET /trucks`, `GET /load-units`, `GET /terminals`. Haku (rekisterinumero; kuormatilalle myös kiinteän korin auton rekisterinumero; terminaalille nimi tai kaupunki, LIKE-merkit kirjaimellisesti, `domain/listing.py`), suodattimet (tyyppi, korityyppi, kuljetusliike, maa), sivutus (oletus 50, enintään 200). Arkistoidut piilossa, `include_archived=true` näyttää ne (D72). Oman kuljetusliikkeen nimi oman yrityksen asiakasriviltä (D73). Mitat ja lämpötilat desimaalimerkkijonoina.
- **Näkymä:** sivupalkin "Rekisterit", välilehdet Vetoautot, Kuormatilat ja Terminaalit. Työpöydällä taulukko, puhelimella (≤ 640 px) kortit (D81). Haku viiveellä, "Näytä arkistoidut", arkistoidut merkitty. Terminaali ilman koordinaatteja näytetään merkinnällä "Sijainti puuttuu" (D101).
- **Ei tässä:** lisäys- ja muokkauslomakkeet, yksityiskohtanäkymät, kartta (D101, 2C:n jälkeen).
- **Valmis kun:** listat toimivat kaikilla rooleilla työpöydällä ja puhelimella, testit menevät läpi ✓ (yhdistetty 1.12.2026, PR #46)

### Rekisterien muokkaus, osa 1 (D72, D81) · yhdistetty, PR #49
Tonin hyväksymä rajaus 2.12.2026: vetoautot ja terminaalit lisätään ja muokataan lomakkeella, ja kaikki kolme rekisteriä voi arkistoida ja palauttaa. Kuormatilan lomake on oma PR:nsä (osa 2), koska rivillä on paljon sääntöjä (D39, D75, D76).
- **Oikeudet:** admin ja planner kirjoittavat, viewer lukee. Planner saa arkistoida kalustoa, koska kaluston poistuminen käytöstä on liikenteenohjauksen arkea (Toni 2.12.2026). Terminaalin arkistoi ja palauttaa vain admin, koska terminaalin sulkeminen muuttaa verkkoa (Toni 3.12.2026). Fyysistä poistoa ei tarjota (D72: vain admin ja vain viittaamaton rivi, myöhemmin).
- **API:** `GET /register-options` (aktiiviset kuljetusliikkeet ja kotipaikat; auton kotipaikka on aina oma terminaali, Toni 3.12.2026), `GET`/`POST`/`PATCH` `/trucks` ja `/terminals`, `POST .../archive` ja `.../unarchive` vetoautoille, kuormatiloille ja terminaaleille. PATCH yhdistää tallennetun rivin ja muutoksen ja tarkistaa kokonaisuuden samoilla domain-säännöillä kuin kanta (`validate_vehicle`, `validate_truck`, `validate_terminal_fields`, postinumero, aikavyöhyke). Rekisterinumero tallennetaan isoilla kirjaimilla. Sama rekisterinumero tai paikan nimi → 409 (`registration_taken`, `name_taken`).
- **Säännöt:** uusi tai vaihdettu kuljetusliike ja kotipaikka on oltava aktiivisia (`carrier_inactive`, `home_invalid`); jo tallennettu arkistoitu kotipaikka saa jäädä (historia, D72). Kiinteän korin auto pysyy saman kuljetusliikkeen kuorma-autona (`fixed_body_host`). Autoa ei arkistoida, kun sen kiinteä kori on käytössä, eikä koria palauteta ennen autoa. Arkistoidun kuljetusliikkeen kalustoa ei palauteta (`carrier_archived`). Arkistoitua riviä ei muokata ennen palautusta (`row_archived`). Terminaali, josta tai johon kulkee voimassa oleva tai tuleva LTL-runkolinja (D96), ei menetä kylmätilaa thermo-linjan aikana (D33, `thermo_linehaul_active`), eikä sen maata, aikavyöhykettä tai arkistointia muuteta (`linehaul_active`). Kaikki estot ovat 409/422 vakaalla koodilla, ja liikenteenohjaaja päättää jatkon (sääntö 8).
- **Jäljitettävyys:** jokainen kirjoitus kirjataan lokiin `fleetfreight.registers` (toiminto, rivin ja käyttäjän tunniste). Ohjausmerkit hylätään tekstikentissä.
- **Näkymä:** "Lisää"-painike ja rivikohtaiset Muokkaa / Arkistoi / Palauta; lomake sivupaneelissa, puhelimella koko ruudulla (D81); arkistointi kysyy vahvistuksen. Lomake tarkistaa samat säännöt ennen lähetystä, jotta virheet näkyvät käyttäjän kielellä kentän alla. Viewer ei näe muokkauspainikkeita (palvelin tarkistaa roolin aina).
- **Ei tässä:** kuormatilan lomake, kelpoisuusjaksot (ATP, katsastus; D67, D70), aukioloajat, fyysinen poisto.
- **Kirjattu myöhemmäksi (ff-logistiikka 2.12.2026):**
  - 2C-2: Job tallentaa avaushetken kuljetusliikkeen ja rekisterinumeron, koska auton kuljetusliike voi vaihtua (D18, D98); auton tai kuormatilan arkistointi tarkistaa tulevat Jobit, tripit ja varaukset.
  - Oma revisio: rekisteröintimaa (`registration_country`) autolle, kuormatilalle ja dollylle; yksilöinti parista maa + tunnus ilman välilyöntejä ja viivoja.
  - Terminaalin maan ja aikavyöhykkeen yhteensopivuus (esim. FI + Europe/Stockholm) varoituksena; terminaalin omistaja (oma / kumppani).
  - Kuljetusliikkeen arkistointi: mitä sen kalustolle ja kuljettajille tapahtuu (esto, varoitus vai planner arkistoi itse).
  - Dokumentit (vaihe 6) tallentavat paikan ja rekisterinumeron dokumentin syntyhetken muodossa.
  - Kuormatilan lomake (osa 2): HCT-yhdistelmän takakytkentä (D61); auton ADR-hyväksyntä kelpoisuusjaksona (D70).
  - Rinnakkaiset muokkaukset: optimistinen lukitus (`updated_at`) ja rivilukitus auton ja korin arkistointiin.
- **Valmis kun:** lisäys, muokkaus, arkistointi ja palautus toimivat adminilla ja plannerilla työpöydällä ja puhelimella, viewer saa 403, testit menevät läpi

### Laituriton terminaali ja erikoisautot (D103, D104)
Tonin päätökset 3.12.2026, toteutus revisiolla `8f9e8e4c5ed4`.
- **D103:** `ck_locations_terminal_fields` sallii `loading_docks = 0` (kenttä pysyy pakollisena). Lomakkeen vihje kertoo, ettei laiturittomaan terminaaliin ohjata umpikaappia.
- **D104:** `ck_trucks_low_fifth_wheel_tractor` ja `ck_trucks_drawbar_hitch_rigid` poistettu; `ck_trucks_fifth_wheel` tarkistaa enää sijainnin auton pituuden sisällä kummallekin tyypille. `validate_truck` ei enää sido kytkentävarusteita tyyppiin. Lomake näyttää kaikki varusteet, tyypin perustapaus ensin.
- **Downgrade** pysähtyy, jos laiturittomia terminaaleja tai erikoisautoja on olemassa.
- **Vaiheeseen 5 (Plan Check), kirjattu:** D105 (purku laiturittomassa terminaalissa: sivupurku trukilla, perälauta tai siirrettävä lastaussilta, muuten BLOCKED; puuttuva tieto OPEN) ja D107 (thermo laiturittomassa kylmäterminaalissa: RISK). Perälautaorderien terminaaliflow (D25) ohjataan vain terminaaliin, jossa purku onnistuu.
- **Yhdistelmät (D61):** `validate_combination_structure` päättelee rakenteen kytkentävarusteista, ei autotyypistä: puoliperävaunu suoraan auton perässä vaatii vetopöydän, täys- ja keskiakseliperävaunu sekä dolly vetokoukun. Vaiheeseen 5: lakiluokka (esim. kuorma-auto + puoliperävaunu on rakenteeltaan puoliperävaunuyhdistelmä) luokitellaan kytkentätavan mukaan D90:n rajoja verrattaessa; määritelmä tarkistetaan EUR-Lexistä ennen toteutusta.

### Terminaalin trukki ja siirrettävä lastaussilta (D106)
Tonin päätös 3.12.2026, revisio `1812f9ba9c10`.
- `forklift_available` sallitaan nyt myös terminaaleille (ennen vain asiakkaan toimipaikat, D93), uusi `mobile_ramp_available` vain terminaaleille. NULL = ei tiedossa.
- Terminaalin lomakkeella valinnat Kyllä / Ei / Ei tiedossa, koska tuntematon on Plan Checkissä OPEN eikä "ei".
- Demoterminaaleilla trukki on ja siirrettävää siltaa ei ole (kiinteät laiturit). Seed lisää tiedot vain uusille riveille, joten vanha kehityskanta päivitetään käsin tai luodaan uudelleen.
- Downgrade poistaa sillan sarakkeen ja tyhjentää terminaalien trukkitiedon (vanha CHECK sallii trukin vain asiakkaan toimipaikoille). Tietoinen poikkeama D103/D104-revision käytännöstä (pysähtyy): tieto on täydentävää eikä sen menetys riko muita rivejä, ja pysähtyminen estäisi downgraden aina demodatan kanssa.

### Rekisterien muokkaus, osa 2a: kuormatilat (D39, D60, D75, D76, D108)
Tonin hyväksymä 3.12.2026, revisio `d5958f658952` (sidontavarusteet).
- **API:** `GET`/`POST`/`PATCH /load-units`; `GET /register-options` antaa myös kiinteän korin autovaihtoehdot (aktiiviset kuorma-autot, tieto onko autolla jo kori). Tyyppiä (traileri / kiinteä kori) ei voi muuttaa luonnin jälkeen.
- **Säännöt:** yhden rivin säännöt domainista (`validate_load_unit`, `validate_model_code`, `validate_partition`, `validate_securing`). Kiinteä kori: aktiivinen saman kuljetusliikkeen kuorma-auto, yksi kori per auto (`truck_has_body`, `truck_inactive`, `fixed_body_host`). Väliseinä seuraa mallikoodia (FD); takaosan enimmäisosuus vain FD:lle.
- **Kylmärakenne (D76):** jokaisella lämpökorilla on kone (3.12.2026). Uusi lämpökori luodaan koneen, sisäyksiköiden ja vyöhykkeiden kanssa (ilman koodia, FB, FS: yksi keulassa; FD: keula ja perä, lohkot aina erikseen säädettäviä). Muokkaus voi muuttaa koneen nimen, voimanlähteen, sähkökytkettävyyden ja vyöhykkeiden lämpötila-alueet, mutta ei rakennetta: lämpömallin tai lämpökorin vaihto antaa 409 `thermo_structure` (arkistoi ja lisää uudelleen). Vanha lämpökori ilman konetta saa sen muokkauksessa.
- **Sidonta (D108):** sidontapisteet, kestävyys (daN), lastaustuet, kitkamatot, sidontaliinat (määrä, LC daN); tyhjä = ei tiedossa.
- **Lomake:** osiot Perustiedot, Mitat ja painot, Varusteet, Kuorman sidonta, Kylmäkone ja vyöhykkeet, Väliseinä (FD), Omistus. Perälauta kaikille kuormatiloille (D113), nostokyky näkyy perälaudan kanssa (D111).
- **Tarkistukset (ff-logistiikka 3.12.2026):** FD:llä EUR-lavapaikat pakolliset ja vähintään yksi väliseinän paikka oltava mahdollinen (`validate_partition_usable`); oven korkeus ≤ sisäkorkeus, ulkomitat ≥ sisämitat (`validate_cargo_space`).
- **Osa 2b (myöhemmin):** kelpoisuusjaksot (ATP, katsastus, kylmäkonehuolto; D67, D70), vyöhykkeiden lavapaikat lavatyypeittäin, **HCT-yhdistelmän takakytkentä (D61)** puoliperävaunulle. Ehdotuksia: oviaukon leveys, kaksikerroslastaus, ripustuskiskot, megan alempi etuosa, kelakourun pituus, ro-ro-merikiinnityspisteet (varmistettava).
- **Tonin vastaukset 3.12.2026** (kirjattu D24, D25, D56, D61, D76, D108, D111–D113): lämpökorilla aina kone; vetoaisa sisältyy ulkopituuteen; sidontaliinat kirjataan; perälaudan nostokyky ja haarukkavaunu kirjataan; perälauta sallittu kaikille kuormatiloille (D113); kylmäkone kytkettävissä sähköön; FD:n lohkot aina erikseen säädettävät; D24 → D110.

### Kuormatilan lisätiedot (D76, D108, D111, D113)
Revisio `cd1e85922756`.
- Kuormatila: sidontaliinat (määrä, LC daN), perälaudan nostokyky (kg, vain perälaudalla), haarukkavaunu. `ck_load_units_semi_trailer_no_tail_lift` poistettu (D113).
- Kylmäkone: `plug_in_capable`; olemassa olevat sähkö- ja hybridikoneet merkitty kytkettäviksi, dieselit ei tiedossa.
- Lämpökori vaatii aina koneen; vanha lämpökori ilman konetta saa sen muokkauksessa. FD:n lohkot tallentuvat aina erikseen säädettäviksi muokattaessa tai luotaessa; olemassa olevia rivejä migraatio ei muuta (demon FD:t ovat jo erikseen säädettäviä).
- Sähkökytkettävyyden oletus: sähkö- ja hybridikoneet ovat kytkettäviä (hybridi = dieselkone sähköisellä varakäytöllä), dieselkoneiden tieto puuttuu kunnes kirjataan.
- Downgrade pysähtyy, jos puoliperävaunulla on perälauta.
- **Katselmointikorjaukset:** uuden kylmärakenteen vyöhykkeet seuraavat mallia (koodittomalla yksi, 422); sähkökonetta ei voi merkitä kytkemättömäksi; perälaudan poisto tyhjentää nostokyvyn; vanha lämpökori ilman konetta saa lomakkeella tyhjät vyöhykkeet täytettäviksi; ulkopituuden vihje: täys- ja keskiakseliperävaunulla vetoaisa mukaan.
- **Revisio `a8a8f66f0125`:** liinan esikiristysvoima STF (`lashing_strap_stf_dan`, valinnainen, > 0); yläraja 10 000 daN on vain API-validointia.
- **Tonin vastaukset 3.12.2026 (ennen Plan Checkiä):** D110 tarkennettu (7.5.4-luokat ilman varotoimea BLOCKED, luokkaa 1 ei kuljeteta); vetokoukun sijaintia ei kirjata, lautalla kokonainen yksikkö 17 m (D61); liinan STF kirjataan (D108, revisio `a8a8f66f0125`); laivalla aina sähkökytkentä (D76); perälaudat pystyyn nousevia (D111); enintään 2 lämpövyöhykettä (D76).
- **Myöhemmäksi (ff-backend):** perälaudan tarkastusjaksot, kun perälauta poistetaan (osa 2b).

### Turvaparkkien karttahaku, osa 1 (D114, Ehdotus) · haara `feat/parking-search`
Tonin hyväksymä rajaus 3.12.2026: ensin haku (vain luku), omat arviot (`parking_reviews`) omana PR:nään. Ei skeemamuutosta.
- **Domain (`domain/parkings.py`):** sertifikaattitasojen järjestys, voimassaolo jokaisena pysähdyksen päivänä (peräkkäiset jaksot kattavat yhdessä, heikoin taso ratkaisee), suodattimet tuloksella kyllä / ei / tuntematon (varma "ei" voittaa tuntemattoman), linnuntie (haversine) ja hakulaatikko.
- **API (kaikki roolit):** `GET /parkings` (sertifikaatti EU SSPA tai TAPA PSR vähintään taso, kumpi tahansa riittää; palvelut; pistokkeet ja paikat vähintään; trailerin jättö, ADR, varattavissa; maa; pysähdys `on`–`on_until`, enintään 14 päivää, oletus tänään paikan aikavyöhykkeellä; etäisyys pisteestä säteellä, lähin ensin) ja `GET /parkings/{id}` (osoite, aukiolo ja koko sertifikaattihistoria). `unknown_count` kertoo, montako paikkaa jäi pois tiedon puuttuessa; etäisyyshaussa paikka ilman koordinaatteja on tuntematon. Hinta omassa valuutassaan. Maan riskitaso D95:n mukaan (raportit ja maan laajuiset riskialueet, korkeampi voittaa); alue- ja tietaso myöhemmin.
- **Näkymä "Turvaparkit" (liikenteen suunnittelu):** suodattimet, "Hae kartan keskipisteestä" valitulla säteellä, Leaflet-kartta ja korttilista rinnakkain; tabletilla ja puhelimella välilehdet Lista / Kartta ja valittu paikka kartan alla (D81). Paikka ilman koordinaatteja vain listassa merkinnällä "Sijainti puuttuu" (D101). Karttatiilet OpenStreetMapista, `VITE_MAP_TILE_URL` vaihtaa palvelimen.
- **Demodata:** 12 uutta keksittyä turvaparkkia käytäville (Hamina, Södertälje, Malmö, Kaunas, Poznań, Stryków, Kamen, Venlo, Antwerpen, Lyon, La Jonquera, Verona): kaikki sertifikaattitasot, vain vanhentunut sertifikaatti (Kaunas), vartiointi ilman sertifikaattia (Malmö), puuttuvia tietoja (Stryków, Verona) ja Verona ilman koordinaatteja.
- **Myöhemmin:** osa 2 omat arviot; palvelut ja varattavuus voivat olla "ei tiedossa" (nyt tyhjä lista ja `false` tarkoittavat "ei"; vaatii revision, ff-logistiikka 3.12.2026); paikan suurin yhdistelmän pituus (täysperä ja HCT eivät mahdu 16,5 m:n paikalle; D61, D112), Tonin päätettäväksi; haku tripiltä legin päivillä ja reitin käytävältä (2C); aukiolo pysähdyksen aikana; yöhinnan valuuttamuunnos (2B-3d); alueen ISO 3166-2 -koodi riskitasoa varten.

### 2B-täydennys: osapuolten lisätiedot (D122, D123, D125) · tulossa
Tehdään ennen 2C-1:tä, koska orderit viittaavat yhteyshenkilöihin ja asiakkaan luottorajaan.
- **Asiakasprofiili (D122):** uudet sarakkeet ovat tyhjiä sallivia (olemassa olevat rivit); `customers`: käyntiosoite `street`, `postal_code`, `city` (katu keksitty, D68); laskutusosoite `billing_*` (tyhjä = käyntiosoite); `payment_terms_days`, `credit_limit_cents`, `vat_id` (ALV-tunnus; `business_id` on kansallinen yritystunnus), `eori`, `note_internal`, `note_documents` (D121); uusi taulu `customer_references`
- **Yhteyshenkilöt (D123):** uusi taulu `contacts` (kohde tasan yksi: asiakas, kuljetusliike tai paikka; rooli, kieli, enintään yksi ensisijainen per kohde ja rooli, arkistointi); `carriers` ja `locations`: `note_internal`, `note_documents` (D121)
- **Kuljettajan yhteystiedot (D123):** `drivers`: `phone`, `email`, `instruction_language`
- **Kuljetusliikkeen tunnukset (D125):** `carriers.vat_id`; oman kuljetusliikkeen rivi lukee `business_id`:n ja `vat_id`:n asiakasriviltä (D73), ei kahteen kertaan: nykyinen CHECK `ck_carriers_own_link` pitää jo `business_id`:n tyhjänä omalla rivillä, ja sama ehto laajennetaan `vat_id`:hen (uusi revisio; `domain.parties` lukee tunnukset asiakasriviltä)
- **Vakuutukset (D125):** uusi jaksotaulu `carrier_insurances` (`document_id` lisätään 2C-3:ssa, kun `documents` on olemassa); olemassa olevan sarakkeen `carriers.liability_insurance_valid_until` arvot siirretään liability-riveiksi ja sarake poistetaan samassa migraatiossa (malli ja `seed_demo_data` päivitetään)
- **Kauttakulkupiste ja rajanylityspaikka (D64, D96, tarkennus 5.12.2026):** termi "gateway" poistuu ja rajanylityksen sarakkeet nimetään samassa migraatiossa:
  - `routing_preferences`: sarakkeet `gateway_location_id` → `via_point_id` ja `gateway_location_type` → `via_point_type`; rajoitteiden ja indeksien nimet `fk_routing_preferences_gateway` → `fk_routing_preferences_via_point`, `ix_routing_preferences_gateway_location_id` → `ix_routing_preferences_via_point_id`; CHECK `ck_routing_preferences_legs` pitää nimensä, ja vain sen sarakeviittaukset muuttuvat
  - koodi: `db/models.py`, `domain/routing.py` (`has_gateway` → `has_via_point`, `validate_gateway_on_route` → `validate_via_point_on_route`, virheviestit ja docstringit), `scripts/seed_demo_data.py` (`gateway`-kentät, -muuttujat, kommentit ja docstringit → `via_point`), testit `test_domain_routing.py`, `test_routing_db.py` ja `test_seed_demo_data.py`; API-tyypit generoidaan uudelleen, jos kenttä näkyy API:ssa
  - valmis revisio `6b0acbaf3f8c` jää ennalleen (sääntö 2); nimenmuutos tehdään uudessa revisiossa
  - HTTP-virhe "Bad gateway" (502) frontendin testissä on tekninen termi eikä muutu
  - **Rajanylityspaikka (hyväksytty 5.12.2026, Toni):** rajanylityksen sarakkeet nimetään samassa migraatiossa, jotta `via_point_*` (satama tai rautatieterminaali) ja rajanylitys eivät sekoitu:
    - `routing_preferences`: `via_location_id` → `crossing_location_id`, `via_location_type` → `crossing_location_type`; `fk_routing_preferences_via` → `fk_routing_preferences_crossing`, `ix_routing_preferences_via_location_id` → `ix_routing_preferences_crossing_location_id`; CHECK `ck_routing_preferences_legs` pitää nimensä, ja vain sen sarakeviittaukset muuttuvat
    - koodi: `db/models.py`, `domain/routing.py` (`has_via` → `has_crossing` ja docstringit; virheviesti "a border crossing" on jo kunnossa eikä muutu), `scripts/seed_demo_data.py` (`_RoutingSpec.via` ja `via`-parametri → `crossing`), testit `test_domain_routing.py`, `test_routing_db.py` ja `test_seed_demo_data.py`; API-tyypit generoidaan uudelleen, jos kenttä näkyy API:ssa
- **Domain:** `domain/credit.py` puhtaana laskentafunktiona (käytettävissä oleva luotto johdetaan); luottorajaesto (D117) ja kytkentä ordereihin ja laskuihin tehdään 2C-2:ssa, kun `orders` ja `holds` ovat olemassa; `domain/insurance.py` (Plan Check -säännöt)
- Demodata: yhteyshenkilöt, asiakasprofiilit ja vakuutukset keksittyinä (sääntö 5, `*.example.com`)
- **Testit:** oman kuljetusliikkeen tunnukset tulevat asiakasriviltä ja omalla rivillä `vat_id` on tyhjä (CHECK), yksi ensisijainen yhteyshenkilö per kohde ja rooli, kohde tasan yksi (CHECK), käytettävissä olevan luoton laskenta, rahtivakuutus vanhentunut ajon aikana → BLOCKED, puuttuu → OPEN, vanhenee 30 päivän sisällä → huomio, vastuuvakuutus vanhentunut → RISK ja puuttuva ei tuota tulosta, vakuutusjaksot eivät mene päällekkäin, migraatio siirtää vastuuvakuutuksen voimassaolon
- **Valmis kun:** taulut ja sarakkeet ovat kannassa, vastuuvakuutus on yhdessä paikassa ja demodata siemennetään idempotentisti

### 2C Kuorma ja keikka · tulossa
- Kuorma: `orders` (tyypit D54, kuormatyyppi D37, tavaralaji D56; noudolle ja toimitukselle pakolliset Earliest ja Latest suosituksena, toimitukselle aikatyyppi, joka kertoo ikkunan sitovat rajat, D80- ja D82-tarkennus 4.12.2026: `domain/time_types.py` päivitetty), `order_lines`, `dangerous_goods`, `temperature_requirements`
- Keikka: `jobs`, `round_trips` (D86), `trips`, `nodes`, `legs` ja `leg_trips` (D55), `order_nodes`, `line_bookings`, `handling_events`, `deviations`, `seals`
- Resurssit ja ajoaika: `duty_events`, `resource_reservations`, `trailer_positions`
- Kylmä, tulli ja dokumentit: `sensors`, `trip_compartment_settings`, `temperature_readings`, `temperature_alarms`,
  `customs_declarations`, `customs_items` (D58), `customs_events`, `documents`
- Kulut ja lavasaldot: `service_codes`, `costs`, `cost_allocations`, `invoices`, `invoice_lines`, `pallet_ledger` (D59)
- Toteumatauluissa vain lisäys, `source` ja `reversal_of_id` (sääntö 9)
- Poikkeusluvat (D85): `exemption_permits` (maa, rajoitus tai rajoitustyyppi, ajoneuvo tai trippi, lupanumero, voimassaolojakso D67, liitedokumentti)
- Noden aikaikkuna = orderin vaatimus; varattu aika ja varausnumero `node_appointments`-taulussa (D82-tarkennus, D120)
- **Rajanylitys legillä (D92):** valinnainen "kautta"-rajanylityspaikka legille tai Node, kun rajalla on tullipysähdys (D48), jotta Plan Check voi käyttää rajan tilaa
- **Avoimet ennen 2C:tä (ff-logistiikka 19.11.2026, D80):** ~~orderin ajan muutoshistoria täsmällisyys-KPI:tä varten~~ (ratkaistu: `audit_log`, D129); aukioloajat viikonpäivittäin ja poikkeuspäivät `locations`-tauluun; jaetussa orderissa (D22) ajat molempiin osiin
- **2C-2: kuljettajaohje ja kuljetustilaus (D97–D99):**
  - **Lauttaosuus (D97):** lähtö (lautta/juna) päättyy satamaan, kärry jää irtoperänä, satama → purku → terminaali on oma Jobinsa, jossa vetäjä vaihtuu (alihankinta). Satamasolmun aikakentän nimi on "Noudettavissa alkaen" (lähdön saapumisaika), ei "Depart latest"
  - **Korjaustila (D97):** tripin versio ja korjaustilan sarakkeet; vahvistettu tai lähetetty trippi lukittu, "Aloita korjaus" → "Päätä korjaus" nostaa versiota ja kysyy muutosilmoituksesta
  - **Solmukentät (D99):** pysäköintipaikka, noudettavissa alkaen, lämpökone päälle, asetuslämpö ja lastauksen maksimilämpö `Numeric(4,1)`, purun aikaikkuna ja aikatyyppi (D80), ennakkoilmoitus, paluupaikka
  - **Lähetysloki (D99):** `instruction_dispatches`
  - **Kotimaan veloitus (D98):** Jobin kotimaan km legeistä → `domain.carrier_rates.price_jobs`; `jobs`-tauluun spotin sovittu hinta `*_cents` ja sopimuksen lukittu km-hinta ja minimi (avauspäivän jakso); avaaminen estetään `opening_blockers`-tuloksella; puuttuva hinnasto varoituksena
- **Tietomallin tarkennukset ennen 2C:tä (D116–D120, D80-, D82- ja D97-tarkennus; hyväksytty 4.12.2026):**
  - **2C-1 orderit:** `orders`: `created_by`, `updated_by`, `updated_at` (D116); noudolle ja toimitukselle Earliest ja Latest pakollisina suosituksina, toimitukselle aikatyyppi, joka kertoo ikkunan sitovat rajat (FIX: Earliest ja Latest samana päivänä, molemmat päiviä tai molemmilla kellonaika; Termin: Latestissa kellonaika; ei erillistä aikakenttää) CHECK-ehtoina `domain/time_types.py`:n mukaan; toimitusikkunan muutos käynnissä olevalla keikalla sallittu ja auditoitu (D82-tarkennus 5.12.2026, D116); `customers`: toimituksen oletusaikatyyppi (D80-tarkennus)
  - **2C-2 tripit:** `trips` ja `jobs`: audit-sarakkeet (D116); `handling_events`: lähde `derived` ja `derived_from_ids` (D118); uudet taulut `holds` (kohteena myös `customers`; `invoice_id` 2C-3:ssa, D117), `trip_responsibilities` (D119) ja `node_appointments` (D120); `locations.booking_required` on jo olemassa, ei uutta saraketta (D120); `opening_blockers` tarkistaa toteutusestot (D117); trippiversioon `edit_level` ja korjaustila D97-tarkennuksen mukaan
  - **2C-3 kulut:** `costs`, `invoices` ja `documents`: audit-sarakkeet (D116); `holds.invoice_id` (D117)
  - **Domain:** `domain/document_flow.py`, `domain/holds.py` (estojen vaikutus ja periytyminen, vapautusoikeudet), `domain/responsibility.py` (ota, palauta, ota toiselta), `domain/trip_edit.py` (tason 1 sallitut muutokset), `domain/appointments.py` (varaus, siirto, Plan Check -säännöt), johdettujen tapahtumien sääntö `domain/handling.py`:ssä; `domain/time_types.py` päivitetty (Termin = vain takaraja, Earliest ja Latest suosituksia, aikatyyppi vain toimituksella; FIX-myöhästyminen samana päivänä RISK, eri päivä BLOCKED, 5.12.2026)
  - **Testit:** estot jokaiselle tilasiirtymälle (sallittu / 409 `hold_planning`, `hold_execution`, `hold_invoicing`), asiakkaan eston periytyminen, vapautusoikeudet rooleittain (planner / admin / viewer 403), johdetun tapahtuman synty ja peruutus, vastuujaksot (yksi avoin, ota toiselta, palautus, sulkeminen ja peruminen), kevyt muokkaus vs. resurssimuutos (409 `correction_required`), korjaus ei muuta toteutunutta, aikavarauksen siirto säilyttää historian, `booking_required` ilman varausta → OPEN / RISK, aikatyypit D82-taulukon mukaan (FIX: myöhästyminen samana päivänä RISK, eri päivä BLOCKED, purkuajan siirto käynnissä olevalla keikalla; Termin: aikainen saapuminen OK, myöhästyminen ja 30 min marginaali RISK; ETA; Sovittava OPEN), dokumenttipuu D65-skenaarion datalla
- **Tietomallin tarkennukset ennen 2C-1:tä (D121–D129; hyväksytty 5.12.2026):**
  - **2C-1 orderit:** `temperature_requirements`: asetuslämpötila (valinnainen), min, max (alue tai yksipuolinen raja) ja aikatoleranssi (orderin ainoa lämpötilavaatimus, ei `orders`-sarakkeita, D121); `orders`: ilmoitettu arvo ja valuutta, muistiinpanot `note_internal`, `note_carrier`, `note_freight_exchange` (D121); `payer_customer_id` ja `contact_id` (D123); `source`, `quote_valid_until` ja tilat Tarjous, Tarjottu, Vastaanotettu ja Hylätty (D124)
  - **2C-2 tripit:** `holds`-kohteeksi `carrier_id` ja kategoriaksi `insurance` (D125); luottorajan ylitys → järjestelmän asettama luottorajaesto (D122, D117); uusi taulu `audit_log` (D129)
  - **2C-3:** `carrier_insurances.document_id` (D125); `documents.type`-luettelo (aiempi ja uusi yhdistettynä) ja käsittelytila `processing_status`, `processed_by`, `processed_at` (D127)
  - **Ei toimipisteitä v1:ssä (D126):** ei `branches`-taulua eikä `branch_id`-sarakkeita
  - **Domain:** `domain/order_states.py` (tarjous- ja vastaanottopolku), `domain/audit.py` (muutosloki), korkean riskin kuorman luettelo ja arvoraja (D121)
  - **Testit:** `temperature_requirements`-rivin CHECK (min ≤ max, kun molemmat annettu; annettu asetus rajojen sisällä; pelkkä alue ja yksipuolinen raja sallittu; kaikki kolme tyhjänä hylätään), korkean riskin kuorma + yöpyminen muualla kuin sertifioidulla turvaparkilla → RISK, tarjous ei näy suunnittelussa eikä vie kapasiteettia, hylkäys vaatii syyn, hyväksyntä siirtää tilaan Avoin, luottorajan ylitys → ehdotettu esto, kuljetusliikkeen esto → 409 `hold_planning`, muutosloki samassa transaktiossa, lokia ei voi muokata eikä poistaa, dokumenttityypin CHECK
  - **Ratkaistu 5.12.2026 (Toni):** lämpötilavaatimus vain `temperature_requirements`-taulussa (D121); `carriers.vat_id`, ja oma kuljetusliike lukee tunnukset asiakasriviltä (D122, D125); vastuuvakuutus vanhentunut → RISK, puuttuu → ei tarkistusta (D125); väriryhmät Tarjous, Tarjottu ja Vastaanotettu → Avoin, Hylätty → Peruttu (D51); kaluston CO₂-luokka jaksoina `equipment_qualifications`-taulussa (D128)
- **Avoimet ennen 2C:tä (ff-logistiikka 5.12.2026, D80-, D82- ja D120-tarkennukset; Tonin päätettäväksi):**
  - Kesäajan siirrossa puuttuva kellonaika pitää hylätä jo orderia tallennettaessa (paikan aikavyöhyke), ei vasta Plan Checkissä: validointifunktio 2C-1:ssä
  - Aikavaraus (D120) ja orderin aika: varattu ikkuna määrää käsittelyn alun (`planned_handling` = myöhäisin saapuminen ja varauksen alku), jolloin Termin vertaa varauksen alkua + käsittelyaikaa; onko saapuminen ennen varattua ikkunaa RISK vai OK ja odotus; varoitus, jos varaus päättyy Termin-ajan jälkeen tai osuu FIX-ajan ulkopuolelle; varaustarkistuksen pakollisuus (D77)
  - Jaettu Node (D71): orderikohtainen käsittelyaika `order_nodes`-tauluun, jotta jokaisen orderin purun alku ja valmistuminen lasketaan järjestyksen mukaan
  - Toimitus terminaalin kautta: tarkistus kohdistuu orderin purkupaikan UNLOAD-Nodeen; suunnittelematon FIX- tai Termin-toimitus on pakollinen OPEN
  - Toimitusikkunan ja aikatyypin ajan johdonmukaisuus (esim. FIX ikkunan ulkopuolella, toimituksen Latest ennen noudon Earliestiä) varoituksena; ikkuna voi esitäyttyä aikatyypin ajasta
  - Termin-myöhästymisen RISK: kuittaus perustelulla ja tieto vastaanottajalle ilmoittamisesta (täsmällisyys-KPI)
  - FIX kellonajalla: ~~saapumiselle marginaali-RISK?~~ Ratkaistu 5.12.2026 (D82): FIX:llä ei marginaalia, myöhästyminen samana päivänä RISK, eri päivä BLOCKED. Avoinna: FIX-päivän odotusaika on alaraja, kunnes aukioloajat yhdistetään (saapuminen ennen FIX-päivää on BLOCKED, D82). Vaihe 6: odotusaika-automaatti veloittaa asiakkaan aiheuttaman odotuksen laskennan alusta purun alkuun (laskennan alku aikatyypeittäin alla); purun alku CMR-merkinnästä tai FEC:stä arvioituna (purettu − normaali purkuaika), vapaa purkuaika asiakkaan sopimuksen mukaan; näyttönä kuljettajan CMR-merkintä (odotus alku–loppu) tai FEC-kuittaukset (paikalla, purettu); FEC:ssä kaksi kuittausta (paikalla, purettu), ei purun alkua; veloitettava odotus = purettu-kuittaus − sitova aika − normaali purkuaika (sopimuksen vapaa purkuaika tai Noden käsittelyaika), CMR-merkintä ensisijainen (D82); myöhässä saapuneelle autolle (paikalla-kuittaus sitovan ajan jälkeen) ei veloiteta odotusta (Toni 5.12.2026); asiakkaan sopimuksen asetukset: vapaa purkuaika, laskutusjakso (alkava jakso ylöspäin, oletus 15 min), minimiveloitus (oletus 0) ja odotuksen tuntihinta; liian aikaisesta saapumisesta johtuva odotus tilastoidaan mutta ei laskuteta (D82, Toni 5.12.2026). Laskennan alku aikatyypeittäin: FIX Latest, Termin Termin-aika, ETA max(paikalla, Earliest), Sovittava sovitun aikavarauksen alku (D120); ei veloitusta, jos myöhässä tai Sovittavalla ei kirjattua aikaa
  - Termin päivällä ilman kellonaikaa ("viimeistään perjantaina"): käyttöliittymä esitäyttää vastaanottajan sulkemisajan, kun aukioloajat ovat olemassa
  - Toimipaikkakohtainen oletusaikatyyppi asiakkaan oletuksen ohittajana; noudon poikkeama suositusikkunasta tietona ehdotuksissa
- **Valmis kun:** D65:n skenaario (Jyväskylä–Vantaa–Lübeck) voidaan kirjata kantaan riveinä, ja liput täsmäävät alirivien kanssa

### Tilakoneet (R3, D50, D53) · tulossa
- Order-, Trip- ja Job-ketjut puhtaina domain-moduuleina; Trip alkaa tilasta Luonnos (D53)
- Peruttu kaikissa ketjuissa D50:n ehdoin; kielletty siirtymä palauttaa 409:n
- Order-ketjun alkuun tarjous- ja vastaanottopolku (D124): Tarjous → Tarjottu → hyväksyntä (siirtymä tilaan Avoin) tai Hylätty; Vastaanotettu → hyväksyntä tai Hylätty; Hylätty on oma päätetila erillään Perutusta, ja hylkäys vaatii syyn
- **Valmis kun:** jokainen sallittu ja kielletty siirtymä on testattu

### Tilatokenit (D51) · tulossa
- Tilat väriryhmiksi CSS-muuttujina molempiin teemoihin, Trip Luonnos ryhmään Avoin (D53); Order Tarjous, Tarjottu ja Vastaanotettu ryhmään Avoin ja Hylätty ryhmään Peruttu (D51-tarkennus, D124)
- Teeman esikatselu väriryhmien mukaan

### Demodata · jatkuu alavaiheittain
- Molempien projektien demodata yhdistettynä, "Demo"-säännöt (sääntö 5, D68), FleetFlow'n ristiriitainen JOB-001-data korjattuna

## Järjestys

2A → tietomalli v1 → 2B-1 → 2B-2 → 2B-3a → 2B-3b → 2B-3c-1 → **2B-3e** → **rekisterinäkymät** (API ja listanäkymät vetoautoille, kuormatiloille ja terminaaleille, mobiili D81) → **turvaparkkien karttahaku ja omat arviot** (D114) → **2B-täydennys** (D122, D123, D125) → **2C-1** orderit → **2C-2** tripit, Nodet, legit, Jobit ja lauttavaraus → **2C-3** kulut → vaiheen 4 D65-demo (Tonin hyväksymä järjestys 24.11.2026). 2B-3c-2, 2B-3c-3 ja 2B-3d tehdään silloin, kun 2C tarvitsee niitä; D128 (käyttövoima ja päästöluokka) tehdään ennen 2B-3d:tä. Tilakoneet voidaan tehdä 2C:n rinnalla, tilatokenit milloin tahansa.

## Vaiheen 2 valmis-kriteerit
- `alembic upgrade head` tyhjään kantaan luo kaikki luvun 3 taulut, ja CI on vihreä
- Tilakoneet ja domain-enumien synkronointitestit menevät läpi
- Demodata siemennetään idempotentisti, ja D65:n skenaarion lähtötiedot ovat olemassa
- ff-auditor tarkistaa koko tietomallin ennen vaihetta 3
