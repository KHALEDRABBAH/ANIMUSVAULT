import logging
logging.basicConfig(level=logging.INFO)
from engine.downloader import DownloadTask, TaskState
import time

task = DownloadTask(task_id='TEST01', url='magnet:?xt=urn:btih:3A38706240212F3BE9CE3CA3EC3A81A9DF66F945&dn=ubuntu-22.04.3-desktop-amd64.iso', save_dir='.')

def prog(tid, dl, tot, spd):
    print(f'Progress: {dl}/{tot} - Speed: {spd/1024/1024:.2f} MB/s')

task.signals.progress.connect(prog)
task.engine = 'aria2'
task.start()
time.sleep(10)
task.stop()

