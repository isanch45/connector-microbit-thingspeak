# Connector micro:bit → ThingSpeak

![Captura real de Connector Microbit-ThingSpeak-Serial v5.1.4](docs/captura_real.png)

Aplicació Windows que connecta una BBC micro:bit per USB/sèrie amb ThingSpeak. Detecta automàticament el port, desa la Write API Key localment, envia fins a vuit camps de sensors i mostra l'estat i els detalls de la comunicació.

> **Estat del codi:** reconstrucció funcional de la versió 5.1.4 a partir del bytecode CPython 3.12 de l'EXE original. El fitxer Python original no s'ha recuperat literalment i el binari resultant no es considera idèntic al distribuït. Vegeu [la traçabilitat tècnica](docs/RECONSTRUCCIO.md).

## Versió 5.1.7 beta — prova prèvia a la distribució

- Identificació per USB VID/PID 0D28:0204 (controlador Microsoft o Mbed).
- Reconnexió automàtica quan es perd el port; cerca cada dos segons.
- Avís quan el port està connectat però no rep dades durant 45 segons.
- Després de transferir el programa a MakeCode, obre el menú de descàrrega i prem **Desconnecta**. Mantén el cable USB connectat. WebUSB i el port sèrie poden consumir el mateix búfer de DAPLink.
- Només es publiquen línies completes acabades en LF, amb 1–8 camps numèrics finits; es descarten trames malmeses, massa llargues i UTF-8 incorrecte.
- Botó **Camps**: fixa opcionalment el nombre de camps esperats sense exigir checksum.
- Es descarta la primera línia després d'obrir el port per evitar començar a mitja trama. L'interval mínim d'enviament es manté.
- El CSV antic continua funcionant, però una pèrdua de dígits que doni un CSV numèric vàlid no és detectable sense checksum. El connector accepta també el format protegit antic si la placa ja l'emet, però no l'exigeix mai. Consulta [protocol CSV](docs/PROTOCOL_515.md).

**Beta:** executable de prova reconstruït, no substitueix automàticament el distribuït. Cal validar maquinari, reconnectar físicament i confirmar lectures reals abans de publicar una versió estable. No s'ha recuperat el logotip institucional original.

### Pausa per programar

Prem Pausa i espera que l’estat indiqui Pausat. Aparella i programa amb MakeCode; després desconnecta WebUSB i prem Reprèn.

### Emparellament per noms (5.1.7)
Amb serial.writeValue("Temperatura", valor) i serial.writeValue("Humitat", valor),
el connector detecta els noms. Obre Camps, selecciona Per noms i assigna cada
sensor a un Field 1–8. Els canvis es desen automàticament. S'envia un conjunt
quan tots els noms assignats tenen una lectura nova (màxim 120 s d'antiguitat).
El mode Per comes continua sent el predeterminat.
[Guia WebUSB](https://isanch45.github.io/microbit-thingspeak-pwa/guia-webusb.html).

## Funcionalitat

- Connexió automàtica al port USB/COM de la micro:bit, a 115200 bauds.
- Enviament HTTPS a l'API de ThingSpeak amb un interval mínim de 15 segons.
- Missatges separats per comes: **23,157,623** envia tres camps. **HORT,23,157,623** ignora l'etiqueta inicial i envia també tres camps.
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
