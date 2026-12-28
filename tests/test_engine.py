import os
import sys
import unittest
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.downloader import DownloadManager, TaskState

class TestDownloadEngine(unittest.TestCase):
    def setUp(self):
        self.mgr = DownloadManager(save_dir=os.path.abspath("test_downloads"))
        self.mgr.db.set_setting("global_speed_kb", 0)

    def tearDown(self):
        # Cleanup tasks
        for tid in list(self.mgr.tasks.keys()):
            self.mgr.remove_task(tid)
            
    def test_manager_initialization(self):
        self.assertIsNotNone(self.mgr.db)
        self.assertEqual(len(self.mgr.tasks), 0)
        
    def test_task_queuing(self):
        tid = self.mgr.add_task("http://ipv4.download.thinkbroadband.com/5MB.zip", "test_file.zip")
        self.assertIn(tid, self.mgr.tasks)
        task = self.mgr.tasks[tid]
        self.assertEqual(task.state, TaskState.QUEUED)
        self.mgr.pause_task(tid)
        self.assertEqual(task.state, TaskState.PAUSED)

if __name__ == "__main__":
    unittest.main()
