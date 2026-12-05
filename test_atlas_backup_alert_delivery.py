import datetime
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from atlas.research import backup_alert_delivery as backup

class BackupDeliveryTests(unittest.TestCase):
    def test_partial_delivery_retains_unknown_and_continues(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            row={"venue":"OKX","symbol":"BTC","timeframe":"1h","alert":True,"candle_close":datetime.datetime.now(datetime.timezone.utc).isoformat()}
            (root/"latest.json").write_text(json.dumps([row]))
            def checkpoint(root,state,public=None):
                (root/"delivery.json").write_text(json.dumps(state))
                if public is not None:(root/"public-receipts.json").write_text(json.dumps(public))
            with patch.dict(os.environ,{"GITHUB_WORKSPACE":d,"TELEGRAM_TOKEN":"fixture","TELEGRAM_CHAT_ID":"1","TELEGRAM_GROUP_CHAT_ID":"2"}),patch.object(backup,"checkpoint",side_effect=checkpoint),patch.object(backup,"message",return_value="fixture"),patch.object(backup,"send_telegram",side_effect=[("unknown",None,None),("sent",{"result":{"message_id":7}},None)]) as send,patch.object(backup.time,"sleep"):
                backup.main()
                self.assertEqual(send.call_count,2)
                state=json.loads((root/"delivery.json").read_text())
                self.assertEqual({v["state"] for v in state.values()},{"unknown","sent"})
                self.assertEqual(len(json.loads((root/"public-receipts.json").read_text())),1)
                backup.main()
                self.assertEqual(send.call_count,2)
