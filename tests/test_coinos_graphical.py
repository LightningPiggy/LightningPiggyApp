import unittest
import lvgl as lv
from mpos import SharedPreferences, Intent, DisplayMetrics
from mpos.activity_navigator import ActivityNavigator
from mpos.ui import back_screen, view
from mpos.ui.testing import wait_for_render
from coinos_setup import CoinosSetup, SIGNUP, empty_wallet


class TestCoinos(unittest.TestCase):
    def test_isolation_and_consent(self):
        prefs = SharedPreferences("com.lightningpiggy.test.coinos")
        ed = prefs.edit()
        ed.remove_all()
        ed.put_string("nwc_url", "existing")
        ed.commit()
        self.assertFalse(empty_wallet(prefs, ""))
        self.assertTrue(empty_wallet(prefs, "_3"))
        self.assertEqual(SIGNUP, "https://coinos.io/")
        intent = Intent(activity_class=CoinosSetup)
        intent.putExtra("setting", {"suffix": "_3"})
        intent.putExtra("prefs", prefs)
        ActivityNavigator.startActivity(intent)
        wait_for_render(iterations=45)
        page = view.screen_stack[-1][0]
        self.assertTrue(isinstance(page, CoinosSetup))
        for index in (0, 1, 2):
            page.page.update_layout()
            if index == 1:
                self.assertTrue(page.page.get_child(0).get_child(1).get_width() > 70)
            page.page.get_child(2).send_event(lv.EVENT.CLICKED, None)
            wait_for_render(iterations=45)
        self.assertEqual(view.screen_stack[-1][0].setting["key"], "nwc_url_3")
        back_screen()
        wait_for_render(iterations=45)
        page._result({"result_code": True, "data": {"value": "invalid"}})
        self.assertIsNone(prefs.get_string("nwc_url_3"))
        self.assertIsNone(prefs.get_string("wallet_type_3"))
        self.assertEqual(prefs.get_string("nwc_url"), "existing")
        url = "nostr+walletconnect://" + "a"*64 + "?relay=wss://example.invalid&secret=" + "b"*64
        page._result({"result_code": True, "data": {"value": url}})
        wait_for_render(iterations=45)
        self.assertEqual(prefs.get_string("nwc_url_3"), url)
        self.assertEqual(prefs.get_string("wallet_type_3"), "nwc")
        self.assertEqual(prefs.get_string("nwc_url"), "existing")
