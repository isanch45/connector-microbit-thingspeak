# Protocol de la 5.1.5 beta

## Compatibilitat
El connector manté CSV de 1–8 valors numèrics, amb etiqueta inicial opcional
(per exemple HORT,23,157,623). Es poden indicar camps esperats amb el botó Camps.
Els valors negatius, decimals amb punt i notació científica són admesos.
No s'envien camps buits, NaN, infinits ni línies parcials.

## Trama protegida opcional
Format: `@COS*CCCC\r\n`, on COS és el CSV exacte (amb o sense etiqueta)
i CCCC són quatre dígits hexadecimals del CRC-16/CCITT-FALSE:
polinomi 0x1021, inicial 0xFFFF, sense reflexió ni XOR final, sobre bytes UTF-8
del COS exclusivament. Vector de prova estàndard 123456789: 29B1.
Cal emetre tota la trama en una única operació i acabar amb LF.
Activa l'opció Exigir checksum del botó Camps només quan la micro:bit emeti
aquest format. Sense aquesta opció, el connector també admet CSV antic.
El CRC detecta errors accidentals, no és una garantia criptogràfica.

Exemple MakeCode (cos ASCII amb valors numèrics):

```typescript
function crc16(s: string): number {
    let crc = 65535
    for (let i = 0; i < s.length; i++) {
        crc ^= s.charCodeAt(i) << 8
        for (let j = 0; j < 8; j++) {
            if (crc & 32768) {
                crc = ((crc << 1) ^ 4129) & 65535
            } else {
                crc = (crc << 1) & 65535
            }
        }
    }
    return crc
}
function enviaProtegit(csv: string) {
    let digits = "0123456789ABCDEF"
    let c = crc16(csv)
    let hex = ""
    for (let j = 12; j >= 0; j -= 4) {
        hex += digits.charAt((c >> j) & 15)
    }
    serial.writeString("@" + csv + "*" + hex + "\r\n")
}
```

L'exemple MakeCode s'ha documentat però no s'ha compilat en una micro:bit.
Els tests de Python sí que verifiquen el parser i el checksum.
Desconnecta WebUSB abans de llegir el port COM amb el connector.
