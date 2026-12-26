import sys
import logging
from logging.handlers import RotatingFileHandler

def setup():
    logger = logging.getLogger("Cherry")
    logger.setLevel(logging.DEBUG)
    
    # 1MB x 3 rotating log file
    handler = RotatingFileHandler(
        r"D:\Cherry\cherry.log", 
        maxBytes=1048576, 
        backupCount=3, 
        encoding="utf-8"
    )
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    class StreamToLogger:
        def __init__(self, logger_instance, level):
            self.logger = logger_instance
            self.level = level
        def write(self, message):
            if message.strip():
                self.logger.log(self.level, message.strip())
        def flush(self):
            pass

    # Redirect stdout/stderr to prevent pythonw.exe crashes
    sys.stdout = StreamToLogger(logger, logging.INFO)
    sys.stderr = StreamToLogger(logger, logging.ERROR)
    
    return logger