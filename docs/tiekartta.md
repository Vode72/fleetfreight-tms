# Tiekartta

Päivitetty 26.12.2026 · Hyväksyy: Toni (product owner)

Missä ollaan, mitä tehdään seuraavaksi ja mikä odottaa päätöstä. Komento `/seuraava` lukee tämän tiedoston,
joten järjestystä muutetaan vain täällä. Ideat ovat tiedostossa `ideapankki.md`.

---

## 1. Lähteet ja roolit

**Lähteiden järjestys (ylempi voittaa):**
1. `suunnitelma.md`: päätösrekisteri (luku 2), tietomalli (luku 3) ja vaiheiden sisältö (luku 5)
2. `vaihe-2.md`, `lastaussuunnittelu.md` ja `analyysi/`: vaiheiden tarkennukset
3. Tämä tiekartta: työjärjestys ja tila
4. `ehdotukset/` ja `ideapankki.md`: ei hyväksyttyä sisältöä, ennen kuin sillä on D-numero

Keskustelu ei ole lähde. Päätös on voimassa vasta, kun se on päätösrekisterissä.

| Rooli | Kuka | Tehtävä |
|---|---|---|
| Product owner | Toni | Päättää sisällön ja järjestyksen, hyväksyy suunnitelmat ja D-päätökset, yhdistää PR:t |
| Suunnittelu | Claude (chat) | Kirjaa ideat, päätökset ja ehdotukset repoon omana docs-PR:nä |
| Toteutus | Claude Code ja ff-agentit | `/seuraava`: suunnitelma → hyväksyntä → koodi → `/toimita` → PR |

---

## 2. Tilanne

| Vaihe | Sisältö | Tila |
|---|---|---|
| 0 | Päätökset ja vanhojen projektien jäädytys | Lähes valmis: README-linkit ja KONTEKSTI-merkintä avoinna |
| 1 | Runko | Valmis |
| 2 | Tietomalli | **Käynnissä:** rekisterit, 2C-1 orderit ja 2C-2a-1–2 trippien runko ja tapahtumat valmiit, seuraavaksi 2C-2a-3 |
| 3 | Siirrettävät moduulit (raha, lisähintamoottori, automaatit) | Ei aloitettu |
| 4 | Läpimenevä polku, ensimmäinen demottava versio (D65) | Ei aloitettu · **tavoite kevät 2027** |
| 5 | Toteutettavuus (Plan Check) | Ei aloitettu |
| 6 | Hinnoittelu, kate, dokumentit ja raportit | Ei aloitettu |
| 6B | Live-seuranta (simuloitu) | Ei aloitettu |
| 7 | Ehdotukset (heuristiikka) | Ei aloitettu |
| 8 | Tuotantovalmius ja julkinen demo | Ei aloitettu |
| 9 | Optimointi | Ei aloitettu |

---

## 3. Seuraavat työt

Ylin rivi, jonka tila ei ole Tehty, on seuraava työ. Tilat: Jonossa · Työn alla · PR auki · Tehty.

| # | Työ | Lähteet | Tila |
|---|---|---|---|
| 1 | Tilaajan ensisijainen yhteyshenkilö valmiiksi orderille ja lautan tarkennukset dokumentteihin | D147, D149, D150 | Tehty (#82) |
| 2a | **2C-2a-1** Runko: tripit, round tripit, Jobit, Nodet ja legit, tilaketjut, ajotyypit ja km, orderin tila tripeistä | D13, D55, D71, D78, D133, D134, D146, D151 | Tehty |
| 2b | **2C-2a-2** Tapahtumat, vastuuhenkilö, aikavaraukset, estot tripille ja Jobille, Noden ohjekentät, perälauta noudolle ja toimitukselle, "ilmoita ennen toimitusta", kutsumanimi | D82, D99, D117–D120, D151, I110; `vaihe-2.md` | Tehty |
| 2b+ | **2C-2a-2:n täydennys** Varauksen siirto niin, että vanha pysyy voimassa; pysäköintipaikka ja lämpökentät kärryittäin ja lohkoittain; vastuun antaminen toiselle | D71, D77, D99, D119, D120 | Tehty |
| 2c | **2C-2a-3** Korjaustila ja tripin versiot, vetäjän ja kärryn ketju kiinnityksineen, Kuljetuksessa-orderin muokkausrajat, orderin jako | D22, D97, D138, D144, D151; `vaihe-2.md` | Jonossa |
| 2d | **2C-2a-4** Lautta tripillä: varaukset, uusi closing, sataman noutoviive, viisi varoitusta, lokin kohteet | D97, D147, D152; `vaihe-2.md` | Jonossa |
| 3 | **2C-2b** API ja ohut trippinäkymä: tripilista, orderin ja vetäjän kytkentä painikkeella, Nodet, korjaus, varoitukset, valinta kun käynnissä olevan tripin ainoa order perutaan | D50, D54, D97, D100, D144, D147, I6, I107, I109 | Jonossa |
| 4 | **2C-2c** Ohjeistus: ajo-ohje, kuljetustilaus (PDF), lähetysikkuna ja lähetysloki | D98, D99, D145, D146, I108 | Jonossa |
| 5 | Paikan aukioloajat ja asiakkaan viitteet (viimeistään ennen vaihetta 4) | D122, I105 | Jonossa |
| 6 | **2C-3** Kulut, taloudellinen sulkeminen ja no show -kulun ehdotus; 2B-3c-3 ja 2B-3d, kun 2C-3 tarvitsee niitä | D57, D127, D132, D147 | Jonossa |
| 7 | Vaihe 2:n loput: tilakoneet, tilatokenit, demodata ja ff-auditorin tarkistus | D50, D51, D53; `vaihe-2.md` | Jonossa |
| 8 | Vaihe 3, sitten vaihe 4 | `suunnitelma.md` luku 5 | Jonossa |

- **2C-2a:n suunnitelma on hyväksytty kaikille neljälle PR:lle (Toni 25.12.2026).** Kun edellinen osa on yhdistetty,
  `/seuraava` jatkaa suoraan seuraavaan osaan ilman uutta suunnitelman hyväksyntää. Pysähdytään vain, jos suunnitelma
  tai päätös muuttuu.
- **D128** (käyttövoima ja päästöluokka) tehdään ennen 2B-3d:tä (tietullit).
- **Turvaparkkien omat arviot** (D114 osa 2) on siirretty myöhemmäksi.
- Ohut näkymä tehdään heti tietomallin perään, jotta mallin virheet löytyvät ajoissa.
- Uudet ideat menevät ideapankkiin, kunnes 2C on valmis.

---

## 4. Odottaa Tonin päätöstä

| # | Asia | Milloin tarvitaan |
|---|---|---|
| D71, D99 | Siirretäänkö myös sähköön kytkentä, sinetöinti ja live / drop kärryittäin (ff-logistiikan suositus: kyllä; nyt koko Nodella, joten ei näy, kumpi kärry kytketään) | Ennen 2C-2b:tä |
| D120 | Varauksen perumiselle syykoodi (siirretty, paikka perui, paikka hylkäsi, ei enää tarvita) vapaan tekstin lisäksi (ff-logistiikan suositus: kyllä; näkyy, kenestä odotus tai myöhästyminen johtuu) | Ennen 2C-2b:tä |
| D120 | Riittääkö yksi vahvistettu varaus per Node, vai voiko yhdistelmän kahdella kärryllä olla omat laituriajat (suositus v1: yksi riittää; kaksi aikaa = kaksi peräkkäistä Nodea) | Ennen 2C-2b:tä |
| D102 | Peruutusmaksun laskutus | Ennen tilakoneita |
| D101 | Karttanäkymä Ordereille ja Tripeille | Ennen vaihetta 4 |
| D115 | Käyttöliittymätarkennukset yhtenä päätöksenä (ideapankin D115-merkinnät) | Ennen vaihetta 4 |
| I8, I30, I40, I48 | Tekoälykokonaisuus yhtenä päätöksenä | Ennen vaihetta 4 |
| I38 | Hinnastojen portaat ja julkaisutila | Ennen vaihetta 3 |
| `ehdotukset/tarjouslaskenta.md` | Tarjouslaskenta ja spot-hinta | Ennen vaihetta 3 |
| `ehdotukset/seurantapalkki.md` | Seurantapalkki ja "Ei etene" -hälytys | Ennen vaihetta 4 |
| D112 | Kaupunkien raskaan liikenteen rajoitusalueet | Ennen vaihetta 5 |
| D114 | Turvaparkkien haku ja omat arviot (osa 1 tehty) | Ei kiirettä |
| D91 | Lastaussuunnittelu 2D ja 3D | Vaiheen 4 jälkeen |
| D21, D34, D35 | Oletukset: ei kaksimiehitystä, oletuskieli englanti, `react-router` | Vahvistetaan sopivassa välissä |

---

## 5. Ylläpito

- **Työ valmistuu:** sama PR merkitsee rivin tilaksi Tehty (luku 3) ja päivittää tarvittaessa luvun 2. Tehdyt rivit
  poistetaan, kun koko alavaihe on valmis. Historia säilyy gitissä.
- **Päätös syntyy:** se kirjataan päätösrekisteriin ja poistetaan luvusta 4 samassa PR:ssä.
- **Uusi idea:** ideapankkiin, ei suoraan työn alle.
- **D- ja I-numero:** seuraava vapaa tarkistetaan `main`-haarasta ja avoimista PR:istä juuri ennen kirjausta.
- **Yksi toteutusistunto kerrallaan.** Docs-PR voi olla auki samaan aikaan, jos se ei koske samoja tiedostoja.
- Ei Gantt-kaavioita eikä tuntiarvioita.
