---
description: Ota tiekartan seuraava työ — lue lähteet, tee suunnitelma, odota Tonin hyväksyntää, toteuta ja vie PR:ksi. Ei yhdistä mainiin.
argument-hint: "[valinnainen: tietty työ, esim. '2C-2b' tai 'I105', tai lisäohje]"
---

Tee FleetFreight TMS:n seuraava työ alusta PR:ään. Lisäohje: $ARGUMENTS

Noudata `CLAUDE.md`:tä. Toni tekee tässä vain kaksi asiaa: hyväksyy suunnitelman ja yhdistää PR:n.
Älä pyydä häntä kopioimaan tai liittämään mitään, vaan hae tiedot reposta.

## 1. Lähtötilanne
- `git status`: jos on commitoimattomia muutoksia, pysähdy ja kysy.
- `git fetch origin` ja lue `docs/tiekartta.md` haarasta `origin/main`.
- Hae avoimet PR:t (`gh pr list`, pilvessä `gh api repos/Vode72/fleetfreight-tms/pulls`).

## 2. Valitse työ
- Oletus on luvun 3 ylin rivi, jonka tila ei ole Tehty. Jos Toni nimesi työn, tee se. Jos se ohittaa järjestyksen, sano se yhdellä lauseella.
- Rivi, jonka PR on jo yhdistetty, on tehty, vaikka taulukko olisi jäljessä. Korjaa taulukko tässä PR:ssä.
- Jos ylimmän rivin PR on auki: jos seuraava työ tarvitsee sitä, pysähdy ja pyydä Tonia yhdistämään se. Muuten siirry seuraavaan riviin.
- Jos työ vaatii päätöksen, joka on luvussa 4, ota se mukaan kohdan 4 kysymyksiin.

## 3. Lue lähteet
- Rivin D-päätökset, `docs/vaihe-2.md` tai muu vaiheen dokumentti, rivin ideat `docs/ideapankki.md`:stä ja nykyinen koodi.
- Uusi toimialuelogiikka: `ff-logistiikka` tarkistaa mallin ennen suunnitelman esittämistä.

## 4. Suunnitelma, sitten pysähdy
Esitä yhdessä viestissä, puhelimella luettavassa muodossa:
1. **Mitä valmistuu** ja mitä jää pois
2. **Muutokset:** tietokanta, domain, API ja käyttöliittymä
3. **Kysymykset** kaikki kerralla numeroituina, jokaisessa suositus. Kysy vain, mitä lähteet eivät ratkaise.
4. **PR:t:** oletus yksi kokonainen ominaisuus per PR. Jaa vain, jos osat voi katselmoida ja yhdistää erikseen.

Lopeta riviin: **"Hyväksytkö suunnitelman? OK = suositukset käyvät."** Älä muuta tiedostoja ennen vastausta.

## 5. Toteuta
- Oma haara `origin/main`ista. Pilvi-istunnossa käytä istunnon omaa haaraa.
- Kirjaa Tonin päätökset päätösrekisteriin. Tarkista seuraava vapaa D-numero `origin/main`ista ja avoimista PR:istä.
- Koodi ja testit. Isot osat `ff-backend`ille ja `ff-frontend`ille.
- Jos eteen tulee asia, joka muuttaisi hyväksyttyä suunnitelmaa tai päätöstä, pysähdy ja kysy. Muut pienet valinnat tee itse ja kirjaa PR-kuvaukseen.
- Uudet ideat `docs/ideapankki.md`:hen, ei toteutukseen.

## 6. Päivitä dokumentit samassa PR:ssä
- `docs/tiekartta.md`: rivi tilaan Tehty, luvut 2 ja 4 tarvittaessa. Jos työ jakautuu useaan PR:ään, jäljellä oleva osa jää omaksi rivikseen.
- `docs/vaihe-2.md` ja `docs/suunnitelma.md` luku 5 tehdyltä osalta.

## 7. PR
- Commitoi ja noudata komentoa `/toimita` (`.claude/commands/toimita.md`) alusta loppuun. Ei yhdistämistä mainiin.
- Raportin loppuun yksi rivi: mikä on tiekartan seuraava työ tämän jälkeen.
