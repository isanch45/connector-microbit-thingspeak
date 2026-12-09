"""Tests unitaris sense micro:bit ni Internet: verificació de la reconstrucció."""
import json
import binascii
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import microbit_thingspeak_gateway as gateway


class GatewayTests(unittest.TestCase):
    def test_detect_microbit_port(self):
        ports = [
            SimpleNamespace(
                description="USB Serial Device",
                manufacturer="Generic",
                product="Generic Serial",
                hwid="USB\\VID_ABCD",
                device="COM2",
            ),
            SimpleNamespace(
                description="BBC micro:bit",
                manufacturer="Micro:bit Foundation",
                product="CMSIS-DAP",
                hwid="USB\\VID_0D28",
                device="COM7",
            ),
        ]
        with patch.object(gateway.list_ports, "comports", return_value=ports):
            self.assertEqual(gateway.find_microbit_port(), "COM7")

    def test_unrelated_single_port_is_not_selected(self):
        p = SimpleNamespace(
            description="Another device",
            manufacturer="?",
            product="?",
            hwid="?",
            device="COM5",
        )
        with patch.object(gateway.list_ports, "comports", return_value=[p]):
            self.assertIsNone(gateway.find_microbit_port())

    def test_no_serial_devices(self):
        with patch.object(gateway.list_ports, "comports", return_value=[]):
            self.assertIsNone(gateway.find_microbit_port())

    def test_generic_microsoft_driver(self):
        p = SimpleNamespace(device="COM3", description="Dispositivo serie USB",
                            manufacturer="Microsoft", vid=0x0D28, pid=0x0204)
        other = SimpleNamespace(device="COM2", description="mbed unrelated",
                                vid=0x1234, pid=0x5678)
        with patch.object(gateway.list_ports, "comports", return_value=[other, p]):
            self.assertEqual(gateway.find_microbit_port(), "COM3")

    def test_hardware_id_fallback(self):
        for hwid in ("USB VID:PID=0D28:0204 SER=XYZ", "USB\\VID_0D28&PID_0204"):
            p = SimpleNamespace(device="COM9", hwid=hwid)
            with patch.object(gateway.list_ports, "comports", return_value=[p]):
                self.assertEqual(gateway.find_microbit_port(), "COM9")

    def test_csv_compatibility(self):
        for raw, expected in [(b"23,157,623\r\n", ["23","157","623"]),
                              (b"HORT,-5.2,0,1e2\r\n", ["-5.2","0","1e2"]),
                              (b"0,1,2,3,4,5,6,7\n", list("01234567")),
                              (b"8,17,19       \r\n", ["8","17","19"])]:
            self.assertEqual(gateway.parse_frame(raw)[1], expected)

    def test_invalid_csv(self):
        for raw in (b"2,3'.35\n", b"2,,35\n", b"8,16,19", b"1,NaN\n",
                    b"1,inf\n", b"1,2,3,4,5,6,7,8,9\n",
                    b"1,2,\xff\n", b"2,3,4 5,6,7\n"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                gateway.parse_frame(raw)

    def test_expected_count(self):
        with self.assertRaises(ValueError):
            gateway.parse_frame(b"917,19\n", expected_fields=3)

    def test_crc_and_corruption(self):
        body = b"14,21,21"
        crc = binascii.crc_hqx(body, 0xffff)
        raw = b"@" + body + f"*{crc:04X}\n".encode()
        self.assertEqual(gateway.parse_frame(raw, 3)[1], ["14","21","21"])
        self.assertEqual(gateway.parse_frame(b"14,21,21\n", 3)[1], ["14","21","21"])
        for bad in (raw.replace(b",21,",b",1,"), raw[1:]):
            with self.assertRaises(ValueError):
                gateway.parse_frame(bad, 3)

    def test_fragmented_line_and_resync(self):
        r = gateway.FrameReader()
        self.assertEqual(r.feed(b"stale\n14,", 0)[0], [])
        self.assertEqual(r.feed(b"21,21\r", 0.1)[0], [])
        self.assertEqual(r.feed(b"\n", 0.2)[0], [b"14,21,21\r\n"])
        self.assertEqual(r.feed(b"8,1", 1)[0], [])
        self.assertEqual(r.feed(b"", 4), ([], 1))
        self.assertEqual(r.feed(b"9\n10,17,20\n", 5)[0], [b"10,17,20\n"])

    def test_oversize_resync(self):
        r = gateway.FrameReader()
        r.feed(b"start\n", 0)
        self.assertEqual(r.feed(b"x"*513, 1), ([], 1))
        self.assertEqual(r.feed(b"end\n1,2,3\n", 1.1)[0], [b"1,2,3\n"])

    def test_reconnect_after_unplug_and_port_change(self):
        app = gateway.GatewayApp.__new__(gateway.GatewayApp)
        app.stop_event = threading.Event()
        app._initialize_channel = MagicMock()
        app.cfg = {"api_key": "TEST", "interval": 15, "name_mapping":{"1":"PM1.0","2":"PM2.5","3":"PM10"}}
        app.last_raw_response = app.last_sent_line = app.last_entry_id = ""
        app.ui = MagicMock()
        first, second = MagicMock(), MagicMock()
        first.is_open = second.is_open = True
        first.readline.side_effect = gateway.serial.SerialException("disconnected")
        def receive(*args):
            app.stop_event.set()
            return b"SYNC\nPM1.0:14\nPM2.5:21\nPM10:21\r\n"
        second.readline.side_effect = receive
        result = MagicMock()
        result.ok = True
        result.text = '{"entry_id": 45}'
        result.json.return_value = {"entry_id": 45}
        with (
            patch.object(gateway, "find_microbit_port", side_effect=[None, "COM3", "COM9"]),
            patch.object(gateway.serial, "Serial", side_effect=[first, second]) as opened,
            patch.object(gateway.requests, "post", return_value=result) as post,
            patch.object(gateway, "RETRY_DELAY", 0),
        ):
            app.run_gateway()
        self.assertEqual([x.args[0] for x in opened.call_args_list], ["COM3", "COM9"])
        self.assertTrue(first.close.called)
        self.assertTrue(second.close.called)
        post.assert_called_once()
        self.assertEqual(app.last_entry_id, "45")

    def test_wrong_known_usb_not_selected(self):
        p = SimpleNamespace(device="COM9", description="mbed unrelated",
                            vid=0x1234, pid=0x5678)
        with patch.object(gateway.list_ports, "comports", return_value=[p]):
            self.assertIsNone(gateway.find_microbit_port())

    def test_named_parser_and_mapping(self):
        self.assertEqual(gateway.parse_named(b"PM2.5:21\r\n"), ("PM2.5", "21"))
        self.assertIsNone(gateway.parse_named(b"PM2.5:21"))
        self.assertIsNone(gateway.parse_named(b"PM2.5:NaN\n"))
        self.assertIsNone(gateway.parse_named(b"10,20,30\n"))
        batch = gateway.NamedBatch()
        batch.configure({"2": "Humitat", "5": "Temperatura"})
        self.assertIsNone(batch.ingest("Temperatura", "23", 0))
        self.assertEqual(batch.ingest("Humitat", "50", 1), {"field2":"50","field5":"23"})
        batch.clear()
        self.assertIsNone(batch.ingest("Humitat", "51", 2))
        self.assertIsNone(batch.ingest("Temperatura", "24", 125))
        batch.configure({"1":"Temperatura"})
        self.assertEqual(batch.ingest("Temperatura","25",126), {"field1":"25"})

    def test_cadence_15_minutes(self):
        c=gateway.ReadingCadence()
        c.observe("T",0)
        self.assertIsNone(c.period("T"))
        self.assertFalse(c.overdue("T",899))
        c.observe("T",900)
        self.assertIsNone(c.period("T"))
        c.observe("T",1800)
        self.assertEqual(c.period("T"),900)
        self.assertFalse(c.overdue("T",2699))
        self.assertFalse(c.overdue("T",3150))
        self.assertTrue(c.overdue("T",3151))
        c.observe("T",3600)
        self.assertFalse(c.overdue("T",3600))

    def test_cadence_distinct_sensors_and_change(self):
        c=gateway.ReadingCadence()
        for n in (0,20,40):
            c.observe("T",n)
        for n in (0,900,1800):
            c.observe("H",n)
        self.assertEqual(c.period("T"),20)
        self.assertEqual(c.period("H"),900)
        self.assertTrue(c.overdue("T",86))
        c.observe("T",940)
        self.assertEqual(c.period("T"),900)
        c.observe("T",960)
        c.observe("T",980)
        self.assertEqual(c.period("T"),20)
        c.reset()
        self.assertIsNone(c.period("H"))

    def test_cadence_ui_state_keeps_sent_reading(self):
        self.assertIn("Enviat",gateway.sample_state(("23",100),100,900,False,False,True))
        self.assertEqual(gateway.sample_state(("23",100),100,None,False,False,True),"Enviat · esperant següent")
        self.assertEqual(gateway.sample_state(("23",100),100,900,True,False,True),"Lectura endarrerida")
        self.assertEqual(gateway.sample_state(None,None,None,False,False,True),"Pendent de primera lectura")
        self.assertEqual(gateway.sample_state(("23",100),100,900,False,True,True),"Pausat")
        self.assertEqual(gateway.sample_state(("23",100),100,900,False,False,False),"Port desconnectat")

    def test_private_labels_use_read_key(self):
        response=MagicMock()
        response.json.return_value={"channel":{"id":3525716,"field1":"Temperatura"}}
        with patch.object(gateway.requests,"get",return_value=response) as get:
            labels=gateway.public_field_labels("3525716","READ-TEST")
            self.assertEqual(labels["field1"],"Temperatura")
            self.assertEqual(get.call_args.kwargs["params"],{"results":0,"api_key":"READ-TEST"})

    def test_partial_batch_sends_without_missing_sensor(self):
        batch=gateway.PartialBatch()
        batch.configure({"1":"Temperatura","2":"Humitat","3":"Llum"})
        batch.ingest("Temperatura","23",100)
        batch.ingest("Llum","42",100.1)
        self.assertEqual(batch.ready(100.5,80,15),{})
        self.assertEqual(batch.ready(101.1,80,15),{"field1":"23","field3":"42"})
        batch.clear()
        self.assertEqual(batch.ready(116,101.1,15),{})

    def test_partial_batch_interval_and_freshness(self):
        batch=gateway.PartialBatch(30)
        batch.configure({"1":"T","2":"H"})
        batch.ingest("T","23",100)
        self.assertEqual(batch.ready(110,100,15),{})
        batch.ingest("H","50",114)
        self.assertEqual(batch.ready(115,100,15),{"field1":"23","field2":"50"})
        self.assertEqual(batch.ready(131,100,15),{"field2":"50"})
        self.assertEqual(batch.ready(145,100,15),{})
        batch.ingest("T","24",146)
        batch.configure({"3":"T"})
        self.assertEqual(batch.ready(150,100,15),{})

    def test_status_only_identification(self):
        response = MagicMock()
        response.json.return_value = {"entry_id": 25, "channel_id": 3525716}
        with patch.object(gateway.requests,"post",return_value=response) as post:
            self.assertEqual(gateway.identify_channel("TEST"),"3525716")
            payload=post.call_args.kwargs["data"]
            self.assertEqual(set(payload), {"api_key","status"})
            self.assertEqual(payload["api_key"],"TEST")

    def test_identification_rejected(self):
        response=MagicMock()
        response.json.return_value=0
        with patch.object(gateway.requests,"post",return_value=response):
            with self.assertRaises(ValueError):
                gateway.identify_channel("TEST")

    def test_public_labels(self):
        response=MagicMock()
        response.json.return_value={"channel":{"id":3525716,"field1":"Temperatura","field2":"Humitat"}}
        with patch.object(gateway.requests,"get",return_value=response) as get:
            labels=gateway.public_field_labels("3525716")
            self.assertEqual(labels["field1"],"Temperatura")
            self.assertEqual(labels["field2"],"Humitat")
            self.assertEqual(labels["field8"],"")
            self.assertEqual(get.call_args.kwargs["params"],{"results":0})

    def test_initialization_once(self):
        app=gateway.GatewayApp.__new__(gateway.GatewayApp)
        app.cfg={"api_key":"TEST"}
        app.stop_event=threading.Event()
        app.last_attempt=float("-inf")
        app.ui=MagicMock()
        app._read_labels=MagicMock()
        with patch.object(gateway,"identify_channel",return_value="3525716") as identify, patch.object(gateway,"save_config"):
            app._initialize_channel(15)
            app._initialize_channel(15)
        identify.assert_called_once_with("TEST")
        self.assertEqual(app.cfg["verified_channel_id"],"3525716")
        self.assertGreater(app.last_attempt,0)
        self.assertEqual(app._read_labels.call_count,2)

    def test_private_channel_fallback(self):
        app=gateway.GatewayApp.__new__(gateway.GatewayApp)
        app.cfg={"api_key":"TEST","verified_channel_id":"3525716"}
        with patch.object(gateway,"public_field_labels",side_effect=gateway.requests.HTTPError("private")):
            app._read_labels("TEST","3525716")
        self.assertIn("Field 1",app.channel_note)

    def test_config_store_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            user_path = str(folder / "saved" / "config.json")
            portable = str(folder / "portable.json")
            legacy = str(folder / "old.json")
            with (
                patch.object(gateway, "USER_CONFIG_PATH", user_path),
                patch.object(gateway, "PORTABLE_CONFIG_PATH", portable),
                patch.object(gateway, "LEGACY_CONFIG_PATH", legacy),
            ):
                gateway.save_config({"api_key": "EXAMPLE-NOT-REAL", "interval": 15})
                self.assertTrue(Path(user_path).is_file())
                self.assertEqual(
                    gateway.load_config()["api_key"], "EXAMPLE-NOT-REAL"
                )

    def test_config_legacy_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            user_path = str(folder / "user" / "config.json")
            portable = str(folder / "portable.json")
            legacy = str(folder / "legacy.json")
            Path(legacy).write_text(
                json.dumps({"api_key": "EXAMPLE", "interval": 20}),
                encoding="utf-8",
            )
            with (
                patch.object(gateway, "USER_CONFIG_PATH", user_path),
                patch.object(gateway, "PORTABLE_CONFIG_PATH", portable),
                patch.object(gateway, "LEGACY_CONFIG_PATH", legacy),
            ):
                self.assertEqual(gateway.load_config()["interval"], 20)
                self.assertTrue(Path(user_path).exists())

    def test_numeric_first_field(self):
        self.assertTrue(gateway.GatewayApp.is_number("23"))
        self.assertTrue(gateway.GatewayApp.is_number("-5.2"))
        self.assertFalse(gateway.GatewayApp.is_number("HORT"))

    def test_send_fields_to_thingspeak(self):
        app = gateway.GatewayApp.__new__(gateway.GatewayApp)
        app.stop_event = threading.Event()
        app._initialize_channel = MagicMock()
        app.cfg = {"api_key": "EXAMPLE-NOT-REAL", "interval": 15, "name_mapping":{"1":"Temperatura","3":"PM2.5","8":"Humitat"}}
        app.last_raw_response = ""
        app.last_sent_line = ""
        app.last_entry_id = ""
        statuses = []
        app.ui = lambda *args: statuses.append(args)

        fake_serial = MagicMock()
        fake_serial.is_open = True

        def first_readline(*args):
            app.stop_event.set()
            return b"SYNC\n23,157,623\r\nTemperatura:23\nPM2.5:21\nHumitat:50\n"

        fake_serial.readline.side_effect = first_readline
        response = MagicMock()
        response.text = '{"entry_id": 42}'
        response.ok = True
        response.json.return_value = {"entry_id": 42}

        with (
            patch.object(gateway, "find_microbit_port", return_value="COM7"),
            patch.object(gateway.serial, "Serial", return_value=fake_serial),
            patch.object(gateway.requests, "post", return_value=response) as post,
            patch.object(gateway.time, "sleep"),
            patch.object(gateway.time, "time", return_value=100.0),
        ):
            app.run_gateway()

        post.assert_called_once()
        _, kwargs = post.call_args
        self.assertEqual(kwargs["data"]["api_key"], "EXAMPLE-NOT-REAL")
        self.assertEqual(kwargs["data"]["field1"], "23")
        self.assertNotIn("field2", kwargs["data"])
        self.assertEqual(kwargs["data"]["field3"], "21")
        self.assertEqual(kwargs["data"]["field8"], "50")
        self.assertEqual(app.last_entry_id, "42")
        self.assertTrue(any("Enviant" in status[0] for status in statuses))
        self.assertTrue(fake_serial.close.called)


if __name__ == "__main__":
    unittest.main()
