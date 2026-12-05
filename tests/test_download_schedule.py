import datetime as dt
import unittest

from download_schedule import is_download_time


class DownloadScheduleTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {
            "download_schedule_enabled": True,
            "download_start": "02:00",
            "download_end": "07:00",
        }

    def test_start_is_inclusive(self):
        self.assertTrue(is_download_time(self.cfg, dt.datetime(2026, 1, 1, 2, 0)))

    def test_end_is_exclusive(self):
        self.assertFalse(is_download_time(self.cfg, dt.datetime(2026, 1, 1, 7, 0)))

    def test_inside_window(self):
        self.assertTrue(is_download_time(self.cfg, dt.datetime(2026, 1, 1, 4, 30)))

    def test_outside_window(self):
        self.assertFalse(is_download_time(self.cfg, dt.datetime(2026, 1, 1, 12, 0)))

    def test_disabled_schedule_allows_downloads(self):
        cfg = {**self.cfg, "download_schedule_enabled": False}
        self.assertTrue(is_download_time(cfg, dt.datetime(2026, 1, 1, 12, 0)))

    def test_overnight_window(self):
        cfg = {**self.cfg, "download_start": "22:00", "download_end": "06:00"}
        self.assertTrue(is_download_time(cfg, dt.datetime(2026, 1, 1, 23, 0)))
        self.assertTrue(is_download_time(cfg, dt.datetime(2026, 1, 1, 5, 59)))
        self.assertFalse(is_download_time(cfg, dt.datetime(2026, 1, 1, 6, 0)))

    def test_equal_times_are_rejected(self):
        cfg = {**self.cfg, "download_end": "02:00"}
        with self.assertRaises(ValueError):
            is_download_time(cfg, dt.datetime(2026, 1, 1, 3, 0))

    def test_invalid_time_is_rejected(self):
        cfg = {**self.cfg, "download_start": "25:90"}
        with self.assertRaises(ValueError):
            is_download_time(cfg, dt.datetime(2026, 1, 1, 3, 0))


if __name__ == "__main__":
    unittest.main()
