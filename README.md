# Connector micro:bit → ThingSpeak

![Captura real de Connector Microbit-ThingSpeak-Serial v5.1.4](docs/captura_real.png)

Aplicació Windows que connecta una BBC micro:bit per USB/sèrie amb ThingSpeak. Detecta automàticament el port, desa la Write API Key localment, envia fins a vuit camps de sensors i mostra l'estat i els detalls de la comunicació.

> **Estat del codi:** reconstrucció funcional de la versió 5.1.4 a partir del bytecode CPython 3.12 de l'EXE original. El fitxer Python original no s'ha recuperat literalment i el binari resultant no es considera idèntic al distribuït. Vegeu [la traçabilitat tècnica](docs/RECONSTRUCCIO.md).

## Versió 5.1.12 NOMS beta

Edició exclusiva per a lectures amb nom (serial.writeValue). No envia CSV.
Obre **Emparellament de camps** i assigna cada sensor detectat a Field 1–8.
Els canvis es desen automàticament en una configuració independent de la 5.1.7.
Només cal la Write API Key. El primer cop s'envia un estat sense valors de sensors
per identificar el canal; es desa l'ID verificat i s'obtenen els noms públics dels camps.
No es repeteix l'enviament d'estat si ja s'ha identificat el canal amb la clau actual.
Es manté l'interval mínim de 15 s després de l'intent. Els canals privats poden continuar
usant Field 1–8. Si falla la identificació, es pot reintentar amb Reinicia pont.
Manté pausa/reprèn, detecció USB, reconnexió i verificació d'entrada de ThingSpeak.
La versió 5.1.7 continua disponible per a CSV.
Beta reconstruïda sense el logotip institucional original; pendent de prova física.

## Funcionalitat

- Connexió automàtica al port USB/COM de la micro:bit, a 115200 bauds.
- Enviament HTTPS a l'API de ThingSpeak amb un interval mínim de 15 segons.
- Missatges per noms: **Temperatura:23**, **Humitat:50**, etc. Envia els camps assignats amb lectures noves disponibles, sense esperar tots els sensors. Els camps que falten s'ometen, no es reutilitzen lectures enviades. El panell en directe mostra els sensors pendents, rebuts i enviats.
- Configuració a AppData amb compatibilitat amb fitxer portable i amb configuracions antigues.
- Botons **Reinicia pont**, **Canvia API Key**, **Debug**, **Quant a** i **Surt**.

![Arquitectura de la comunicació](docs/arquitectura.svg)

**Important:** no és una connexió Wi-Fi directa de la micro:bit. La placa es connecta per USB a Windows, i l'ordinador envia els valors a Internet.

## Instal·lació i ús

1. Crea un canal a [ThingSpeak](https://thingspeak.mathworks.com/) i activa els camps necessaris.
2. Copia la **Write API Key** del canal, no la Read API Key.
3. Programa la micro:bit amb els exemples de la carpeta [examples](examples/). Pots connectar la placa receptora per USB, i una emissora per ràdio.
4. Executa l'aplicació. La primera vegada et demanarà la Write API Key.
5. Obre el canal ThingSpeak i comprova les entrades. Per als diagnòstics, prem **Debug**.

Consulta la [Guia d'ús pas a pas](docs/GUIA_US.md), la [Presentació d'ús](docs/PRESENTACIO_US.md) i la [presentació PowerPoint editable (8 diapositives)](docs/Presentacio_us_Connector_microbit_ThingSpeak.pptx).

## Executar des dels fonts

Requereix Windows 10/11 i Python 3.12.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python microbit_thingspeak_gateway.py
~~~

Per construir un EXE independent:

~~~cmd
build_windows.bat
~~~

La compilació es documenta a [Compilació](docs/COMPILACIO.md). El flux de GitHub Actions genera un EXE **sense signar**; per a SignPath cal una revisió pròpia i construir des d'un commit públic verificat.

## Privacitat

La Write API Key s'emmagatzema en un fitxer JSON **sense xifrar** dins de:

~~~text
%APPDATA%\Microbit-ThingSpeak-Gateway\config.json
~~~

No comparteixis aquest fitxer, no el pugis a GitHub i regenera la clau si ha estat divulgada. El programa només envia les dades al servidor oficial https://api.thingspeak.com/update.json.

## Continguts

| Element | Propòsit |
| --- | --- |
| microbit_thingspeak_gateway.py | Aplicació reconstruïda a partir de la 5.1.4 |
| examples/ | MicroPython per a emissora i receptora |
| docs/GUIA_US.md | Manual detallat per a l'aula |
| docs/PRESENTACIO_US.md | Guió de presentació i demostració |
| docs/arquitectura.svg | Diagrama del flux de sensors |
| docs/RECONSTRUCCIO.md | Procedència i límits de la reconstrucció |
| tests/ | Proves automatitzades sense maquinari |
| .github/workflows/build-windows.yml | Compilació Windows sense signatura |

## Llicència i reconeixements

- **Codi:** EUPL 1.2, d'acord amb la informació que apareix a l'EXE original. Text oficial a [LICENSE](LICENSE).
- **Desenvolupament indicat a l'EXE:** Ignasi Sánchez Rodríguez, projecte Estació Meteorològica en Xarxa, programa Mentoria 4.0.
- **Copyright indicat a l'EXE:** © 2026 Generalitat de Catalunya · Departament d’Educació i Formació Professional.
- Els materials educatius històrics indiquen **CC BY-NC-SA 4.0**.
- Aquest connector és un projecte independent, sense afiliació ni aval de la Micro:bit Educational Foundation, MathWorks o Microsoft.
- El logotip institucional incrustat al binari històric no es publica en aquest repositori. S'hi utilitza una icona alternativa pròpia.

El repositori **no garanteix equivalència binària ni verificació amb maquinari real**. Cal validar qualsevol nova versió abans de redistribuir-la. Consultes i contribucions: [CONTRIBUTING.md](CONTRIBUTING.md) i [SECURITY.md](SECURITY.md).

### Canals privats

A Emparellament de camps, obre Canal privat / ID manual. Pots indicar l’ID del canal i la Read API Key opcional per recuperar els noms privats. Es desen localment; no es publiquen. La Write API Key determina el canal d’escriptura i es verifica que coincideixi amb l’ID manual.

### Freqüència de MakeCode automàtica

La freqüència depèn del programa de la micro:bit. El connector aprèn l'interval de cada sensor després de tres lectures en una mateixa connexió. Mentre aprèn, no marca una espera com a error. Mostra l'hora de l'última lectura i la següent estimada. Una lectura és endarrerida si supera el 150% de l'interval après (mínim 45 s). En reconnectar o reiniciar, es torna a aprendre; no cal configurar l'interval dues vegades. L'interval mínim de ThingSpeak i la caducitat de les lectures pendents no canvien. No hi ha cap petició addicional a Internet.
