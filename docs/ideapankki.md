# Ideapankki

Kaikki ideat ja toiveet kirjataan tänne. Mitään ei poisteta: hylätty idea jää näkyviin syineen, jotta sitä ei
käsitellä uudelleen ja jotta sen voi myöhemmin herättää. Idea ei ole päätös. Vain päätösrekisteri (`suunnitelma.md` luku 2) on.

**Tilat:** Uusi · Seulottu · Vaiheeseen X · Hyväksytty (Dxx) · Toteutettu · Ei toteuteta

**Käsittely:**
1. Kirjaa heti, älä aloita. Keskeneräinen työ jatkuu.
2. Seulo: onko asia jo päätetty, viekö se kohti seuraavaa välitavoitetta, ja onko se pieni lisäys vai uusi kokonaisuus? Ehdota paikkaa.
3. Toni päättää viikkokatsauksessa, ei innostuksen hetkellä.
4. Poikkeus: tietomallia muuttava idea käsitellään heti, koska taulujen muuttaminen myöhemmin on kallista.
5. Jos idea ohittaa sovitun järjestyksen, sano se ääneen.

Merkintä **D115** tarkoittaa, että idea kuuluu yhteiseen käyttöliittymäpäätökseen (tiekartta, luku 4), ja **Tekoäly**, että se
kuuluu tekoälykokonaisuuden päätökseen. Seuraava vapaa numero: **I119**.

| # | Idea | Tila | Paikka tai perustelu |
|---|---|---|---|
| I1 | Tripillä laskettu aika sinisellä, sovittu tai kiinnitetty mustalla | Seulottu | Vaihe 4, D115; lähtö-Nodeilla jo D144 |
| I2 | Tallennetut näkymät ja yhteenvetorivi (kpl, t, LDM, m³), myös seurannassa ja "Omat tripit" (D119) | Seulottu | Vaihe 4, D115 |
| I3 | Tuplaklikkaus tripillä avaa tripin tiedot | Seulottu | Vaihe 4, D115 |
| I4 | Tripin Asetukset-välilehti: "tilaa vapaana", pidä orderin ajat | Seulottu | Vaihe 4, D115 |
| I5 | Tripsuunnittelun paneelijako, raahaus, pikavalikko, Fix & ohjeista, "+" Nodejen väliin, Kumoa, Laske uudelleen ja Tulosta | Seulottu | Vaihe 4, D115 |
| I6 | Lautan closing-laskuri, ja varaamaton lähtö alle 24 h = RISK | Hyväksytty (D147) | 2C-2b |
| I7 | Ohjepohjat myös puolaksi ja liettuaksi | Seulottu | Vaihe 6 |
| I8 | Tilausagentti: sähköposti, vapaa teksti tai liite → orderiluonnos → ihminen vahvistaa | Uusi | Tekoäly |
| I9 | "Hae sopivat" -ehdotuksiin selitys syineen | Seulottu | Vaihe 7 |
| I10 | Kuljetusliikkeen tilitys ja ostolaskun täsmäytys kululajeittain, mitätöinti hyvityslaskulla | Seulottu | Vaihe 6 |
| I11 | Lisien ja sanktioiden tunnistus tilityksessä | Seulottu | Vaihe 6 |
| I12 | Talousagentti: ostolaskujen esitarkistus | Uusi | Vaiheen 6 jälkeen |
| I13 | Asiakkaan seurantalinkki ja ETA-viesti | Seulottu | Vaihe 6B |
| I14 | Kuljetusliikkeiden järjestys orderilla (hinta, suorituskyky, prioriteetti), ihminen valitsee | Uusi | Vaihe 7 |
| I15 | CO₂ per ajo: laskettu ja raportoitu erikseen, jakoperuste näkyvissä, kuormattu ja tyhjä eriteltynä | Seulottu | Vaiheet 6 ja 9 |
| I16 | Mitä jos -skenaariot ja optimoinnin selitys | Seulottu | Vaihe 7 |
| I17 | Kuljetusliikkeiden toteutusanalyysi: toimitustäsmällisyys, viivästyssyyt, käyttöaste, kuljetusaika ja laskujen täsmällisyys | Seulottu | Vaihe 6 |
| I18 | Sama käyttäjä, eri kalustonäkymät (thermo ja pressu) | Uusi | Vaihe 8 |
| I19 | Kelirikko ja siltojen painorajat rajapinnasta | Vaiheeseen 5+ | Integraationa, ei käsin syötettynä |
| I20 | Kuljettajan mobiilinäkymä: POD-kuva, kuittaus ja poikkeamakuvat | Seulottu | Vaihe 6B (D81) |
| I21 | Kuormien suunnittelu kartalla raahaamalla | Uusi | Myöhemmin, työläs |
| I22 | Oikea GPS-seuranta ja reittihistoria | Ei toteuteta | Vaatisi telematiikan; demossa simuloitu (D30) |
| I23 | Asiakasportaali | Ei toteuteta | Korvattu tilausagentilla (I8) |
| I24 | Muut kuljetusmuodot (lento, kontti, last mile) | Ei toteuteta | Rajaus: tie, lautta ja juna |
| I25 | Aikajanan palkkien väri toiminnon ja tilan mukaan | Seulottu | Vaihe 4, D115 |
| I26 | Täyttöastepalkki order- ja trippilistan riville | Seulottu | Vaihe 4, D115 |
| I27 | Roolikohtainen aloitussivu: pikalinkit ja tunnuslukukortit | Seulottu | Vaihe 6 |
| I28 | Kuljetusliikkeiden sopimushankinta: tarjouspyyntö, kapasiteetti, osuus ja simulaatiot | Uusi | Vaihe 7+, laajentaa I14:ää |
| I29 | Kustannusanalyysi: viikko, kulkumuoto, kululaji, kuljetusliike, maa ja laskutusestot | Seulottu | Vaihe 6 |
| I30 | Luonnollisen kielen kysely dataan, merkintä "tehty tekoälyllä, tarkista" | Uusi | Tekoäly; toteutus vaiheen 6 jälkeen |
| I31 | Orderin rivihierarkia: lähetys → lava → laatikko → tuote | Seulottu | Pääosin katettu `order_lines`-taululla ja D91:llä |
| I32 | Dokumenttiketju puuna | Hyväksytty (D116) | |
| I33 | Suunnittelu-, toteutus- ja laskutusesto | Hyväksytty (D117) | |
| I34 | Kartalla suunnittelemattomat orderit suorina viivoina, suunnitellut reittinä | Seulottu | Vaihe 4, D101 ja D115 |
| I35 | Massamuutos usealle valitulle orderille tai tripille | Seulottu | Vaihe 4 tai 5, D115 |
| I36 | Seurannan esitystapa: tilamerkit, pysähdyskortit, toteutunut reitti yhtenäisenä ja suunniteltu katkoviivana | Seulottu | Vaiheet 4 ja 6B, D115 |
| I37 | Tapahtuman lähde ja johdetut tapahtumat | Hyväksytty (D118) | |
| I38 | Hinnastot portaittain, hinnaston elinkaari, taulukkotuonti ja -vienti | Seulottu | **Tietomalli:** päätettävä ennen vaihetta 3 |
| I39 | Hinnan laskentaloki jokaiselle hintariville | Seulottu | Vaiheet 3 ja 6, laajentaa D98:aa |
| I40 | Keskusteleva suunnittelu: komento vapaana tekstinä, agentti ehdottaa Plan Checkin kautta, ihminen tallentaa | Uusi | Tekoäly; toteutus vaihe 7 |
| I41 | Tripin vastuuhenkilö: ota, palauta tai ota toiselta | Hyväksytty (D119) | |
| I42 | Piilota valmis trippi seurannasta ennen sulkemista, palautettavissa | Seulottu | Vaihe 4 tai 6B, D115 |
| I43 | Lauttaraportti lähdöittäin: kaikki yksiköt varustamolle ja satamaan | Seulottu | Vaihe 6 |
| I44 | Palauta seurannasta suunnitteluun | Hyväksytty (D97) | Sama kuin Aloita korjaus (taso 2) |
| I45 | Aikavaraus Nodelle | Hyväksytty (D120) | |
| I46 | Telematiikka-adapteri: sijainti, ajoaika ja vikakoodit yhdestä rajapinnasta; demossa simulaattori | Seulottu | Vaihe 6B, D30 |
| I47 | Priorisoitu poikkeamajono: kiireellisin ensin, syy näkyvissä; sääntöpohjainen | Seulottu | Vaiheet 5 ja 6B, D100 |
| I48 | MCP-palvelin: tekoälytyökalut lukevat orderit, tripit ja Plan Checkin (vain luku) | Uusi | Tekoäly |
| I49 | Kalustoviasta huolto-orderin ehdotus | Seulottu | Vaihe 6B+, vaatii I20:n tai I46:n |
| I50 | Kuljettajien ajotapa- ja turvallisuuspisteet | Ei toteuteta | Kalustonhallintaa, ei TMS:ää |
| I51 | Rahtipörssijulkaisu kuormattomalle orderille tai vapaalle kalustolle | Uusi | Vaihe 7+, demossa simuloitu |
| I52 | Vahinko- ja reklamaatiokäsittely: summa, vastuu, tila, takaisinperintä ja liitteet | Seulottu | Vaihe 6, D117 |
| I53 | Kuljettajan puhelin sijaintilähteenä | Seulottu | Vaihe 6B, osa I46:ta |
| I54 | Kirjanpitovienti | Seulottu | Vaihe 6, ei omaa kirjanpitoa |
| I55 | Operatiivinen ajotila tripin rinnalla: odottaa, lastaa, aikataulussa, myöhässä, purkaa tai rikki | Seulottu | Vaihe 4 tai 6B, johdetaan tapahtumista (D118) |
| I56 | Lämpötilan ala- ja yläraja ja aikatoleranssi orderilla | Hyväksytty (D121) | |
| I57 | Tavaran ilmoitettu arvo ja korkean riskin tavaralaji | Hyväksytty (D121) | |
| I58 | Muistiinpanojen näkyvyys | Hyväksytty (D121) | |
| I59 | Kuljetusliikkeen hyväksyntä ja vakuutuksen voimassaolo esteenä ajojärjestelylle | Seulottu | Vaihe 5, D125 |
| I60 | Dieselin hintaindeksi polttoainelisän pohjaksi, spot-hintaindeksi vertailuun | Seulottu | Vaiheet 6 ja 7 |
| I61 | "Seurattava"-merkintä tripille | Seulottu | D115 |
| I62 | Orderipohjat toistuville keikoille | Seulottu | Vaihe 4 |
| I63 | Asiakasprofiilin laajennus: laskutusosoite, maksuehto, luottoraja ja tunnukset | Hyväksytty (D122) | Kieli ja valuutta vaihe 6 |
| I64 | Tarjous ja vastaanotettu tilaus orderin elinkaaren alkuun | Hyväksytty (D124) | Hinta: `ehdotukset/tarjouslaskenta.md` |
| I65 | Paikan vaatimukset: takalaitanostin, sisäänkanto, soita ennen | Seulottu | Lisättävissä myöhemmin; aikavaraus jo D120 |
| I66 | Yhteinen yhteyshenkilömalli asiakkaalle, kuljetusliikkeelle ja paikalle | Hyväksytty (D123) | |
| I67 | Kuljetusliikkeen esto, vakuutukset ja profiili | Hyväksytty (D125) | |
| I68 | Odotusaikalisän ehdotus toteutuneista ajoista | Seulottu | Vaihe 3, D118 ja D120 |
| I69 | Myynti- ja ostoreskontran ikäjakauma | Seulottu | Vaihe 6 |
| I70 | Kuljettajien palkanmaksu | Ei toteuteta | Palkanlaskentaa, ei TMS:ää |
| I71 | Tavoitekate ja varoitus, kun kate jää alle | Seulottu | Vaihe 6, D42 |
| I72 | Toimipisteet | Hyväksytty (D126) | v1 ilman toimipisteitä; osastot D141 |
| I73 | Dokumenttityypit ja käsittelytila | Hyväksytty (D127) | Sähköinen allekirjoitus myöhemmin |
| I74 | Kaluston perustiedot, käyttövoima ja päästöluokka | Hyväksytty (D128) | Ennen 2B-3d:tä |
| I75 | Huoltohistoria, km-lukema ja huoltovälin muistutus | Seulottu | Vaihe 6B, historia huolto-ordereista (D54) |
| I76 | Kaluston omistus, leasing tai vuokra | Seulottu | Vaihe 6 |
| I77 | Kuljettajan yhteystiedot ja kieli | Hyväksytty (D123) | |
| I78 | Vakioyhdistelmä: kuljettaja, vetäjä ja kuormatila oletukseksi | Seulottu | Vaihe 4 |
| I79 | Rekisterien massatuonti taulukosta esikatselulla | Seulottu | Vaihe 8 |
| I80 | Kuljettajan liikennerikkomus- ja sakkoloki | Ei toteuteta | Arkaluonteista henkilötietoa |
| I81 | Laskutettava km erikseen ajetusta ja tyhjä-km | Seulottu | Vaiheet 3 ja 6, D133 |
| I82 | Asiakkaan dokumentissa vain sen omat pysähdykset, kuljetusliikkeen dokumentissa kaikki | Seulottu | D99 ja vaihe 6 |
| I83 | Enimmäisostohinta myyntihinnasta ja tavoitekatteesta | Seulottu | Vaiheet 6 ja 7, laajentaa I71:tä |
| I84 | Kenttätason muutosloki | Hyväksytty (D129) | |
| I85 | BI-kokonaisuus: ensin talous ja round trip, sitten kalusto. Azure vain, jos käyttö on ilmaista; muuten PostgreSQL ja Power BI Desktop | Seulottu | Vaihe 6, oma päätös ennen sitä |
| I86 | BI-tietomalli tähtimallina: faktat Order-, Trip-, Leg- ja Node-tasolla, jaettu kulu omana faktanaan | Seulottu | Vaihe 6, D132–D134 |
| I87 | BI:n datan laadunvarmistus ja täsmäytystestit | Seulottu | Vaiheet 6 ja 8 |
| I88 | Lautta- ja reittivaihtoehtojen vertailu: kulu, km, tietullit, aika ja CO₂e | Seulottu | Vaiheet 6 ja 7 |
| I89 | Vuosivaikutuksen laskuri: paluukuorman rahtitulo − lisäkulut, ei "vältetyt km × €/km", koska tyhjät km muuttuvat kuormatuiksi | Seulottu | Vaihe 6 |
| I90 | Julkaisupaketti: esittelyvideo, verkkodemo, arkkitehtuurikuvaus ja testausraportti | Seulottu | Kevyt vaiheen 4 jälkeen, täysi vaihe 8 |
| I91 | Demon paluulegi: ensin tyhjä paluu, sitten suunnittelija valitsee paluukuorman ja kate lasketaan (D134) | Seulottu | Vaihe 4 |
| I92–I95 | Varattu BI-ehdotukselle: tunnuslukujen luettelo, Analytiikka-osio, raporttien rakentaja ja synteettinen historia | Uusi | Päätetään I85:n yhteydessä |
| I96 | Rekisterivälilehden nimi "Kuormatilat" kömpelö; vaihtoehto "Kärryt ja korit" | Seulottu | D115; pidetään toistaiseksi |
| I97 | Teemojen kontrasti WCAG AA -tasolle | Toteutettu | PR #66 |
| I98 | Yläpalkin asennusvihje lyhyemmäksi | Seulottu | D115 |
| I99 | Maksaja osuuskohtaisesti toimitusehdon paikan mukaan | Seulottu | Vaihe 6, D140 |
| I100 | Sovittu reittihinta kolmantena hintatapana, merkintä sisältyvistä lisistä ja tila "odottaa summaa" | Seulottu | Vaihe 3 I38:n kanssa, laskutus vaihe 6 |
| I101 | "Ei laskuteta" ja syy orderille, linkki alkuperäiseen; kulut kirjautuvat silti | Seulottu | Vaihe 6 |
| I102 | "Vastaa viimeistään" vastaanotetulle tilaukselle ja tarjouspyynnölle, muistutus | Seulottu | D124 |
| I103 | Päivävalitsin: viikko maanantaista, viikkonumerot ja maiden pyhäpäivät | Seulottu | Vaihe 4, D115 |
| I104 | Useampi laskutusosoite asiakkaalle | Seulottu | Vaihe 6 |
| I105 | Paikan aukioloajat ehdotuksena nouto- ja toimitusikkunaan | Seulottu | Tiekartan luku 3, rivi 5 |
| I106 | ADR:n merikuljetustiedot: leimahduspiste, tekninen nimi, netto ja brutto | Seulottu | Vaatimukset ensin säädöstekstistä (D46) |
| I107 | Suunnittelulistan luettavuus: puuttuva tieto viivana, summan kattavuus, lämpötila omana sarakkeena, myöhässä olevat ylimpänä | Vaiheeseen 2C-2b | Ohut osa; täysi vaihe 4 |
| I108 | Kuorma thermossa ilman lämpötilavaatimusta: ohjeessa "ei lämpötilavaatimusta", ei estoa | Hyväksytty (D99) | 2C-2c |
| I109 | Ilmoitus, kun tripille kytketyn orderin aika tai määrä muuttuu | Vaiheeseen 2C-2b | |
| I110 | Perälauta erikseen noudolle ja toimitukselle; "ilmoita ennen toimitusta" | Toteutettu | 2C-2a-2, D151 |
| I111 | Monistuksen nopeutus: kysytään vain muuttuvat tiedot | Toteutettu | PR #79; useampi kopio kerralla myöhemmin |
| I112 | Lauttapolttoainelisän taulukko: summa tai prosentti, voimassaolo ja laskentaperuste näkyvissä | Uusi | Vaihe 3 |
| I113 | Lauttavarauksen lisätiedot: väliaikainen rekisteri, kooste varustamolle ja "odottaa vahvistusta" | Seulottu | Vasta tarpeesta, D147 riittää v1:ssä |
| I114 | Leveiden kollien lavametrit, kun kollit eivät mahdu rinnakkain | Seulottu | Viimeistään D91:n yhteydessä |
| I115 | Palvelutuote orderille erillään osastosta, ohjaa hinnastoa ja raportointia | Uusi | Vaihe 3, I38 ja I100 |
| I116 | Yhteyshenkilölle omat roolit päivystykselle ja reklamaatioille | Seulottu | Vasta tarpeesta, I52 |
| I117 | Varoitus, kun aikavaraus on voimassa, mutta Node ei ole enää millään tripillä (kuten lautan varoitus 5) | Uusi | 2C-2b, D120, D147 |
| I118 | Omat tripit -näkymään merkintä "annettu sinulle", kun toinen suunnittelija antaa tripin vastuun | Uusi | 2C-2b, D119 |
